"""Wire and chat models for the demo agent (split from main.py)."""

import os
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class Message(BaseModel):
    """聊天消息"""

    role: str
    content: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class A2ARequest(BaseModel):
    """A2A 请求"""

    agent_type: str
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None


class A2AResponse(BaseModel):
    """A2A 响应"""

    request_id: str
    status: str  # "success" or "failed"
    data: dict[str, Any] | None = None
    error: str | None = None
    trace_id: str | None = None
    agent_id: str = Field(default_factory=lambda: os.getenv("AGENT_ID", "agent_demo"))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AskRequest(BaseModel):
    """Ask a peer through THIS agent's own A2A client."""

    target: str
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    """聊天请求"""

    message: str
    session_id: str | None = None
    user_id: str | None = None


class ChatResponse(BaseModel):
    """聊天响应"""

    reply: str
    agent_id: str = Field(default_factory=lambda: os.getenv("AGENT_ID", "agent_demo"))
    agent_name: str = Field(default_factory=lambda: os.getenv("AGENT_NAME", "Demo"))
    session_id: str | None = None
    trace_id: str | None = None
