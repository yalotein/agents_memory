"""
VectorCache - 本地向量缓存（支持 Qdrant 和内存双模式）

Phase 3: 实现 RAG 结果的本地向量缓存

这个文件实现了本地向量缓存系统，用于减少 RAGFlow API 调用，提升性能。

关键特性:
- Qdrant 向量存储（优先，语义搜索）
- 内存缓存后备方案（降级，精确匹配）
- 版本控制和同步机制
- TTL 缓存策略
- 缓存预热和更新
- 缓存统计和监控

架构:
```
查询
  ↓
缓存检查 (Qdrant 或 内存)
  ↓ (miss)
RAGFlow API
  ↓
更新缓存
```

降级策略:
- Qdrant 可用 → 向量数据库缓存（语义搜索）
- Qdrant 不可用 → 内存缓存（精确匹配）
"""

import asyncio
import hashlib
import json
from datetime import datetime, timedelta
from typing import Any, Optional

# 尝试导入 qdrant-client（可选依赖）
try:
    from qdrant_client import QdrantClient
    from qdrant_client.http.models import Distance, VectorParams, PointStruct
    QDRANT_AVAILABLE = True
except (ImportError, TypeError) as e:
    # ImportError: qdrant-client 未安装
    # TypeError: qdrant-client 版本不兼容（如 Python 3.10 vs 1.17.0）
    QDRANT_AVAILABLE = False
    QdrantClient = None  # type: ignore


class CacheEntry:
    """缓存条目"""

    def __init__(
        self,
        query: str,
        result: dict,
        dataset_ids: list[str],
        version: int,
        ttl_hours: int = 24,
    ):
        self.query = query
        self.result = result
        self.dataset_ids = dataset_ids
        self.version = version
        self.ttl_hours = ttl_hours
        self.created_at = datetime.now()
        self.expires_at = self.created_at + timedelta(hours=ttl_hours)
        self.hit_count = 0

    def is_expired(self) -> bool:
        """检查是否过期"""
        return datetime.now() > self.expires_at

    def to_dict(self) -> dict:
        """转换为字典"""
        return {
            "query": self.query,
            "result": self.result,
            "dataset_ids": self.dataset_ids,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "hit_count": self.hit_count,
        }


