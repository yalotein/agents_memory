"""
API 限流和熔断机制

提供 API 限流、熔断器等功能，保护系统免受过载影响。

特性:
- 基于令牌桶的限流算法
- 滑动窗口限流
- 熔断器模式

作用域 / 重要限制（per-process / 进程内）:
    本模块的所有限流器、熔断器与中间件状态（令牌桶余量、滑动窗口计数、
    IP 限流表、熔断器状态）都只保存在**单个进程的内存**中，**不**跨进程或
    跨实例共享，也没有任何分布式 / Redis 后端支持。

    因此在多 worker（如 uvicorn ``--workers N`` 或多副本部署）下，每个进程各自
    独立计数，实际生效的全局速率约为「配置值 × 进程数」。如需真正的分布式限流，
    需要引入外部共享存储（如 Redis），目前尚未实现。
"""

import asyncio
import os
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Optional

from fastapi import Request, Response, HTTPException
from fastapi.responses import JSONResponse


# 限流默认值（可通过环境变量覆盖；未设置时保持原有默认行为）
DEFAULT_RATE_LIMIT_PER_SECOND = 10.0
DEFAULT_RATE_LIMIT_PER_MINUTE = 100
DEFAULT_RATE_LIMIT_BURST = 20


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


# ========== 限流器 ==========

class RateLimitExceeded(HTTPException):
    """限流异常"""
    def __init__(self, retry_after: int | None = None):
        super().__init__(
            status_code=429,
            detail="Rate limit exceeded"
        )
        self.retry_after = retry_after


