"""
Cache Version Control - 缓存版本控制和同步

Phase 3: 实现缓存版本控制和增量同步机制

这个文件实现了：
- 缓存版本管理
- RAGFlow 知识库变更监听
- 增量同步机制
- 缓存一致性保证
"""

import asyncio
from datetime import datetime
from typing import Any, Optional

# 导入双模式缓存（优先使用 v2，降级到 v1）
try:
    from vector_cache_v2 import VectorCache, get_global_cache
    print("✅ 使用双模式缓存 (Qdrant + 内存后备)")
except ImportError:
    from vector_cache import VectorCache, get_global_cache
    print("⚠️  使用基础缓存模式")


class CacheVersionManager:
    """
    缓存版本管理器

    管理缓存与 RAGFlow 知识库之间的版本一致性。

    Attributes:
        cache: 向量缓存实例
        versions: 数据集版本映射
        ragflow_client: RAGFlow MCP 客户端

    Example:
        ```python
        version_manager = CacheVersionManager()
        await version_manager.sync_dataset("dataset-1")
        ```
    """

    def __init__(self, cache: Optional[VectorCache] = None):
        """
        初始化版本管理器

        Args:
            cache: 向量缓存实例（可选）
        """
        self.cache = cache or get_global_cache()
        self.versions: dict[str, int] = {}
        self._sync_lock = asyncio.Lock()

    async def get_dataset_version(self, dataset_id: str) -> int:
        """
        获取数据集版本

        Args:
            dataset_id: 数据集 ID

        Returns:
            版本号
        """
        # 如果本地有缓存版本，直接返回
        if dataset_id in self.versions:
            return self.versions[dataset_id]

        # 否则从 RAGFlow 获取
        # TODO: 实际项目中应该调用 RAGFlow API 获取版本
        # 这里使用模拟版本
        self.versions[dataset_id] = int(datetime.now().timestamp())
        return self.versions[dataset_id]

    async def check_version(self, dataset_id: str) -> bool:
        """
        检查缓存版本是否有效

        Args:
            dataset_id: 数据集 ID

        Returns:
            版本是否有效
        """
        local_version = self.versions.get(dataset_id, 0)
        remote_version = await self.get_dataset_version(dataset_id)

        return local_version >= remote_version

    async def invalidate_dataset(self, dataset_id: str) -> None:
        """
        使数据集缓存失效

        Args:
            dataset_id: 数据集 ID
        """
        async with self._sync_lock:
            # 更新版本号
            self.versions[dataset_id] = await self.get_dataset_version(dataset_id)

            # 清除相关缓存
            await self.cache.invalidate_dataset(dataset_id)

            print(f"  🗑️  数据集缓存已失效: {dataset_id}")

    async def sync_dataset(
        self,
        dataset_id: str,
        force: bool = False,
    ) -> dict[str, Any]:
        """
        同步数据集

        Args:
            dataset_id: 数据集 ID
            force: 是否强制同步

        Returns:
            同步结果
        """
        async with self._sync_lock:
            # 获取远程版本
            remote_version = await self.get_dataset_version(dataset_id)
            local_version = self.versions.get(dataset_id, 0)

            # 检查是否需要同步
            if not force and local_version >= remote_version:
                return {
                    "dataset_id": dataset_id,
                    "synced": False,
                    "reason": "已是最新版本",
                    "local_version": local_version,
                    "remote_version": remote_version,
                }

            print(f"  🔄 同步数据集: {dataset_id}")
            print(f"     本地版本: {local_version}")
            print(f"     远程版本: {remote_version}")

            # 使旧缓存失效
            await self.invalidate_dataset(dataset_id)

            # 更新本地版本
            self.versions[dataset_id] = remote_version

            return {
                "dataset_id": dataset_id,
                "synced": True,
                "local_version": remote_version,
                "remote_version": remote_version,
                "synced_at": datetime.now().isoformat(),
            }

    async def sync_all_datasets(
        self,
        dataset_ids: list[str],
        force: bool = False,
    ) -> list[dict[str, Any]]:
        """
        同步所有数据集

        Args:
            dataset_ids: 数据集 ID 列表
            force: 是否强制同步

        Returns:
            同步结果列表
        """
        results = []

        for dataset_id in dataset_ids:
            result = await self.sync_dataset(dataset_id, force)
            results.append(result)

        return results

    async def watch_datasets(
        self,
        dataset_ids: list[str],
        interval_seconds: int = 60,
    ) -> None:
        """
        监听数据集变更

        Args:
            dataset_ids: 数据集 ID 列表
            interval_seconds: 检查间隔（秒）
        """
        print(f"  👀 开始监听数据集变更: {len(dataset_ids)} 个数据集")
        print(f"     检查间隔: {interval_seconds} 秒")

        while True:
            try:
                await asyncio.sleep(interval_seconds)

                for dataset_id in dataset_ids:
                    # 检查版本
                    if not await self.check_version(dataset_id):
                        print(f"  📢 检测到数据集更新: {dataset_id}")
                        await self.sync_dataset(dataset_id)

            except asyncio.CancelledError:
                print("  ⏹️  停止监听数据集变更")
                break
            except Exception as e:
                print(f"  ⚠️  监听错误: {e}")
                await asyncio.sleep(interval_seconds)


