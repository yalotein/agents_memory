"""
API 限流和熔断机制

提供 API 限流、熔断器等功能，保护系统免受过载影响。

特性:
- 基于令牌桶的限流算法
- 滑动窗口限流
- 熔断器模式
- 可信代理名单：仅当直连对端位于名单（IP/CIDR）内时才采信 X-Forwarded-For / X-Real-IP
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

import asyncio
import inspect
import ipaddress
import logging
import os
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.routing import Match

logger = logging.getLogger(__name__)

# 限流默认值（可通过环境变量覆盖；未设置时保持原有默认行为）
DEFAULT_RATE_LIMIT_PER_SECOND = 10.0
DEFAULT_RATE_LIMIT_PER_MINUTE = 100
DEFAULT_RATE_LIMIT_BURST = 20

# 有界增长上限：熔断器状态历史与 IP 限流表都只保留最近/最多少量条目，
# 防止长跑进程内存无界增长。
_STATE_HISTORY_MAX = 1000
_MAX_IP_LIMITERS = 10_000
# 路由熔断表上限。正常只会有「路由模板数 + 少量 404 原始路径」个熔断器，
# 远小于 IP 表；404 原始路径键由 LRU 逐出兜底，攻击者轮换无限 distinct
# 路径（如 /teams/<random>）也无法撑爆进程内存。
_MAX_ROUTE_BREAKERS = 1_000

# 不经过熔断器的路由：健康检查与内部端点不应被业务路由的失败拖垮。
_BREAKER_EXEMPT_PATHS = frozenset({"/health"})
_BREAKER_EXEMPT_PREFIXES = ("/_internal/",)


def _env_float(name: str, default: float) -> float:
    """读取浮点型环境变量；未设置或无法解析时保留默认值。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    """读取整型环境变量；未设置或无法解析时保留默认值。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _env_str_list(name: str) -> tuple[str, ...]:
    """读取逗号分隔的字符串环境变量；未设置或为空时返回空元组。"""
    raw = os.environ.get(name)
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


# ========== 限流器 ==========


class RateLimitExceeded(HTTPException):
    """限流异常"""

    def __init__(self, retry_after: int | None = None):
        super().__init__(status_code=429, detail="Rate limit exceeded")
        self.retry_after = retry_after


@dataclass
class RateLimitConfig:
    """限流配置（默认值可由环境变量覆盖，未设置时保持原有默认）"""

    requests_per_second: float = field(
        default_factory=lambda: _env_float("RATE_LIMIT_PER_SECOND", DEFAULT_RATE_LIMIT_PER_SECOND)
    )
    requests_per_minute: int = field(
        default_factory=lambda: _env_int("RATE_LIMIT_PER_MINUTE", DEFAULT_RATE_LIMIT_PER_MINUTE)
    )
    burst_size: int = field(
        default_factory=lambda: _env_int("RATE_LIMIT_BURST_SIZE", DEFAULT_RATE_LIMIT_BURST)
    )
    enabled: bool = True


class TokenBucket:
    """
    令牌桶限流器

    以固定速率生成令牌，请求消耗令牌。
    """

    def __init__(
        self,
        rate: float,  # 令牌生成速率（令牌/秒）
        capacity: int,  # 桶容量
    ):
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.last_update = time.time()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: int = 1) -> bool:
        """
        获取令牌

        Args:
            tokens: 需要的令牌数

        Returns:
            是否成功获取
        """
        async with self._lock:
            now = time.time()
            elapsed = now - self.last_update

            # 添加新令牌
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
            self.last_update = now

            # 检查是否有足够令牌
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True

            return False

    async def wait_for_token(self, tokens: int = 1, timeout: float = 10.0) -> bool:
        """
        等待直到获取到令牌

        Args:
            tokens: 需要的令牌数
            timeout: 超时时间

        Returns:
            是否成功获取
        """
        start = time.time()

        while time.time() - start < timeout:
            if await self.acquire(tokens):
                return True
            await asyncio.sleep(0.01)

        return False

    def get_available_tokens(self) -> float:
        """获取可用令牌数（统计近似值）

        有意不持有锁：仅供统计/观测使用，与 ``acquire`` 并发执行时读到的
        数值可能略有滞后；需要精确判断时请使用 ``acquire``。
        """
        return self.tokens


class SlidingWindowLimiter:
    """
    滑动窗口限流器

    在固定时间窗口内限制请求数。
    """

    def __init__(
        self,
        window_size: int = 60,  # 窗口大小（秒）
        max_requests: int = 100,  # 最大请求数
    ):
        self.window_size = window_size
        self.max_requests = max_requests
        self.requests: deque = deque()
        self._lock = asyncio.Lock()

    async def is_allowed(self) -> bool:
        """
        检查是否允许请求

        Returns:
            是否允许
        """
        async with self._lock:
            now = time.time()

            # 移除窗口外的请求
            while self.requests and self.requests[0] < now - self.window_size:
                self.requests.popleft()

            # 检查是否超过限制
            if len(self.requests) >= self.max_requests:
                return False

            self.requests.append(now)
            return True

    async def wait_until_allowed(self, timeout: float = 10.0) -> bool:
        """
        等待直到允许请求

        Args:
            timeout: 超时时间

        Returns:
            是否允许
        """
        start = time.time()

        while time.time() - start < timeout:
            if await self.is_allowed():
                return True
            await asyncio.sleep(0.1)

        return False

    def get_request_count(self) -> int:
        """获取当前窗口内的请求数（统计近似值）

        有意不持有锁：仅供统计/观测使用，与 ``is_allowed`` 并发执行时
        读到的数值可能略有滞后；窗口清理以 ``is_allowed`` 为准。
        """
        now = time.time()

        # 移除窗口外的请求
        while self.requests and self.requests[0] < now - self.window_size:
            self.requests.popleft()

        return len(self.requests)


class RateLimiter:
    """
    组合限流器

    结合令牌桶和滑动窗口两种算法。
    """

    def __init__(self, config: RateLimitConfig | None = None):
        self.config = config or RateLimitConfig()
        self.token_bucket = TokenBucket(
            rate=self.config.requests_per_second, capacity=self.config.burst_size
        )
        self.sliding_window = SlidingWindowLimiter(
            window_size=60, max_requests=self.config.requests_per_minute
        )

    async def is_allowed(self) -> bool:
        """检查是否允许请求"""
        if not self.config.enabled:
            return True

        # 先检查令牌桶
        if not await self.token_bucket.acquire():
            return False

        # 再检查滑动窗口
        return await self.sliding_window.is_allowed()

    def get_stats(self) -> dict[str, Any]:
        """获取限流统计"""
        return {
            "tokens_available": self.token_bucket.get_available_tokens(),
            "tokens_capacity": self.token_bucket.capacity,
            "window_requests": self.sliding_window.get_request_count(),
            "window_max": self.sliding_window.max_requests,
            "enabled": self.config.enabled,
        }


# ========== 熔断器 ==========


class CircuitState(Enum):
    """熔断器状态"""

    CLOSED = "closed"  # 正常状态
    OPEN = "open"  # 熔断状态
    HALF_OPEN = "half_open"  # 半开状态（尝试恢复）


@dataclass
class CircuitBreakerConfig:
    """熔断器配置"""

    failure_threshold: int = 5  # 失败阈值
    success_threshold: int = 2  # 恢复阈值（半开状态）
    timeout: float = 60.0  # 熔断超时（秒）
    half_open_max_calls: int = 3  # 半开状态最大尝试次数
    enabled: bool = True


class CircuitBreaker:
    """
    熔断器

    当失败率达到阈值时打开熔断器，阻止后续请求。
    """

    def __init__(self, config: CircuitBreakerConfig | None = None, name: str = "default"):
        self.config = config or CircuitBreakerConfig()
        self.name = name
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = 0.0
        self.half_open_calls = 0
        self._lock = asyncio.Lock()
        self._state_history: deque[tuple[CircuitState, float]] = deque(maxlen=_STATE_HISTORY_MAX)

    async def call(self, func: Callable, *args, **kwargs) -> Any:
        """
        通过熔断器调用函数

        Args:
            func: 要调用的函数
            *args: 函数参数
            **kwargs: 函数关键字参数

        Returns:
            函数返回值

        Raises:
            CircuitBreakerOpenError: 熔断器打开时
        """
        if not self.config.enabled:
            return (
                await func(*args, **kwargs)
                if inspect.iscoroutinefunction(func)
                else func(*args, **kwargs)
            )

        # 检查是否可以调用
        async with self._lock:
            if self.state == CircuitState.OPEN:
                # 检查是否可以尝试恢复
                if time.time() - self.last_failure_time >= self.config.timeout:
                    self._transition_to(CircuitState.HALF_OPEN)
                    self.half_open_calls = 0
                else:
                    raise CircuitBreakerOpenError(
                        f"Circuit breaker '{self.name}' is open. "
                        f"Retry after {self.config.timeout - (time.time() - self.last_failure_time):.1f}s"
                    )

        # 执行调用
        try:
            if inspect.iscoroutinefunction(func):
                result = await func(*args, **kwargs)
            else:
                result = func(*args, **kwargs)

            # 记录成功
            await self.on_success()

            return result

        except Exception:
            # 记录失败
            await self.on_failure()
            raise

    async def on_success(self) -> None:
        """处理成功调用"""
        async with self._lock:
            if self.state == CircuitState.HALF_OPEN:
                self.success_count += 1
                self.half_open_calls += 1

                # 半开状态下的成功次数达到阈值，关闭熔断器
                if self.success_count >= self.config.success_threshold:
                    self._transition_to(CircuitState.CLOSED)
                    self.success_count = 0
                    self.failure_count = 0

            elif self.state == CircuitState.CLOSED:
                self.success_count += 1
                # 成功调用可以减少失败计数
                self.failure_count = max(0, self.failure_count - 1)

    async def on_failure(self) -> None:
        """处理失败调用"""
        async with self._lock:
            self.failure_count += 1
            self.last_failure_time = time.time()

            if self.state == CircuitState.HALF_OPEN:
                # 半开状态下失败，重新打开熔断器
                self._transition_to(CircuitState.OPEN)

            elif (
                self.state == CircuitState.CLOSED
                and self.failure_count >= self.config.failure_threshold
            ):
                # 达到失败阈值，打开熔断器
                self._transition_to(CircuitState.OPEN)

    def _transition_to(self, new_state: CircuitState) -> None:
        """转换状态"""
        old_state = self.state
        self.state = new_state
        self._state_history.append((new_state, time.time()))

        logger.info(
            "[CircuitBreaker:%s] %s -> %s", self.name, old_state.value, new_state.value
        )

    def get_state(self) -> CircuitState:
        """获取当前状态"""
        return self.state

    def get_stats(self) -> dict[str, Any]:
        """获取统计信息"""
        return {
            "name": self.name,
            "state": self.state.value,
            "failure_count": self.failure_count,
            "success_count": self.success_count,
            "failure_threshold": self.config.failure_threshold,
            "success_threshold": self.config.success_threshold,
            "enabled": self.config.enabled,
            "last_failure_time": self.last_failure_time,
            "time_until_retry": max(0, self.config.timeout - (time.time() - self.last_failure_time))
            if self.state == CircuitState.OPEN
            else 0,
        }

    def reset(self) -> None:
        """重置熔断器"""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = 0.0
        self.half_open_calls = 0


class CircuitBreakerOpenError(Exception):
    """熔断器打开异常"""



# ========== FastAPI 中间件 ==========


@dataclass
class MiddlewareConfig:
    """中间件配置"""

    # 限流配置
    rate_limit_enabled: bool = True
    rate_limit_per_second: float = 10.0
    rate_limit_per_minute: int = 100

    # 熔断器配置
    circuit_breaker_enabled: bool = True
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_timeout: float = 60.0

    # IP 限流
    ip_limit_enabled: bool = True
    ip_limit_per_minute: int = 50

    # 可信代理名单（IP 或 CIDR，逗号分隔，经 AGENT_TRUSTED_PROXIES 配置）：
    # 仅当直连对端（request.client.host）位于名单内时才采信 X-Forwarded-For /
    # X-Real-IP。默认为空 = 不信任任何代理头，直接使用传输层对端 IP。
    trusted_proxies: tuple[str, ...] = field(
        default_factory=lambda: _env_str_list("AGENT_TRUSTED_PROXIES")
    )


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
        self._trusted_proxy_nets: list = []
        for entry in self.config.trusted_proxies:
            try:
                self._trusted_proxy_nets.append(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                logger.warning("Ignoring unparsable trusted proxy entry: %r", entry)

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
        # 获取客户端 IP
        client_ip = self._get_client_ip(request)

        # 检查 IP 限流
        if self.config.ip_limit_enabled and not await self._check_ip_limit(client_ip):
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "RATE_LIMIT_EXCEEDED",
                        "message": "IP rate limit exceeded",
                        "details": {"limit_type": "ip"},
                    }
                },
                headers={
                    "X-RateLimit-Limit": str(self.config.ip_limit_per_minute),
                    "X-RateLimit-Remaining": "0",
                    "Retry-After": "60",
                },
            )

        # 检查全局限流
        if self.config.rate_limit_enabled and not await self.global_limiter.is_allowed():
            stats = self.global_limiter.get_stats()
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "RATE_LIMIT_EXCEEDED",
                        "message": "Global rate limit exceeded",
                        "details": stats,
                    }
                },
                headers={
                    "X-RateLimit-Limit": str(self.config.rate_limit_per_minute),
                    "X-RateLimit-Remaining": str(
                        max(0, self.config.rate_limit_per_minute - stats["window_requests"])
                    ),
                    "Retry-After": "60",
                },
            )

        # 通过熔断器处理请求（健康检查与内部端点直接放行，不经熔断器；
        # 豁免判断一律基于原始路径）
        raw_path = request.url.path
        if self._is_breaker_exempt(raw_path):
            return await call_next(request)

        # 参数化路由按模板归一化（/teams/111 → /teams/{tenant}）共用熔断器；
        # 未命中路由（404）退回原始路径。两种键都受 _MAX_ROUTE_BREAKERS 约束。
        breaker = self._get_breaker(self._resolve_breaker_scope(request))
        try:
            response = await breaker.call(call_next, request)
            return response
        except CircuitBreakerOpenError as e:
            stats = breaker.get_stats()
            return JSONResponse(
                status_code=503,
                content={
                    "error": {"code": "SERVICE_UNAVAILABLE", "message": str(e), "details": stats}
                },
                headers={"Retry-After": str(int(stats["time_until_retry"]))},
            )

    @staticmethod
    def _is_breaker_exempt(path: str) -> bool:
        """健康检查与内部端点不经过熔断器"""
        return path in _BREAKER_EXEMPT_PATHS or path.startswith(_BREAKER_EXEMPT_PREFIXES)

    def _resolve_breaker_scope(self, request: Request) -> str:
        """把请求归一化为熔断器作用域键：优先路由模板，未命中退回原始路径。"""
        template = self._match_route_template(request)
        return template if template is not None else request.url.path

    def _match_route_template(self, request: Request) -> str | None:
        """在应用路由表中预匹配当前请求的路由模板（如 ``/teams/{team_id}``）。

        本中间件运行在 Starlette 路由分发之前，``request.scope['route']``
        此刻尚未设置，因此用与路由器相同的 ``matches`` 语义自行预匹配：
        优先返回 FULL 匹配的路由模板；无 FULL 时返回首个 PARTIAL（405 方法
        不允许也归属于该路由）；全部未命中（即 404）返回 ``None``，由调用方
        退回原始路径。
        """
        if self._app is None:
            return None
        partial: str | None = None
        for route in self._app.routes:
            matches = getattr(route, "matches", None)
            path = getattr(route, "path", None)
            if matches is None or not isinstance(path, str):
                continue
            match, _child_scope = matches(request.scope)
            if match == Match.FULL:
                return path
            if match == Match.PARTIAL and partial is None:
                partial = path
        return partial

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
        """获取客户端 IP

        仅当直连对端（transport peer）位于可信代理名单内时才采信
        ``X-Forwarded-For`` / ``X-Real-IP``；名单为空（默认）时一律使用
        传输层对端 IP，防止客户端伪造代理头绕过限流。
        """
        peer = request.client.host if request.client else None

        if peer is not None and self._is_trusted_proxy(peer):
            forwarded_for = request.headers.get("X-Forwarded-For")
            if forwarded_for:
                return forwarded_for.split(",")[0].strip()

            real_ip = request.headers.get("X-Real-IP")
            if real_ip:
                return real_ip

        if peer is not None:
            return peer

        return "unknown"

    def _is_trusted_proxy(self, host: str) -> bool:
        """直连对端是否位于可信代理名单（IP 或 CIDR）内"""
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            return False
        return any(addr in net for net in self._trusted_proxy_nets)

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
    """
    为 FastAPI 应用添加限流中间件

    Args:
        app: FastAPI 应用
        config: 中间件配置

    Returns:
        RateLimitMiddleware 实例

    Example:
        ```python
        from fastapi import FastAPI
        from rate_limit import add_rate_limiting

        app = FastAPI()
        middleware = add_rate_limiting(app)
        ```
    """
    middleware = RateLimitMiddleware(config, app=app)

    app.middleware("http")(middleware)

    # 添加统计端点
    @app.get("/_internal/rate_limit_stats")
    async def rate_limit_stats():
        """获取限流统计"""
        return middleware.get_stats()

    return middleware


# ========== 装饰器 ==========


def rate_limit(max_calls: int = 10, period: float = 1.0):
    """
    限流装饰器

    Args:
        max_calls: 最大调用次数
        period: 时间周期（秒）

    Example:
        @rate_limit(max_calls=5, period=1)
        async def expensive_function():
            ...
    """
    limiter = TokenBucket(rate=max_calls / period, capacity=max_calls)

    def decorator(func: Callable):
        async def wrapper(*args, **kwargs):
            if not await limiter.acquire():
                raise RateLimitExceeded()

            if asyncio.iscoroutinefunction(func):
                return await func(*args, **kwargs)
            else:
                return func(*args, **kwargs)

        return wrapper

    return decorator


def circuit_breaker(failure_threshold: int = 5, timeout: float = 60.0, name: str | None = None):
    """
    熔断器装饰器

    Args:
        failure_threshold: 失败阈值
        timeout: 熔断超时
        name: 熔断器名称

    Example:
        @circuit_breaker(failure_threshold=3, timeout=30)
        async def external_api_call():
            ...
    """
    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=failure_threshold, timeout=timeout),
        name=name or "decorator",
    )

    def decorator(func: Callable):
        async def wrapper(*args, **kwargs):
            return await breaker.call(func, *args, **kwargs)

        wrapper._circuit_breaker = breaker  # type: ignore
        return wrapper

    return decorator


# ========== 测试 ==========


async def main():
    """测试限流和熔断"""
    print("=" * 70)
    print("🧪 限流和熔断测试")
    print("=" * 70)

    # 测试令牌桶
    print("\n1. 令牌桶测试")
    bucket = TokenBucket(rate=10, capacity=20)

    for i in range(25):
        allowed = await bucket.acquire()
        print(f"  请求 {i + 1}: {'允许' if allowed else '拒绝'} (令牌: {bucket.tokens:.1f})")

    # 测试滑动窗口
    print("\n2. 滑动窗口测试")
    window = SlidingWindowLimiter(window_size=1, max_requests=5)

    for i in range(10):
        allowed = await window.is_allowed()
        print(
            f"  请求 {i + 1}: {'允许' if allowed else '拒绝'} (计数: {window.get_request_count()})"
        )

    # 测试熔断器
    print("\n3. 熔断器测试")
    breaker = CircuitBreaker(CircuitBreakerConfig(failure_threshold=3, timeout=5), name="test")

    async def failing_function():
        raise RuntimeError("模拟失败")

    # 触发失败
    for i in range(5):
        try:
            await breaker.call(failing_function)
        except (CircuitBreakerOpenError, RuntimeError):
            print(f"  调用 {i + 1}: 状态={breaker.get_state().value}")

    print(f"  熔断器统计: {breaker.get_stats()}")

    print("\n" + "=" * 70)
    print("✅ 限流和熔断测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
