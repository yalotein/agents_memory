"""Circuit breaker (moved out of ``rate_limit``)."""

import asyncio
import inspect
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

logger = logging.getLogger("agents_memory.platform.rate_limit")

# 有界增长上限：熔断器状态历史与 IP 限流表都只保留最近/最多少量条目，
# 防止长跑进程内存无界增长。
_STATE_HISTORY_MAX = 1000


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

    async def call(
        self,
        func: Callable,
        *args,
        failed: Callable[[Any], bool] | None = None,
        **kwargs,
    ) -> Any:
        """
        通过熔断器调用函数

        Args:
            func: 要调用的函数
            *args: 函数参数
            failed: 判定 ``func`` 的返回值：为真按一次失败计。平台传的是「答案说了存储已失效」，
                按答案的 code 判，不看状态码；只有这样的答案与抛出的异常算失败。
                不传时只有抛出的异常算失败。3xx 答案（重定向）两者都不算。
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

            # 记录结果：被判定为失败的答案与抛出异常一样是失败；重定向（3xx）既不算成功
            # 也不算失败——它不说明这条路由的状况（挂载点的精确路径每次都是 307，跟随
            # 重定向后的那次答案才是路由的回答；算成功会把它之后的失败计数减回去）；
            # 其余按成功。
            status = getattr(result, "status_code", None)
            if failed is not None and failed(result):
                await self.on_failure()
            elif not (status is not None and 300 <= status < 400):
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

        logger.info("[CircuitBreaker:%s] %s -> %s", self.name, old_state.value, new_state.value)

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
