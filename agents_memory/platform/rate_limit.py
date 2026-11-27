"""
API 限流和熔断机制

提供 API 限流、熔断器等功能，保护系统免受过载影响。

特性:
- 基于令牌桶的限流算法
- 滑动窗口限流
- 熔断器模式
- 可信代理名单：仅当直连对端位于名单（IP/CIDR）内时才采信 X-Forwarded-For / X-Real-IP
- 按调用方限流：带 Bearer 凭据的请求按凭据（解析后的 token）哈希计数，其余按客户端 IP 计数；
  凭据未通过认证（鉴权依赖未设置 request.state.authenticated）的请求同时计入客户端 IP；
  /health 不限流，/ready 仅对可信代理与回环地址不限流；
  全局共享桶默认关闭（RATE_LIMIT_PER_SECOND > 0 时开启）
- IP 限流表为 LRU：表满时逐出最久未访问的条目，而不是拒绝新 IP
- 熔断器按路由模板归一化（/teams/111 与 /teams/222 共用 /teams/{team_id} 的熔断器），
  熔断表同为 LRU：表满时逐出最久未访问的条目，而不是无限增长

作用域 / 重要限制（per-process / 进程内）:
    本模块的所有限流器、熔断器与中间件状态（令牌桶余量、滑动窗口计数、
    IP 限流表、熔断器状态）都只保存在**单个进程的内存**中，**不**跨进程或
    跨实例共享，也没有任何分布式 / Redis 后端支持。

    因此在多 worker（如 uvicorn ``--workers N`` 或多副本部署）下，每个进程各自
    独立计数，实际生效的全局速率约为「配置值 × 进程数」。如需真正的分布式限流，
    需要引入外部共享存储（如 Redis），目前尚未实现。
"""

import hashlib
import ipaddress
import logging
import re
import socket
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Request, Response
from starlette.routing import Match

from agents_memory.memory.errors import DEAD_STORE_ANSWER

from .circuit_breaker import (  # noqa: F401  re-exported
    _STATE_HISTORY_MAX,
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerOpenError,
    CircuitState,
)
from .error_handlers import render_error
from .rate_limit_buckets import (  # noqa: F401  re-exported
    DEFAULT_RATE_LIMIT_BURST,
    DEFAULT_RATE_LIMIT_PER_MINUTE,
    DEFAULT_RATE_LIMIT_PER_SECOND,
    RateLimitConfig,
    RateLimiter,
    SlidingWindowLimiter,
    TokenBucket,
    _env_float,
    _env_int,
    _env_str_list,
)

logger = logging.getLogger(__name__)

# 有界增长上限：IP 限流表只保留最多少量条目，防止长跑进程内存无界增长。
_MAX_IP_LIMITERS = 10_000
# 路由熔断表上限。正常只会有「路由模板数 + 少量 404 原始路径」个熔断器，
# 远小于 IP 表；404 原始路径键由 LRU 逐出兜底，攻击者轮换无限 distinct
# 路径（如 /teams/<random>）也无法撑爆进程内存。
_MAX_ROUTE_BREAKERS = 1_000

# 不经过熔断器的路由：健康检查与内部端点不应被业务路由的失败拖垮。
# /health 也不计入任何限流：编排器的高频探测不能把服务判死（MCQ-01）。/ready 每次都查库，
# 只对可信代理与回环地址（编排器、网关 /healthz）豁免，其余调用方照常按 IP 限流。
_BREAKER_EXEMPT_PATHS = frozenset({"/health", "/ready"})
_BREAKER_EXEMPT_PREFIXES = ("/_internal/",)


# ========== FastAPI 中间件 ==========


def _limited(request: Request, details: dict, headers: dict[str, str]) -> Response:
    """429 ``RATE_LIMITED`` from the one catalog; ``Retry-After`` stays the window length."""
    response = render_error(request, "RATE_LIMITED", details)
    response.headers.update({**headers, "Retry-After": "60"})
    return response


