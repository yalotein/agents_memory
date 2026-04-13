"""
SupabaseChatMessageHistory - LangChain 标准 BaseChatMessageHistory 实现

Phase 1.1: 实现 LangChain 标准的历史存储接口

这个类实现了 LangChain 的 BaseChatMessageHistory 接口，使得现有的
Supabase 存储可以与 LangChain 生态无缝集成。

关键特性:
- 实现 BaseChatMessageHistory 接口
- 异步方法支持 (aadd_messages, aget_messages)
- 消息序列化/反序列化
- 兼容 LangChain Checkpointer
"""

from __future__ import annotations

import json
from typing import Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    messages_from_dict,
)
from langchain_core.chat_history import BaseChatMessageHistory

from langchain_agent.supabase_memory import SupabaseRlsMemory


class SupabaseChatMessageHistory(BaseChatMessageHistory):
    """
    Supabase 实现的 LangChain ChatMessageHistory

    使用 Supabase 作为后端存储，支持 RLS 多租户隔离。

    Example:
        ```python
        history = SupabaseChatMessageHistory(
            supabase_url="https://xxx.supabase.co",
            supabase_anon_key="your_anon_key",
            session_id="session_123",
            user_jwt="user_jwt_token",
        )

        # 添加消息
        await history.aadd_messages([
            HumanMessage(content="Hello"),
            AIMessage(content="Hi there!"),
        ])

        # 获取消息
        messages = await history.aget_messages()
        ```
    """

    def __init__(
        self,
        supabase_url: str,
        supabase_anon_key: str,
        session_id: str,
        user_jwt: str,
        *,
        timeout_seconds: float = 15.0,
    ):
        """
        初始化 ChatMessageHistory

        Args:
            supabase_url: Supabase 项目 URL
            supabase_anon_key: Supabase anon key
            session_id: 会话 ID
            user_jwt: 用户 JWT token（用于 RLS）
            timeout_seconds: HTTP 请求超时时间
        """
        self.supabase_url = supabase_url
        self.supabase_anon_key = supabase_anon_key
        self.session_id = session_id
        self.user_jwt = user_jwt
        self.timeout_seconds = timeout_seconds

        # 创建 SupabaseRlsMemory 实例
        self.memory = SupabaseRlsMemory(
            supabase_url=supabase_url,
            supabase_anon_key=supabase_anon_key,
            timeout_seconds=timeout_seconds,
        )

        # 缓存消息（可选，提升性能）
        self._cache: list[BaseMessage] | None = None

    @property
    def messages(self) -> list[BaseMessage]:
        """
        同步获取消息（LangChain 兼容）

        注意：这是同步方法，但实际上会执行异步操作。
        在异步环境中应该使用 aget_messages()。
        """
        # 由于我们需要异步操作，这里先返回缓存
        # 如果缓存为空，返回空列表
        if self._cache is None:
            # 在同步上下文中，我们无法执行异步操作
            # 返回空列表，建议使用异步方法
            return []
        return self._cache

    async def aget_messages(self) -> list[BaseMessage]:
        """
        异步获取所有消息

        Returns:
            消息列表（按时间顺序）
        """
        rows = await self.memory.get_recent_messages(
            session_id=self.session_id,
            limit=1000,  # 获取所有消息
        )

        # 转换为 LangChain BaseMessage
        messages = []
        for row in rows:
            role = row.get("role", "")
            content = row.get("content", "")

            if role == "user":
                messages.append(HumanMessage(content=content))
            elif role == "assistant":
                messages.append(AIMessage(content=content))
            elif role == "system":
                messages.append(SystemMessage(content=content))

        # 更新缓存
        self._cache = messages
        return messages

    async def aadd_messages(self, messages: Sequence[BaseMessage]) -> None:
        """
        异步添加消息

        Args:
            messages: 要添加的消息序列
        """
        for message in messages:
            # 确定 role
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                role = "assistant"
            elif isinstance(message, SystemMessage):
                role = "system"
            else:
                # 对于其他类型，使用 type 属性
                role = getattr(message, "type", "user")

            # 获取内容
            content = message.content

            # 添加到数据库
            await self.memory.append_message(
                session_id=self.session_id,
                role=role,
                content=str(content),
            )

        # 清除缓存，强制下次重新加载
        self._cache = None

    def add_message(self, message: BaseMessage) -> None:
        """
        同步添加消息（LangChain 兼容）

        注意：这是同步方法，但实际上会执行异步操作。
        在异步环境中应该使用 aadd_messages()。
        """
        # 在同步上下文中，我们无法执行异步操作
        # 这里只是一个占位符，实际应该使用异步方法
        raise NotImplementedError(
            "add_message is not supported in async context. "
            "Use aadd_messages instead."
        )

    def add_messages(self, messages: Sequence[BaseMessage]) -> None:
        """
        同步批量添加消息（LangChain 兼容）

        注意：这是同步方法，但实际上会执行异步操作。
        在异步环境中应该使用 aadd_messages()。
        """
        # 在同步上下文中，我们无法执行异步操作
        # 这里只是一个占位符，实际应该使用异步方法
        raise NotImplementedError(
            "add_messages is not supported in async context. "
            "Use aadd_messages instead."
        )

    def clear(self) -> None:
        """
        清除所有消息（LangChain 兼容）

        注意：这只是一个占位符，实际应该使用异步方法。
        """
        raise NotImplementedError(
            "clear is not supported. Implement a specific clear method if needed."
        )

    async def aclear(self) -> None:
        """
        异步清除所有消息

        注意：当前实现中 SupabaseRlsMemory 没有删除接口，
        如果需要可以扩展。
        """
        # TODO: 实现删除功能
        # await self.memory.delete_session(self.session_id)
        # self._cache = None
        raise NotImplementedError("Clear history is not implemented yet.")

    @classmethod
    def from_dict(cls, data: dict) -> "SupabaseChatMessageHistory":
        """
        从字典创建实例（用于 Checkpoint 序列化）

        Args:
            data: 包含配置的字典

        Returns:
            SupabaseChatMessageHistory 实例
        """
        return cls(
            supabase_url=data["supabase_url"],
            supabase_anon_key=data["supabase_anon_key"],
            session_id=data["session_id"],
            user_jwt=data.get("user_jwt", ""),
            timeout_seconds=data.get("timeout_seconds", 15.0),
        )

    def to_dict(self) -> dict:
        """
        转换为字典（用于 Checkpoint 序列化）

        Returns:
            包含配置的字典
        """
        return {
            "supabase_url": self.supabase_url,
            "supabase_anon_key": self.supabase_anon_key,
            "session_id": self.session_id,
            "user_jwt": self.user_jwt,
            "timeout_seconds": self.timeout_seconds,
        }

    def __repr__(self) -> str:
        """字符串表示"""
        return f"SupabaseChatMessageHistory(session_id={self.session_id!r})"
