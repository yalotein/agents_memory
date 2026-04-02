"""
优化节点 - Phase 2 快速优化

Phase 2: 实现查询预处理、响应验证和降级策略

这些节点在原有 LangGraph 基础上添加了：
1. 查询预处理：判断是否需要检索，查询重写
2. 响应验证：检查响应相关性，低质量重新检索
3. 降级策略：RAGFlow 故障处理
"""

import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from langchain_agent.agent_state import NodeNames, StateKeys


async def preprocess_query_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    查询预处理节点

    在发送给 Agent 之前，对用户查询进行预处理：
    1. 检测是否需要检索（闲聊、问候语等）
    2. 查询重写（优化查询表述）
    3. 添加上下文信息

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("🔍 查询预处理节点执行中...")

    user_input = state.get(StateKeys.USER_INPUT, "")
    if not user_input:
        return state

    # 1. 检测是否需要检索
    needs_retrieval = _check_if_needs_retrieval(user_input)
    print(f"  📊 需要检索: {needs_retrieval}")

    if not needs_retrieval:
        print(f"  ⏭️  跳过检索，直接回答")
        # 添加预处理标记
        new_state = state.copy()
        new_state[StateKeys.NEXT] = NodeNames.END
        new_state[StateKeys.AGENT_OUTPUT] = _direct_answer(user_input)
        return new_state

    # 2. 查询重写
    rewritten_query = _rewrite_query(user_input)
    print(f"  ✍️  查询重写: {rewritten_query}")

    # 3. 添加上下文
    new_state = state.copy()
    new_state[StateKeys.USER_INPUT] = rewritten_query

    # 添加系统消息提供上下文
    context_message = SystemMessage(content=f"""原始查询: {user_input}

优化提示: 请基于用户的原始查询来回答，确保理解用户的真实意图。""")

    new_state[StateKeys.MESSAGES] = state.get(StateKeys.MESSAGES, []) + [context_message]

    return new_state


def _check_if_needs_retrieval(query: str) -> bool:
    """
    检查查询是否需要检索

    Args:
        query: 用户查询

    Returns:
        True 如果需要检索，False 否则
    """
    # 不需要检索的情况
    no_retrieval_patterns = [
        r"^(你好|hi|hello|嗨)\s*[.!]*$",  # 纯问候
        r"^(你是|what are you|who are you)\s+",  # 询问身份
        r"^(谢谢|thanks|谢谢)\s*[.!]*$",  # 感谢
        r"^(再见|bye|再见)\s*[.!]*$",  # 告别
    ]

    query_lower = query.strip().lower()

    for pattern in no_retrieval_patterns:
        if re.match(pattern, query_lower):
            return False

    return True


def _rewrite_query(query: str) -> str:
    """
    重写查询以提高检索质量

    Args:
        query: 原始查询

    Returns:
        优化后的查询
    """
    # 清理查询
    query = query.strip()

    # 移除多余空格
    query = re.sub(r'\s+', ' ', query)

    # 添加上下文（如果查询过短）
    if len(query) < 10:
        # 保持原样，让 LLM 来处理
        return query

    # 检测是否有明确的意图关键词
    query_lower = query.lower()
    intent_keywords = ["如何", "怎么", "what", "是什么", "how to"]
    if not any(keyword in query_lower for keyword in intent_keywords):
        # 如果查询过短且无明确意图，可能是模糊查询
        if len(query) < 20:
            # 添加一些引导词
            return f"关于：{query}"

    return query


