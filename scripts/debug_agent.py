"""调试 Agent 执行问题"""
import asyncio
import traceback
import sys
from pathlib import Path

# 添加项目根路径（scripts/ 的上一级目录）
sys.path.insert(0, str(Path(__file__).parent.parent))

from langchain_agent.config import get_settings
from langchain_agent.supabase_memory import SupabaseRlsMemory
from langchain_agent.ragflow_mcp import RagflowMcpClient
from langchain_agent.enhanced_agent_runner import EnhancedTrueAgent

async def main():
    try:
        print("加载配置...")
        settings = get_settings()
        print(f"✅ 配置加载成功")
        print(f"  - Supabase URL: {settings.supabase_url}")
        print(f"  - RAGFlow MCP URL: {settings.ragflow_mcp_url}")
        print(f"  - Dataset IDs: {settings.ragflow_dataset_ids}")

        print("\n创建 Agent 组件...")
        memory = SupabaseRlsMemory(
            supabase_url=settings.supabase_url,
            supabase_anon_key=settings.supabase_anon_key
        )
        print("✅ Memory 创建成功")

        ragflow = RagflowMcpClient(mcp_url=settings.ragflow_mcp_url)
        print("✅ RAGFlow MCP 客户端创建成功")

        print("\n创建 Agent...")
        agent = EnhancedTrueAgent(
            settings=settings,
            memory=memory,
            ragflow=ragflow,
            use_cache=True,
            use_postgres=False
        )
        print("✅ Agent 创建成功")

        print("\n运行测试查询...")
        result = await agent.run_agent_turn(
            jwt=settings.supabase_anon_key,
            session_id=None,
            message="你好",
            debug=True
        )

        print("\n✅ 查询执行成功!")
        print(f"回答: {result.get('answer', 'N/A')[:200]}")

    except Exception as e:
        print(f"\n❌ 发生错误:")
        print(f"错误类型: {type(e).__name__}")
        print(f"错误信息: {str(e)}")
        print(f"\n完整堆栈跟踪:")
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