@dataclass
class RateLimitConfig:
    """限流配置（默认值可由环境变量覆盖，未设置时保持原有默认）"""
    requests_per_second: float = field(
        default_factory=lambda: _env_float(
            "RATE_LIMIT_PER_SECOND", DEFAULT_RATE_LIMIT_PER_SECOND
        )
    )
    requests_per_minute: int = field(
        default_factory=lambda: _env_int(
            "RATE_LIMIT_PER_MINUTE", DEFAULT_RATE_LIMIT_PER_MINUTE
        )
    )
    burst_size: int = field(
        default_factory=lambda: _env_int(
            "RATE_LIMIT_BURST_SIZE", DEFAULT_RATE_LIMIT_BURST
        )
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
        capacity: int  # 桶容量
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
            self.tokens = min(
                self.capacity,
                self.tokens + elapsed * self.rate
            )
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
        """获取可用令牌数"""
        return self.tokens


class SlidingWindowLimiter:
    """
    滑动窗口限流器

    在固定时间窗口内限制请求数。
    """

    def __init__(
        self,
        window_size: int = 60,  # 窗口大小（秒）
        max_requests: int = 100  # 最大请求数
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
        """获取当前窗口内的请求数"""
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
            rate=self.config.requests_per_second,
            capacity=self.config.burst_size
        )
        self.sliding_window = SlidingWindowLimiter(
            window_size=60,
            max_requests=self.config.requests_per_minute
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

    def __init__(
        self,
        config: CircuitBreakerConfig | None = None,
        name: str = "default"
    ):
        self.config = config or CircuitBreakerConfig()
        self.name = name
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = 0.0
        self.half_open_calls = 0
        self._lock = asyncio.Lock()
        self._state_history: list[tuple[CircuitState, float]] = []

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
            return await func(*args, **kwargs) if asyncio.iscoroutinefunction(func) else func(*args, **kwargs)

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
            if asyncio.iscoroutinefunction(func):
                result = await func(*args, **kwargs)
            else:
                result = func(*args, **kwargs)

            # 记录成功
            await self.on_success()

            return result

        except Exception as e:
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

            elif self.state == CircuitState.CLOSED:
                # 达到失败阈值，打开熔断器
                if self.failure_count >= self.config.failure_threshold:
                    self._transition_to(CircuitState.OPEN)

    def _transition_to(self, new_state: CircuitState) -> None:
        """转换状态"""
        old_state = self.state
        self.state = new_state
        self._state_history.append((new_state, time.time()))

        print(f"[CircuitBreaker:{self.name}] {old_state.value} -> {new_state.value}")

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
            "time_until_retry": max(
                0,
                self.config.timeout - (time.time() - self.last_failure_time)
            ) if self.state == CircuitState.OPEN else 0,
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
    pass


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


class RateLimitMiddleware:
    """
    限流中间件

    为 FastAPI 应用添加限流功能。
    """

    def __init__(self, config: MiddlewareConfig | None = None):
        self.config = config or MiddlewareConfig()

        # 全局限流器
        self.global_limiter = RateLimiter(
            RateLimitConfig(
                requests_per_second=self.config.rate_limit_per_second,
                requests_per_minute=self.config.rate_limit_per_minute,
                enabled=self.config.rate_limit_enabled
            )
        )

        # IP 限流器
        self.ip_limiters: dict[str, SlidingWindowLimiter] = {}

        # 熔断器
        self.circuit_breaker = CircuitBreaker(
            CircuitBreakerConfig(
                failure_threshold=self.config.circuit_breaker_failure_threshold,
                timeout=self.config.circuit_breaker_timeout,
                enabled=self.config.circuit_breaker_enabled
            ),
            name="api"
        )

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
        if self.config.ip_limit_enabled:
            if not await self._check_ip_limit(client_ip):
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "RATE_LIMIT_EXCEEDED",
                            "message": "IP rate limit exceeded",
                            "details": {"limit_type": "ip"}
                        }
                    },
                    headers={
                        "X-RateLimit-Limit": str(self.config.ip_limit_per_minute),
                        "X-RateLimit-Remaining": "0",
                        "Retry-After": "60"
                    }
                )

        # 检查全局限流
        if self.config.rate_limit_enabled:
            if not await self.global_limiter.is_allowed():
                stats = self.global_limiter.get_stats()
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "RATE_LIMIT_EXCEEDED",
                            "message": "Global rate limit exceeded",
                            "details": stats
                        }
                    },
                    headers={
                        "X-RateLimit-Limit": str(self.config.rate_limit_per_minute),
                        "X-RateLimit-Remaining": str(max(0, self.config.rate_limit_per_minute - stats["window_requests"])),
                        "Retry-After": "60"
                    }
                )

        # 通过熔断器处理请求
        try:
            response = await self.circuit_breaker.call(call_next, request)
            return response
        except CircuitBreakerOpenError as e:
            stats = self.circuit_breaker.get_stats()
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "code": "SERVICE_UNAVAILABLE",
                        "message": str(e),
                        "details": stats
                    }
                },
                headers={
                    "Retry-After": str(int(stats["time_until_retry"]))
                }
            )

    def _get_client_ip(self, request: Request) -> str:
        """获取客户端 IP"""
        # 检查代理头
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            return forwarded_for.split(",")[0].strip()

        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip

        # 使用客户端地址
        if request.client:
            return request.client.host

        return "unknown"

    async def _check_ip_limit(self, ip: str) -> bool:
        """检查 IP 限流"""
        if ip not in self.ip_limiters:
            self.ip_limiters[ip] = SlidingWindowLimiter(
                window_size=60,
                max_requests=self.config.ip_limit_per_minute
            )

        return await self.ip_limiters[ip].is_allowed()

    def get_stats(self) -> dict[str, Any]:
        """获取中间件统计"""
        return {
            "rate_limiter": self.global_limiter.get_stats(),
            "circuit_breaker": self.circuit_breaker.get_stats(),
            "ip_limiters": {
                ip: limiter.get_request_count()
                for ip, limiter in list(self.ip_limiters.items())[:10]  # 只显示前 10 个
            }
        }


def add_rate_limiting(
    app,
    config: MiddlewareConfig | None = None
) -> RateLimitMiddleware:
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
    middleware = RateLimitMiddleware(config)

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


def circuit_breaker(
    failure_threshold: int = 5,
    timeout: float = 60.0,
    name: str | None = None
):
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
        CircuitBreakerConfig(
            failure_threshold=failure_threshold,
            timeout=timeout
        ),
        name=name or "decorator"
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
        print(f"  请求 {i+1}: {'允许' if allowed else '拒绝'} (令牌: {bucket.tokens:.1f})")

    # 测试滑动窗口
    print("\n2. 滑动窗口测试")
    window = SlidingWindowLimiter(window_size=1, max_requests=5)

    for i in range(10):
        allowed = await window.is_allowed()
        print(f"  请求 {i+1}: {'允许' if allowed else '拒绝'} (计数: {window.get_request_count()})")

    # 测试熔断器
    print("\n3. 熔断器测试")
    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=3, timeout=5),
        name="test"
    )

    async def failing_function():
        raise RuntimeError("模拟失败")

    # 触发失败
    for i in range(5):
        try:
            await breaker.call(failing_function)
        except (CircuitBreakerOpenError, RuntimeError):
            print(f"  调用 {i+1}: 状态={breaker.get_state().value}")

    print(f"  熔断器统计: {breaker.get_stats()}")

    print("\n" + "=" * 70)
    print("✅ 限流和熔断测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