def _direct_answer(query: str) -> str:
    """
    对不需要检索的查询直接回答

    Args:
        query: 用户查询

    Returns:
        直接回答
    """
    query_lower = query.strip().lower()

    # 问候语
    if re.match(r"^(你好|hi|hello|嗨)\s*[.!]*$", query_lower):
        return "你好！我是 RAGFlow 智能助手，有什么可以帮助你的吗？"

    # 询问身份
    if re.match(r"^(你是|what are you|who are you)\s+", query_lower):
        return "我是 RAGFlow 智能助手，可以帮助你查询文档、分析数据和回答问题。"

    # 感谢
    if re.match(r"^(谢谢|thanks|谢了)\s*[.!]*$", query_lower):
        return "不客气！如果还有其他问题，随时问我。"

    # 告别
    if re.match(r"^(再见|bye|拜拜)\s*[.!]*$", query_lower):
        return "再见！祝你有美好的一天！"

    # 默认回答
    return f"收到你的消息：{query}。请问还有什么我可以帮助你的？"


async def validate_response_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    响应验证节点

    在 Agent 返回结果后，验证响应质量：
    1. 检查响应相关性
    2. 检查响应完整性
    3. 如果质量低，触发重新检索

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("🔍 响应验证节点执行中...")

    messages = state.get(StateKeys.MESSAGES, [])
    if not messages:
        return state

    # 获取最后一条 AI 消息
    last_message = None
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            last_message = msg
            break

    if not last_message:
        return state

    response_content = last_message.content

    # 1. 检查响应相关性
    relevance_score = _calculate_relevance(response_content)
    print(f"  📊 响应相关性: {relevance_score:.2f}")

    # 2. 检查响应完整性
    completeness_score = _calculate_completeness(response_content)
    print(f"  📊 响应完整性: {completeness_score:.2f}")

    # 3. 综合评分
    quality_score = (relevance_score + completeness_score) / 2

    if quality_score < 0.6:
        print(f"  ⚠️  响应质量较低 ({quality_score:.2f} < 0.6)")
        # 标记需要重新检索
        new_state = state.copy()
        new_state[StateKeys.ERROR] = "响应质量低，需要重新检索"
        new_state[StateKeys.NEXT] = NodeNames.TOOLS  # 重新检索
        return new_state

    # 响应质量合格
    print(f"  ✅ 响应质量合格 ({quality_score:.2f} >= 0.6)")
    new_state = state.copy()
    new_state[StateKeys.NEXT] = NodeNames.END

    return new_state


def _calculate_relevance(text: str) -> float:
    """
    计算响应相关性得分

    Args:
        text: 响应文本

    Returns:
        相关性得分 (0-1)
    """
    score = 1.0

    # 检查是否包含拒绝回答
    rejection_patterns = [
        "我不知道",
        "我不确定",
        "无法回答",
        "抱歉",
        "很遗憾",
    ]
    text_lower = text.lower()
    for pattern in rejection_patterns:
        if pattern in text_lower:
            score -= 0.3
            break

    # 检查是否包含确定性词汇
    certainty_patterns = [
        "根据",
        "按照",
        "通过",
        "使用",
    ]
    for pattern in certainty_patterns:
        if pattern in text:
            score += 0.1

    # 检查响应长度
    if len(text) < 20:
        score -= 0.2
    elif len(text) > 500:
        score -= 0.1

    return max(0.0, min(1.0, score))


def _calculate_completeness(text: str) -> float:
    """
    计算响应完整性得分

    Args:
        text: 响应文本

    Returns:
    完整性得分 (0-1)
    """
    score = 1.0

    # 检查是否有结构
    if not text:
        return 0.0

    # 检查是否包含列表或要点
    if re.search(r"[-•]\s", text):
        score += 0.1

    # 检查是否包含示例
    if "例如" in text or "比如" in text:
        score += 0.1

    # 检查是否包含结论
    conclusion_patterns = [
        "总之",
        "总结",
        "因此",
        "综上",
    ]
    for pattern in conclusion_patterns:
        if pattern in text:
            score += 0.1
            break

    return max(0.0, min(1.0, score))


