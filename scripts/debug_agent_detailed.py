"""调试 Agent 执行问题 - 详细版本"""
import asyncio
import traceback
import sys
from pathlib import Path

# 添加项目根路径（scripts/ 的上一级目录）
sys.path.insert(0, str(Path(__file__).parent.parent))

from langchain_agent.config import get_settings
from langchain_agent.supabase_memory import SupabaseRlsMemory
from langchain_agent.ragflow_mcp import RagflowMcpClient
from langchain_agent.enhanced_agent_graph import EnhancedRagflowAgentGraph

async def main():
    try:
        print("加载配置...")
        settings = get_settings()
        print(f"✅ 配置加载成功")

        print("\n创建 Agent 组件...")
        ragflow = RagflowMcpClient(mcp_url=settings.ragflow_mcp_url)
        print("✅ RAGFlow MCP 客户端创建成功")

        print("\n创建 Agent Graph...")
        graph = EnhancedRagflowAgentGraph(checkpointer=None, enable_cache=False)
        print("✅ Agent Graph 创建成功")

        print("\n运行测试查询...")
        result = await graph.run(
            query="你好",
            thread_id=None,
            dataset_ids=settings.ragflow_dataset_ids,
            chat_history=[],
            ragflow_client=ragflow,
            debug=True
        )

        print("\n✅ 查询执行成功!")
        print(f"结果类型: {type(result)}")
        print(f"结果键: {result.keys() if isinstance(result, dict) else 'N/A'}")

        if isinstance(result, dict):
            for key, value in result.items():
                if isinstance(value, str):
                    print(f"{key}: {value[:200]}")
                else:
                    print(f"{key}: {value}")

    except Exception as e:
        print(f"\n❌ 发生错误:")
        print(f"错误类型: {type(e).__name__}")
        print(f"错误信息: {str(e)}")
        print(f"\n完整堆栈跟踪:")
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
