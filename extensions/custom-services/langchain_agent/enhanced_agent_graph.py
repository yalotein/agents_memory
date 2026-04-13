"""
Enhanced Agent Graph - 集成 Phase 2 优化的 LangGraph StateGraph

Phase 2: 将优化节点集成到主 Agent Graph

这个文件创建了一个增强版的 LangGraph 工作流，包括：
- 查询预处理节点 (preprocess_query_node)
- 响应验证节点 (validate_response_node)
- 降级策略节点 (degradation_strategy_node)
- 原有的 agent_node 和 tools_node

工作流:
extract_input -> preprocess_query -> router
router -> (agent -> tools -> validate_response -> router)
router -> degradation_strategy -> router
router -> end
"""

from typing import Annotated, Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph, START
from langgraph.checkpoint.memory import MemorySaver

from langchain_agent.agent_nodes import (
    agent_node,
    extract_user_input,
    router_node,
    tools_node,
)
from langchain_agent.agent_state import AgentState, NodeNames, StateKeys
from langchain_agent.optimization_nodes import (
    preprocess_query_node,
    validate_response_node,
    degradation_strategy_node,
)


# 路由函数返回值常量（必须与 add_conditional_edges 的映射键匹配）
ROUTE_END = "__end__"  # 使用特殊字符串表示 END


