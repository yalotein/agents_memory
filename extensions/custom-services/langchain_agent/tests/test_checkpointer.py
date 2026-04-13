"""
Checkpointer 测试

测试 SupabasePostgresSaver 和 MemoryCheckpointer 的实现
"""

import asyncio
import pytest
from unittest.mock import Mock, AsyncMock, MagicMock, patch

from langchain_core.messages import HumanMessage, AIMessage
from langgraph.checkpoint.base import Checkpoint


class TestMemoryCheckpointer:
    """测试 MemoryCheckpointer"""

    def test_init(self):
        """测试初始化"""
        from checkpointer import MemoryCheckpointer

        checkpointer = MemoryCheckpointer()
        assert checkpointer.checkpoints == {}

    @pytest.mark.asyncio
    async def test_save_and_get_checkpoint(self):
        """测试保存和获取 Checkpoint"""
        from checkpointer import MemoryCheckpointer

        checkpointer = MemoryCheckpointer()

        # 准备 Checkpoint
        checkpoint = {
            "messages": [HumanMessage(content="Hello"), AIMessage(content="Hi there!")],
        }

        config = {
            "configurable": {"thread_id": "test-thread-1"}
        }

        # 保存
        await checkpointer.save_checkpoint(config, checkpoint)

        # 获取
        result = await checkpointer.get_checkpoint(config)

        assert result is not None
        checkpoint_id, retrieved_checkpoint, metadata = result
        assert checkpoint_id is not None
        assert len(retrieved_checkpoint["messages"]) == 2
        assert retrieved_checkpoint["messages"][0].content == "Hello"
        assert retrieved_checkpoint["messages"][1].content == "Hi there!"

    @pytest.mark.asyncio
    async def test_list_checkpoints(self):
        """测试列出 Checkpoint"""
        from checkpointer import MemoryCheckpointer

        checkpointer = MemoryCheckpointer()

        config = {
            "configurable": {"thread_id": "test-thread-2"}
        }

        # 保存多个 Checkpoint
        for i in range(3):
            checkpoint = {
                "messages": [HumanMessage(content=f"Message {i}")],
            }
            await checkpointer.save_checkpoint(config, checkpoint)

        # 列出
        checkpoints = await checkpointer.list_checkpoints(config, limit=2)

        assert len(checkpoints) == 2

    @pytest.mark.asyncio
    async def test_delete_checkpoint(self):
        """测试删除 Checkpoint"""
        from checkpointer import MemoryCheckpointer

        checkpointer = MemoryCheckpointer()

        config = {
            "configurable": {"thread_id": "test-thread-3"}
        }

        # 保存
        checkpoint = {"messages": [HumanMessage(content="Test")]}
        await checkpointer.save_checkpoint(config, checkpoint)

        # 验证存在
        result = await checkpointer.get_checkpoint(config)
        assert result is not None

        # 删除
        deleted = await checkpointer.delete_checkpoint(config)
        assert deleted is True

        # 验证已删除
        result = await checkpointer.get_checkpoint(config)
        assert result is None


class TestSupabasePostgresSaver:
    """测试 SupabasePostgresSaver"""

    @pytest.mark.asyncio
    async def test_init_without_settings(self):
        """测试没有设置时的初始化"""
        from checkpointer import SupabasePostgresSaver

        with patch('checkpointer.get_settings', return_value=None):
            checkpointer = SupabasePostgresSaver()
            assert checkpointer.settings is None
            assert checkpointer._use_http is False

    @pytest.mark.asyncio
    async def test_save_checkpoint_without_settings(self):
        """测试没有设置时保存 Checkpoint（应该不保存）"""
        from checkpointer import SupabasePostgresSaver

        with patch('checkpointer.get_settings', return_value=None):
            checkpointer = SupabasePostgresSaver()

            checkpoint = {"messages": [HumanMessage(content="Test")]}
            config = {"configurable": {"thread_id": "test-thread"}}

            # 不应该抛出异常，只是不保存
            await checkpointer.save_checkpoint(config, checkpoint)

    @pytest.mark.asyncio
    async def test_get_checkpoint_without_settings(self):
        """测试没有设置时获取 Checkpoint（应该返回 None）"""
        from checkpointer import SupabasePostgresSaver

        with patch('checkpointer.get_settings', return_value=None):
            checkpointer = SupabasePostgresSaver()

            config = {"configurable": {"thread_id": "test-thread"}}
            result = await checkpointer.get_checkpoint(config)

            assert result is None


