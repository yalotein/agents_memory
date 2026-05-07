"""
Multi-Agent Wrapper for LangChain Agent

Wraps the existing EnhancedTrueAgent to be compatible with the
Multi-Agent orchestration layer.
"""

import logging
from typing import Optional

from ..orchestration import AgentRequest, AgentResponse, AgentType, register_agent
from ..orchestration.models import AgentCapability
from .enhanced_agent_runner import EnhancedTrueAgent


logger = logging.getLogger(__name__)


@register_agent(
    AgentType.RAG,
    capability=AgentCapability(
        agent_type="rag_agent",
        name="RAG Knowledge Agent",
        description="Retrieval-Augmented Generation agent for knowledge base queries",
        task_types=["rag", "knowledge", "search", "qa"],
        max_concurrent=10,
        priority=10,
    )
)
class MultiAgentRAGWrapper:
    """
    Wrapper that makes the existing RAG Agent compatible with Multi-Agent orchestration.

    This wrapper:
    1. Implements the process() method expected by the orchestration layer
    2. Translates AgentRequest to the existing agent's input format
    3. Translates agent responses back to AgentResponse format
    4. Preserves all existing functionality (Supabase memory, RAGFlow tools, etc.)
    """

    def __init__(self):
        """Initialize the wrapper with the existing agent."""
        self.inner_agent = EnhancedTrueAgent()
        self.agent_type = "rag_agent"

    async def process(self, request: AgentRequest) -> AgentResponse:
        """
        Process an AgentRequest using the inner RAG agent.

        Args:
            request: The multi-agent formatted request

        Returns:
            AgentResponse with the result
        """
        try:
            # Extract message from payload
            payload = request.payload
            message = payload.get("message") or payload.get("text") or ""

            # Get parameters with defaults
            dataset_ids = payload.get("dataset_ids", [])
            history_limit = payload.get("history_limit", 20)
            debug = payload.get("debug", False)

            # Call the existing agent's chat method
            result = await self.inner_agent.chat(
                session_id=request.session_id or "default",
                message=message,
                dataset_ids=dataset_ids,
                history_limit=history_limit,
                debug=debug,
            )

            # Extract response content
            response_text = result.get("response", "")

            return AgentResponse(
                request_id=request.request_id,
                status="success",
                result={
                    "response": response_text,
                    "sources": result.get("sources", []),
                    "metadata": result.get("metadata", {}),
                },
                agent_type=self.agent_type,
                callback_url=request.callback_url,
                metadata={
                    "dataset_ids": dataset_ids,
                    "model": result.get("model", "unknown"),
                },
            )

        except Exception as e:
            logger.error(f"Error in MultiAgentRAGWrapper.process: {e}")
            return AgentResponse(
                request_id=request.request_id,
                status="failed",
                result={},
                agent_type=self.agent_type,
                error=str(e),
            )

    async def chat(
        self,
        session_id: str,
        message: str,
        dataset_ids: Optional[list] = None,
        history_limit: int = 20,
        debug: bool = False,
    ) -> dict:
        """
        Direct chat method for backward compatibility.

        This allows the wrapper to be used like the original agent.
        """
        request = AgentRequest(
            source="internal",
            task_type="rag",
            payload={
                "message": message,
                "dataset_ids": dataset_ids or [],
                "history_limit": history_limit,
                "debug": debug,
            },
            session_id=session_id,
        )

        response = await self.process(request)

        return {
            "response": response.result.get("response", ""),
            "sources": response.result.get("sources", []),
            "metadata": response.result.get("metadata", {}),
        }


