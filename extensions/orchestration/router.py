"""
Router Agent

Routes incoming requests to the appropriate agent based on
source identification and task type analysis.
"""

import logging
from typing import Literal, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver

from .models import AgentRequest, AgentResponse, AgentSource, ResponseStatus
from .registry import AgentRegistry, AgentType

logger = logging.getLogger(__name__)


class RouterState(dict):
    """
    State for the Router Agent graph.

    Attributes:
        messages: Conversation messages
        request_source: Source of the request
        task_type: Detected task type
        callback_url: Optional callback URL
        session_id: Session identifier
        next_agent: Next agent to route to
        should_delegate: Whether to delegate or handle directly
        response: Final response to return
    """

    def __init__(
        self,
        messages: Optional[list] = None,
        request_source: AgentSource = AgentSource.INTERNAL_SYSTEM,
        task_type: str = "rag",
        callback_url: Optional[str] = None,
        session_id: Optional[str] = None,
        next_agent: Optional[str] = None,
        should_delegate: bool = True,
        response: Optional[dict] = None,
        **kwargs
    ):
        super().__init__(
            messages=messages or [],
            request_source=request_source,
            task_type=task_type,
            callback_url=callback_url,
            session_id=session_id,
            next_agent=next_agent,
            should_delegate=should_delegate,
            response=response or {},
            **kwargs
        )


