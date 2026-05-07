"""
Multi-Agent Integration Tests

Tests the complete Multi-Agent orchestration flow including:
- Request routing
- Agent registry
- Response handling
- Request tracking
"""

import asyncio
import os
import pytest
from uuid import uuid4

# Add parent directory to path
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from extensions.orchestration import (
    AgentRequest,
    AgentResponse,
    AgentSource,
    ResponseStatus,
    RouterAgent,
    initialize_registry,
)
from extensions.orchestration.models import AgentCapability
from extensions.orchestration.registry import AgentRegistry, AgentType
from extensions.orchestration.response_handler import ResponseHandler
from extensions.orchestration.tracker import InMemoryTracker


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
async def registry():
    """Initialize and return the agent registry."""
    registry = await initialize_registry()
    yield registry
    # Cleanup if needed


@pytest.fixture
def router():
    """Return a RouterAgent instance."""
    return RouterAgent()


@pytest.fixture
def tracker():
    """Return an in-memory request tracker."""
    return InMemoryTracker()


@pytest.fixture
def response_handler():
    """Return a ResponseHandler instance."""
    return ResponseHandler()


# ============================================================================
# Test Agent Registry
# ============================================================================

@pytest.mark.asyncio
async def test_registry_initialization(registry):
    """Test that the registry initializes correctly."""
    agents = await registry.list_agents()

    assert "rag_agent" in agents
    assert "code_agent" in agents
    assert "data_agent" in agents

    # Check agent info
    rag_info = agents["rag_agent"]
    assert rag_info["class"] == "MultiAgentRAGWrapper"
    assert rag_info["capability"] is not None


@pytest.mark.asyncio
async def test_registry_get_agent(registry):
    """Test retrieving an agent from the registry."""
    agent = await registry.get(AgentType.RAG)

    assert agent is not None
    assert hasattr(agent, "process")
    assert agent.agent_type == "rag_agent"


@pytest.mark.asyncio
async def test_registry_invalid_agent(registry):
    """Test that requesting an invalid agent raises an error."""
    with pytest.raises(ValueError, match="not registered"):
        await registry.get(AgentType.CUSTOM)  # Not registered


# ============================================================================
# Test Request Models
# ============================================================================

def test_agent_request_creation():
    """Test creating an AgentRequest."""
    request = AgentRequest(
        source=AgentSource.INTERNAL_SYSTEM,
        task_type="rag",
        payload={"message": "Hello, world!"},
        session_id="test-session",
    )

    assert request.request_id is not None
    assert request.source == AgentSource.INTERNAL_SYSTEM
    assert request.task_type == "rag"
    assert request.payload["message"] == "Hello, world!"


def test_agent_response_creation():
    """Test creating an AgentResponse."""
    response = AgentResponse(
        request_id="test-request-id",
        status=ResponseStatus.SUCCESS,
        result={"response": "Test response"},
        agent_type="rag_agent",
    )

    assert response.request_id == "test-request-id"
    assert response.status == ResponseStatus.SUCCESS
    assert response.result["response"] == "Test response"


# ============================================================================
# Test Router Agent
# ============================================================================

@pytest.mark.asyncio
async def test_router_simple_request(router):
    """Test router handling a simple greeting request."""
    request = AgentRequest(
        source=AgentSource.WEB_UI,
        task_type="rag",
        payload={"message": "hello"},
        session_id="test-session",
    )

    response = await router.process(request)

    assert response.request_id == request.request_id
    assert response.status == ResponseStatus.SUCCESS
    # Simple greetings should be handled directly by router
    assert response.agent_type in ["router", "rag_agent"]


@pytest.mark.asyncio
async def test_router_complex_request(router):
    """Test router handling a complex RAG request."""
    request = AgentRequest(
        source=AgentSource.INTERNAL_SYSTEM,
        task_type="rag",
        payload={
            "message": "What is the capital of France?",
            "dataset_ids": ["dataset1"],
        },
        session_id="test-session",
    )

    response = await router.process(request)

    assert response.request_id == request.request_id
    # Complex requests are delegated
    assert response.agent_type in ["rag_agent", "router"]


@pytest.mark.asyncio
async def test_router_source_routing(router):
    """Test that router routes based on source."""
    sources = [
        AgentSource.INTERNAL_SYSTEM,
        AgentSource.EXTERNAL_API,
        AgentSource.WEB_UI,
    ]

    for source in sources:
        request = AgentRequest(
            source=source,
            task_type="rag",
            payload={"message": "Tell me something long and complex that requires delegation"},
            session_id=f"test-{source.value}",
        )

        response = await router.process(request)

        assert response.request_id == request.request_id
        # Response should have routing metadata
        if "routing" in response.metadata:
            assert response.metadata["routing"]["source"] == source.value


# ============================================================================
# Test Response Handler
# ============================================================================