class EnhancedRagflowAgentGraph:
    """
    增强版 RAGFlow Agent Graph - LangGraph StateGraph 实现（含 Phase 2 优化）

    这个类封装了完整的 LangGraph 工作流，包括 Phase 2 的所有优化节点。

    主要特性:
    - StateGraph 工作流
    - Checkpoint 支持（用于状态持久化和恢复）
    - Agent 循环（自动决定是否需要调用工具）
    - 查询预处理（智能判断是否需要检索）
    - 响应验证（检查响应质量）
    - 错误处理和重试（降级策略）

    Example:
        ```python
        graph = EnhancedRagflowAgentGraph()
        result = await graph.run(user_input="查询文档")
        ```
    """

    def __init__(self, checkpointer: MemorySaver | None = None, enable_cache: bool = True):
        """
        初始化增强版 Agent Graph

        Args:
            checkpointer: 可选的 Checkpointer（用于状态持久化）
            enable_cache: 是否启用缓存（Phase 3，暂时未使用）
        """
        self.checkpointer = checkpointer
        self.enable_cache = enable_cache
        self.graph = self._build_graph()

    def _build_graph(self) -> StateGraph:
        """
        构建增强版 LangGraph StateGraph

        Returns:
            构建好的 StateGraph
        """
        print("🏗️  构建增强版 LangGraph StateGraph（含 Phase 2 优化）...")

        # 定义状态结构
        from typing import TypedDict

        class GraphState(TypedDict):
            messages: list
            next: str
            user_input: str
            agent_output: str
            tool_calls_made: list
            error: str
            query_processed: bool  # 是否已预处理
            response_validated: bool  # 是否已验证

        # 创建 StateGraph
        workflow = StateGraph(GraphState)

        # 添加节点
        workflow.add_node("extract_input", extract_user_input)
        workflow.add_node("preprocess_query", self._preprocess_query_wrapper)
        workflow.add_node(NodeNames.AGENT, agent_node)
        workflow.add_node(NodeNames.TOOLS, tools_node)
        workflow.add_node("validate_response", self._validate_response_wrapper)
        workflow.add_node("degradation_strategy", self._degradation_strategy_wrapper)
        workflow.add_node("router", router_node)

        # 设置入口点
        workflow.set_entry_point("extract_input")

        # 添加边
        workflow.add_edge("extract_input", "preprocess_query")

        # 预处理后的路由
        workflow.add_conditional_edges(
            "preprocess_query",
            self._route_after_preprocess,
            {
                NodeNames.AGENT: NodeNames.AGENT,
                ROUTE_END: END,  # 使用 END 对象而不是字符串
            }
        )

        # Agent 节点后的路由
        workflow.add_edge(NodeNames.AGENT, "validate_response")

        # 验证后的路由
        workflow.add_conditional_edges(
            "validate_response",
            self._route_after_validation,
            {
                NodeNames.TOOLS: NodeNames.TOOLS,
                "degradation_strategy": "degradation_strategy",
                ROUTE_END: END,  # 使用 END 对象而不是字符串
            }
        )

        # Tools 节点后回到 Agent
        workflow.add_edge(NodeNames.TOOLS, NodeNames.AGENT)

        # 降级策略后结束
        workflow.add_edge("degradation_strategy", END)  # 使用 END 对象

        print("✅ 增强版 LangGraph StateGraph 构建完成")
        print("   - 查询预处理: ✅")
        print("   - 响应验证: ✅")
        print("   - 降级策略: ✅")

        # Compile the graph (required for invoke/ainvoke)
        compiled_graph = workflow.compile(checkpointer=self.checkpointer)
        return compiled_graph

    async def _preprocess_query_wrapper(self, state: dict[str, Any]) -> dict[str, Any]:
        """查询预处理包装器"""
        result = await preprocess_query_node(state)

        # 添加预处理标记
        result["query_processed"] = True
        return result

    async def _validate_response_wrapper(self, state: dict[str, Any]) -> dict[str, Any]:
        """响应验证包装器"""
        result = await validate_response_node(state)

        # 添加验证标记
        result["response_validated"] = True
        return result

    async def _degradation_strategy_wrapper(self, state: dict[str, Any]) -> dict[str, Any]:
        """降级策略包装器"""
        return await degradation_strategy_node(state)

    def _route_after_preprocess(self, state: dict[str, Any]) -> str:
        """预处理后的路由决策"""
        next_node = state.get(StateKeys.NEXT, NodeNames.AGENT)

        # 如果预处理决定直接结束（例如闲聊），则跳过 Agent
        if next_node == NodeNames.END:
            return ROUTE_END  # 返回特殊标记表示 END

        # 否则进入 Agent
        return NodeNames.AGENT

    def _route_after_validation(self, state: dict[str, Any]) -> str:
        """验证后的路由决策"""
        error = state.get(StateKeys.ERROR, "")

        # 如果有错误（响应质量低），需要重新检索
        if error and "质量" in error:
            return NodeNames.TOOLS

        # 如果有其他错误，进入降级策略
        if error:
            return "degradation_strategy"

        # 否则正常结束
        return ROUTE_END  # 返回特殊标记表示 END

    async def run(
        self,
        query: str,
        thread_id: str | None = None,
        dataset_ids: list[str] | None = None,
        chat_history: list[Any] | None = None,
        ragflow_client: Any = None,
        debug: bool = False,
    ) -> dict[str, Any]:
        """
        运行增强版 Agent Graph

        Args:
            query: 用户查询
            thread_id: 会话线程 ID（用于 Checkpoint）
            dataset_ids: RAGFlow 数据集 ID 列表（暂未使用，保留用于未来扩展）
            chat_history: 聊天历史（暂未使用，保留用于未来扩展）
            ragflow_client: RAGFlow MCP 客户端（暂未使用，保留用于未来扩展）
            debug: 是否启用调试模式

        Returns:
            Agent 执行结果，包含以下字段:
            - agent_output: Agent 的最终输出
            - tool_calls_made: 工具调用记录
            - error: 错误信息（如果有）
            - query_processed: 是否进行了查询预处理
            - response_validated: 是否进行了响应验证
        """
        print("=" * 70)
        print("🚀 运行增强版 RAGFlow Agent Graph（含 Phase 2 优化）")
        print("=" * 70)
        print(f"用户查询: {query[:100]}...")

        # 初始化状态
        initial_state = {
            StateKeys.USER_INPUT: query,
            "query_processed": False,
            "response_validated": False,
        }

        # 准备配置
        config = {}

        # 如果有 checkpointer，添加 thread_id
        if self.checkpointer and thread_id:
            config["configurable"] = {
                "thread_id": thread_id,
            }

        try:
            # 执行工作流
            result = await self.graph.ainvoke(initial_state, config)

            print("\n" + "=" * 70)
            print("✅ 增强版 Agent 执行完成")
            print("=" * 70)

            # 输出结果
            if StateKeys.AGENT_OUTPUT in result:
                print(f"\n📝 Agent 输出:")
                print(f"{result[StateKeys.AGENT_OUTPUT]}")

            if StateKeys.TOOL_CALLS_MADE in result and result[StateKeys.TOOL_CALLS_MADE]:
                print(f"\n🔧 工具调用: {len(result[StateKeys.TOOL_CALLS_MADE])} 次")

            # 显示优化统计
            print(f"\n📊 优化统计:")
            print(f"  - 查询预处理: {'✅' if result.get('query_processed') else '❌'}")
            print(f"  - 响应验证: {'✅' if result.get('response_validated') else '❌'}")

            return result

        except Exception as e:
            import traceback
            print(f"\n❌ Agent 执行失败: {e}")
            print(f"异常类型: {type(e).__name__}")
            print(f"异常消息: '{str(e)}'")
            print(f"异常表示: {repr(e)}")
            print("\n堆栈跟踪:")
            traceback.print_exc()

            # 构建详细的错误消息
            error_msg = str(e) if str(e) else f"{type(e).__name__} (无错误消息)"
            if not str(e).strip():
                error_msg = f"{type(e).__name__}"

            # 返回错误状态
            return {
                StateKeys.ERROR: error_msg,
                StateKeys.AGENT_OUTPUT: f"抱歉，执行过程中发生错误: {error_msg}",
                StateKeys.NEXT: NodeNames.END,
            }

    def stream(
        self,
        user_input: str,
        config: dict[str, Any] | None = None,
        thread_id: str | None = None,
    ):
        """
        流式运行增强版 Agent Graph

        Args:
            user_input: 用户输入
            config: 可选的配置
            thread_id: 会话线程 ID

        Yields:
            中间状态和结果
        """
        print("=" * 70)
        print("🚀 流式运行增强版 RAGFlow Agent Graph")
        print("=" * 70)

        # 初始化状态
        initial_state = {
            StateKeys.USER_INPUT: user_input,
            "query_processed": False,
            "response_validated": False,
        }

        # 准备配置
        if config is None:
            config = {}

        # 如果有 checkpointer，添加 thread_id
        if self.checkpointer and thread_id:
            config["configurable"] = {
                "thread_id": thread_id,
            }

        # 异步生成器
        async def stream_async():
            async for event in self.graph.astream(initial_state, config):
                yield event

        # 返回异步生成器
        return stream_async()

    def get_graph_info(self) -> dict[str, Any]:
        """
        获取 Graph 信息

        Returns:
            Graph 的结构和元数据
        """
        return {
            "nodes": self.graph.nodes,
            "edges": self.graph.edges,
            "entry_point": self.graph.entry_point,
            "finish_point": self.graph.finish_point,
            "optimizations": {
                "query_preprocessing": True,
                "response_validation": True,
                "degradation_strategy": True,
            }
        }


