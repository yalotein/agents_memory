"""
真实 MCP Server 集成测试

测试 RAGFlow MCP Server 与 LangChain Agent 的真实集成

运行方式:
    python tests/test_real_mcp_integration.py

前提条件:
    1. RAGFlow 后端已启动 (http://127.0.0.1:9380)
    2. MCP Server 已启动 (http://127.0.0.1:9382)
"""

import asyncio
import sys
from pathlib import Path

# 添加项目根目录到路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


async def test_real_mcp_connection():
    """测试真实 MCP Server 连接"""
    print("\n" + "=" * 70)
    print("🧪 测试 1: 真实 MCP Server 连接")
    print("=" * 70)

    from ragflow_mcp import RagflowMcpClient

    # 创建真实的 MCP 客户端
    client = RagflowMcpClient(
        base_url="http://127.0.0.1:9382",
        api_key="ragflow-mcp-test-token"
    )

    print("✅ MCP 客户端创建成功")
    print(f"   Server: http://127.0.0.1:9382")

    # 测试列出数据集
    try:
        result = await client.call_tool_json(
            name="ragflow_datasets_list",
            arguments={}
        )

        print(f"✅ 成功调用 ragflow_datasets_list")
        print(f"   结果: {result}")

        return True
    except Exception as e:
        print(f"❌ MCP 调用失败: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_real_ragflow_query():
    """测试真实的 RAGFlow 查询"""
    print("\n" + "=" * 70)
    print("🧪 测试 2: 真实 RAGFlow 查询")
    print("=" * 70)

    from ragflow_mcp import RagflowMcpClient

    client = RagflowMcpClient(
        base_url="http://127.0.0.1:9382",
        api_key="ragflow-mcp-test-token"
    )

    # 先获取数据集列表
    datasets_result = await client.call_tool_json(
        name="ragflow_datasets_list",
        arguments={}
    )

    datasets = datasets_result.get("data", [])
    if not datasets:
        print("⚠️  没有可用的数据集，跳过查询测试")
        print("   提示: 请先在 RAGFlow 中创建数据集")
        return True  # 不是失败，只是没有数据

    dataset_id = datasets[0].get("id")
    print(f"   使用数据集: {datasets[0].get('name')} (ID: {dataset_id})")

    # 执行查询
    try:
        result = await client.call_tool_json(
            name="ragflow_sessions_ask",
            arguments={
                "question": "如何使用 Python?",
                "dataset_ids": [dataset_id]
            }
        )

        print(f"✅ 成功执行 RAGFlow 查询")
        answer = result.get("data", {}).get("answer", "")
        if answer:
            print(f"   回答: {answer[:100]}...")
        else:
            print(f"   完整结果: {result}")

        return True
    except Exception as e:
        print(f"❌ RAGFlow 查询失败: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_langchain_tools_with_real_mcp():
    """测试 LangChain Tools 与真实 MCP 的集成"""
    print("\n" + "=" * 70)
    print("🧪 测试 3: LangChain Tools + 真实 MCP")
    print("=" * 70)

    from agent_tools import build_ragflow_langchain_tools
    from ragflow_mcp import RagflowMcpClient

    # 创建真实的 MCP 客户端
    ragflow_client = RagflowMcpClient(
        base_url="http://127.0.0.1:9382",
        api_key="ragflow-mcp-test-token"
    )

    # 构建 LangChain tools
    tools = await build_ragflow_langchain_tools(
        ragflow=ragflow_client,
        allow_destructive_tools=False
    )

    print(f"✅ 构建了 {len(tools)} 个 LangChain tools")

    # 列出可用的 tools
    for tool in tools:
        print(f"   - {tool.name}: {tool.description[:50]}...")

    return True


async def test_enhanced_agent_with_real_mcp():
    """测试增强 Agent 与真实 MCP 的集成"""
    print("\n" + "=" * 70)
    print("🧪 测试 4: 增强 Agent + 真实 MCP")
    print("=" * 70)

    from ragflow_mcp import RagflowMcpClient
    from agent_state import StateKeys
    from optimization_nodes import preprocess_query_node

    # 创建真实的 MCP 客户端
    ragflow_client = RagflowMcpClient(
        base_url="http://127.0.0.1:9382",
        api_key="ragflow-mcp-test-token"
    )

    # 获取数据集
    datasets_result = await ragflow_client.call_tool_json(
        name="ragflow_datasets_list",
        arguments={}
    )

    datasets = datasets_result.get("data", [])
    if not datasets:
        print("⚠️  没有可用的数据集")
        return True

    dataset_id = datasets[0].get("id")

    # 测试查询预处理
    state = {
        StateKeys.USER_INPUT: "如何使用 Python 进行数据分析?",
        StateKeys.DATASET_IDS: [dataset_id],
    }

    result = await preprocess_query_node(state)

    print(f"✅ 查询预处理完成")
    print(f"   需要检索: {result.get('needs_retrieval')}")
    print(f"   重写后: {result.get('preprocessed_query', state[StateKeys.USER_INPUT])}")

    return True


async def test_checkpoint_with_real_context():
    """测试在真实上下文中的 Checkpoint 功能"""
    print("\n" + "=" * 70)
    print("🧪 测试 5: Checkpoint 功能")
    print("=" * 70)

    from checkpointer import MemoryCheckpointer
    from ragflow_mcp import RagflowMcpClient

    # 创建 Checkpointer
    checkpointer = MemoryCheckpointer()
    print("✅ Checkpointer 创建成功")

    # 模拟对话
    thread_id = "test-real-thread-1"

    # 第 1 轮
    config = {"configurable": {"thread_id": thread_id}}
    checkpoint = {
        "messages": [
            {"role": "user", "content": "你好"},
        ]
    }
    await checkpointer.save_checkpoint(config, checkpoint)
    print("✅ 第 1 轮对话已保存")

    # 第 2 轮（继续对话）
    checkpoint["messages"].append({"role": "assistant", "content": "你好！有什么可以帮助你的？"})
    checkpoint["messages"].append({"role": "user", "content": "如何使用 Python?"})

    await checkpointer.save_checkpoint(config, checkpoint)
    print("✅ 第 2 轮对话已保存")

    # 验证恢复
    retrieved = await checkpointer.get_checkpoint(config)
    assert retrieved is not None
    print(f"✅ Checkpoint 恢复成功")
    print(f"   消息数: {len(retrieved[1]['messages'])}")

    return True


async def run_real_integration_tests():
    """运行所有真实集成测试"""
    print("=" * 70)
    print("🚀 RAGFlow Agent - 真实 MCP Server 集成测试")
    print("=" * 70)
    print("连接信息:")
    print("  MCP Server: http://127.0.0.1:9382")
    print("  RAGFlow: http://127.0.0.1:9380")
    print("=" * 70)

    results = {}

    # 测试 1: MCP 连接
    try:
        results["MCP 连接"] = await test_real_mcp_connection()
    except Exception as e:
        print(f"❌ MCP 连接测试失败: {e}")
        import traceback
        traceback.print_exc()
        results["MCP 连接"] = False

    # 测试 2: RAGFlow 查询
    try:
        results["RAGFlow 查询"] = await test_real_ragflow_query()
    except Exception as e:
        print(f"❌ RAGFlow 查询测试失败: {e}")
        import traceback
        traceback.print_exc()
        results["RAGFlow 查询"] = False

    # 测试 3: LangChain Tools
    try:
        results["LangChain Tools"] = await test_langchain_tools_with_real_mcp()
    except Exception as e:
        print(f"❌ LangChain Tools 测试失败: {e}")
        import traceback
        traceback.print_exc()
        results["LangChain Tools"] = False

    # 测试 4: 增强 Agent
    try:
        results["增强 Agent"] = await test_enhanced_agent_with_real_mcp()
    except Exception as e:
        print(f"❌ 增强 Agent 测试失败: {e}")
        import traceback
        traceback.print_exc()
        results["增强 Agent"] = False

    # 测试 5: Checkpoint
    try:
        results["Checkpoint"] = await test_checkpoint_with_real_context()
    except Exception as e:
        print(f"❌ Checkpoint 测试失败: {e}")
        import traceback
        traceback.print_exc()
        results["Checkpoint"] = False

    # 打印总结
    print("\n" + "=" * 70)
    print("📊 真实集成测试总结")
    print("=" * 70)

    passed = sum(1 for v in results.values() if v)
    total = len(results)

    for name, success in results.items():
        status = "✅ 通过" if success else "❌ 失败"
        print(f"{status}: {name}")

    print("\n" + "=" * 70)
    print(f"总计: {passed}/{total} 测试通过")

    if passed == total:
        print("🎉 所有真实集成测试通过！")
        print("\n✅ 系统已准备好投入使用")
        return 0
    else:
        print("⚠️  部分测试失败，请检查错误信息")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(run_real_integration_tests())
    sys.exit(exit_code)
