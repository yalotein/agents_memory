"""
Debug script to test LLM configuration
"""
import asyncio
import os
import sys
from pathlib import Path

# 添加项目路径
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

# 设置环境变量（从 .env 文件加载）
from dotenv import load_dotenv
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(env_path)

from langchain_openai import ChatOpenAI
from langchain_agent.config import get_settings


async def test_settings():
    """Test settings loading"""
    print("=" * 70)
    print("Testing Settings Loading")
    print("=" * 70)

    try:
        settings = get_settings()
        print(f"✅ Settings loaded successfully")
        print(f"  Supabase URL: {settings.supabase_url}")
        print(f"  RAGFlow MCP URL: {settings.ragflow_mcp_url}")
        print(f"  Dataset IDs: {settings.ragflow_dataset_ids}")
        print(f"  OpenRouter Base URL: {settings.openrouter_base_url}")
        print(f"  OpenRouter Model: {settings.openrouter_model}")
        print(f"  API Key: {settings.openrouter_api_key[:20]}...")
        return settings
    except Exception as e:
        print(f"❌ Settings loading failed: {e}")
        import traceback
        traceback.print_exc()
        return None


async def test_llm(settings):
    """Test LLM invocation"""
    print("\n" + "=" * 70)
    print("Testing LLM Invocation")
    print("=" * 70)

    try:
        llm = ChatOpenAI(
            base_url=settings.openrouter_base_url,
            api_key=settings.openrouter_api_key,
            model=settings.openrouter_model,
            temperature=0,
        )

        print(f"✅ LLM created successfully")
        print(f"  Model: {settings.openrouter_model}")

        # Test simple invocation
        from langchain_core.messages import HumanMessage

        messages = [HumanMessage(content="你好，请简单介绍一下你自己。")]
        print(f"\n📝 Sending test message...")

        response = await llm.ainvoke(messages)

        print(f"✅ LLM invocation successful")
        print(f"  Response: {response.content[:200]}...")

        return True

    except Exception as e:
        print(f"❌ LLM invocation failed: {e}")
        import traceback
        traceback.print_exc()
        return False


async def main():
    """Main test function"""
    print("🧪 LLM Configuration Debug Test")
    print("=" * 70)

    # Test 1: Settings
    settings = await test_settings()
    if not settings:
        print("\n❌ Cannot proceed without valid settings")
        return

    # Test 2: LLM
    llm_ok = await test_llm(settings)

    print("\n" + "=" * 70)
    print("Summary")
    print("=" * 70)
    print(f"Settings: {'✅' if settings else '❌'}")
    print(f"LLM: {'✅' if llm_ok else '❌'}")

    if settings and llm_ok:
        print("\n✅ All tests passed!")
    else:
        print("\n❌ Some tests failed")


if __name__ == "__main__":
    asyncio.run(main())
