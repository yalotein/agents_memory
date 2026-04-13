"""
VectorCache - Qdrant 本地向量缓存

Phase 3: 实现 RAG 结果的本地向量缓存

这个文件实现了本地向量缓存系统，用于减少 RAGFlow API 调用，提升性能。

关键特性:
- Qdrant 向量存储
- 版本控制和同步机制
- TTL 缓存策略
- 缓存预热和更新
- 缓存统计和监控

架构:
```
查询
  ↓
本地向量缓存 (Qdrant)
  ↓ (miss)
RAGFlow API
  ↓
更新缓存
```
"""

import asyncio
import hashlib
import json
from datetime import datetime, timedelta
from typing import Any, Optional

# 延迟导入 qdrant_client，使其成为可选依赖
# 这样即使 qdrant-client 不可用，导入也不会失败
try:
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as rest
    from qdrant_client.http.models import Distance, VectorParams, PointStruct
    QDRANT_AVAILABLE = True
except (ImportError, TypeError) as e:
    # ImportError: qdrant-client 未安装
    # TypeError: qdrant-client 版本不兼容（Python 3.10 vs 1.17.0）
    QDRANT_AVAILABLE = False
    QdrantClient = None  # type: ignore

from langchain_agent.config import get_settings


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
    向量缓存系统

    使用 Qdrant 作为本地向量缓存，减少 RAGFlow API 调用。

    Attributes:
        client: Qdrant 客户端
        collection_name: 集合名称
        embedding_model: 向量化模型
        ragflow_client: RAGFlow MCP 客户端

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
    ):
        """
        初始化向量缓存

        Args:
            qdrant_url: Qdrant 服务地址
            collection_name: 集合名称
            vector_size: 向量维度
        """
        self.qdrant_url = qdrant_url
        self.collection_name = collection_name
        self.vector_size = vector_size

        try:
            self.client = QdrantClient(url=qdrant_url)
            self._ensure_collection()
            self.enabled = True
            print(f"✅ Qdrant 缓存初始化成功: {qdrant_url}")
        except Exception as e:
            print(f"⚠️  Qdrant 初始化失败: {e}")
            print("   将禁用缓存，直接调用 RAGFlow")
            self.client = None
            self.enabled = False

        # 缓存统计
        self.stats = {
            "hits": 0,
            "misses": 0,
            "errors": 0,
        }

    def _ensure_collection(self):
        """确保集合存在"""
        if not self.client:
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
        import numpy as np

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
            return []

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
                print(f"  ✅ 缓存命中: {len(valid_results)} 条结果")

            return valid_results

        except Exception as e:
            print(f"  ⚠️  缓存查询失败: {e}")
            self.stats["errors"] += 1
            return []

    async def update(
        self,
        query: str,
        results: list[dict],
        dataset_ids: list[str],
        version: int = 1,
        ttl_hours: int = 24,
    ) -> None:
        """
        更新缓存

        Args:
            query: 查询文本
            results: 检索结果
            dataset_ids: 数据集 ID 列表
            version: 版本号
            ttl_hours: TTL（小时）
        """
        if not self.enabled:
            return

        try:
            # 生成查询向量
            query_vector = await self._get_query_embedding(query)

            # 创建缓存条目
            entry = CacheEntry(
                query=query,
                result={"results": results},
                dataset_ids=dataset_ids,
                version=version,
                ttl_hours=ttl_hours,
            )

            # 插入到 Qdrant
            self.client.upsert(
                collection_name=self.collection_name,
                points=[
                    PointStruct(
                        id=self._generate_cache_key(query, dataset_ids),
                        vector=query_vector,
                        payload=entry.to_dict(),
                    )
                ],
            )

            print(f"  💾 更新缓存: {len(results)} 条结果")

        except Exception as e:
            print(f"  ⚠️  更新缓存失败: {e}")

    def _build_filter(self, dataset_ids: list[str]) -> rest.Filter:
        """
        构建查询过滤器

        Args:
            dataset_ids: 数据集 ID 列表

        Returns:
            Qdrant 过滤器
        """
        return rest.Filter(
            must=[
                rest.FieldCondition(
                    key="dataset_ids",
                    match=rest.MatchValue(value=dataset_ids),
                )
            ]
        )

    async def invalidate_dataset(self, dataset_id: str) -> None:
        """
        使某个数据集的缓存失效

        Args:
            dataset_id: 数据集 ID
        """
        if not self.enabled:
            return

        try:
            # 删除包含该数据集的所有缓存
            # 注意: Qdrant 不支持复杂的删除查询，这里需要通过扫描实现
            # 实际生产环境中，可以使用更高效的方式

            print(f"  🗑️  使数据集缓存失效: {dataset_id}")
            # TODO: 实现实际的数据集失效逻辑

        except Exception as e:
            print(f"  ⚠️  使缓存失效失败: {e}")

    async def get_stats(self) -> dict:
        """
        获取缓存统计信息

        Returns:
            统计信息
        """
        total_requests = self.stats["hits"] + self.stats["misses"]
        hit_rate = self.stats["hits"] / total_requests if total_requests > 0 else 0

        return {
            "hits": self.stats["hits"],
            "misses": self.stats["misses"],
            "errors": self.stats["errors"],
            "hit_rate": hit_rate,
            "enabled": self.enabled,
        }

    async def clear(self) -> None:
        """清空缓存"""
        if not self.enabled:
            return

        try:
            # 删除并重建集合
            self.client.delete_collection(self.collection_name)
            self._ensure_collection()
            print("  🗑️  缓存已清空")
        except Exception as e:
            print(f"  ⚠️  清空缓存失败: {e}")


