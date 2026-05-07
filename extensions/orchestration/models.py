"""
Multi-Agent Communication Models

Defines the standard request/response protocols for inter-agent communication.
Compatible with A2A (Agent-to-Agent) protocol concepts.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class AgentSource(str, Enum):
    """
    Enum representing the source of an agent request.

    Attributes:
        INTERNAL_SYSTEM: Request from internal systems
        EXTERNAL_API: Request from external API callers
        WEB_UI: Request from web user interface
        ANOTHER_AGENT: Request delegated from another agent
    """
    INTERNAL_SYSTEM = "internal_system"
    EXTERNAL_API = "external_api"
    WEB_UI = "web_ui"
    ANOTHER_AGENT = "another_agent"


class ResponseStatus(str, Enum):
    """
    Enum representing the status of an agent response.

    Attributes:
        SUCCESS: Request completed successfully
        PARTIAL: Request partially completed
        FAILED: Request failed
        DELEGATED: Request delegated to another agent
        PENDING: Request is being processed (async)
    """
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    DELEGATED = "delegated"
    PENDING = "pending"


class AgentRequest(BaseModel):
    """
    Standard request format for multi-agent communication.

    This model defines the contract for requests between agents and
    external callers. It includes source identification, routing info,
    and task payload.

    Attributes:
        request_id: Unique identifier for this request
        source: Where the request originated from
        callback_url: Optional URL to send the response
        task_type: Type of task to execute (e.g., 'rag', 'code', 'data')
        payload: Task-specific data
        session_id: Optional session identifier for context
        parent_request_id: For tracking delegated requests
        metadata: Additional metadata
        created_at: Request creation timestamp
    """
    request_id: str = Field(default_factory=lambda: str(uuid4()))
    source: AgentSource = Field(default=AgentSource.INTERNAL_SYSTEM)
    callback_url: Optional[str] = Field(default=None)
    task_type: str = Field(default="rag")
    payload: dict[str, Any] = Field(default_factory=dict)
    session_id: Optional[str] = Field(default=None)
    parent_request_id: Optional[str] = Field(default=None)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat(),
        }


class AgentResponse(BaseModel):
    """
    Standard response format for multi-agent communication.

    This model defines the contract for responses from agents.
    It includes status, results, and routing information.

    Attributes:
        request_id: The request this response is for
        status: Response status
        result: Response data
        agent_type: Type of agent that processed the request
        callback_url: URL for response callback
        error: Error message if status is FAILED
        metadata: Additional metadata
        created_at: Response creation timestamp
        completed_at: Request completion timestamp
    """
    request_id: str
    status: ResponseStatus = Field(default=ResponseStatus.SUCCESS)
    result: dict[str, Any] = Field(default_factory=dict)
    agent_type: str = Field(default="unknown")
    callback_url: Optional[str] = Field(default=None)
    error: Optional[str] = Field(default=None)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    completed_at: Optional[str] = Field(default=None)


class AgentCapability(BaseModel):
    """
    Describes an agent's capabilities for registration.

    Attributes:
        agent_type: Type identifier for the agent
        name: Human-readable name
        description: What this agent does
        task_types: List of task types this agent can handle
        max_concurrent: Maximum concurrent requests
        priority: Processing priority (higher = first)
    """
    agent_type: str
    name: str
    description: str
    task_types: list[str]
    max_concurrent: int = 10
    priority: int = 0


class AgentHeartbeat(BaseModel):
    """
    Heartbeat signal from an agent to indicate it's alive.

    Attributes:
        agent_type: Type of the agent
        agent_id: Unique identifier for the agent instance
        status: Current status (idle, busy, error)
        active_requests: Number of requests currently being processed
        timestamp: When this heartbeat was sent
    """
    agent_type: str
    agent_id: str
    status: str = "idle"  # idle, busy, error
    active_requests: int = 0
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
