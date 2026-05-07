"""
Multi-Agent API v2

Enhanced FastAPI application with Multi-Agent orchestration support.
Provides both v1 (backward compatible) and v2 (multi-agent) endpoints.
"""

import os
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from ..orchestration import (
    AgentRequest,
    AgentResponse,
    AgentSource,
    RouterAgent,
    initialize_registry,
)
from .enhanced_agent_runner import EnhancedTrueAgent


# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# API Keys (in production, load from environment or database)
API_KEYS = {
    "sk_internal_system": os.getenv("API_KEY_INTERNAL", "sk_internal_dev"),
    "sk_external_api": os.getenv("API_KEY_EXTERNAL", "sk_external_dev"),
    "sk_web_ui": os.getenv("API_KEY_WEB", "sk_web_dev"),
}

SOURCE_FROM_KEY = {
    "sk_internal_system": AgentSource.INTERNAL_SYSTEM,
    "sk_external_api": AgentSource.EXTERNAL_API,
    "sk_web_ui": AgentSource.WEB_UI,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize and cleanup application resources."""
    logger.info("Starting Multi-Agent API...")

    # Initialize agent registry
    await initialize_registry()
    logger.info("Agent registry initialized")

    # Initialize router
    app.state.router = RouterAgent()
    logger.info("Router agent initialized")

    # Initialize v1 agent for backward compatibility
    app.state.v1_agent = EnhancedTrueAgent()
    logger.info("V1 agent initialized")

    yield

    logger.info("Shutting down Multi-Agent API...")


# Create FastAPI app
app = FastAPI(
    title="Multi-Agent API",
    description="Multi-agent orchestration API for agents_memory",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# Request/Response Models
# ============================================================================

class HealthResponse(BaseModel):
    """Health check response."""
    status: str
    version: str
    agents_available: list[str]


class ChatRequestV1(BaseModel):
    """V1 chat request (backward compatible)."""
    session_id: str
    message: str
    dataset_ids: Optional[list[str]] = None
    history_limit: int = 20
    debug: bool = False


class ChatResponseV1(BaseModel):
    """V1 chat response."""
    response: str
    sources: list[dict] = []
    metadata: dict = {}


class AgentRequestV2(BaseModel):
    """V2 multi-agent request."""
    task_type: str = "rag"
    payload: dict
    callback_url: Optional[str] = None
    session_id: Optional[str] = None
    metadata: dict = {}


class AgentResponseV2(BaseModel):
    """V2 multi-agent response."""
    request_id: str
    status: str
    result: dict
    agent_type: str
    error: Optional[str] = None


# ============================================================================
# Middleware
# ============================================================================

async def verify_api_key(api_key: str) -> AgentSource:
    """
    Verify API key and return the associated source.

    Args:
        api_key: The API key from X-API-Key header

    Returns:
        The AgentSource associated with the key

    Raises:
        HTTPException: If key is invalid
    """
    # Check against known keys
    for key, source in SOURCE_FROM_KEY.items():
        if api_key == key:
            return source

    # Check against environment variable keys
    for source in AgentSource:
        env_key = f"API_KEY_{source.value.upper()}"
        if os.getenv(env_key) == api_key:
            return source

    raise HTTPException(
        status_code=403,
        detail="Invalid API key",
    )


# ============================================================================
# Endpoints
# ============================================================================

@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    from ..orchestration import AgentRegistry

    registry = await AgentRegistry.instance()
    agents = await registry.list_agents()

    return HealthResponse(
        status="healthy",
        version="2.0.0",
        agents_available=list(agents.keys()),
    )


@app.get("/")
async def root():
    """Root endpoint with API information."""
    return {
        "name": "Multi-Agent API",
        "version": "2.0.0",
        "docs": "/docs",
        "endpoints": {
            "v1": {
                "chat": "/v1/chat",
            },
            "v2": {
                "agent": "/v2/agent",
                "agents": "/v2/agents",
            },
        },
    }


# ============================================================================
# V1 Endpoints (Backward Compatible)
# ============================================================================

@app.post("/v1/chat", response_model=ChatResponseV1)
async def chat_v1(request: ChatRequestV1):
    """
    V1 Chat endpoint (backward compatible).

    Directly calls the existing LangChain agent without routing.
    """
    try:
        result = await app.state.v1_agent.chat(
            session_id=request.session_id,
            message=request.message,
            dataset_ids=request.dataset_ids or [],
            history_limit=request.history_limit,
            debug=request.debug,
        )

        return ChatResponseV1(
            response=result.get("response", ""),
            sources=result.get("sources", []),
            metadata=result.get("metadata", {}),
        )

    except Exception as e:
        logger.error(f"Error in /v1/chat: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat", response_model=ChatResponseV1)
async def chat_legacy(request: ChatRequestV1):
    """Legacy chat endpoint (same as v1)."""
    return await chat_v1(request)


# ============================================================================
# V2 Endpoints (Multi-Agent)
# ============================================================================

@app.post("/v2/agent", response_model=AgentResponseV2)
async def agent_v2(
    request: AgentRequestV2,
    x_api_key: str = Header(..., alias="X-API-Key"),
):
    """
    V2 Multi-Agent endpoint.

    This endpoint:
    1. Verifies the API key to identify the source
    2. Routes the request through the Router Agent
    3. Returns the formatted response

    The response will be formatted based on the source type.
    """
    try:
        # Verify API key and get source
        source = await verify_api_key(x_api_key)

        # Build AgentRequest
        agent_request = AgentRequest(
            source=source,
            task_type=request.task_type,
            payload=request.payload,
            callback_url=request.callback_url,
            session_id=request.session_id,
            metadata=request.metadata,
        )

        # Route through Router Agent
        response: AgentResponse = await app.state.router.process(agent_request)

        return AgentResponseV2(
            request_id=response.request_id,
            status=response.status.value,
            result=response.result,
            agent_type=response.agent_type,
            error=response.error,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in /v2/agent: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/agent", response_model=AgentResponseV2)
async def agent_v2_shortcut(
    request: AgentRequestV2,
    x_api_key: str = Header(..., alias="X-API-Key"),
):
    """Shortcut to v2 agent endpoint."""
    return await agent_v2(request, x_api_key)


@app.get("/v2/agents")
async def list_agents_v2(x_api_key: str = Header(..., alias="X-API-Key")):
    """
    List all available agents and their capabilities.

    Requires API key authentication.
    """
    try:
        # Verify API key
        await verify_api_key(x_api_key)

        from ..orchestration import AgentRegistry

        registry = await AgentRegistry.instance()
        agents = await registry.list_agents()

        return {
            "agents": agents,
            "count": len(agents),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in /v2/agents: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# WebSocket Support (Optional, for real-time updates)
# ============================================================================

from fastapi import WebSocket, WebSocketDisconnect


class ConnectionManager:
    """Manages WebSocket connections."""

    def __init__(self):
        self.active_connections: dict[str, WebSocket] = {}

    async def connect(self, session_id: str, websocket: WebSocket):
        """Connect a WebSocket for a session."""
        await websocket.accept()
        self.active_connections[session_id] = websocket
        logger.info(f"WebSocket connected for session: {session_id}")

    def disconnect(self, session_id: str):
        """Disconnect a WebSocket."""
        if session_id in self.active_connections:
            del self.active_connections[session_id]
            logger.info(f"WebSocket disconnected for session: {session_id}")

    async def send_message(self, session_id: str, message: dict):
        """Send a message to a session's WebSocket."""
        if session_id in self.active_connections:
            await self.active_connections[session_id].send_json(message)


manager = ConnectionManager()


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """
    WebSocket endpoint for real-time agent responses.

    Connect with: ws://host:port/ws/{session_id}
    """
    await manager.connect(session_id, websocket)

    try:
        while True:
            # Receive messages from client
            data = await websocket.receive_json()

            # Process through router
            agent_request = AgentRequest(
                source=AgentSource.WEB_UI,
                task_type=data.get("task_type", "rag"),
                payload=data.get("payload", {}),
                session_id=session_id,
            )

            response = await app.state.router.process(agent_request)

            # Send response back via WebSocket
            await websocket.send_json({
                "type": "agent_response",
                "data": {
                    "request_id": response.request_id,
                    "status": response.status.value,
                    "result": response.result,
                    "agent_type": response.agent_type,
                },
            })

    except WebSocketDisconnect:
        manager.disconnect(session_id)
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        manager.disconnect(session_id)


# ============================================================================
# Run with: uvicorn api_v2:app --host 0.0.0.0 --port 8008
# ============================================================================
