"""
Agent State 定义 - LangGraph 状态管理

Phase 1.2: 定义 Agent 的状态结构

这个文件定义了 LangGraph StateGraph 使用的状态结构，
用于管理 Agent 执行过程中的数据流。
"""

from typing import Annotated, Literal, TypedDict

from langchain_core.messages import BaseMessage
from typing_extensions import TypedDict


class AgentState(TypedDict):
    """
    Agent 状态定义

    这个类定义了 Agent 在执行过程中需要维护的所有状态。
    LangGraph 会根据这个定义来管理和传递状态。

    Attributes:
        messages: 对话历史消息列表
        next: 下一个要执行的节点名称
        user_input: 用户的原始输入
        agent_output: Agent 的输出结果
        tool_calls_made: 已调用的工具列表
        error: 执行过程中的错误信息
    """

    # 必需字段
    messages: list[BaseMessage]
    """对话历史消息列表"""

    # 可选字段
    next: str
    """下一个要执行的节点名称（如 "agent", "tools", "end"）"""

    user_input: str
    """用户的原始输入"""

    agent_output: str
    """Agent 的最终输出"""

    tool_calls_made: list[dict]
    """已调用的工具列表"""

    error: str
    """执行过程中的错误信息"""


# 为了类型提示，定义一个更严格的版本
class TypedAgentState(TypedDict, total=False):
    """
    类型化的 Agent 状态

    使用 Annotated 和 TypedDict 提供更好的类型提示和验证。
    """

    messages: Annotated[list[BaseMessage], "对话历史"]
    next: Annotated[str, "下一个节点"]
    user_input: Annotated[str, "用户输入"]
    agent_output: Annotated[str, "Agent 输出"]


# 节点名称常量
class NodeNames:
    """LangGraph 节点名称常量"""

    START = "start"
    """起始节点"""

    AGENT = "agent"
    """Agent 决策节点（LLM 选择工具）"""

    TOOLS = "tools"
    """工具执行节点"""

    END = "end"
    """结束节点"""

    ROUTER = "router"
    """路由节点（决定下一步）"""

    # Phase 2: 优化节点
    PREPROCESS = "preprocess_query"
    """查询预处理节点"""

    VALIDATE = "validate_response"
    """响应验证节点"""

    DEGRADATION = "degradation_strategy"
    """降级策略节点"""

    # Phase 3: 缓存节点
    CACHE_RETRIEVE = "cache_retrieve"
    """缓存检索节点"""

    RAGFLOW_RETRIEVE = "ragflow_retrieve"
    """RAGFlow 检索节点"""

    CACHE_STATS = "cache_stats"
    """缓存统计节点"""


# 状态键常量
class StateKeys:
    """状态键常量"""

    MESSAGES = "messages"
    """消息列表键"""

    NEXT = "next"
    """下一个节点键"""

    USER_INPUT = "user_input"
    """用户输入键"""

    AGENT_OUTPUT = "agent_output"
    """Agent 输出键"""

    TOOL_CALLS_MADE = "tool_calls_made"
    """工具调用记录键"""

    ERROR = "error"
    """错误信息键"""

    # 增强功能的状态键
    DATASET_IDS = "dataset_ids"
    """数据集 ID 列表键"""

    CHAT_HISTORY = "chat_history"
    """聊天历史键"""

    RETRIEVED_DOCS = "retrieved_docs"
    """检索到的文档键"""

    PREPROCESSED_QUERY = "preprocessed_query"
    """预处理后的查询键"""

    NEEDS_RETRIEVAL = "needs_retrieval"
    """是否需要检索键"""

    RESPONSE_VALIDATED = "response_validated"
    """响应是否验证通过键"""

    CACHE_HIT = "cache_hit"
    """缓存是否命中键"""
