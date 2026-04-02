"""
Agent Graph - LangGraph StateGraph 工作流

Phase 1.2: 创建 LangGraph StateGraph

这个文件创建了完整的 LangGraph 工作流，包括：
- StateGraph 定义
- 节点连接
- 条件边
- Checkpointer 集成

增强版（含 Phase 2 优化）请参见: enhanced_agent_graph.py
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


class RagflowAgentGraph:
    """
    RAGFlow Agent Graph - LangGraph StateGraph 实现

    这个类封装了完整的 LangGraph 工作流，替代原有的 AgentExecutor。

    主要特性:
    - StateGraph 工作流
    - Checkpoint 支持（用于状态持久化和恢复）
    - Agent 循环（自动决定是否需要调用工具）
    - 错误处理和重试

    Example:
        ```python
        graph = RagflowAgentGraph()
        result = await graph.run(user_input="查询文档")
        ```
    """

    def __init__(self, checkpointer: MemorySaver | None = None):
        """
        初始化 Agent Graph

        Args:
            checkpointer: 可选的 Checkpointer（用于状态持久化）
        """
        self.checkpointer = checkpointer
        self.graph = self._build_graph()

    def _build_graph(self) -> StateGraph:
        """
        构建 LangGraph StateGraph

        Returns:
            构建好的 StateGraph
        """
        print("🏗️  构建 LangGraph StateGraph...")

        # 定义状态结构
        # 使用 TypedDict 来明确定义状态结构
        from typing import TypedDict

        class GraphState(TypedDict):
            messages: list
            next: str
            user_input: str
            agent_output: str
            tool_calls_made: list
            error: str

        # 创建 StateGraph
        workflow = StateGraph(GraphState)

        # 添加节点
        workflow.add_node("extract_input", extract_user_input)
        workflow.add_node(NodeNames.AGENT, agent_node)
        workflow.add_node(NodeNames.TOOLS, tools_node)
        workflow.add_node("router", router_node)

        # 设置入口点
        workflow.set_entry_point("extract_input")

        # 添加边
        workflow.add_edge("extract_input", "router")
        workflow.add_edge(NodeNames.AGENT, "router")
        workflow.add_edge(NodeNames.TOOLS, "router")

        # 添加条件边（路由）
        workflow.add_conditional_edges(
            "router",
            router_node,  # 使用 router_node 作为路由函数
            {
                NodeNames.AGENT: NodeNames.AGENT,
                NodeNames.TOOLS: NodeNames.TOOLS,
                NodeNames.END: END,
            },
        )

        print("✅ LangGraph StateGraph 构建完成")

        # Compile the graph (required for invoke/ainvoke)
        compiled_graph = workflow.compile(checkpointer=self.checkpointer)
        return compiled_graph

    async def run(
        self,
        user_input: str,
        config: dict[str, Any] | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """
        运行 Agent Graph

        Args:
            user_input: 用户输入
            config: 可选的配置
            thread_id: 会话线程 ID（用于 Checkpoint）

        Returns:
            Agent 执行结果
        """
        print("=" * 70)
        print("🚀 运行 RAGFlow Agent Graph")
        print("=" * 70)
        print(f"用户输入: {user_input[:100]}...")

        # 初始化状态
        initial_state = {
            StateKeys.USER_INPUT: user_input,
        }

        # 准备配置
        if config is None:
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
            print("✅ Agent 执行完成")
            print("=" * 70)

            # 输出结果
            if StateKeys.AGENT_OUTPUT in result:
                print(f"\n📝 Agent 输出:")
                print(f"{result[StateKeys.AGENT_OUTPUT]}")

            if StateKeys.TOOL_CALLS_MADE in result and result[StateKeys.TOOL_CALLS_MADE]:
                print(f"\n🔧 工具调用: {len(result[StateKeys.TOOL_CALLS_MADE])} 次")

            return result

        except Exception as e:
            print(f"\n❌ Agent 执行失败: {e}")

            # 返回错误状态
            return {
                StateKeys.ERROR: str(e),
                StateKeys.AGENT_OUTPUT: f"抱歉，执行过程中发生错误: {str(e)}",
                StateKeys.NEXT: NodeNames.END,
            }

    def stream(
        self,
        user_input: str,
        config: dict[str, Any] | None = None,
        thread_id: str | None = None,
    ):
        """
        流式运行 Agent Graph

        Args:
            user_input: 用户输入
            config: 可选的配置
            thread_id: 会话线程 ID

        Yields:
            中间状态和结果
        """
        print("=" * 70)
        print("🚀 流式运行 RAGFlow Agent Graph")
        print("=" * 70)

        # 初始化状态
        initial_state = {
            StateKeys.USER_INPUT: user_input,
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
        }


# 便捷函数
async def create_agent_graph(
    checkpointer: MemorySaver | None = None,
) -> RagflowAgentGraph:
    """
    创建 Agent Graph 实例

    Args:
        checkpointer: 可选的 Checkpointer

    Returns:
        AgentGraph 实例
    """
    return RagflowAgentGraph(checkpointer=checkpointer)


async def run_agent(
    user_input: str,
    thread_id: str | None = None,
    checkpointer: MemorySaver | None = None,
) -> dict[str, Any]:
    """
    快捷运行 Agent

    Args:
        user_input: 用户输入
        thread_id: 会话线程 ID
        checkpointer: 可选的 Checkpointer

    Returns:
        Agent 执行结果
    """
    graph = await create_agent_graph(checkpointer)
    return await graph.run(user_input, thread_id=thread_id)