def _dead_store_answer(request: Request) -> Callable[[Response], bool]:
    """The breaker's judge for one request: its answer said the store is dead.

    The answer is rendered inside the app, so the status cannot tell. The handlers and the tools
    RPC flag it on the request's state (:func:`agents_memory.memory.errors.note_dead_store`); any
    other answer, 5xx or not, is not a failure. An exception still counts as one."""
    return lambda _response: getattr(request.state, DEAD_STORE_ANSWER, False)


# Unset or blank AGENT_TRUSTED_PROXIES trusts only loopback (the native gateway); compose passes "gateway".
DEFAULT_TRUSTED_PROXIES = ("127.0.0.1", "::1")
_HOSTNAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_HOST_TTL_S = 30.0
_host_cache: dict[str, tuple[float, frozenset]] = {}


def _trusted_proxies_env() -> tuple[str, ...]:
    return _env_str_list("AGENT_TRUSTED_PROXIES") or DEFAULT_TRUSTED_PROXIES


def _proxy_nets(entries) -> list:
    """可信代理名单解析为 ipaddress 网络对象；主机名（如 compose 的 ``gateway``）保留为字符串，
    比对时解析；无法解析的条目记警告后跳过"""
    nets: list = []
    for entry in entries:
        try:
            nets.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            if _HOSTNAME_RE.fullmatch(entry):
                nets.append(entry)
            else:
                logger.warning("Ignoring unparsable trusted proxy entry: %r", entry)
    return nets


def _host_addresses(host: str) -> frozenset:
    """A hostname's current addresses, cached 30 s (a recreated container gets a new address).

    shortcut: blocking getaddrinfo at most once per host per 30 s; move off the loop if DNS gets slow.
    """
    now = time.monotonic()
    hit = _host_cache.get(host)
    if hit and now - hit[0] < _HOST_TTL_S:
        return hit[1]
    try:
        infos = socket.getaddrinfo(host, None)
        addresses = frozenset(ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos)
    except (OSError, ValueError):
        addresses = frozenset()
    _host_cache[host] = (now, addresses)
    return addresses


def client_ip(request: Request, trusted_nets: list | None = None) -> str:
    """获取客户端 IP

    仅当直连对端（transport peer）位于可信代理名单内时才采信
    ``X-Forwarded-For`` / ``X-Real-IP``，否则一律使用
    传输层对端 IP，防止客户端伪造代理头绕过限流。``trusted_nets`` 缺省时
    读取 ``AGENT_TRUSTED_PROXIES``（路由按 IP 计数邮件请求时使用）。
    """
    nets = _proxy_nets(_trusted_proxies_env()) if trusted_nets is None else trusted_nets
    peer = request.client.host if request.client else None

    if peer is not None and _is_trusted(peer, nets):
        hops = [
            hop.strip()
            for hop in request.headers.get("X-Forwarded-For", "").split(",")
            if hop.strip()
        ]
        # Proxies append, so only entries right of the last trusted hop are vouched for; the left
        # end is the client's own.
        for hop in reversed(hops):
            if not _is_trusted(hop, nets):
                return hop
        if hops:
            return hops[0]

        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip

    if peer is not None:
        return peer

    return "unknown"


def _credential_key(authorization: str | None) -> str | None:
    """Limiter key for a bearer, parsed as ``require_live_principal`` parses it (so case and spacing
    variants of one token share one budget); a hash, so the table never holds a bearer. None if not a bearer."""
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return "credential:" + hashlib.sha256(token.encode()).hexdigest()[:32]


def _is_trusted(host: str, nets: list) -> bool:
    """直连对端是否位于可信代理名单（IP 或 CIDR）内"""
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(addr in (_host_addresses(net) if isinstance(net, str) else net) for net in nets)


