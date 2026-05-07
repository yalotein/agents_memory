"""
Agent Nodes - LangGraph 节点函数

Phase 1.2: 实现 LangGraph 的各个节点

这个文件实现了 LangGraph StateGraph 中使用的各个节点函数，
包括 Agent 节点、工具执行节点和路由节点。
"""

import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

from langchain_agent.agent_state import NodeNames, StateKeys
from langchain_agent.agent_tools import build_ragflow_langchain_tools, build_document_tools
from langchain_agent.config import get_settings
from langchain_agent.ragflow_mcp import RagflowMcpClient


async def agent_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    Agent 决策节点

    这个节点使用 LLM 来决定下一步要做什么：
    - 直接回答用户
    - 调用工具
    - 询问更多信息

    Args:
        state: 当前状态

    Returns:
        更新后的状态
    """
    print("🤖 Agent 节点执行中...")

    try:
        # 获取配置
        settings = get_settings()

        # 创建 LLM
        llm = ChatOpenAI(
            base_url=settings.openrouter_base_url,
            api_key=settings.openrouter_api_key,
            model=settings.openrouter_model,
            temperature=0,
        )

        # 构建工具列表（try-except 包装，如果失败则不使用工具）
        tools = []
        try:
            # 创建 RAGFlow MCP 客户端
            ragflow_client = RagflowMcpClient(
                mcp_url=settings.ragflow_mcp_url,
                timeout_seconds=10,
            )
            tools = await build_ragflow_langchain_tools(
                ragflow=ragflow_client,
                allow_destructive_tools=False,  # 默认不允许破坏性工具
            )
            print(f"  🔧 加载了 {len(tools)} 个 RAGFlow 工具")
        except Exception as tool_error:
            print(f"  ⚠️  RAGFlow 工具加载失败: {tool_error}")

        # Add document writing tools (always available)
        try:
            doc_tools = build_document_tools()
            tools.extend(doc_tools)
            print(f"  Loaded {len(doc_tools)} document tools (write_plan, write_learning)")
        except Exception as doc_error:
            print(f"  Warning: Document tools loading failed: {doc_error}")

        # 如果没有任何工具，直接回答
        if not tools:
            print(f"  ℹ️  没有可用工具，直接回答")

        # Build system prompt
        system_prompt = """You are an intelligent assistant that helps users answer questions and execute tasks.

## Available Tools

### Knowledge Base Tools
- ragflow_search: Search RAGFlow knowledge base
- ragflow_retrieval: Retrieve relevant documents
- Other RAGFlow tools...

### Document Management Tools
- write_plan: Write formulated plans to docs/plans/ folder
  Usage: Call this tool when user asks to formulate plans or proposals
  Parameters: title(title), content(content), tags(tags)

- write_learning: Write learned knowledge to docs/learning/ folder
  Usage: Call this tool when you learn new knowledge, summarize experience, or discover important information
  Parameters: topic(topic), content(content), source(source)

## Workflow

1. Understand user requirements
2. Select appropriate tools (if needed)
3. Execute tasks and analyze results
4. If plans are formulated or new knowledge learned, proactively record to documentation

Please select the most appropriate tool based on user questions, or answer directly (if no tools are needed).

When using tools, ensure:
1. Understand tool purpose and parameters
2. Provide correct parameter values
3. Analyze tool returned results
4. Provide clear answers based on results