class RouterAgent:
    """
    Multi-Agent Router that identifies request sources and routes to appropriate agents.

    The router analyzes each incoming request to:
    1. Identify the source (internal system, external API, web UI, or another agent)
    2. Determine the task type (RAG, code, data, etc.)
    3. Decide whether to handle directly or delegate to a specialist agent
    4. Route the request and return the response
    """

    # Routing rules based on source and task type
    ROUTING_TABLE = {
        AgentSource.INTERNAL_SYSTEM: {
            "default": AgentType.RAG,
            "code": AgentType.CODE,
            "data": AgentType.DATA,
        },
        AgentSource.EXTERNAL_API: {
            "default": AgentType.CODE,
            "rag": AgentType.RAG,
            "data": AgentType.DATA,
        },
        AgentSource.WEB_UI: {
            "default": AgentType.RAG,
            "chat": AgentType.RAG,
            "analysis": AgentType.DATA,
        },
        AgentSource.ANOTHER_AGENT: {
            "default": AgentType.ORCHESTRATOR,
        },
    }

    def __init__(self):
        """Initialize the Router Agent with its state graph."""
        self.registry = None  # Will be set on first use
        self.graph = self._build_graph()
        self.checkpointer = MemorySaver()

    def _build_graph(self) -> StateGraph:
        """
        Build the Router Agent's state graph.

        The graph flow:
        START -> identify_source -> route_decision
        route_decision -> [handle_directly | delegate_to_agent]
        handle_directly -> END
        delegate_to_agent -> aggregate_response -> END
        """
        builder = StateGraph(RouterState)

        # Add nodes
        builder.add_node("identify_source", self._identify_source)
        builder.add_node("route_decision", self._route_decision)
        builder.add_node("handle_directly", self._handle_directly)
        builder.add_node("delegate_to_agent", self._delegate_to_agent)
        builder.add_node("aggregate_response", self._aggregate_response)

        # Add edges
        builder.add_edge(START, "identify_source")
        builder.add_edge("identify_source", "route_decision")

        # Conditional routing
        builder.add_conditional_edges(
            "route_decision",
            lambda state: "delegate" if state.get("should_delegate", True) else "handle",
            {
                "delegate": "delegate_to_agent",
                "handle": "handle_directly",
            }
        )

        builder.add_edge("delegate_to_agent", "aggregate_response")
        builder.add_edge("handle_directly", END)
        builder.add_edge("aggregate_response", END)

        return builder.compile(checkpointer=self.checkpointer)

    async def _identify_source(self, state: RouterState) -> RouterState:
        """
        Identify the request source and determine appropriate handling.

        This node analyzes the request metadata to identify where it came from
        and updates the routing decision accordingly.
        """
        source = state.get("request_source", AgentSource.INTERNAL_SYSTEM)
        task_type = state.get("task_type", "rag")

        # Update routing based on source
        routing = self.ROUTING_TABLE.get(source, {})
        next_agent = routing.get(task_type, routing.get("default", AgentType.RAG))

        state["next_agent"] = next_agent

        logger.info(
            f"Router: Identified source={source.value}, task={task_type}, "
            f"routing to {next_agent.value if isinstance(next_agent, AgentType) else next_agent}"
        )

        return state

    async def _route_decision(self, state: RouterState) -> RouterState:
        """
        Decide whether to handle directly or delegate to another agent.

        Simple requests (greetings, basic questions) can be handled directly.
        Complex tasks are delegated to specialist agents.
        """
        messages = state.get("messages", [])

        # Simple heuristic: single short message might be handled directly
        if len(messages) == 1:
            msg = messages[0]
            if isinstance(msg, HumanMessage):
                content = msg.content if isinstance(msg.content, str) else str(msg.content)

                # Check for simple greetings
                greetings = ["你好", "hello", "hi", "嗨", "您好"]
                if content.lower().strip() in greetings:
                    state["should_delegate"] = False
                    return state

                # Check for very short queries that don't need RAG
                if len(content) < 30:
                    state["should_delegate"] = False
                    return state

        # Default: delegate to specialist
        state["should_delegate"] = True
        return state

    async def _handle_directly(self, state: RouterState) -> RouterState:
        """
        Handle the request directly without delegation.

        Used for simple queries that don't require agent capabilities.
        """
        messages = state.get("messages", [])
        if messages:
            last_msg = messages[-1]
            if isinstance(last_msg, HumanMessage):
                content = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content)

                # Simple response
                responses = {
                    "你好": "你好！有什么我可以帮助你的吗？",
                    "hello": "Hello! How can I help you today?",
                    "hi": "Hi! What can I do for you?",
                    "嗨": "嗨！有什么需要帮助的吗？",
                    "您好": "您好！请问有什么可以帮到您？",
                }

                response_text = responses.get(content.lower().strip())
                if not response_text:
                    response_text = "收到您的消息，请稍等片刻，我来帮您处理。"

                state["response"] = {
                    "status": "success",
                    "message": response_text,
                    "agent": "router",
                }

        return state

    async def _delegate_to_agent(self, state: RouterState) -> RouterState:
        """
        Delegate the request to the appropriate specialist agent.

        This node retrieves the target agent from the registry and
        invokes it with the request payload.
        """
        if self.registry is None:
            self.registry = await AgentRegistry.instance()

        next_agent = state.get("next_agent")
        if isinstance(next_agent, str):
            try:
                next_agent = AgentType(next_agent)
            except ValueError:
                next_agent = AgentType.RAG

        try:
            agent = await self.registry.get(next_agent)

            # Call the agent's process method if it exists
            if hasattr(agent, "process"):
                # Build AgentRequest from state
                request = AgentRequest(
                    source=state.get("request_source"),
                    task_type=state.get("task_type", "rag"),
                    payload={"message": state.get("messages", [{}])[-1]},
                    session_id=state.get("session_id"),
                    callback_url=state.get("callback_url"),
                )

                response = await agent.process(request)
                state["response"] = {
                    "status": response.status.value,
                    "result": response.result,
                    "agent": response.agent_type,
                }
            else:
                # Fallback: use agent's chat method
                messages = state.get("messages", [])
                if messages:
                    last_msg = messages[-1]
                    content = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content)

                    if hasattr(agent, "chat"):
                        result = await agent.chat(
                            session_id=state.get("session_id", "default"),
                            message=content,
                        )
                        state["response"] = {
                            "status": "success",
                            "result": result,
                            "agent": next_agent.value,
                        }

        except Exception as e:
            logger.error(f"Error delegating to agent {next_agent}: {e}")
            state["response"] = {
                "status": "error",
                "error": str(e),
                "agent": "router",
            }

        return state

    async def _aggregate_response(self, state: RouterState) -> RouterState:
        """
        Aggregate the delegated agent's response for final return.

        This node can add metadata, formatting, or additional processing
        to the response before returning it.
        """
        response = state.get("response", {})

        # Add metadata about routing
        response["routing"] = {
            "source": state.get("request_source", "unknown").value,
            "task_type": state.get("task_type", "unknown"),
            "agent": state.get("next_agent", "unknown"),
        }

        state["response"] = response
        return state

    async def process(self, request: AgentRequest) -> AgentResponse:
        """
        Process an incoming request through the routing graph.

        Args:
            request: The AgentRequest to process

        Returns:
            AgentResponse with the result
        """
        if self.registry is None:
            self.registry = await AgentRegistry.instance()

        # Extract message from payload
        message_content = request.payload.get("message", "")
        if not message_content and "text" in request.payload:
            message_content = request.payload["text"]

        # Build initial state
        initial_state = RouterState(
            messages=[HumanMessage(content=message_content)],
            request_source=request.source,
            task_type=request.task_type,
            callback_url=request.callback_url,
            session_id=request.session_id,
        )

        # Run the graph
        thread_id = request.session_id or request.request_id
        config = {"configurable": {"thread_id": thread_id}}

        try:
            final_state = await self.graph.ainvoke(initial_state, config)

            response_data = final_state.get("response", {})

            return AgentResponse(
                request_id=request.request_id,
                status=ResponseStatus.SUCCESS if response_data.get("status") == "success" else ResponseStatus.FAILED,
                result=response_data.get("result", response_data),
                agent_type=response_data.get("agent", "router"),
                callback_url=request.callback_url,
                error=response_data.get("error"),
                metadata=response_data.get("routing", {}),
            )

        except Exception as e:
            logger.error(f"Error in RouterAgent.process: {e}")
            return AgentResponse(
                request_id=request.request_id,
                status=ResponseStatus.FAILED,
                result={},
                agent_type="router",
                error=str(e),
            )