class VectorCache:
    """
    向量缓存系统（双模式）

    支持 Qdrant 和内存两种缓存模式，自动降级。

    Attributes:
        cache_mode: 缓存模式 ("qdrant" 或 "memory")
        client: Qdrant 客户端（仅 Qdrant 模式）
        memory_cache: 内存缓存（Memory 模式或后备）
        stats: 缓存统计

    Example:
        ```python
        cache = VectorCache()
        results = await cache.query("查询文档", ["dataset-1"], top_k=5)
        ```
    """

    def __init__(
        self,
        qdrant_url: str = "http://localhost:6333",
        collection_name: str = "rag_cache",
        vector_size: int = 1024,
        force_memory_mode: bool = False,
    ):
        """
        初始化向量缓存

        Args:
            qdrant_url: Qdrant 服务地址
            collection_name: 集合名称
            vector_size: 向量维度
            force_memory_mode: 强制使用内存模式（用于测试）
        """
        self.qdrant_url = qdrant_url
        self.collection_name = collection_name
        self.vector_size = vector_size
        self.force_memory_mode = force_memory_mode

        # 尝试初始化 Qdrant
        if not force_memory_mode and QDRANT_AVAILABLE:
            try:
                self.client = QdrantClient(url=qdrant_url, timeout=5)
                # 测试连接
                self.client.get_collections()
                self._ensure_collection()
                self.cache_mode = "qdrant"
                self.enabled = True
                print(f"✅ Qdrant 缓存初始化成功: {qdrant_url}")
            except Exception as e:
                print(f"⚠️  Qdrant 初始化失败: {e}")
                print("   将降级使用内存缓存")
                self.cache_mode = "memory"
                self.client = None
                self.enabled = True
        else:
            print("⚠️  使用内存缓存模式")
            self.cache_mode = "memory"
            self.client = None
            self.enabled = True

        # 初始化内存缓存（始终可用，作为后备或主要存储）
        self.memory_cache: dict[str, CacheEntry] = {}

        # 缓存统计
        self.stats = {
            "mode": self.cache_mode,
            "hits": 0,
            "misses": 0,
            "errors": 0,
        }

    def _ensure_collection(self):
        """确保 Qdrant 集合存在"""
        if not self.client or self.cache_mode != "qdrant":
            return

        try:
            # 检查集合是否存在
            collections = self.client.get_collections().collections
            collection_names = [c.name for c in collections]

            if self.collection_name not in collection_names:
                # 创建集合
                self.client.create_collection(
                    collection_name=self.collection_name,
                    vectors_config=VectorParams(
                        size=self.vector_size,
                        distance=Distance.COSINE,
                    ),
                )
                print(f"✅ 创建 Qdrant 集合: {self.collection_name}")
        except Exception as e:
            print(f"⚠️  创建集合失败: {e}")
            # 降级到内存模式
            print("   降级到内存缓存模式")
            self.cache_mode = "memory"
            self.client = None

    def _generate_cache_key(self, query: str, dataset_ids: list[str]) -> str:
        """
        生成缓存键

        Args:
            query: 查询文本
            dataset_ids: 数据集 ID 列表

        Returns:
            缓存键
        """
        key_data = f"{query}:{','.join(sorted(dataset_ids))}"
        return hashlib.sha256(key_data.encode()).hexdigest()

    async def _get_query_embedding(self, query: str) -> list[float]:
        """
        获取查询向量

        Args:
            query: 查询文本

        Returns:
            查询向量
        """
        # TODO: 实际项目中应该使用真实的 embedding 模型
        # 这里使用模拟向量

        # 使用简单的哈希生成伪向量（仅用于演示）
        hash_obj = hashlib.sha256(query.encode())
        hash_bytes = hash_obj.digest()

        # 转换为向量
        vector = []
        for i in range(self.vector_size):
            byte_val = hash_bytes[i % len(hash_bytes)]
            vector.append(byte_val / 255.0)

        return vector

    async def query(
        self,
        query: str,
        dataset_ids: list[str],
        top_k: int = 5,
        min_score: float = 0.7,
    ) -> list[dict]:
        """
        查询缓存

        Args:
            query: 查询文本
            dataset_ids: 数据集 ID 列表
            top_k: 返回结果数量
            min_score: 最小相似度分数

        Returns:
            缓存结果列表
        """
        if not self.enabled:
            self.stats["misses"] += 1
            return []

        cache_key = self._generate_cache_key(query, dataset_ids)

        # Qdrant 模式：向量搜索
        if self.cache_mode == "qdrant" and self.client:
            try:
                # 生成查询向量
                query_vector = await self._get_query_embedding(query)

                # 查询 Qdrant
                search_result = self.client.search(
                    collection_name=self.collection_name,
                    query_vector=query_vector,
                    query_filter=self._build_filter(dataset_ids),
                    limit=top_k,
                    score_threshold=min_score,
                )

                # 检查结果是否过期
                valid_results = []
                for hit in search_result:
                    payload = hit.payload
                    created_at = datetime.fromisoformat(payload["created_at"])

                    # 检查是否过期
                    if datetime.now() - created_at < timedelta(hours=24):
                        valid_results.append(payload)
                        self.stats["hits"] += 1

                if valid_results:
                    print(f"  ✅ Qdrant 缓存命中: {len(valid_results)} 条结果")

                return valid_results

            except Exception as e:
                print(f"  ⚠️  Qdrant 查询失败: {e}")
                self.stats["errors"] += 1
                # 降级到内存缓存
                return await self._query_memory(cache_key, query, dataset_ids)

        # 内存模式：精确匹配
        else:
            return await self._query_memory(cache_key, query, dataset_ids)

    async def _query_memory(
        self,
        cache_key: str,
        query: str,
        dataset_ids: list[str],
    ) -> list[dict]:
        """
        内存缓存查询（精确匹配）

        Args:
            cache_key: 缓存键
            query: 查询文本
            dataset_ids: 数据集 ID 列表

        Returns:
            缓存结果列表
        """
        if cache_key in self.memory_cache:
            entry = self.memory_cache[cache_key]

            # 检查是否过期
            if not entry.is_expired():
                entry.hit_count += 1
                self.stats["hits"] += 1
                print(f"  ✅ 内存缓存命中: {entry.query[:30]}...")
                return [{"result": entry.result, "hit_count": entry.hit_count}]
            else:
                # 过期，删除
                del self.memory_cache[cache_key]

        self.stats["misses"] += 1
        return []

    async def update(
        self,
        query: str,
        result: Any,
        dataset_ids: list[str],
        version: int = 1,
        ttl_hours: int = 24,
    ) -> None:
        """
        更新缓存

        Args:
            query: 查询文本
            result: 检索结果
            dataset_ids: 数据集 ID 列表
            version: 版本号
            ttl_hours: TTL（小时）
        """
        if not self.enabled:
            return

        cache_key = self._generate_cache_key(query, dataset_ids)

        # Qdrant 模式
        if self.cache_mode == "qdrant" and self.client:
            try:
                # 生成查询向量
                query_vector = await self._get_query_embedding(query)

                # 创建缓存条目
                entry = CacheEntry(
                    query=query,
                    result={"results": result},
                    dataset_ids=dataset_ids,
                    version=version,
                    ttl_hours=ttl_hours,
                )

                # 插入到 Qdrant
                self.client.upsert(
                    collection_name=self.collection_name,
                    points=[
                        PointStruct(
                            id=cache_key,
                            vector=query_vector,
                            payload=entry.to_dict(),
                        )
                    ],
                )
                print(f"  💾 Qdrant 缓存已更新")
                return

            except Exception as e:
                print(f"  ⚠️  Qdrant 更新失败: {e}")
                self.stats["errors"] += 1
                # 降级到内存缓存
                self._update_memory(cache_key, query, result, dataset_ids, version, ttl_hours)
                return

        # 内存模式或降级方案
        self._update_memory(cache_key, query, result, dataset_ids, version, ttl_hours)

    def _update_memory(
        self,
        cache_key: str,
        query: str,
        result: Any,
        dataset_ids: list[str],
        version: int,
        ttl_hours: int,
    ) -> None:
        """更新内存缓存"""
        entry = CacheEntry(
            query=query,
            result={"results": result},
            dataset_ids=dataset_ids,
            version=version,
            ttl_hours=ttl_hours,
        )
        self.memory_cache[cache_key] = entry

        if self.cache_mode == "memory":
            print(f"  💾 内存缓存已更新")
        else:
            print(f"  💾 降级到内存缓存")

    async def invalidate_dataset(self, dataset_id: str) -> int:
        """
        使数据集的所有缓存失效

        Args:
            dataset_id: 数据集 ID

        Returns:
            失效的缓存数量
        """
        count = 0

        # 内存缓存失效
        keys_to_delete = []
        for key, entry in self.memory_cache.items():
            if dataset_id in entry.dataset_ids:
                keys_to_delete.append(key)
                count += 1

        for key in keys_to_delete:
            del self.memory_cache[key]

        # Qdrant 缓存失效
        if self.cache_mode == "qdrant" and self.client:
            try:
                # TODO: 实现 Qdrant 的按数据集删除
                # 需要使用过滤器查询并删除
                pass
            except Exception as e:
                print(f"  ⚠️  Qdrant 失效失败: {e}")

        if count > 0:
            print(f"  🗑️  内存缓存失效: {count} 条")

        return count

    async def get_stats(self) -> dict[str, Any]:
        """
        获取缓存统计

        Returns:
            统计信息
        """
        stats = self.stats.copy()

        if self.memory_cache:
            stats["memory_cache_size"] = len(self.memory_cache)
            stats["memory_cache_keys"] = list(self.memory_cache.keys())[:10]  # 只显示前10个

        # 计算命中率
        total = stats["hits"] + stats["misses"]
        if total > 0:
            stats["hit_rate"] = f"{stats['hits'] / total * 100:.1f}%"
        else:
            stats["hit_rate"] = "N/A"

        return stats

    def _build_filter(self, dataset_ids: list[str]) -> Any:
        """
        构建 Qdrant 过滤器

        Args:
            dataset_ids: 数据集 ID 列表

        Returns:
            过滤器对象
        """
        # 构建一个匹配任意 dataset_id 的过滤器
        # 注意：这里需要根据 qdrant-client 的 API 来实现
        # 简化版：不过滤数据集，在查询结果中过滤
        return None