class TestCreateCheckpointer:
    """测试 create_checkpointer 函数"""

    def test_create_memory_checkpointer(self):
        """测试创建内存 Checkpointer"""
        from checkpointer import create_checkpointer

        checkpointer = create_checkpointer(use_postgres=False)
        assert checkpointer.__class__.__name__ == "MemoryCheckpointer"

    def test_create_postgres_checkpointer_fallback(self):
        """测试 PostgreSQL 失败时回退到内存模式"""
        from checkpointer import create_checkpointer

        with patch('checkpointer.get_settings', side_effect=Exception("Test error")):
            checkpointer = create_checkpointer(use_postgres=True)
            assert checkpointer.__class__.__name__ == "MemoryCheckpointer"


# 集成测试（需要实际的 Supabase 配置）
class TestCheckpointIntegration:
    """集成测试"""

    @pytest.mark.asyncio
    async def test_full_checkpoint_workflow(self):
        """测试完整的 Checkpoint 工作流"""
        from checkpointer import MemoryCheckpointer

        # 创建 Checkpointer
        checkpointer = MemoryCheckpointer()

        # 模拟对话
        config = {
            "configurable": {"thread_id": "integration-test-thread"}
        }

        # 第一个回合
        checkpoint_1 = {
            "messages": [
                HumanMessage(content="你好"),
                AIMessage(content="你好！有什么可以帮助你的？"),
            ],
        }

        await checkpointer.save_checkpoint(config, checkpoint_1)

        # 第二个回合
        checkpoint_2 = {
            "messages": checkpoint_1["messages"] + [
                HumanMessage(content="帮我查询文档"),
                AIMessage(content="好的，我来帮你查询文档。"),
            ],
        }

        await checkpointer.save_checkpoint(config, checkpoint_2)

        # 获取最新的 Checkpoint
        result = await checkpointer.get_checkpoint(config)
        assert result is not None

        checkpoint_id, checkpoint, metadata = result
        assert len(checkpoint["messages"]) == 4
        assert checkpoint["messages"][2].content == "帮我查询文档"

        # 列出所有 Checkpoint
        checkpoints = await checkpointer.list_checkpoints(config)
        assert len(checkpoints) >= 2


# 测试运行
async def main():
    """运行测试"""
    print("=" * 70)
    print("🧪 Checkpointer 测试")
    print("=" * 70)

    # 测试 MemoryCheckpointer
    print("\n1. 测试 MemoryCheckpointer")
    print("-" * 70)

    checkpointer = MemoryCheckpointer()
    print("✅ 初始化成功")

    config = {"configurable": {"thread_id": "demo-thread"}}

    # 保存
    checkpoint = {
        "messages": [
            HumanMessage(content="Hello"),
            AIMessage(content="Hi there!"),
        ],
    }

    await checkpointer.save_checkpoint(config, checkpoint)
    print("✅ 保存 Checkpoint 成功")

    # 获取
    result = await checkpointer.get_checkpoint(config)
    assert result is not None
    checkpoint_id, retrieved_checkpoint, metadata = result
    print(f"✅ 获取 Checkpoint 成功: id={checkpoint_id[:8]}..., messages={len(retrieved_checkpoint['messages'])}")

    # 列出
    checkpoints = await checkpointer.list_checkpoints(config)
    print(f"✅ 列出 Checkpoint 成功: count={len(checkpoints)}")

    print("\n" + "=" * 70)
    print("✅ 所有测试通过")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
