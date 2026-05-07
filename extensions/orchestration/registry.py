"""
Agent Registry

Central registry for managing available agents in the multi-agent system.
Provides agent discovery, capability registration, and instance management.
"""

import asyncio
from typing import Callable, Dict, Optional

from .models import AgentCapability, AgentHeartbeat, AgentType


class AgentRegistry:
    """
    Singleton registry for managing agent types and their capabilities.

    Agents register themselves using the @register decorator, and can
    be retrieved by their AgentType enum.

    Example:
        ```python
        @AgentRegistry.register(AgentType.RAG)
        class RAGAgent:
            pass

        # Later...
        agent = AgentRegistry.get(AgentType.RAG)
        ```
    """

    _instance: Optional["AgentRegistry"] = None
    _lock = asyncio.Lock()

    def __init__(self):
        # Prevent direct instantiation
        raise RuntimeError("Use AgentRegistry.instance()")

    @classmethod
    async def instance(cls) -> "AgentRegistry":
        """Get the singleton instance."""
        if cls._instance is None:
            async with cls._lock:
                if cls._instance is None:
                    cls._instance = object.__new__(cls)
                    cls._instance._agents: Dict[AgentType, Callable] = {}
                    cls._instance._capabilities: Dict[AgentType, AgentCapability] = {}
                    cls._instance._instances: Dict[AgentType, object] = {}
                    cls._instance._heartbeats: Dict[str, AgentHeartbeat] = {}
        return cls._instance

    @classmethod
    def register(cls, agent_type: AgentType, capability: Optional[AgentCapability] = None):
        """
        Decorator to register an agent class.

        Args:
            agent_type: The AgentType enum value
            capability: Optional capability description

        Returns:
            Decorator function
        """
        def decorator(agent_class):
            async def _register():
                registry = await cls.instance()
                registry._agents[agent_type] = agent_class
                if capability:
                    registry._capabilities[agent_type] = capability

            # Store for later async initialization
            agent_class._agent_type = agent_type
            agent_class._capability = capability
            agent_class._register_func = _register

            return agent_class
        return decorator

    async def get(self, agent_type: AgentType) -> object:
        """
        Get an agent instance by type.

        Args:
            agent_type: The AgentType to retrieve

        Returns:
            Agent instance

        Raises:
            ValueError: If agent type is not registered
        """
        self = await self.instance()

        if agent_type not in self._agents:
            raise ValueError(
                f"Agent '{agent_type}' not registered. "
                f"Available agents: {list(self._agents.keys())}"
            )

        # Return cached instance or create new one
        if agent_type not in self._instances:
            agent_class = self._agents[agent_type]
            self._instances[agent_type] = agent_class()

        return self._instances[agent_type]

    async def register_capability(self, capability: AgentCapability):
        """
        Register or update agent capability information.

        Args:
            capability: The capability to register
        """
        self = await self.instance()
        agent_type = AgentType(capability.agent_type)
        self._capabilities[agent_type] = capability

    async def get_capability(self, agent_type: AgentType) -> Optional[AgentCapability]:
        """Get capability info for an agent type."""
        self = await self.instance()
        return self._capabilities.get(agent_type)

    async def list_agents(self) -> Dict[str, dict]:
        """
        List all registered agents with their info.

        Returns:
            Dict mapping agent type names to their info
        """
        self = await self.instance()
        result = {}
        for agent_type, agent_class in self._agents.items():
            capability = self._capabilities.get(agent_type)
            result[agent_type.value] = {
                "class": agent_class.__name__,
                "capability": capability.model_dump() if capability else None,
                "has_instance": agent_type in self._instances,
            }
        return result

    async def update_heartbeat(self, heartbeat: AgentHeartbeat):
        """
        Update heartbeat for an agent instance.

        Args:
            heartbeat: The heartbeat signal
        """
        self = await self.instance()
        self._heartbeats[heartbeat.agent_id] = heartbeat

    async def get_heartbeat(self, agent_id: str) -> Optional[AgentHeartbeat]:
        """Get the latest heartbeat for an agent instance."""
        self = await self.instance()
        return self._heartbeats.get(agent_id)

    async def get_active_agents(self) -> list[AgentHeartbeat]:
        """Get list of agents with recent heartbeats."""
        self = await self.instance()
        from datetime import datetime, timedelta

        now = datetime.utcnow()
        recent = []
        for heartbeat in self._heartbeats.values():
            hb_time = datetime.fromisoformat(heartbeat.timestamp)
            if now - hb_time < timedelta(seconds=30):  # 30 second timeout
                recent.append(heartbeat)
        return recent


# Convenience function for sync registration
def register_agent(agent_type: AgentType, capability: Optional[AgentCapability] = None):
    """Sync wrapper for AgentRegistry.register decorator."""
    return AgentRegistry.register(agent_type, capability)


async def initialize_registry():
    """
    Initialize all registered agents.
    Call this at application startup to register all decorated agents.
    """
    # Import agent modules to trigger decoration
    from ..custom_services.langchain_agent.multi_agent_wrapper import (
        MultiAgentRAGWrapper,
    )

    # Initialize all decorated classes
    registry = await AgentRegistry.instance()

    # Manually register imported classes
    await registry._register_class(MultiAgentRAGWrapper)

    return registry


# Export enum
class AgentType(str, Enum):
    """Enumeration of available agent types."""
    RAG = "rag_agent"
    CODE = "code_agent"
    DATA = "data_agent"
    ORCHESTRATOR = "orchestrator"
    CUSTOM = "custom_agent"


# Fix import - need Enum at top level
from enum import Enum