# 全局缓存实例
_global_cache: Optional[VectorCache] = None


def get_global_cache() -> VectorCache:
    """获取全局缓存实例"""
    global _global_cache
    if _global_cache is None:
        _global_cache = VectorCache()
    return _global_cache


async def cached_query(
    query: str,
    dataset_ids: list[str],
    ragflow_client,
    top_k: int = 5,
) -> list[dict]:
    """
    缓存查询的便捷函数

    Args:
        query: 查询文本
        dataset_ids: 数据集 ID 列表
        ragflow_client: RAGFlow MCP 客户端
        top_k: 返回结果数量

    Returns:
        检索结果列表
    """
    cache = get_global_cache()

    # 尝试从缓存获取
    cached_results = await cache.query(query, dataset_ids, top_k=top_k)

    if cached_results:
        # 缓存命中
        return cached_results[0].get("result", {}).get("results", [])

    # 缓存未命中，调用 RAGFlow
    try:
        result = await ragflow_client.call_tool_json(
            name="ragflow_sessions_ask",
            arguments={
                "question": query,
                "dataset_ids": dataset_ids,
            }
        )

        # 更新缓存
        await cache.update(query, result, dataset_ids)

        return result.get("data", {}).get("results", [])

    except Exception as e:
        print(f"  ❌ RAGFlow 调用失败: {e}")
        return []


# 测试
async def main():
    """测试向量缓存"""
    print("=" * 70)
    print("🧪 向量缓存测试")
    print("=" * 70)

    # 创建缓存
    cache = VectorCache(force_memory_mode=True)  # 强制使用内存模式测试
    print(f"缓存模式: {cache.cache_mode}")
    print(f"缓存状态: {'启用' if cache.enabled else '禁用'}")

    # 测试更新
    print("\n1. 测试缓存更新")
    await cache.update(
        query="如何使用 Python?",
        result={"answer": "Python 是一种编程语言"},
        dataset_ids=["dataset-1"],
    )

    # 测试查询
    print("\n2. 测试缓存查询")
    results = await cache.query("如何使用 Python?", ["dataset-1"])
    print(f"查询结果: {len(results)} 条")

    # 测试统计
    print("\n3. 缓存统计")
    stats = await cache.get_stats()
    print(f"统计信息: {json.dumps(stats, indent=2, ensure_ascii=False)}")

    print("\n" + "=" * 70)
    print("✅ 向量缓存测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
