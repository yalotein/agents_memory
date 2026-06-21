"""
Unified Cache Interface - 统一缓存接口

整合项目中的所有缓存层，提供统一的接口和策略。

缓存层级（从快到慢）:
1. L1 缓存: 内存缓存（最快，容量小）
2. L2 缓存: Redis/分布式缓存（快，容量中等）
3. L3 缓存: Qdrant/向量数据库（较慢，容量大，支持语义搜索）

特性:
- 统一的缓存接口
- 自动降级策略
- 缓存穿透/击穿/雪崩保护
- 缓存统计和监控
- 支持多种缓存后端
"""

import asyncio
import fnmatch
import hashlib
import json
import logging
import os
import time
import weakref
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Optional, Protocol

logger = logging.getLogger(__name__)

# 缓存配置默认值（可通过环境变量覆盖；未设置时保持原有默认行为）
DEFAULT_CACHE_REDIS_URL = "redis://localhost:6379/0"
DEFAULT_L1_MAX_SIZE = 1000
DEFAULT_L1_TTL = 300  # 5 分钟


def _env_redis_url() -> str:
    """Redis URL，单一来源：环境变量 CACHE_REDIS_URL，未设置时回落到默认值。"""
    return os.environ.get("CACHE_REDIS_URL", DEFAULT_CACHE_REDIS_URL)