async def degradation_strategy_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    降级策略节点

    当 RAGFlow 或其他服务不可用时，提供降级方案：
    1. 检测服务状态
    2. 使用缓存数据
    3. 提供友好错误提示

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("⚠️  降级策略节点执行中...")

    # 检查是否有错误
    error = state.get(StateKeys.ERROR, "")
    if not error:
        return state

    # 根据错误类型提供不同的降级策略
    if "timeout" in error.lower():
        print("  ⏱️  超时错误：使用缓存响应")
        new_state = state.copy()
        new_state[StateKeys.AGENT_OUTPUT] = _get_cached_response(state)
        new_state[StateKeys.NEXT] = NodeNames.END
        return new_state

    elif "connection" in error.lower():
        print("  🌐 连接错误：提示用户检查网络")
        new_state = state.copy()
        new_state[StateKeys.AGENT_OUTPUT] = (
            "抱歉，无法连接到服务。请检查网络连接后重试。"
        )
        new_state[StateKeys.NEXT] = NodeNames.END
        return new_state

    elif "quality" in error.lower():
        print("  📉 质量错误：提示用户提供更多信息")
        new_state = state.copy()
        new_state[StateKeys.AGENT_OUTPUT] = (
            "抱歉，我无法找到相关的信息。你能提供更多细节或换个方式描述你的问题吗？"
        )
        new_state[StateKeys.NEXT] = NodeNames.END
        return new_state

    else:
        print("  ❓ 未知错误：通用错误处理")
        new_state = state.copy()
        new_state[StateKeys.AGENT_OUTPUT] = (
            "抱歉，处理你的请求时遇到了问题。请稍后再试，或者联系技术支持。"
        )
        new_state[StateKeys.NEXT] = NodeNames.END
        return new_state


def _get_cached_response(state: dict[str, Any]) -> str:
    """
    从缓存获取响应

    Args:
        state: 当前状态

    Returns:
        缓存的响应
    """
    # TODO: 实现真实的缓存逻辑
    # 这里使用模拟数据
    return "抱歉，我暂时无法处理你的请求，请稍后再试。"


def create_optimized_workflow():
    """
    创建优化后的工作流

    将优化节点集成到 StateGraph 中。

    Returns:
        优化后的 StateGraph
    """
    from agent_graph import RagflowAgentGraph
    from agent_state import AgentState, NodeNames, StateKeys

    # TODO: 在 agent_graph.py 中集成优化节点
    # 这里只是概念性代码

    print("📊 优化工作流设计:")
    print("  extract_input -> preprocess_query -> router")
    print("  router -> (agent -> validate_response -> router)")
    print("  router -> tools -> router")
    print("  router -> degradation_strategy -> router")
    print("  router -> end")

    return None


# 测试验证
async def main():
    print("=" * 70)
    print("🧪 Phase 2: 快速优化测试")
    print("=" * 70)

    # 测试查询预处理
    print("\n1. 查询预处理测试")
    print("-" * 70)
    test_queries = [
        "你好",
        "如何使用 Python?",
        "查询 RAG 文档",
        "谢谢",
    ]

    for query in test_queries:
        state = {StateKeys.USER_INPUT: query}
        new_state = await preprocess_query_node(state)
        print(f"\n输入: {query}")
        print(f"  下一步: {new_state.get(StateKeys.NEXT)}")

    # 测试响应验证
    print("\n2. 响应验证测试")
    print("-" * 70)
    test_responses = [
        "根据文档，你需要注意以下几点...",
        "我不知道答案",
        "这个问题很复杂，需要更多信息...",
    ]

    for response in test_responses:
        state = {
            StateKeys.MESSAGES: [HumanMessage(content="测试"), AIMessage(content=response)]
        }
        new_state = await validate_response_node(state)
        print(f"\n响应: {response[:30]}...")
        print(f"  下一步: {new_state.get(StateKeys.NEXT)}")

    print("\n" + "=" * 70)
    print("✅ Phase 2: 快速优化测试完成")
    print("=" * 70)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