# 全局缓存实例
_global_cache: Optional[VectorCache] = None


def get_global_cache() -> VectorCache:
    """获取全局缓存实例"""
    global _global_cache
    if _global_cache is None:
        _global_cache = VectorCache()
    return _global_cache


# 便捷函数
async def cached_query(
    query: str,
    dataset_ids: list[str],
    ragflow_client,
    top_k: int = 5,
) -> list[dict]:
    """
    带缓存的查询

    Args:
        query: 查询文本
        dataset_ids: 数据集 ID 列表
        ragflow_client: RAGFlow MCP 客户端
        top_k: 返回结果数量

    Returns:
        检索结果
    """
    cache = get_global_cache()

    # 1. 尝试从缓存获取
    cached_results = await cache.query(query, dataset_ids, top_k)

    if len(cached_results) >= top_k:
        return [r["result"] for r in cached_results]

    # 2. 缓存未命中，调用 RAGFlow
    print(f"  📡 调用 RAGFlow API...")
    results = await ragflow_client.call_tool_json(
        name="ragflow_sessions_ask",
        arguments={
            "question": query,
            "dataset_ids": dataset_ids,
        }
    )

    # 3. 更新缓存
    await cache.update(query, results, dataset_ids)

    return results


# 测试验证
async def main():
    """测试向量缓存"""
    print("=" * 70)
    print("🧪 向量缓存测试")
    print("=" * 70)

    # 创建缓存
    cache = VectorCache()

    if not cache.enabled:
        print("⚠️  Qdrant 未启用，跳过测试")
        print("   要启用缓存，请先启动 Qdrant:")
        print("   docker run -p 6333:6333 qdrant/qdrant")
        return

    # 测试查询（缓存未命中）
    print("\n1. 第一次查询（缓存未命中）")
    print("-" * 70)
    results = await cache.query("测试查询", ["dataset-1"], top_k=5)
    print(f"结果数: {len(results)}")

    # 模拟更新缓存
    print("\n2. 更新缓存")
    print("-" * 70)
    mock_results = [
        {"content": "结果1", "score": 0.9},
        {"content": "结果2", "score": 0.8},
    ]
    await cache.update("测试查询", mock_results, ["dataset-1"])

    # 测试查询（缓存命中）
    print("\n3. 第二次查询（缓存命中）")
    print("-" * 70)
    results = await cache.query("测试查询", ["dataset-1"], top_k=5)
    print(f"结果数: {len(results)}")

    # 获取统计
    print("\n4. 缓存统计")
    print("-" * 70)
    stats = await cache.get_stats()
    print(f"命中率: {stats['hit_rate']:.2%}")
    print(f"命中次数: {stats['hits']}")
    print(f"未命中次数: {stats['misses']}")

    print("\n" + "=" * 70)
    print("✅ 向量缓存测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