class CacheSyncService:
    """
    缓存同步服务

    提供更高层次的缓存同步功能。
    """

    def __init__(self):
        """初始化同步服务"""
        self.version_manager = CacheVersionManager()
        self._watch_task: Optional[asyncio.Task] = None

    async def warmup_cache(
        self,
        queries: list[str],
        dataset_ids: list[str],
        ragflow_client,
    ) -> None:
        """
        缓存预热

        Args:
            queries: 预设查询列表
            dataset_ids: 数据集 ID 列表
            ragflow_client: RAGFlow MCP 客户端
        """
        print(f"  🔥 开始缓存预热: {len(queries)} 个查询")

        for query in queries:
            try:
                # 调用 RAGFlow 获取结果
                results = await ragflow_client.call_tool_json(
                    name="ragflow_sessions_ask",
                    arguments={
                        "question": query,
                        "dataset_ids": dataset_ids,
                    }
                )

                # 更新缓存
                await self.version_manager.cache.update(
                    query,
                    results,
                    dataset_ids,
                )

                print(f"  ✅ 预热完成: {query[:30]}...")
                await asyncio.sleep(0.1)  # 避免过载

            except Exception as e:
                print(f"  ⚠️  预热失败: {query[:30]}... - {e}")

        print("  🔥 缓存预热完成")

    async def start_auto_sync(
        self,
        dataset_ids: list[str],
        interval_seconds: int = 60,
    ) -> None:
        """
        启动自动同步

        Args:
            dataset_ids: 数据集 ID 列表
            interval_seconds: 检查间隔
        """
        if self._watch_task is not None:
            print("  ⚠️  自动同步已在运行")
            return

        self._watch_task = asyncio.create_task(
            self.version_manager.watch_datasets(dataset_ids, interval_seconds)
        )

        print(f"  ✅ 自动同步已启动")

    async def stop_auto_sync(self) -> None:
        """停止自动同步"""
        if self._watch_task is not None:
            self._watch_task.cancel()
            try:
                await self._watch_task
            except asyncio.CancelledError:
                pass
            self._watch_task = None
            print("  ⏹️  自动同步已停止")

    async def get_sync_status(self) -> dict[str, Any]:
        """
        获取同步状态

        Returns:
            同步状态信息
        """
        return {
            "watching": self._watch_task is not None,
            "versions": self.version_manager.versions,
            "cache_stats": await self.version_manager.cache.get_stats(),
        }


# 测试验证
async def main():
    """测试缓存版本控制"""
    print("=" * 70)
    print("🧪 缓存版本控制测试")
    print("=" * 70)

    # 创建版本管理器
    version_manager = CacheVersionManager()

    # 测试版本检查
    print("\n1. 检查数据集版本")
    print("-" * 70)
    is_valid = await version_manager.check_version("dataset-1")
    print(f"版本有效: {is_valid}")

    # 测试同步
    print("\n2. 同步数据集")
    print("-" * 70)
    result = await version_manager.sync_dataset("dataset-1")
    print(f"同步结果: {result}")

    # 测试同步服务
    print("\n3. 测试同步服务")
    print("-" * 70)
    sync_service = CacheSyncService()

    status = await sync_service.get_sync_status()
    print(f"同步状态: {status}")

    print("\n" + "=" * 70)
    print("✅ 缓存版本控制测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