@dataclass
class MiddlewareConfig:
    """中间件配置"""

    # 全局（所有调用方共享）令牌桶：默认关闭，仅当 RATE_LIMIT_PER_SECOND 设为大于 0 时开启——
    # 共享桶会让少数人的突发请求把所有人 429（MCQ-01）。
    rate_limit_enabled: bool = field(
        default_factory=lambda: _env_float("RATE_LIMIT_PER_SECOND", 0.0) > 0
    )
    rate_limit_per_second: float = field(
        default_factory=lambda: _env_float("RATE_LIMIT_PER_SECOND", DEFAULT_RATE_LIMIT_PER_SECOND)
    )
    rate_limit_per_minute: int = field(
        default_factory=lambda: _env_int("RATE_LIMIT_PER_MINUTE", DEFAULT_RATE_LIMIT_PER_MINUTE)
    )

    # 熔断器配置
    circuit_breaker_enabled: bool = True
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_timeout: float = 60.0

    # 按调用方限流：带凭据的请求按凭据哈希计数，其余按客户端 IP 计数
    ip_limit_enabled: bool = True
    ip_limit_per_minute: int = field(
        default_factory=lambda: _env_int("RATE_LIMIT_IP_PER_MINUTE", 50)
    )

    # 可信代理名单（IP 或 CIDR，逗号分隔，经 AGENT_TRUSTED_PROXIES 配置）：
    # 仅当直连对端（request.client.host）位于名单内时才采信 X-Forwarded-For /
    # X-Real-IP。未设置或为空时仅信任回环地址（本机网关）；compose 传入 ``gateway``。
    trusted_proxies: tuple[str, ...] = field(default_factory=_trusted_proxies_env)