# 便捷函数
async def create_enhanced_agent_graph(
    checkpointer: MemorySaver | None = None,
) -> EnhancedRagflowAgentGraph:
    """
    创建增强版 Agent Graph 实例

    Args:
        checkpointer: 可选的 Checkpointer

    Returns:
        EnhancedAgentGraph 实例
    """
    return EnhancedRagflowAgentGraph(checkpointer=checkpointer)


async def run_enhanced_agent(
    user_input: str,
    thread_id: str | None = None,
    checkpointer: MemorySaver | None = None,
) -> dict[str, Any]:
    """
    快捷运行增强版 Agent

    Args:
        user_input: 用户输入
        thread_id: 会话线程 ID
        checkpointer: 可选的 Checkpointer

    Returns:
        Agent 执行结果
    """
    graph = await create_enhanced_agent_graph(checkpointer)
    return await graph.run(user_input, thread_id=thread_id)


# 测试验证
async def main():
    print("=" * 70)
    print("🧪 增强版 Agent Graph 测试（Phase 2 优化集成）")
    print("=" * 70)

    # 创建增强版 Graph
    graph = await create_enhanced_agent_graph()

    # 测试查询
    test_queries = [
        "你好",  # 应该跳过检索
        "如何使用 Python?",  # 应该进行检索
        "谢谢",  # 应该跳过检索
    ]

    for query in test_queries:
        print(f"\n{'=' * 70}")
        print(f"测试查询: {query}")
        print('=' * 70)

        result = await graph.run(query)

        print(f"\n结果: {result.get(StateKeys.AGENT_OUTPUT, 'No output')[:100]}...")

    print("\n" + "=" * 70)
    print("✅ 增强版 Agent Graph 测试完成")
    print("=" * 70)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
