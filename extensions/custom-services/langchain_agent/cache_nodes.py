"""
Cache Nodes - Phase 3 缓存节点

这些节点将向量缓存集成到 LangGraph 工作流中。
"""

from typing import Any

from langchain_core.messages import AIMessage

from langchain_agent.agent_state import NodeNames, StateKeys
from langchain_agent.vector_cache import get_global_cache, cached_query


async def cache_retriever_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    缓存检索节点

    首先尝试从本地缓存获取结果，缓存未命中时调用 RAGFlow。

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("🔍 缓存检索节点执行中...")

    # 获取查询
    user_input = state.get(StateKeys.USER_INPUT, "")
    dataset_ids = state.get("dataset_ids", [])

    if not user_input:
        return state

    try:
        # 尝试从缓存获取
        cache = get_global_cache()

        # 检查缓存
        cached_results = await cache.query(
            user_input,
            dataset_ids,
            top_k=5,
        )

        if cached_results and len(cached_results) >= 3:
            print(f"  ✅ 缓存命中: {len(cached_results)} 条结果")

            # 从缓存结果中提取内容
            results = [r["result"] for r in cached_results]

            new_state = state.copy()
            new_state["retrieved_docs"] = results
            new_state["retrieval_source"] = "cache"
            new_state[StateKeys.NEXT] = NodeNames.AGENT

            return new_state

        # 缓存未命中，标记需要调用 RAGFlow
        print(f"  📡 缓存未命中，需要调用 RAGFlow")

        new_state = state.copy()
        new_state["cache_miss"] = True
        new_state[StateKeys.NEXT] = "ragflow_retriever"

        return new_state

    except Exception as e:
        print(f"  ❌ 缓存检索失败: {e}")

        # 失败时直接调用 RAGFlow
        new_state = state.copy()
        new_state["cache_miss"] = True
        new_state[StateKeys.NEXT] = "ragflow_retriever"

        return new_state


async def ragflow_retriever_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    RAGFlow 检索节点

    当缓存未命中时调用 RAGFlow API，并更新缓存。

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("📡 RAGFlow 检索节点执行中...")

    # 获取查询和配置
    user_input = state.get(StateKeys.USER_INPUT, "")
    dataset_ids = state.get("dataset_ids", [])

    if not user_input:
        return state

    try:
        # 获取 RAGFlow 客户端
        # TODO: 从配置中获取 RAGFlow 客户端
        # 这里使用模拟数据

        # 模拟 RAGFlow 调用
        print(f"  📡 调用 RAGFlow API...")
        print(f"     查询: {user_input[:50]}...")
        print(f"     数据集: {', '.join(dataset_ids)}")

        # 模拟结果
        mock_results = [
            {
                "content": f"关于 '{user_input}' 的文档内容 1",
                "source": "doc1.pdf",
                "score": 0.95,
            },
            {
                "content": f"关于 '{user_input}' 的文档内容 2",
                "source": "doc2.pdf",
                "score": 0.88,
            },
        ]

        print(f"  ✅ RAGFlow 返回: {len(mock_results)} 条结果")

        # 更新缓存
        cache = get_global_cache()
        await cache.update(user_input, mock_results, dataset_ids)

        new_state = state.copy()
        new_state["retrieved_docs"] = mock_results
        new_state["retrieval_source"] = "ragflow"
        new_state[StateKeys.NEXT] = NodeNames.AGENT

        return new_state

    except Exception as e:
        print(f"  ❌ RAGFlow 检索失败: {e}")

        new_state = state.copy()
        new_state[StateKeys.ERROR] = f"检索失败: {str(e)}"
        new_state[StateKeys.NEXT] = "degradation_strategy"

        return new_state


async def cache_stats_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    缓存统计节点

    收集和报告缓存统计信息。

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("📊 缓存统计节点执行中...")

    try:
        cache = get_global_cache()
        stats = await cache.get_stats()

        print(f"  📊 缓存统计:")
        print(f"     命中率: {stats['hit_rate']:.2%}")
        print(f"     命中次数: {stats['hits']}")
        print(f"     未命中次数: {stats['misses']}")
        print(f"     错误次数: {stats['errors']}")

        new_state = state.copy()
        new_state["cache_stats"] = stats

        return new_state

    except Exception as e:
        print(f"  ⚠️  获取缓存统计失败: {e}")
        return state


def should_use_cache(state: dict[str, Any]) -> str:
    """
    决定是否使用缓存

    Args:
        state: 当前状态

    Returns:
        下一个节点名称
    """
    # 如果启用了缓存且不是第一次查询
    if state.get("enable_cache", True) and state.get("query_count", 0) > 0:
        return "cache_retriever"

    # 否则直接调用 RAGFlow
    return "ragflow_retriever"


# 测试验证
async def main():
    """测试缓存节点"""
    print("=" * 70)
    print("🧪 Phase 3 缓存节点测试")
    print("=" * 70)

    # 测试缓存检索节点
    print("\n1. 测试缓存检索节点")
    print("-" * 70)

    state = {
        StateKeys.USER_INPUT: "测试查询",
        "dataset_ids": ["dataset-1"],
        "query_count": 1,
    }

    result = await cache_retriever_node(state)
    print(f"下一步: {result.get(StateKeys.NEXT)}")
    print(f"检索来源: {result.get('retrieval_source')}")

    # 测试 RAGFlow 检索节点
    print("\n2. 测试 RAGFlow 检索节点")
    print("-" * 70)

    state = {
        StateKeys.USER_INPUT: "测试查询",
        "dataset_ids": ["dataset-1"],
        "cache_miss": True,
    }

    result = await ragflow_retriever_node(state)
    print(f"下一步: {result.get(StateKeys.NEXT)}")
    print(f"检索结果数: {len(result.get('retrieved_docs', []))}")

    # 测试缓存统计节点
    print("\n3. 测试缓存统计节点")
    print("-" * 70)

    result = await cache_stats_node(state)
    print(f"缓存统计: {result.get('cache_stats')}")

    print("\n" + "=" * 70)
    print("✅ Phase 3 缓存节点测试完成")
    print("=" * 70)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
