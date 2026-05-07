"""
A2A (Agent-to-Agent) 通信协议模型

定义 Agent 之间直接通信的请求和响应格式
"""
from pydantic import BaseModel, Field
from typing import Optional, Any, Dict
from datetime import datetime, timezone
from uuid import uuid4


class A2ARequest(BaseModel):
    """A2A 请求模型

    当 Agent A 需要调用 Agent B 时使用此格式
    """
    request_id: str = Field(
        default_factory=lambda: str(uuid4()),
        description="请求唯一标识符"
    )
    agent_type: str = Field(
        ...,
        description="目标 Agent 类型 (如 'ragflow_agent', 'agent_b')"
    )
    action: str = Field(
        ...,
        description="要执行的动作 (如 'query_knowledge', 'data_analysis')"
    )
    params: Dict[str, Any] = Field(
        default_factory=dict,
        description="动作参数"
    )
    context: Dict[str, Any] = Field(
        default_factory=dict,
        description="上下文信息 (user_id, session_id, source_request_id 等)"
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "agent_type": "ragflow_agent",
                    "action": "query_knowledge",
                    "params": {"query": "查询内容", "limit": 10},
                    "context": {
                        "user_id": "user-123",
                        "session_id": "session-456",
                        "source_request_id": "original-uuid"
                    }
                }
            ]
        }
    }


class A2AResponse(BaseModel):
    """A2A 响应模型

    Agent B 处理完请求后返回给 Agent A 的响应格式
    """
    request_id: str = Field(
        ...,
        description="对应的请求 ID"
    )
    status: str = Field(
        ...,
        description="处理状态: 'success' 或 'failed'"
    )
    data: Optional[Dict[str, Any]] = Field(
        None,
        description="成功时的返回数据"
    )
    error: Optional[str] = Field(
        None,
        description="失败时的错误信息"
    )
    trace_id: Optional[str] = Field(
        None,
        description="分布式追踪 ID"
    )
    completed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="完成时间 (UTC)"
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "request_id": "uuid-xxx",
                    "status": "success",
                    "data": {
                        "results": [...],
                        "agent_metadata": {...}
                    },
                    "error": None,
                    "trace_id": "trace-xxx"
                },
                {
                    "request_id": "uuid-xxx",
                    "status": "failed",
                    "data": None,
                    "error": "Agent not found",
                    "trace_id": "trace-xxx"
                }
            ]
        }
    }


class A2AErrorCode:
    """A2A 错误码定义"""
    TIMEOUT = 408
    AGENT_NOT_FOUND = 404
    INVALID_REQUEST = 400
    RATE_LIMITED = 429
    INTERNAL_ERROR = 500
    UNAUTHORIZED = 401
    FORBIDDEN = 403


class AgentInfo(BaseModel):
    """Agent 信息模型

    存储在配置文件中的 Agent 信息
    """
    name: str = Field(..., description="Agent 显示名称")
    host: str = Field(..., description="Agent 主机地址")
    port: int = Field(..., description="Agent 端口", ge=1, le=65535)
    protocol: str = Field(default="http", description="协议 (http/https)")
    capabilities: list[str] = Field(
        default_factory=list,
        description="Agent 能力列表"
    )
    api_key: str = Field(..., description="Agent 的 A2A API Key")
    health_check: str = Field(default="/health", description="健康检查路径")

    @property
    def base_url(self) -> str:
        """获取 Agent 基础 URL"""
        return f"{self.protocol}://{self.host}:{self.port}"

    @property
    def a2a_url(self) -> str:
        """获取 A2A 调用 URL"""
        return f"{self.base_url}/a2a/call"

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "name": "RAGFlow Agent",
                    "host": "ragflow-agent",
                    "port": 8008,
                    "protocol": "http",
                    "capabilities": ["knowledge_retrieval", "rag_chat"],
                    "api_key": "sk_a2a_ragflow_xxx",
                    "health_check": "/health"
                }
            ]
        }
    }
