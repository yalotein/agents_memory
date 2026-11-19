"""Token-bucket and sliding-window rate limiters (moved out of ``rate_limit``)."""

import asyncio
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("extensions.custom_services.langchain_agent.rate_limit")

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


def _env_str_list(name: str) -> tuple[str, ...]:
    """读取逗号分隔的字符串环境变量；未设置或为空时返回空元组。"""
    raw = os.environ.get(name)
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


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