def _env_int(name: str, default: int) -> int:
    """读取整型环境变量；未设置或无法解析时保留默认值。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default

# 缓存结果类型
@dataclass
class CacheResult:
    """缓存结果"""
    hit: bool
    value: Any = None
    source: str = ""  # "l1", "l2", "l3", "origin"
    ttl: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


class CacheBackend(ABC):
    """缓存后端抽象接口"""

    @abstractmethod
    async def get(self, key: str) -> Optional[Any]:
        """获取缓存值"""
        pass

    @abstractmethod
    async def set(self, key: str, value: Any, ttl: int = 3600) -> bool:
        """设置缓存值"""
        pass

    @abstractmethod
    async def delete(self, key: str) -> bool:
        """删除缓存值"""
        pass

    @abstractmethod
    async def clear(self) -> bool:
        """清空缓存"""
        pass

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """检查键是否存在"""
        pass

    async def get_many(self, keys: list[str]) -> dict[str, Any]:
        """批量获取"""
        result = {}
        for key in keys:
            value = await self.get(key)
            if value is not None:
                result[key] = value
        return result

    async def set_many(self, items: dict[str, Any], ttl: int = 3600) -> int:
        """批量设置"""
        count = 0
        for key, value in items.items():
            if await self.set(key, value, ttl):
                count += 1
        return count


class MemoryCacheBackend(CacheBackend):
    """内存缓存后端（L1）

    使用 ``collections.OrderedDict`` 实现真正的 LRU（最近最少使用）淘汰：
    每次 ``get``/``set`` 命中都会 ``move_to_end``，容量满时用
    ``popitem(last=False)`` 淘汰**最久未使用**的项（而不是按过期时间）。
    TTL/过期语义保持不变。
    """

    def __init__(self, max_size: int = 1000):
        # key -> (value, expiry, ttl)，OrderedDict 保留访问顺序（队尾 = 最近使用）
        self._cache: "OrderedDict[str, tuple[Any, float, int]]" = OrderedDict()
        self._max_size = max_size
        self._lock = asyncio.Lock()
        self._hits = 0
        self._misses = 0

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            if key not in self._cache:
                self._misses += 1
                return None

            value, expiry, _ = self._cache[key]

            # 检查是否过期
            if expiry < time.time():
                del self._cache[key]
                self._misses += 1
                return None

            # LRU：标记为最近使用
            self._cache.move_to_end(key)
            self._hits += 1
            return value

    async def set(self, key: str, value: Any, ttl: int = 3600) -> bool:
        async with self._lock:
            # LRU 淘汰：容量满且为新键时，移除最久未使用的项（队首）
            if len(self._cache) >= self._max_size and key not in self._cache:
                self._cache.popitem(last=False)

            expiry = time.time() + ttl
            self._cache[key] = (value, expiry, ttl)
            # 写入也视为一次使用，移动到队尾（覆盖已有键时刷新顺序）
            self._cache.move_to_end(key)
            return True

    async def delete(self, key: str) -> bool:
        async with self._lock:
            if key in self._cache:
                del self._cache[key]
                return True
            return False

    async def clear(self) -> bool:
        async with self._lock:
            self._cache.clear()
            return True

    async def exists(self, key: str) -> bool:
        async with self._lock:
            if key not in self._cache:
                return False

            _, expiry, _ = self._cache[key]
            if expiry < time.time():
                del self._cache[key]
                return False

            return True

    async def delete_matching(self, predicate: Callable[[str], bool]) -> int:
        """删除所有满足 ``predicate(key)`` 的键，返回删除数量。

        用于按命名空间 + 通配符模式失效（见 ``UnifiedCache.invalidate_pattern``）。
        不影响过期/LRU 顺序之外的其它键。
        """
        async with self._lock:
            matched = [k for k in self._cache if predicate(k)]
            for k in matched:
                del self._cache[k]
            return len(matched)

    def get_stats(self) -> dict[str, Any]:
        """获取统计信息"""
        total = self._hits + self._misses
        hit_rate = self._hits / total if total > 0 else 0
        return {
            "type": "memory",
            "size": len(self._cache),
            "max_size": self._max_size,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": hit_rate,
        }


class RedisCacheBackend(CacheBackend):
    """Redis 缓存后端（L2）"""

    def __init__(self, url: str | None = None, prefix: str = "cache:"):
        # url 未显式传入时，从单一来源（CACHE_REDIS_URL，否则默认值）读取
        self.url = url if url is not None else _env_redis_url()
        self.prefix = prefix
        self._client = None
        self._connected = False
        # Redis 操作错误计数（可见性指标）。每次 get/set/delete/exists 失败 +1。
        self.errors = 0

    async def _connect(self):
        """连接 Redis"""
        if self._connected:
            return

        try:
            import redis.asyncio as aioredis
            self._client = await aioredis.from_url(self.url)
            self._connected = True
        except ImportError:
            raise RuntimeError("redis 包未安装，请安装: pip install redis")
        except Exception as e:
            raise RuntimeError(f"Redis 连接失败: {e}")

    def _record_failure(self, op: str, key: str, exc: Exception) -> None:
        """记录一次 Redis 操作失败并重置连接，使下次调用重连。

        - 记日志（带操作名/键/异常），让失败可见（不再静默吞掉）。
        - 递增 ``self.errors`` 计数指标。
        - 丢弃当前 client 并标记未连接，下一次 ``_connect`` 会重建连接。

        调用方仍返回安全回退值（miss/False），不向上抛出，避免拖垮上层。
        """
        self.errors += 1
        logger.warning(
            "Redis cache %s failed for key %r: %s; resetting connection",
            op,
            key,
            exc,
        )
        self._client = None
        self._connected = False

    def _make_key(self, key: str) -> str:
        """生成带前缀的键"""
        return f"{self.prefix}{key}"

    async def get(self, key: str) -> Optional[Any]:
        await self._connect()

        try:
            value = await self._client.get(self._make_key(key))
            if value is None:
                return None

            # 尝试解析 JSON
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value.decode("utf-8")
        except Exception as e:
            self._record_failure("get", key, e)
            return None

    async def set(self, key: str, value: Any, ttl: int = 3600) -> bool:
        await self._connect()

        try:
            # 序列化值
            if isinstance(value, (dict, list)):
                serialized = json.dumps(value, ensure_ascii=False)
            else:
                serialized = str(value)

            await self._client.setex(
                self._make_key(key),
                ttl,
                serialized
            )
            return True
        except Exception as e:
            self._record_failure("set", key, e)
            return False

    async def delete(self, key: str) -> bool:
        await self._connect()

        try:
            result = await self._client.delete(self._make_key(key))
            return result > 0
        except Exception as e:
            self._record_failure("delete", key, e)
            return False

    async def clear(self) -> bool:
        await self._connect()

        try:
            # 只删除带前缀的键
            pattern = f"{self.prefix}*"
            keys = []
            async for key in self._client.scan_iter(match=pattern):
                keys.append(key)

            if keys:
                await self._client.delete(*keys)
            return True
        except Exception:
            return False

    async def delete_pattern(self, pattern: str) -> int:
        """删除匹配 ``pattern`` 的键（仅限本后端前缀下），返回删除数量。

        ``pattern`` 针对的是**未加 Redis 前缀**的逻辑键（含 ``*`` 通配符）；
        这里加上 ``self.prefix`` 后用 ``scan_iter`` 在服务端匹配，再批量 ``delete``。
        失败时返回 0（与本后端其它方法的容错策略一致）。
        """
        await self._connect()

        try:
            match = self._make_key(pattern)
            keys = []
            async for key in self._client.scan_iter(match=match):
                keys.append(key)

            if not keys:
                return 0
            deleted = await self._client.delete(*keys)
            return int(deleted)
        except Exception:
            return 0

    async def exists(self, key: str) -> bool:
        await self._connect()

        try:
            result = await self._client.exists(self._make_key(key))
            return result > 0
        except Exception as e:
            self._record_failure("exists", key, e)
            return False


class VectorCacheBackend(CacheBackend):
    """向量缓存后端（L3）- 适配现有的 VectorCache"""

    def __init__(self, vector_cache=None):
        self.vector_cache = vector_cache

    async def get(self, key: str) -> Optional[Any]:
        if self.vector_cache is None:
            return None

        # 从查询中提取信息（这里简化处理）
        # 实际使用时需要根据 key 结构解析 query 和 dataset_ids
        return None

    async def set(self, key: str, value: Any, ttl: int = 3600) -> bool:
        if self.vector_cache is None:
            return False

        # 这里简化处理，实际使用时需要解析 key
        return True

    async def delete(self, key: str) -> bool:
        return True

    async def clear(self) -> bool:
        return True

    async def exists(self, key: str) -> bool:
        return False


@dataclass
class UnifiedCacheConfig:
    """统一缓存配置"""
    # L1 内存缓存（默认值可由环境变量覆盖，未设置时保持原有默认）
    l1_enabled: bool = True
    l1_max_size: int = field(
        default_factory=lambda: _env_int("CACHE_L1_MAX_SIZE", DEFAULT_L1_MAX_SIZE)
    )
    l1_ttl: int = field(
        default_factory=lambda: _env_int("CACHE_L1_TTL", DEFAULT_L1_TTL)
    )  # 5 分钟

    # L2 Redis 缓存（单一来源：CACHE_REDIS_URL）
    l2_enabled: bool = False
    l2_url: str = field(default_factory=_env_redis_url)
    l2_ttl: int = 3600  # 1 小时

    # L3 向量缓存
    # 默认关闭：VectorCacheBackend 目前是 no-op 占位实现（get/set/delete 不做
    # 任何真实工作），开启只会增加无意义的一层。待 L3 真正落地后再改为 True。
    l3_enabled: bool = False
    l3_ttl: int = 86400  # 24 小时

    # 缓存保护
    enable_null_cache: bool = True  # 缓存空值防止穿透
    enable_lockout: bool = True  # 防止击穿
    lockout_timeout: int = 10  # 击穿锁定超时（秒）

    # 统计
    enable_stats: bool = True


class UnifiedCache:
    """
    统一缓存接口

    整合多层缓存，提供统一的访问接口。

    Example:
        ```python
        config = UnifiedCacheConfig()
        cache = UnifiedCache(config)
        result = await cache.get("user:123", fetch_func=lambda: fetch_user(123))
        ```
    """

    def __init__(
        self,
        config: UnifiedCacheConfig | None = None,
        vector_cache=None
    ):
        self.config = config or UnifiedCacheConfig()
        self.vector_cache = vector_cache

        # 初始化缓存后端
        self.l1 = MemoryCacheBackend(max_size=self.config.l1_max_size) if self.config.l1_enabled else None

        self.l2 = None
        if self.config.l2_enabled:
            try:
                self.l2 = RedisCacheBackend(url=self.config.l2_url)
            except RuntimeError:
                logger.warning("Redis 初始化失败，L2 缓存不可用", exc_info=True)

        self.l3 = VectorCacheBackend(vector_cache) if self.config.l3_enabled else None

        # 统计信息
        self.stats = {
            "l1_hits": 0,
            "l2_hits": 0,
            "l3_hits": 0,
            "misses": 0,
            "errors": 0,
        }

        # 防击穿锁：用 WeakValueDictionary，锁在无人持有引用时被 GC 自动回收，
        # 从而避免高基数（大量不同 key）工作负载下 _locks 无限增长。
        # 仍保证防击穿语义：对**同一个 key** 的并发 get 会拿到同一把锁——
        # 只要至少有一个调用方持有该锁的强引用（_get_lock 的调用方会把返回值
        # 绑定到局部变量，在 ``async with lock`` 期间一直存活）。
        self._locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = (
            weakref.WeakValueDictionary()
        )

    def _get_lock(self, key: str) -> asyncio.Lock:
        """获取键的锁（弱引用缓存，无人持有时自动回收）。

        返回的锁必须由调用方绑定到局部变量（保持强引用），否则可能在使用前被
        GC 回收。并发的同 key 调用方共享同一把锁，前提是已有调用方持有强引用。
        """
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    def _make_key(self, namespace: str, *args: Any) -> str:
        """生成缓存键"""
        key_parts = [namespace] + [str(a) for a in args]
        key = ":".join(key_parts)

        # 如果键太长，使用哈希
        if len(key) > 200:
            key_hash = hashlib.sha256(key.encode()).hexdigest()[:16]
            key = f"{namespace}:{key_hash}"

        return key

    async def get(
        self,
        key: str,
        fetch_func: Callable[[], Any] | None = None,
        ttl: int | None = None,
        namespace: str = "default"
    ) -> CacheResult:
        """
        获取缓存值

        Args:
            key: 缓存键
            fetch_func: 缓存未命中时的获取函数
            ttl: 缓存过期时间
            namespace: 命名空间

        Returns:
            CacheResult
        """
        full_key = self._make_key(namespace, key)

        # L1 缓存
        if self.l1:
            value = await self.l1.get(full_key)
            if value is not None:
                self.stats["l1_hits"] += 1
                return CacheResult(hit=True, value=value, source="l1", ttl=self.config.l1_ttl)

        # L2 缓存
        if self.l2:
            value = await self.l2.get(full_key)
            if value is not None:
                self.stats["l2_hits"] += 1
                # 回填 L1
                if self.l1:
                    await self.l1.set(full_key, value, ttl or self.config.l1_ttl)
                return CacheResult(hit=True, value=value, source="l2", ttl=ttl or self.config.l2_ttl)

        # 缓存未命中
        self.stats["misses"] += 1

        # 如果没有获取函数，直接返回未命中
        if fetch_func is None:
            return CacheResult(hit=False)

        # 防击穿：使用锁
        if self.config.enable_lockout:
            lock = self._get_lock(full_key)

            async with lock:
                # 再次检查缓存（可能其他请求已经填充）
                if self.l1:
                    value = await self.l1.get(full_key)
                    if value is not None:
                        return CacheResult(hit=True, value=value, source="l1")

                # 调用获取函数
                try:
                    if asyncio.iscoroutinefunction(fetch_func):
                        value = await fetch_func()
                    else:
                        value = fetch_func()

                    # 缓存空值防穿透
                    if value is None and not self.config.enable_null_cache:
                        return CacheResult(hit=False, value=None)

                    # 写入缓存
                    await self.set(key, value, ttl, namespace)

                    return CacheResult(hit=True, value=value, source="origin")

                except Exception as e:
                    self.stats["errors"] += 1
                    return CacheResult(hit=False, metadata={"error": str(e)})

        return CacheResult(hit=False)

    async def set(
        self,
        key: str,
        value: Any,
        ttl: int | None = None,
        namespace: str = "default"
    ) -> bool:
        """
        设置缓存值

        Args:
            key: 缓存键
            value: 缓存值
            ttl: 过期时间
            namespace: 命名空间

        Returns:
            是否成功
        """
        full_key = self._make_key(namespace, key)

        success = True

        # 写入 L1
        if self.l1:
            if not await self.l1.set(full_key, value, ttl or self.config.l1_ttl):
                success = False

        # 写入 L2
        if self.l2:
            if not await self.l2.set(full_key, value, ttl or self.config.l2_ttl):
                success = False

        return success

    async def delete(self, key: str, namespace: str = "default") -> bool:
        """删除缓存"""
        full_key = self._make_key(namespace, key)

        success = True

        if self.l1:
            if not await self.l1.delete(full_key):
                success = False

        if self.l2:
            if not await self.l2.delete(full_key):
                success = False

        # 清理锁（WeakValueDictionary 条目可能已被 GC 回收，用 pop 容错）
        self._locks.pop(full_key, None)

        return success

    async def invalidate_pattern(self, pattern: str, namespace: str = "default") -> int:
        """
        按模式失效缓存（仅删除匹配的键，不再整体清空）。

        键的内部形态由 ``_make_key`` 生成，为 ``"{namespace}:{key}"``。本方法把
        调用方传入的 ``pattern``（针对 key 部分，支持 ``*`` 通配符）拼接成完整的
        命名空间匹配模式 ``"{namespace}:{pattern}"``，仅删除匹配该模式的键：

        - L1：遍历内存键，用 ``fnmatch`` 逐一匹配后删除。
        - L2：用 Redis ``scan_iter(match=...)`` 找到匹配键（含 Redis 前缀）后批量删除。

        Args:
            pattern: 针对 key 部分的模式（支持 ``*`` 通配符）。
            namespace: 命名空间。

        Returns:
            实际失效（删除）的缓存键数量（L1 + L2 之和）。
        """
        full_pattern = self._make_key(namespace, pattern)

        count = 0

        # L1：内存键直接用 fnmatch 匹配
        if self.l1:
            count += await self.l1.delete_matching(
                lambda k: fnmatch.fnmatchcase(k, full_pattern)
            )

        # L2：交给 Redis 的 scan_iter(match=...) 做服务端匹配后删除
        if self.l2:
            count += await self.l2.delete_pattern(full_pattern)

        return count

    async def get_stats(self) -> dict[str, Any]:
        """获取缓存统计"""
        stats = self.stats.copy()

        total_requests = (
            stats["l1_hits"] + stats["l2_hits"] +
            stats["l3_hits"] + stats["misses"]
        )

        if total_requests > 0:
            stats["hit_rate"] = (stats["l1_hits"] + stats["l2_hits"] + stats["l3_hits"]) / total_requests
        else:
            stats["hit_rate"] = 0

        stats["l1_stats"] = self.l1.get_stats() if self.l1 else {"disabled": True}
        stats["total_requests"] = total_requests

        return stats

    async def clear_all(self) -> bool:
        """清空所有缓存"""
        success = True

        if self.l1:
            if not await self.l1.clear():
                success = False

        if self.l2:
            if not await self.l2.clear():
                success = False

        return success


# 全局缓存实例
_global_cache: UnifiedCache | None = None


def get_global_cache(
    config: UnifiedCacheConfig | None = None,
    vector_cache=None
) -> UnifiedCache:
    """获取全局缓存实例"""
    global _global_cache
    if _global_cache is None:
        _global_cache = UnifiedCache(config, vector_cache)
    return _global_cache


def set_global_cache(cache: UnifiedCache) -> None:
    """设置全局缓存实例"""
    global _global_cache
    _global_cache = cache


# 便捷装饰器
def cached(
    ttl: int = 3600,
    namespace: str = "default",
    key_func: Callable[..., str] | None = None
):
    """
    缓存装饰器

    Args:
        ttl: 过期时间
        namespace: 命名空间
        key_func: 自定义键生成函数

    Example:
        @cached(ttl=600, namespace="user")
        async def get_user(user_id: str):
            return await fetch_user(user_id)
    """
    def decorator(func: Callable):
        async def wrapper(*args, **kwargs):
            cache = get_global_cache()

            # 生成缓存键
            if key_func:
                key = key_func(*args, **kwargs)
            else:
                key = f"{func.__name__}:{args}:{kwargs}"

            # 尝试获取缓存
            result = await cache.get(
                key,
                fetch_func=lambda: func(*args, **kwargs),
                ttl=ttl,
                namespace=namespace
            )

            return result.value

        return wrapper
    return decorator


# 测试
async def main():
    """测试统一缓存"""
    print("=" * 70)
    print("🧪 统一缓存测试")
    print("=" * 70)

    config = UnifiedCacheConfig(l1_enabled=True, l2_enabled=False)
    cache = UnifiedCache(config)

    # 测试基础操作
    print("\n1. 基础操作测试")
    await cache.set("key1", "value1", namespace="test")
    result = await cache.get("key1", namespace="test")
    print(f"  设置后获取: hit={result.hit}, value={result.value}, source={result.source}")

    # 测试缓存未命中
    result = await cache.get("key2", fetch_func=lambda: "computed", namespace="test")
    print(f"  计算后获取: hit={result.hit}, value={result.value}, source={result.source}")

    # 测试统计
    print("\n2. 统计信息")
    stats = await cache.get_stats()
    print(f"  {json.dumps(stats, indent=2)}")

    print("\n" + "=" * 70)
    print("✅ 统一缓存测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
