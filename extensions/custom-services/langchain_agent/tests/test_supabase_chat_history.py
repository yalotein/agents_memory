"""
SupabaseChatMessageHistory 单元测试

Phase 1.1 测试 - 目标覆盖率 60%

测试内容:
1. 基础功能测试
2. 消息序列化/反序列化
3. 异步方法测试
4. 边界条件测试
5. 错误处理测试
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from langchain_agent.supabase_chat_history import SupabaseChatMessageHistory


class TestSupabaseChatMessageHistory:
    """SupabaseChatMessageHistory 测试套件"""

    @pytest.fixture
    def config(self):
        """测试配置"""
        return {
            "supabase_url": "https://test.supabase.co",
            "supabase_anon_key": "test_anon_key",
            "session_id": "test_session_123",
            "user_jwt": "test_jwt_token",
            "timeout_seconds": 15.0,
        }

    @pytest.fixture
    def memory_mock(self):
        """模拟 SupabaseRlsMemory"""
        mock = AsyncMock()
        return mock

    @pytest.fixture
    def chat_history(self, config, memory_mock):
        """创建 SupabaseChatMessageHistory 实例"""
        with patch(
            "supabase_chat_history.SupabaseRlsMemory",
            return_value=memory_mock,
        ):
            return SupabaseChatMessageHistory(**config)

    def test_init(self, config):
        """测试初始化"""
        with patch("supabase_chat_history.SupabaseRlsMemory"):
            history = SupabaseChatMessageHistory(**config)

            assert history.supabase_url == config["supabase_url"]
            assert history.supabase_anon_key == config["supabase_anon_key"]
            assert history.session_id == config["session_id"]
            assert history.user_jwt == config["user_jwt"]
            assert history.timeout_seconds == config["timeout_seconds"]
            assert history._cache is None

    @pytest.mark.asyncio
    async def test_aget_messages_empty(self, chat_history, memory_mock):
        """测试获取空消息列表"""
        memory_mock.get_recent_messages = AsyncMock(return_value=[])

        messages = await chat_history.aget_messages()

        assert messages == []
        memory_mock.get_recent_messages.assert_called_once_with(
            session_id="test_session_123",
            limit=1000,
        )

    @pytest.mark.asyncio
    async def test_aget_messages_with_data(self, chat_history, memory_mock):
        """测试获取消息（有数据）"""
        # 模拟返回数据
        memory_mock.get_recent_messages = AsyncMock(
            return_value=[
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Hi there!"},
                {"role": "system", "content": "System message"},
            ]
        )

        messages = await chat_history.aget_messages()

        assert len(messages) == 3
        assert isinstance(messages[0], HumanMessage)
        assert messages[0].content == "Hello"
        assert isinstance(messages[1], AIMessage)
        assert messages[1].content == "Hi there!"
        assert isinstance(messages[2], SystemMessage)
        assert messages[2].content == "System message"

    @pytest.mark.asyncio
    async def test_aadd_messages_single(self, chat_history, memory_mock):
        """测试添加单条消息"""
        memory_mock.append_message = AsyncMock()

        await chat_history.aadd_messages([HumanMessage(content="Test")])

        memory_mock.append_message.assert_called_once_with(
            session_id="test_session_123",
            role="user",
            content="Test",
        )

    @pytest.mark.asyncio
    async def test_aadd_messages_multiple(self, chat_history, memory_mock):
        """测试添加多条消息"""
        memory_mock.append_message = AsyncMock()

        messages = [
            HumanMessage(content="Hello"),
            AIMessage(content="Hi there!"),
            SystemMessage(content="System message"),
        ]

        await chat_history.aadd_messages(messages)

        assert memory_mock.append_message.call_count == 3

        # 验证调用参数
        calls = memory_mock.append_message.call_args_list
        assert calls[0][1]["role"] == "user"
        assert calls[0][1]["content"] == "Hello"
        assert calls[1][1]["role"] == "assistant"
        assert calls[1][1]["content"] == "Hi there!"
        assert calls[2][1]["role"] == "system"
        assert calls[2][1]["content"] == "System message"

    @pytest.mark.asyncio
    async def test_aadd_messages_clears_cache(self, chat_history, memory_mock):
        """测试添加消息后清除缓存"""
        memory_mock.append_message = AsyncMock()
        memory_mock.get_recent_messages = AsyncMock(return_value=[])

        # 先加载消息，建立缓存
        await chat_history.aget_messages()
        assert chat_history._cache == []

        # 添加消息
        await chat_history.aadd_messages([HumanMessage(content="Test")])

        # 缓存应该被清除
        assert chat_history._cache is None

    def test_messages_property_with_cache(self, chat_history):
        """测试 messages 属性（有缓存）"""
        chat_history._cache = [HumanMessage(content="Cached")]

        messages = chat_history.messages

        assert len(messages) == 1
        assert messages[0].content == "Cached"

    def test_messages_property_no_cache(self, chat_history):
        """测试 messages 属性（无缓存）"""
        chat_history._cache = None

        messages = chat_history.messages

        # 在同步上下文中返回空列表
        assert messages == []

    def test_add_message_not_supported(self, chat_history):
        """测试同步 add_message 不支持"""
        with pytest.raises(NotImplementedError, match="add_message is not supported"):
            chat_history.add_message(HumanMessage(content="Test"))

    def test_add_messages_not_supported(self, chat_history):
        """测试同步 add_messages 不支持"""
        with pytest.raises(NotImplementedError, match="add_messages is not supported"):
            chat_history.add_messages([HumanMessage(content="Test")])

    def test_clear_not_supported(self, chat_history):
        """测试同步 clear 不支持"""
        with pytest.raises(NotImplementedError, match="clear is not supported"):
            chat_history.clear()

    @pytest.mark.asyncio
    async def test_aclear_not_implemented(self, chat_history):
        """测试异步 aclear 未实现"""
        with pytest.raises(NotImplementedError, match="Clear history is not implemented"):
            await chat_history.aclear()

    def test_to_dict(self, chat_history, config):
        """测试序列化为字典"""
        result = chat_history.to_dict()

        assert result["supabase_url"] == config["supabase_url"]
        assert result["supabase_anon_key"] == config["supabase_anon_key"]
        assert result["session_id"] == config["session_id"]
        assert result["user_jwt"] == config["user_jwt"]
        assert result["timeout_seconds"] == config["timeout_seconds"]

    def test_from_dict(self, config):
        """测试从字典反序列化"""
        with patch("supabase_chat_history.SupabaseRlsMemory"):
            history = SupabaseChatMessageHistory.from_dict(config)

            assert history.supabase_url == config["supabase_url"]
            assert history.supabase_anon_key == config["supabase_anon_key"]
            assert history.session_id == config["session_id"]
            assert history.user_jwt == config["user_jwt"]
            assert history.timeout_seconds == config["timeout_seconds"]

    def test_from_dict_with_optional_fields(self, config):
        """测试从字典反序列化（包含可选字段）"""
        data = config.copy()
        data["user_jwt"] = ""  # 空字符串
        data["timeout_seconds"] = 30.0  # 自定义超时

        with patch("supabase_chat_history.SupabaseRlsMemory"):
            history = SupabaseChatMessageHistory.from_dict(data)

            assert history.user_jwt == ""
            assert history.timeout_seconds == 30.0

    def test_repr(self, chat_history):
        """测试字符串表示"""
        result = repr(chat_history)

        assert "SupabaseChatMessageHistory" in result
        assert "test_session_123" in result

    @pytest.mark.asyncio
    async def test_message_with_special_characters(self, chat_history, memory_mock):
        """测试包含特殊字符的消息"""
        memory_mock.append_message = AsyncMock()

        special_message = HumanMessage(content="Test with unicode: 你好 🚀\nNewlines\tTabs")

        await chat_history.aadd_messages([special_message])

        # 验证内容被正确转换为字符串
        memory_mock.append_message.assert_called_once()
        assert "你好" in str(memory_mock.append_message.call_args[1]["content"])

    @pytest.mark.asyncio
    async def test_aget_messages_with_invalid_role(self, chat_history, memory_mock):
        """测试处理无效的 role"""
        # 模拟返回包含无效 role 的数据
        memory_mock.get_recent_messages = AsyncMock(
            return_value=[
                {"role": "unknown_role", "content": "Unknown"},
                {"role": "user", "content": "User"},
            ]
        )

        messages = await chat_history.aget_messages()

        # 对于未知 role，应该回退到使用 "user" 类型
        assert len(messages) == 2
        # 第一个消息应该被处理（可能作为 HumanMessage 的 fallback）
        assert isinstance(messages[1], HumanMessage)


# 运行测试
if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
