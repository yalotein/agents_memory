"""
A2A (Agent-to-Agent) 通信模块

提供 Agent 之间直接通信的能力，无需中央 Orchestrator

主要组件:
- AgentRegistry: 基于配置文件的服务发现
- A2AServer: 处理来自其他 Agent 的调用
- A2AClient: 调用其他 Agent 的客户端
- A2ARequest/A2AResponse: 通信协议模型

使用示例:
    from extensions.a2a import AgentRegistry, A2AClient, A2AServer

    # 1. 初始化 Registry
    registry = AgentRegistry(my_agent_id="my_agent")

    # 2. 初始化 Client
    client = A2AClient(
        my_agent_id="my_agent",
        my_api_key="sk_a2a_xxx",
        registry=registry
    )

    # 3. 调用其他 Agent
    response = await client.call(
        target_agent="other_agent",
        action="do_something",
        params={"key": "value"}
    )

    # 4. 注册动作处理器
    from extensions.a2a.server import register_handler
    register_handler("do_something", handler_func)
"""

from .models import (
    A2ARequest,
    A2AResponse,
    A2AErrorCode,
    AgentInfo
)

from .registry import AgentRegistry

from .client import A2AClient

from .server import (
    app as a2a_app,
    init_registry,
    get_registry,
    register_handler,
    unregister_handler
)

__all__ = [
    # Models
    "A2ARequest",
    "A2AResponse",
    "A2AErrorCode",
    "AgentInfo",
    # Registry
    "AgentRegistry",
    # Client
    "A2AClient",
    # Server
    "a2a_app",
    "init_registry",
    "get_registry",
    "register_handler",
    "unregister_handler",
]

__version__ = "0.1.0"