If unsure, ask user for more information first."""

        # 构建消息列表
        messages = [SystemMessage(content=system_prompt)]
        messages.extend(state.get(StateKeys.MESSAGES, []))

        # 如果有新的用户输入，添加到消息列表
        if StateKeys.USER_INPUT in state:
            messages.append(HumanMessage(content=state[StateKeys.USER_INPUT]))

        # 调用 LLM（只在有工具时传递工具）
        try:
            if tools:
                response = await llm.ainvoke(messages, tools=tools)
            else:
                response = await llm.ainvoke(messages)
        except Exception as llm_error:
            print(f"  ⚠️  LLM 调用失败（带工具），尝试不带工具: {llm_error}")
            # 如果带工具调用失败，尝试不带工具
            response = await llm.ainvoke(messages)

        # 更新状态
        new_state = state.copy()
        new_state[StateKeys.MESSAGES] = state.get(StateKeys.MESSAGES, []) + [response]

        # 检查是否有工具调用
        if hasattr(response, 'tool_calls') and response.tool_calls:
            print(f"  📞 LLM 决定调用工具: {len(response.tool_calls)} 个")
            new_state[StateKeys.NEXT] = NodeNames.TOOLS
        else:
            print(f"  ✅ LLM 直接回答")
            new_state[StateKeys.NEXT] = NodeNames.END
            new_state[StateKeys.AGENT_OUTPUT] = response.content

        return new_state

    except Exception as e:
        print(f"  ❌ Agent 节点错误: {e}")
        import traceback
        traceback.print_exc()

        new_state = state.copy()
        new_state[StateKeys.ERROR] = str(e)
        new_state[StateKeys.NEXT] = NodeNames.END

        return new_state


async def tools_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    工具执行节点

    这个节点执行 LLM 选择的工具调用。

    Args:
        state: 当前状态

    Returns:
        更新后的状态（包含工具执行结果）
    """
    print("🔧 工具节点执行中...")

    try:
        # 获取配置
        settings = get_settings()

        # 构建工具列表
        # 创建 RAGFlow MCP 客户端
        ragflow_client = RagflowMcpClient(
            mcp_url=settings.ragflow_mcp_url,
            timeout_seconds=10,
        )
        tools = await build_ragflow_langchain_tools(
            ragflow=ragflow_client,
            allow_destructive_tools=False,  # 默认不允许破坏性工具
        )

        # 创建工具映射
        tools_map = {tool.name: tool for tool in tools}

        # 获取最后一条消息（应该包含工具调用）
        messages = state.get(StateKeys.MESSAGES, [])
        if not messages:
            raise ValueError("没有消息可以执行")

        last_message = messages[-1]

        if not hasattr(last_message, 'tool_calls') or not last_message.tool_calls:
            raise ValueError("最后一条消息没有工具调用")

        # 执行工具调用
        tool_results = []
        for tool_call in last_message.tool_calls:
            tool_name = tool_call.name
            tool_args = tool_call.args

            print(f"  📞 调用工具: {tool_name}")
            print(f"     参数: {tool_args}")

            if tool_name not in tools_map:
                raise ValueError(f"未找到工具: {tool_name}")

            tool = tools_map[tool_name]

            # 执行工具
            try:
                result = await tool.ainvoke(tool_args)
                print(f"  ✅ 工具执行成功")

                # 创建工具消息
                tool_message = ToolMessage(
                    content=str(result),
                    tool_call_id=tool_call.id,
                    name=tool_name,
                )

                tool_results.append(tool_message)

            except Exception as e:
                print(f"  ❌ 工具执行失败: {e}")
                # 创建错误消息
                tool_message = ToolMessage(
                    content=f"错误: {str(e)}",
                    tool_call_id=tool_call.id,
                    name=tool_name,
                )

                tool_results.append(tool_message)

        # 更新状态
        new_state = state.copy()
        new_state[StateKeys.MESSAGES] = messages + tool_results
        new_state[StateKeys.NEXT] = NodeNames.AGENT  # 回到 Agent 节点继续

        # 记录工具调用
        new_state[StateKeys.TOOL_CALLS_MADE] = state.get(StateKeys.TOOL_CALLS_MADE, [])
        for tool_call in last_message.tool_calls:
            new_state[StateKeys.TOOL_CALLS_MADE].append({
                "name": tool_call.name,
                "args": tool_call.args,
            })

        return new_state

    except Exception as e:
        print(f"  ❌ 工具节点错误: {e}")

        new_state = state.copy()
        new_state[StateKeys.ERROR] = str(e)
        new_state[StateKeys.NEXT] = NodeNames.AGENT  # 回到 Agent 节点

        return new_state


def router_node(state: dict[str, Any]) -> str:
    """
    路由节点

    根据当前状态决定下一步执行哪个节点。

    Args:
        state: 当前状态

    Returns:
        下一个节点的名称
    """
    next_node = state.get(StateKeys.NEXT, NodeNames.END)

    print(f"🔀 路由节点: {next_node}")

    return next_node


async def extract_user_input(state: dict[str, Any]) -> dict[str, Any]:
    """
    提取用户输入节点

    从请求中提取用户输入并初始化状态。

    Args:
        state: 包含用户输入的初始状态

    Returns:
        初始化后的状态
    """
    print("📝 提取用户输入...")

    user_input = state.get(StateKeys.USER_INPUT, "")

    new_state = {
        StateKeys.MESSAGES: [],
        StateKeys.NEXT: NodeNames.AGENT,
        StateKeys.USER_INPUT: user_input,
        StateKeys.AGENT_OUTPUT: "",
        StateKeys.TOOL_CALLS_MADE: [],
        StateKeys.ERROR: "",
    }

    print(f"  用户输入: {user_input[:100]}...")

    return new_state
