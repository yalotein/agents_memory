"""
Phase 3 Tests - 缓存层测试

测试向量缓存、版本控制和缓存节点
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, Mock, patch

from langchain_agent.cache_nodes import cache_retriever_node, ragflow_retriever_node, cache_stats_node
from cache_sync import CacheVersionManager, CacheSyncService
from langchain_agent.agent_state import StateKeys, NodeNames


class TestCacheVersionManager:
    """测试缓存版本管理器"""

    @pytest.mark.asyncio
    async def test_init(self):
        """测试初始化"""
        from cache_sync import CacheVersionManager

        manager = CacheVersionManager()
        assert manager is not None
        assert manager.versions == {}

    @pytest.mark.asyncio
    async def test_get_dataset_version(self):
        """测试获取数据集版本"""
        from cache_sync import CacheVersionManager

        manager = CacheVersionManager()

        version = await manager.get_dataset_version("test-dataset")
        assert version > 0

    @pytest.mark.asyncio
    async def test_check_version(self):
        """测试版本检查"""
        from cache_sync import CacheVersionManager

        manager = CacheVersionManager()

        # 第一次检查（应该有效）
        is_valid = await manager.check_version("test-dataset")
        assert is_valid is True

    @pytest.mark.asyncio
    async def test_sync_dataset(self):
        """测试数据集同步"""
        from cache_sync import CacheVersionManager

        manager = CacheVersionManager()

        result = await manager.sync_dataset("test-dataset")
        assert result["dataset_id"] == "test-dataset"
        assert "synced_at" in result


class TestCacheSyncService:
    """测试缓存同步服务"""

    def test_init(self):
        """测试初始化"""
        from cache_sync import CacheSyncService

        service = CacheSyncService()
        assert service is not None
        assert service._watch_task is None

    @pytest.mark.asyncio
    async def test_get_sync_status(self):
        """测试获取同步状态"""
        from cache_sync import CacheSyncService

        service = CacheSyncService()

        status = await service.get_sync_status()
        assert "watching" in status
        assert "versions" in status
        assert "cache_stats" in status


class TestCacheNodes:
    """测试缓存节点"""

    @pytest.mark.asyncio
    async def test_cache_retriever_node(self):
        """测试缓存检索节点"""
        state = {
            StateKeys.USER_INPUT: "test query",
            "dataset_ids": ["dataset-1"],
        }

        result = await cache_retriever_node(state)
        assert result is not None
        assert StateKeys.NEXT in result

    @pytest.mark.asyncio
    async def test_ragflow_retriever_node(self):
        """测试 RAGFlow 检索节点"""
        state = {
            StateKeys.USER_INPUT: "test query",
            "dataset_ids": ["dataset-1"],
            "cache_miss": True,
        }

        result = await ragflow_retriever_node(state)
        assert result is not None
        assert "retrieved_docs" in result
        assert len(result["retrieved_docs"]) > 0

    @pytest.mark.asyncio
    async def test_cache_stats_node(self):
        """测试缓存统计节点"""
        state = {}

        result = await cache_stats_node(state)
        assert result is not None


# 集成测试
class TestCacheIntegration:
    """缓存集成测试"""

    @pytest.mark.asyncio
    async def test_full_cache_workflow(self):
        """测试完整的缓存工作流"""
        from cache_sync import CacheSyncService

        service = CacheSyncService()

        # 1. 检查同步状态
        status = await service.get_sync_status()
        assert status is not None

        # 2. 获取版本管理器
        version_manager = service.version_manager
        assert version_manager is not None

        # 3. 同步数据集
        result = await version_manager.sync_dataset("test-dataset")
        assert result["dataset_id"] == "test-dataset"


# 运行测试
async def main():
    """运行测试"""
    print("=" * 70)
    print("🧪 Phase 3 测试")
    print("=" * 70)

    # 测试版本管理器
    print("\n1. 测试版本管理器")
    print("-" * 70)

    version_manager = CacheVersionManager()
    version = await version_manager.get_dataset_version("test-dataset")
    print(f"✅ 数据集版本: {version}")

    is_valid = await version_manager.check_version("test-dataset")
    print(f"✅ 版本有效: {is_valid}")

    # 测试同步服务
    print("\n2. 测试同步服务")
    print("-" * 70)

    sync_service = CacheSyncService()
    status = await sync_service.get_sync_status()
    print(f"✅ 同步状态: watching={status['watching']}")

    # 测试缓存节点
    print("\n3. 测试缓存节点")
    print("-" * 70)

    state = {
        StateKeys.USER_INPUT: "测试查询",
        "dataset_ids": ["dataset-1"],
    }

    result = await cache_retriever_node(state)
    print(f"✅ 缓存检索节点: next={result.get(StateKeys.NEXT)}")

    result = await ragflow_retriever_node(state)
    print(f"✅ RAGFlow 检索节点: docs={len(result.get('retrieved_docs', []))}")

    result = await cache_stats_node(state)
    print(f"✅ 缓存统计节点: stats={result.get('cache_stats')}")

    print("\n" + "=" * 70)
    print("✅ Phase 3 测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