@register_agent(
    AgentType.CODE,
    capability=AgentCapability(
        agent_type="code_agent",
        name="Code Analysis Agent",
        description="Agent for code analysis, generation, and debugging",
        task_types=["code", "programming", "debug", "generate"],
        max_concurrent=5,
        priority=5,
    )
)
class MultiAgentCodeWrapper:
    """
    Code-focused agent wrapper.

    Uses the same underlying agent but with code-focused prompts
    and tool configurations.
    """

    def __init__(self):
        """Initialize with the base agent."""
        self.inner_agent = EnhancedTrueAgent()
        self.agent_type = "code_agent"

    async def process(self, request: AgentRequest) -> AgentResponse:
        """Process code-related requests."""
        try:
            payload = request.payload
            message = self._prepare_code_prompt(
                payload.get("message", ""),
                payload.get("language"),
                payload.get("context"),
            )

            result = await self.inner_agent.chat(
                session_id=request.session_id or "default",
                message=message,
                dataset_ids=payload.get("dataset_ids", []),
                history_limit=payload.get("history_limit", 10),
                debug=payload.get("debug", False),
            )

            return AgentResponse(
                request_id=request.request_id,
                status="success",
                result={
                    "response": result.get("response", ""),
                    "code_blocks": self._extract_code_blocks(result.get("response", "")),
                    "metadata": result.get("metadata", {}),
                },
                agent_type=self.agent_type,
                callback_url=request.callback_url,
            )

        except Exception as e:
            logger.error(f"Error in MultiAgentCodeWrapper.process: {e}")
            return AgentResponse(
                request_id=request.request_id,
                status="failed",
                result={},
                agent_type=self.agent_type,
                error=str(e),
            )

    def _prepare_code_prompt(self, message: str, language: Optional[str] = None, context: Optional[str] = None) -> str:
        """Prepare a code-focused prompt."""
        parts = ["Please help with this code-related request:"]
        if language:
            parts.append(f"Language: {language}")
        if context:
            parts.append(f"Context:\n```\n{context}\n```")
        parts.append(f"Request: {message}")
        parts.append("Please provide clear, well-commented code in your response.")
        return "\n\n".join(parts)

    def _extract_code_blocks(self, text: str) -> list[dict]:
        """Extract code blocks from markdown response."""
        import re

        pattern = r"```(\w*)\n(.*?)```"
        blocks = []
        for match in re.finditer(pattern, text, re.DOTALL):
            language = match.group(1) or "text"
            code = match.group(2).strip()
            blocks.append({"language": language, "code": code})
        return blocks


@register_agent(
    AgentType.DATA,
    capability=AgentCapability(
        agent_type="data_agent",
        name="Data Processing Agent",
        description="Agent for data analysis, processing, and visualization",
        task_types=["data", "analysis", "visualization", "statistics"],
        max_concurrent=5,
        priority=5,
    )
)
class MultiAgentDataWrapper:
    """
    Data-focused agent wrapper.

    Specialized for data analysis and processing tasks.
    """

    def __init__(self):
        """Initialize with the base agent."""
        self.inner_agent = EnhancedTrueAgent()
        self.agent_type = "data_agent"

    async def process(self, request: AgentRequest) -> AgentResponse:
        """Process data-related requests."""
        try:
            payload = request.payload
            message = payload.get("message", "")

            # Add data analysis context to the prompt
            enhanced_message = f"""You are a data analysis assistant. The user is asking:

{message}

Please provide:
1. Clear analysis of the data
2. Actionable insights
3. Recommendations where appropriate

If code is needed, provide it in well-commented Python."""

            result = await self.inner_agent.chat(
                session_id=request.session_id or "default",
                message=enhanced_message,
                dataset_ids=payload.get("dataset_ids", []),
                history_limit=payload.get("history_limit", 10),
                debug=payload.get("debug", False),
            )

            return AgentResponse(
                request_id=request.request_id,
                status="success",
                result={
                    "response": result.get("response", ""),
                    "insights": self._extract_insights(result.get("response", "")),
                    "metadata": result.get("metadata", {}),
                },
                agent_type=self.agent_type,
                callback_url=request.callback_url,
            )

        except Exception as e:
            logger.error(f"Error in MultiAgentDataWrapper.process: {e}")
            return AgentResponse(
                request_id=request.request_id,
                status="failed",
                result={},
                agent_type=self.agent_type,
                error=str(e),
            )

    def _extract_insights(self, text: str) -> list[str]:
        """Extract key insights from the response."""
        # Simple extraction - look for bullet points or numbered lists
        import re

        patterns = [
            r"[-*]\s+(.+)",  # Bullet points
            r"\d+\.\s+(.+)",  # Numbered lists
        ]

        insights = []
        for pattern in patterns:
            for match in re.finditer(pattern, text):
                insight = match.group(1).strip()
                if len(insight) > 10 and len(insight) < 200:
                    insights.append(insight)

        return insights[:5]  # Max 5 insights