def test_response_formatter_internal():
    """Test formatting responses for internal systems."""
    from extensions.orchestration.response_handler import ResponseFormatter

    response = AgentResponse(
        request_id="test-id",
        status=ResponseStatus.SUCCESS,
        result={"response": "Test result"},
        agent_type="rag_agent",
    )

    formatted = ResponseFormatter.format(response, AgentSource.INTERNAL_SYSTEM)

    assert formatted["request_id"] == "test-id"
    assert formatted["status"] == "success"
    assert formatted["data"]["response"] == "Test result"
    assert "agent" in formatted
    assert formatted["agent"]["type"] == "rag_agent"


def test_response_formatter_web_ui():
    """Test formatting responses for web UI."""
    from extensions.orchestration.response_handler import ResponseFormatter

    response = AgentResponse(
        request_id="test-id",
        status=ResponseStatus.SUCCESS,
        result={"response": "Hello! How can I help?"},
        agent_type="rag_agent",
    )

    formatted = ResponseFormatter.format(response, AgentSource.WEB_UI)

    assert formatted["message"] == "Hello! How can I help?"
    assert formatted["status"] == "success"


def test_response_formatter_external_api():
    """Test formatting responses for external API."""
    from extensions.orchestration.response_handler import ResponseFormatter

    response = AgentResponse(
        request_id="test-id",
        status=ResponseStatus.SUCCESS,
        result={"response": "API result"},
        agent_type="rag_agent",
    )

    formatted = ResponseFormatter.format(response, AgentSource.EXTERNAL_API)

    assert formatted["data"]["response"] == "API result"
    assert formatted["status"] == "success"


# ============================================================================
# Test Request Tracker
# ============================================================================

@pytest.mark.asyncio
async def test_tracker_request_lifecycle(tracker):
    """Test tracking a request through its lifecycle."""
    request = AgentRequest(
        source=AgentSource.INTERNAL_SYSTEM,
        task_type="rag",
        payload={"message": "Test"},
    )

    # Track request start
    tracked = await tracker.track_request(request)
    assert tracked is True

    # Retrieve tracked request
    retrieved = await tracker.get_request(request.request_id)
    assert retrieved is not None
    assert retrieved["status"] == "processing"

    # Update status
    response = AgentResponse(
        request_id=request.request_id,
        status=ResponseStatus.SUCCESS,
        result={"response": "Test response"},
        agent_type="rag_agent",
    )

    updated = await tracker.update_status(
        request.request_id,
        "success",
        response=response,
    )
    assert updated is True

    # Verify update
    retrieved = await tracker.get_request(request.request_id)
    assert retrieved["status"] == "success"
    assert retrieved["result"]["response"] == "Test response"


@pytest.mark.asyncio
async def test_tracker_session_history(tracker):
    """Test tracking session history."""
    session_id = "test-session"

    # Create multiple requests in the same session
    for i in range(3):
        request = AgentRequest(
            source=AgentSource.WEB_UI,
            task_type="rag",
            payload={"message": f"Message {i}"},
            session_id=session_id,
        )
        await tracker.track_request(request)

    # Get session history
    history = await tracker.get_session_history(session_id)

    assert len(history) == 3
    assert all(h["session_id"] == session_id for h in history)


@pytest.mark.asyncio
async def test_tracker_metrics(tracker):
    """Test getting metrics from tracker."""
    # Create some test requests
    for i in range(5):
        request = AgentRequest(
            source=AgentSource.INTERNAL_SYSTEM,
            task_type="rag",
            payload={"message": f"Test {i}"},
        )
        await tracker.track_request(request)

        # Complete most of them
        if i < 4:
            await tracker.update_status(request.request_id, "success")

    # Get metrics
    metrics = await tracker.get_metrics()

    assert metrics["total_requests"] >= 5
    assert metrics["successful"] >= 4


# ============================================================================
# Test End-to-End Flow
# ============================================================================

@pytest.mark.asyncio
async def test_e2e_flow(router, tracker):
    """Test complete end-to-end request flow."""
    # Create request
    request = AgentRequest(
        source=AgentSource.INTERNAL_SYSTEM,
        task_type="rag",
        payload={"message": "Test message"},
        session_id="e2e-session",
    )

    # Track request
    await tracker.track_request(request)

    # Process through router
    response = await router.process(request)

    # Update tracker
    await tracker.update_status(
        request.request_id,
        response.status.value,
        response=response,
    )

    # Verify
    assert response.request_id == request.request_id

    tracked = await tracker.get_request(request.request_id)
    assert tracked["status"] == response.status.value


# ============================================================================
# Test API Key Verification
# ============================================================================

def test_api_key_verification():
    """Test API key to source mapping."""
    from extensions.custom_services.langchain_agent.api_v2 import SOURCE_FROM_KEY

    # Test each key maps to correct source
    assert SOURCE_FROM_KEY["sk_internal_system"] == AgentSource.INTERNAL_SYSTEM
    assert SOURCE_FROM_KEY["sk_external_api"] == AgentSource.EXTERNAL_API
    assert SOURCE_FROM_KEY["sk_web_ui"] == AgentSource.WEB_UI


# ============================================================================
# Run tests
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
