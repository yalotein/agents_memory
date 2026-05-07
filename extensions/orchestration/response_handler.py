"""
Response Handler

Handles formatting and delivery of agent responses, including
callback execution and source-specific formatting.
"""

import logging
from typing import Optional

import httpx
from pydantic import HttpUrl

from .models import AgentResponse, AgentSource


logger = logging.getLogger(__name__)


class ResponseFormatter:
    """
    Formats agent responses based on the request source.

    Different sources may require different response formats:
    - Internal systems: Detailed structured data
    - External APIs: Standard JSON with data field
    - Web UI: User-friendly messages
    - Other agents: Full metadata for routing decisions
    """

    @staticmethod
    def format_internal(response: AgentResponse) -> dict:
        """
        Format response for internal systems.

        Includes all metadata and technical details.
        """
        return {
            "request_id": response.request_id,
            "status": response.status.value,
            "data": response.result,
            "agent": {
                "type": response.agent_type,
                "metadata": response.metadata,
            },
            "timing": {
                "created_at": response.created_at,
                "completed_at": response.completed_at,
            },
            "callback": response.callback_url,
        }

    @staticmethod
    def format_external(response: AgentResponse) -> dict:
        """
        Format response for external API callers.

        Follows standard API conventions with data field.
        """
        base = {
            "request_id": response.request_id,
            "status": response.status.value,
            "data": response.result,
        }

        if response.status.value == "failed" and response.error:
            base["error"] = response.error

        return base

    @staticmethod
    def format_web_ui(response: AgentResponse) -> dict:
        """
        Format response for web UI.

        User-friendly format with messages.
        """
        # Extract the main response message
        if isinstance(response.result, dict):
            message = response.result.get("response") or response.result.get("message") or response.result.get("answer", "")
        else:
            message = str(response.result)

        return {
            "request_id": response.request_id,
            "message": message,
            "status": "success" if response.status.value == "success" else "error",
        }

    @staticmethod
    def format_agent(response: AgentResponse) -> dict:
        """
        Format response for another agent.

        Includes full metadata for agent-to-agent communication.
        """
        return {
            "request_id": response.request_id,
            "status": response.status.value,
            "result": response.result,
            "agent_type": response.agent_type,
            "metadata": response.metadata,
            "delegatable": response.status.value in ["success", "partial"],
        }

    @classmethod
    def format(cls, response: AgentResponse, source: AgentSource) -> dict:
        """
        Format response based on source.

        Args:
            response: The AgentResponse to format
            source: The destination source

        Returns:
            Formatted response dictionary
        """
        formatters = {
            AgentSource.INTERNAL_SYSTEM: cls.format_internal,
            AgentSource.EXTERNAL_API: cls.format_external,
            AgentSource.WEB_UI: cls.format_web_ui,
            AgentSource.ANOTHER_AGENT: cls.format_agent,
        }

        formatter = formatters.get(source, cls.format_external)
        return formatter(response)


class ResponseHandler:
    """
    Handles delivery of agent responses.

    Features:
    - Source-specific formatting
    - HTTP callback delivery
    - Retry logic for failed callbacks
    - Timeout handling
    """

    def __init__(
        self,
        timeout: float = 30.0,
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ):
        """
        Initialize the response handler.

        Args:
            timeout: HTTP request timeout in seconds
            max_retries: Maximum number of retry attempts
            retry_delay: Delay between retries in seconds
        """
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.formatter = ResponseFormatter()

    async def send_response(
        self,
        response: AgentResponse,
        callback_url: Optional[str] = None,
        source: AgentSource = AgentSource.INTERNAL_SYSTEM,
    ) -> bool:
        """
        Send response to callback URL.

        Args:
            response: The AgentResponse to send
            callback_url: URL to send the response to
            source: The source for formatting

        Returns:
            True if successful, False otherwise
        """
        if not callback_url:
            logger.info(f"No callback URL provided for request {response.request_id}")
            return False

        # Format response for the source
        formatted = self.formatter.format(response, source)

        # Send with retry logic
        for attempt in range(self.max_retries):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        callback_url,
                        json=formatted,
                        headers={
                            "Content-Type": "application/json",
                            "X-Request-ID": response.request_id,
                        },
                    )

                    if resp.status_code == 200:
                        logger.info(
                            f"Successfully delivered response for {response.request_id} "
                            f"to {callback_url}"
                        )
                        return True
                    else:
                        logger.warning(
                            f"Callback returned {resp.status_code} for {response.request_id} "
                            f"(attempt {attempt + 1}/{self.max_retries})"
                        )

            except httpx.TimeoutException:
                logger.warning(
                    f"Callback timeout for {response.request_id} "
                    f"(attempt {attempt + 1}/{self.max_retries})"
                )
            except Exception as e:
                logger.error(
                    f"Callback error for {response.request_id}: {e} "
                    f"(attempt {attempt + 1}/{self.max_retries})"
                )

            # Wait before retry
            if attempt < self.max_retries - 1:
                import asyncio
                await asyncio.sleep(self.retry_delay * (2 ** attempt))  # Exponential backoff

        logger.error(f"Failed to deliver response for {response.request_id} after {self.max_retries} attempts")
        return False

    async def format_and_send(
        self,
        response: AgentResponse,
        source: AgentSource,
        callback_url: Optional[str] = None,
    ) -> dict:
        """
        Format response and optionally send to callback.

        Args:
            response: The AgentResponse to handle
            source: The destination source
            callback_url: Optional callback URL

        Returns:
            The formatted response
        """
        formatted = self.formatter.format(response, source)

        if callback_url:
            # Send asynchronously without waiting
            import asyncio
            asyncio.create_task(self.send_response(response, callback_url, source))

        return formatted

    def format_for_websocket(self, response: AgentResponse, source: AgentSource) -> dict:
        """
        Format response for WebSocket delivery.

        Similar to HTTP formatting but optimized for real-time.
        """
        formatted = self.formatter.format(response, source)

        return {
            "type": "agent_response",
            "data": formatted,
        }