class RateLimitMiddleware:
    """
    限流中间件

    为 FastAPI 应用添加限流功能。

    客户端 IP 仅在直连对端位于可信代理名单（``MiddlewareConfig.trusted_proxies``）
    内时才取自 ``X-Forwarded-For`` / ``X-Real-IP``，否则一律使用传输层对端 IP，
    防止客户端伪造代理头绕过限流。
    """

    def __init__(self, config: MiddlewareConfig | None = None, app: FastAPI | None = None):
        self.config = config or MiddlewareConfig()

        # 全局限流器
        self.global_limiter = RateLimiter(
            RateLimitConfig(
                requests_per_second=self.config.rate_limit_per_second,
                requests_per_minute=self.config.rate_limit_per_minute,
                enabled=self.config.rate_limit_enabled,
            )
        )

        # IP 限流器：OrderedDict 实现 LRU——命中时 move_to_end，
        # 表满时 popitem(last=False) 逐出最久未访问的条目
        self.ip_limiters: OrderedDict[str, SlidingWindowLimiter] = OrderedDict()

        # 可信代理名单：预先解析为 ipaddress 网络对象（纯 IP 视为 /32、/128）；
        # 无法解析的条目记警告后跳过
        self._trusted_proxy_nets = _proxy_nets(self.config.trusted_proxies)

        # 熔断器：按路由模板隔离（LRU，上限见 _MAX_ROUTE_BREAKERS），
        # 一个路由的失败不会拖垮其他路由；表满逐出最久未访问的熔断器
        self.circuit_breakers: OrderedDict[str, CircuitBreaker] = OrderedDict()

        # 可选的 FastAPI 应用引用：用于把请求路径归一化为路由模板。
        # 中间件运行在路由分发之前（scope['route'] 此刻尚未设置），
        # 只能拿应用路由表自行预匹配；为 None 时一律退回原始路径。
        self._app = app

    async def __call__(self, request: Request, call_next) -> Response:
        """
        中间件处理

        Args:
            request: FastAPI 请求
            call_next: 下一个中间件/路由

        Returns:
            Response
        """
        raw_path = request.url.path
        ip = self._get_client_ip(request)
        if raw_path == "/health" or (raw_path == "/ready" and self._is_probe_peer(ip)):
            return await call_next(request)  # probes: never limited, never behind a breaker

        credential = _credential_key(request.headers.get("authorization"))
        ip_headers = {
            "X-RateLimit-Limit": str(self.config.ip_limit_per_minute),
            "X-RateLimit-Remaining": "0",
        }
        if self.config.ip_limit_enabled:
            if credential:
                # A credential gets its own budget; an address that already spent its budget (on anonymous
                # or refused-credential calls) cannot dodge it by inventing bearers.
                if self._ip_exhausted(ip):
                    return _limited(request, {"limit_type": "ip"}, ip_headers)
                if not await self._check_ip_limit(credential):
                    return _limited(request, {"limit_type": "credential"}, ip_headers)
            elif not await self._check_ip_limit(ip):
                return _limited(request, {"limit_type": "ip"}, ip_headers)

        # 检查全局限流（默认关闭）
        if self.config.rate_limit_enabled and not await self.global_limiter.is_allowed():
            stats = self.global_limiter.get_stats()
            remaining = max(0, self.config.rate_limit_per_minute - stats["window_requests"])
            return _limited(
                request,
                {"limit_type": "global", **stats},
                {
                    "X-RateLimit-Limit": str(self.config.rate_limit_per_minute),
                    "X-RateLimit-Remaining": str(remaining),
                },
            )

        response = await self._dispatch(request, call_next, raw_path)
        if (
            credential
            and self.config.ip_limit_enabled
            and not getattr(request.state, "authenticated", False)
        ):
            await self._check_ip_limit(
                ip
            )  # a bearer that did not authenticate counts against its address
        return response

    async def _dispatch(self, request: Request, call_next, raw_path: str) -> Response:
        """通过熔断器处理请求（内部端点直接放行，不经熔断器；豁免判断一律基于原始路径）

        路由答了失效的存储也算失败：错误处理器把存储错误变成应用内的 503 响应，它不会以
        异常的形式到达熔断器，所以熔断器读响应留在请求上的标记。其他 5xx 响应（调用方自己
        无法解析的请求体、未配置的邮件服务）不是存储的错，不算失败。"""
        if self._is_breaker_exempt(raw_path):
            return await call_next(request)

        # 参数化路由按模板归一化（/teams/111 → /teams/{tenant}）共用熔断器；
        # 未命中路由（404）退回原始路径。两种键都受 _MAX_ROUTE_BREAKERS 约束。
        breaker = self._get_breaker(self._resolve_breaker_scope(request))
        try:
            return await breaker.call(call_next, request, failed=_dead_store_answer(request))
        except CircuitBreakerOpenError:
            stats = breaker.get_stats()
            # The breaker opens on repeated dead-store answers from one route.
            response = render_error(
                request, "STORE_UNAVAILABLE", {"reason": "circuit_open", **stats}
            )
            response.headers["Retry-After"] = str(int(stats["time_until_retry"]))
            return response

    @staticmethod
    def _is_breaker_exempt(path: str) -> bool:
        """健康检查与内部端点不经过熔断器"""
        return path in _BREAKER_EXEMPT_PATHS or path.startswith(_BREAKER_EXEMPT_PREFIXES)

    def _resolve_breaker_scope(self, request: Request) -> str:
        """把请求归一化为熔断器作用域键：优先路由模板，未命中退回原始路径。"""
        template = self._match_route_template(request)
        return template if template is not None else request.url.path

    def _match_route_template(self, request: Request) -> str | None:
        """Pre-match the app's route table for the request's route template (``/teams/{team_id}``).

        The middleware runs before Starlette routes, so ``request.scope['route']`` is not set yet;
        this matches with the router's own ``matches`` semantics. A FULL match's template wins;
        without one, the first PARTIAL (a 405 belongs to that route too). No match (a 404) is
        ``None``: the caller falls back to the raw path."""
        if self._app is None:
            return None
        partial: str | None = None
        for template, matches in self._route_table():
            match, _child_scope = matches(request.scope)
            if match == Match.FULL:
                return template
            if match == Match.PARTIAL and partial is None:
                partial = template
        return partial

    def _route_table(self):
        """``(template, matches)`` for the app's routes, in the router's own dispatch order.

        A router included under a prefix (``app.include_router(r, prefix="/am/v1")``) is one entry
        of ``app.routes`` with no ``path`` of its own, which is where the platform's parameterized
        routes live. Its routes are its effective route contexts, nested includes flattened
        depth-first, each carrying the full template. A static frontend build served with
        ``router.frontend`` is matched after these and is not listed: its paths keep a raw-path
        breaker, like any path no route matches."""
        for route in self._app.routes:
            contexts = getattr(route, "effective_route_contexts", None)
            if callable(contexts):
                for leaf in contexts():
                    starlette = getattr(leaf, "starlette_route", None)
                    yield getattr(starlette, "path_format", None) or leaf.path_format, leaf.matches
                continue
            matches = getattr(route, "matches", None)
            path = getattr(route, "path", None)
            if matches is None or not isinstance(path, str):
                continue
            yield path, matches

    def _get_breaker(self, path: str) -> CircuitBreaker:
        """按路由路径获取（或惰性创建）熔断器，实现失败隔离。

        circuit_breakers 为 LRU 表：命中即 ``move_to_end`` 标记最近使用，
        表满时 ``popitem(last=False)`` 逐出最久未访问的熔断器（上限见
        ``_MAX_ROUTE_BREAKERS``）——否则攻击者轮换无限 distinct 路径即可
        撑爆进程内存。
        """
        breaker = self.circuit_breakers.get(path)
        if breaker is None:
            if len(self.circuit_breakers) >= _MAX_ROUTE_BREAKERS:
                self.circuit_breakers.popitem(last=False)
            breaker = CircuitBreaker(
                CircuitBreakerConfig(
                    failure_threshold=self.config.circuit_breaker_failure_threshold,
                    timeout=self.config.circuit_breaker_timeout,
                    enabled=self.config.circuit_breaker_enabled,
                ),
                name=f"route:{path}",
            )
            self.circuit_breakers[path] = breaker
        else:
            # 命中即标记为最近使用
            self.circuit_breakers.move_to_end(path)
        return breaker

    def _get_client_ip(self, request: Request) -> str:
        """获取客户端 IP（见模块函数 :func:`client_ip`）"""
        return client_ip(request, self._trusted_proxy_nets)

    def _is_probe_peer(self, ip: str) -> bool:
        """Loopback (the container healthcheck) or a trusted proxy calling for itself (the gateway's /healthz)."""
        try:
            if ipaddress.ip_address(ip).is_loopback:
                return True
        except ValueError:
            return False
        return _is_trusted(ip, self._trusted_proxy_nets)

    def _ip_exhausted(self, ip: str) -> bool:
        """该地址本窗口的预算是否已用完（只读，不计数）"""
        limiter = self.ip_limiters.get(ip)
        return limiter is not None and limiter.get_request_count() >= limiter.max_requests

    async def _check_ip_limit(self, ip: str) -> bool:
        """检查 IP 限流（ip_limiters 为 LRU 表，容量上限见 _MAX_IP_LIMITERS）"""
        limiter = self.ip_limiters.get(ip)
        if limiter is None:
            if len(self.ip_limiters) >= _MAX_IP_LIMITERS:
                # 表已满：逐出最久未访问的条目，而不是拒绝新 IP——
                # 否则攻击者轮换伪造 IP 即可把后续所有新客户端永久 429（自锁）。
                self.ip_limiters.popitem(last=False)
            limiter = SlidingWindowLimiter(
                window_size=60, max_requests=self.config.ip_limit_per_minute
            )
            self.ip_limiters[ip] = limiter
        else:
            # 命中即标记为最近使用
            self.ip_limiters.move_to_end(ip)

        return await limiter.is_allowed()

    def get_stats(self) -> dict[str, Any]:
        """获取中间件统计"""
        return {
            "rate_limiter": self.global_limiter.get_stats(),
            "circuit_breakers": {
                path: breaker.get_stats() for path, breaker in self.circuit_breakers.items()
            },
            "ip_limiters": {
                ip: limiter.get_request_count()
                for ip, limiter in list(self.ip_limiters.items())[:10]  # 只显示前 10 个
            },
        }


def add_rate_limiting(app, config: MiddlewareConfig | None = None) -> RateLimitMiddleware:
    """Add the limiter to ``app`` as an HTTP middleware and return it (``get_stats()`` in process:
    per-caller counters are not public, MSEC-09)."""
    middleware = RateLimitMiddleware(config, app=app)
    app.middleware("http")(middleware)
    return middleware
