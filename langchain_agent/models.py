"""
标题: HTTP API 的请求/响应模型（Pydantic v2）

Input:
 - 参数: 无（由 FastAPI 自动解析 JSON body）

Output:
 - 请求/响应模型，用于校验与 OpenAPI schema

Why:
 - 显式化输入输出契约，便于前后端联调与审计。

References:
 - Pydantic v2 - https://docs.pydantic.dev/latest/

Calls:
 - 无

Example:
 - AgentRequest(message=\"...\") -> AgentResponse(session_id=\"...\", answer=\"...\")
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """
    标题: POST /chat - 请求体（固定链路）
    """

    session_id: str | None = Field(default=None)
    message: str = Field(min_length=1)
    dataset_ids: list[str] | None = Field(default=None)
    history_limit: int = Field(default=20, ge=1, le=200)
    debug: bool = Field(default=False)


class ChatResponse(BaseModel):
    """
    标题: POST /chat - 响应体
    """

    session_id: str
    answer: str
    reference: list[Any] = Field(default_factory=list)
    raw_ragflow: dict[str, Any] | None = Field(default=None)


class RagflowToolsResponse(BaseModel):
    tools: list[dict[str, Any]] = Field(default_factory=list)


class RagflowCallRequest(BaseModel):
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class RagflowCallResponse(BaseModel):
    payload: dict[str, Any]


class AgentRequest(BaseModel):
    """
    标题: POST /agent - 真 Agent 请求体
    """

    session_id: str | None = Field(default=None)
    message: str = Field(min_length=1)
    history_limit: int = Field(default=20, ge=1, le=200)
    debug: bool = Field(default=False)


class AgentResponse(BaseModel):
    session_id: str
    answer: str
    trace: Any | None = None

