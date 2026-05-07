#!/usr/bin/env python3
"""
A2A 通信测试脚本

用于验证 Agent-to-Agent 通信功能
"""
import asyncio
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from extensions.a2a import (
    AgentRegistry,
    A2AClient,
    A2ARequest,
    A2AResponse,
    register_handler
)


async def test_registry():
    """测试 Agent Registry"""
    print("=" * 50)
    print("Testing Agent Registry")
    print("=" * 50)

    # 使用绝对路径
    config_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "config",
        "agents.yaml"
    )

    registry = AgentRegistry(
        config_path=config_path,
        my_agent_id="ragflow_agent"
    )

    print(f"Registry loaded: {registry}")
    print(f"My Agent ID: {registry.my_agent_id}")
    print(f"Total agents: {registry.agent_count}")
    print()

    # 列出所有 Agent
    print("Registered Agents:")
    for agent_id, info in registry.list_all().items():
        print(f"  - {agent_id}: {info.name} @ {info.base_url}")
        print(f"    Capabilities: {info.capabilities}")
    print()

    # 测试 ACL
    print("ACL Checks:")
    print(f"  ragflow_agent can call agent_b: {registry.can_call('ragflow_agent', 'agent_b')}")
    print(f"  ragflow_agent can call agent_c: {registry.can_call('ragflow_agent', 'agent_c')}")
    print(f"  agent_b can call ragflow_agent: {registry.can_call('agent_b', 'ragflow_agent')}")
    print()

    # 按能力查找 Agent
    print("Agents by capability:")
    for capability in ["knowledge_retrieval", "data_analysis", "code_execution"]:
        agents = registry.find_by_capability(capability)
        print(f"  {capability}: {agents}")
    print()

    return registry


async def test_a2a_request_response():
    """测试 A2A 请求/响应模型"""
    print("=" * 50)
    print("Testing A2A Request/Response Models")
    print("=" * 50)

    # 创建请求
    request = A2ARequest(
        agent_type="ragflow_agent",
        action="query_knowledge",
        params={"query": "测试查询", "limit": 10},
        context={"user_id": "user-123", "session_id": "session-456"}
    )

    print(f"A2A Request:")
    print(f"  request_id: {request.request_id}")
    print(f"  agent_type: {request.agent_type}")
    print(f"  action: {request.action}")
    print(f"  params: {request.params}")
    print(f"  context: {request.context}")
    print()

    # 创建响应
    response = A2AResponse(
        request_id=request.request_id,
        status="success",
        data={"results": ["result1", "result2"]},
        trace_id="trace-123"
    )

    print(f"A2A Response:")
    print(f"  request_id: {response.request_id}")
    print(f"  status: {response.status}")
    print(f"  data: {response.data}")
    print(f"  trace_id: {response.trace_id}")
    print(f"  completed_at: {response.completed_at}")
    print()

    return request, response


async def test_a2a_client_mock():
    """测试 A2A Client (模拟)"""
    print("=" * 50)
    print("Testing A2A Client (Mock)")
    print("=" * 50)

    config_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "config",
        "agents.yaml"
    )

    registry = AgentRegistry(
        config_path=config_path,
        my_agent_id="ragflow_agent"
    )

    client = A2AClient(
        my_agent_id="ragflow_agent",
        my_api_key="sk_a2a_ragflow_agent_dev",
        registry=registry
    )

    # 获取可调用的 Agent
    available = client.get_available_agents()
    print(f"Available agents to call:")
    for agent_id, name in available.items():
        print(f"  - {agent_id}: {name}")
    print()

    # 获取 Agent 的动作
    print("Agent actions:")
    for agent_id in registry.agents.keys():
        actions = client.get_agent_actions(agent_id)
        print(f"  - {agent_id}: {actions}")
    print()

    return client


async def test_server_handler():
    """测试 Server 处理器注册"""
    print("=" * 50)
    print("Testing Server Handler Registration")
    print("=" * 50)

    # 导入 server 模块
    from extensions.a2a import server

    config_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "config",
        "agents.yaml"
    )

    # 初始化 registry
    server.init_registry(
        config_path=config_path,
        my_agent_id="ragflow_agent"
    )

    # 定义一个测试处理器
    async def test_handler(request: A2ARequest):
        return {
            "message": f"Processed action '{request.action}'",
            "params": request.params,
            "timestamp": "2026-05-07T12:00:00Z"
        }

    # 注册处理器
    register_handler("test_action", test_handler)
    print("Registered handler for action: test_action")

    # 查看已注册的处理器
    print(f"Registered handlers: {list(server._handlers.keys())}")
    print()

    # 注销处理器
    server.unregister_handler("test_action")
    print("Unregistered handler for action: test_action")
    print()


async def main():
    """运行所有测试"""
    print()
    print("╔══════════════════════════════════════════════════════════╗")
    print("║         A2A (Agent-to-Agent) Communication Test          ║")
    print("╚══════════════════════════════════════════════════════════╝")
    print()

    try:
        # 测试 Registry
        registry = await test_registry()

        # 测试请求/响应模型
        await test_a2a_request_response()

        # 测试 Client
        await test_a2a_client_mock()

        # 测试 Server 处理器
        await test_server_handler()

        print("=" * 50)
        print("✅ All tests passed!")
        print("=" * 50)
        print()
        print("Next steps:")
        print("  1. 启动 A2A Server: uvicorn extensions.a2a.server:app --host 0.0.0.0 --port 8008")
        print("  2. 测试 A2A 调用: curl -X POST http://localhost:8008/a2a/call ...")
        print("  3. 集成到现有 Agent")
        print()

    except Exception as e:
        print(f"❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
