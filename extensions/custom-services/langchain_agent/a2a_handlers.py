"""
A2A 请求处理器 - 处理来自其他 Agent 的 A2A 调用

Input:
 - request: A2ARequest - A2A 请求对象

Output:
 - Dict[str, Any] - 处理结果数据

Why:
 - 让其他 Agent 可以调用 RAGFlow Agent 的能力
 - 提供知识库查询、RAG 对话、语义搜索等功能

References:
 - A2A 模型: extensions/a2a/models.py
 - Enhanced Agent: enhanced_agent_runner.py
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from extensions.a2a.models import A2ARequest
from langchain_agent.enhanced_agent_runner import EnhancedTrueAgent
from langchain_agent.ragflow_mcp import RagflowMcpClient

logger = logging.getLogger(__name__)


# 全局 Agent 实例，将在 init_a2a_handlers 中设置
_agent_instance: EnhancedTrueAgent | None = None
_ragflow_client: RagflowMcpClient | None = None


def init_a2a_handlers(
    agent: EnhancedTrueAgent,
    ragflow: RagflowMcpClient
) -> None:
    """初始化 A2A Handlers

    Args:
        agent: EnhancedTrueAgent 实例
        ragflow: RagflowMcpClient 实例
    """
    global _agent_instance, _ragflow_client
    _agent_instance = agent
    _ragflow_client = ragflow
    logger.info("A2A handlers initialized")


def _ensure_initialized() -> None:
    """确保 A2A Handlers 已初始化"""
    if _agent_instance is None:
        raise RuntimeError("A2A handlers not initialized. Call init_a2a_handlers() first.")
    if _ragflow_client is None:
        raise RuntimeError("RAGFlow client not initialized. Call init_a2a_handlers() first.")


async def handle_query_knowledge(request: A2ARequest) -> Dict[str, Any]:
    """处理知识库查询请求

    Args:
        request: A2A 请求，params 应包含:
            - query (str): 查询内容
            - dataset_ids (List[str], optional): 数据集 ID 列表
            - limit (int, optional): 返回结果数量限制

    Returns:
        {
            "query": str,
            "answer": str,
            "sources": List[Dict],
            "tool_used": str
        }
    """
    _ensure_initialized()

    query = request.params.get("query", "").strip()
    if not query:
        raise ValueError("params.query is required")

    dataset_ids = request.params.get("dataset_ids", [])
    limit = request.params.get("limit", 5)

    logger.info(f"A2A: query_knowledge - query={query[:50]}... limit={limit}")

    try:
        # 使用 RAGFlow MCP 进行知识检索
        tool_name = "ragflow_retrieval_tool"
        arguments = {
            "query": query,
            "top_k": limit,
        }

        if dataset_ids:
            arguments["dataset_ids"] = dataset_ids

        payload = await _ragflow_client.call_tool(name=tool_name, arguments=arguments)

        # 解析结果
        results = payload.get("results", [])
        answer = payload.get("answer", "")

        if not answer and results:
            # 如果没有直接答案，从结果中生成
            answer = f"找到 {len(results)} 条相关结果：\n" + "\n".join([
                f"- {r.get('content', '')[:100]}..." for r in results[:3]
            ])

        return {
            "query": query,
            "answer": answer,
            "sources": results,
            "tool_used": tool_name,
            "result_count": len(results),
        }

    except Exception as e:
        logger.error(f"A2A: query_knowledge failed - {e}", exc_info=True)
        raise


async def handle_rag_chat(request: A2ARequest) -> Dict[str, Any]:
    """处理 RAG 对话请求

    Args:
        request: A2A 请求，params 应包含:
            - message (str): 用户消息
            - session_id (str, optional): 会话 ID
            - history_limit (int, optional): 历史消息数量限制

    Returns:
        {
            "session_id": str,
            "answer": str,
            "cache_hit": bool,
            "optimization": Dict
        }
    """
    _ensure_initialized()

    message = request.params.get("message", "").strip()
    if not message:
        raise ValueError("params.message is required")

    session_id = request.params.get("session_id")
    history_limit = request.params.get("history_limit", 20)
    debug = request.params.get("debug", False)

    # 从 context 获取 JWT token（如果有）
    context = request.context or {}
    jwt = context.get("jwt", "")

    if not jwt:
        # 如果没有提供 JWT，使用默认的测试 token
        logger.warning("A2A: rag_chat - no JWT provided, using default")
        jwt = _agent_instance.settings.supabase_anon_key or ""

    logger.info(f"A2A: rag_chat - message={message[:50]}... session_id={session_id}")

    try:
        result = await _agent_instance.run_agent_turn(
            jwt=jwt,
            session_id=session_id,
            message=message,
            history_limit=history_limit,
            debug=debug,
        )

        return {
            "session_id": result["session_id"],
            "answer": result["answer"],
            "cache_hit": result.get("cache_hit", False),
            "optimization": result.get("optimization", {}),
        }

    except Exception as e:
        logger.error(f"A2A: rag_chat failed - {e}", exc_info=True)
        raise


async def handle_semantic_search(request: A2ARequest) -> Dict[str, Any]:
    """处理语义搜索请求

    Args:
        request: A2A 请求，params 应包含:
            - query (str): 搜索查询
            - dataset_ids (List[str], optional): 数据集 ID 列表
            - limit (int, optional): 返回结果数量限制

    Returns:
        {
            "query": str,
            "results": List[Dict],
            "result_count": int
        }
    """
    _ensure_initialized()

    query = request.params.get("query", "").strip()
    if not query:
        raise ValueError("params.query is required")

    dataset_ids = request.params.get("dataset_ids", [])
    limit = request.params.get("limit", 10)

    logger.info(f"A2A: semantic_search - query={query[:50]}... limit={limit}")

    try:
        # 使用 RAGFlow MCP 进行语义搜索
        tool_name = "ragflow_semantic_search"
        arguments = {
            "query": query,
            "top_k": limit,
        }

        if dataset_ids:
            arguments["dataset_ids"] = dataset_ids

        payload = await _ragflow_client.call_tool(name=tool_name, arguments=arguments)

        results = payload.get("results", [])

        return {
            "query": query,
            "results": results,
            "result_count": len(results),
        }

    except Exception as e:
        logger.error(f"A2A: semantic_search failed - {e}", exc_info=True)
        raise


async def handle_get_session_history(request: A2ARequest) -> Dict[str, Any]:
    """获取会话历史记录

    Args:
        request: A2A 请求，params 应包含:
            - session_id (str): 会话 ID
            - limit (int, optional): 返回消息数量限制

    Returns:
        {
            "session_id": str,
            "messages": List[Dict],
            "message_count": int
        }
    """
    _ensure_initialized()

    session_id = request.params.get("session_id")
    if not session_id:
        raise ValueError("params.session_id is required")

    limit = request.params.get("limit", 20)

    # 从 context 获取 JWT token
    context = request.context or {}
    jwt = context.get("jwt", "")
    if not jwt:
        jwt = _agent_instance.settings.supabase_anon_key or ""

    logger.info(f"A2A: get_session_history - session_id={session_id} limit={limit}")

    try:
        messages = await _agent_instance.memory.get_recent_messages(
            jwt=jwt,
            session_id=session_id,
            limit=limit,
        )

        return {
            "session_id": session_id,
            "messages": messages,
            "message_count": len(messages),
        }

    except Exception as e:
        logger.error(f"A2A: get_session_history failed - {e}", exc_info=True)
        raise


async def handle_health_check(request: A2ARequest) -> Dict[str, Any]:
    """健康检查处理器

    Returns:
        {
            "status": str,
            "agent_type": str,
            "capabilities": List[str]
        }
    """
    _ensure_initialized()

    return {
        "status": "healthy",
        "agent_type": "ragflow_agent",
        "capabilities": list(A2A_HANDLERS.keys()),
        "ragflow_connected": _ragflow_client is not None,
    }


async def handle_list_mcp_tools(request: A2ARequest) -> Dict[str, Any]:
    """列出所有可用的 RAGFlow MCP 工具

    Returns:
        {
            "tools": List[Dict],
            "tool_count": int
        }
    """
    _ensure_initialized()

    try:
        tools = await _ragflow_client.list_tools()
        return {
            "tools": tools,
            "tool_count": len(tools),
        }
    except Exception as e:
        logger.error(f"A2A: list_mcp_tools failed - {e}", exc_info=True)
        raise


async def handle_call_mcp_tool(request: A2ARequest) -> Dict[str, Any]:
    """通用 RAGFlow MCP 工具调用处理器

    可以调用任意 RAGFlow MCP 工具，无需为每个工具单独写 Handler

    Args:
        request: A2A 请求，params 应包含:
            - tool_name (str): MCP 工具名称
            - arguments (Dict): 工具参数

    Returns:
        MCP 工具调用的原始返回结果

    Examples:
        # 调用 ragflow_list_datasets
        {
            "tool_name": "ragflow_list_datasets",
            "arguments": {"page": 1, "page_size": 10}
        }

        # 调用 ragflow_web_search
        {
            "tool_name": "ragflow_web_search",
            "arguments": {"query": "Python"}
        }

        # 调用 ragflow_doc_add
        {
            "tool_name": "ragflow_doc_add",
            "arguments": {"dataset_ids": ["dataset1"], "name": "doc.pdf", "url": "..."}
        }
    """
    _ensure_initialized()

    tool_name = request.params.get("tool_name", "").strip()
    if not tool_name:
        raise ValueError("params.tool_name is required")

    arguments = request.params.get("arguments")
    if not isinstance(arguments, dict):
        raise ValueError("params.arguments must be a dict")

    logger.info(f"A2A: call_mcp_tool - tool_name={tool_name}")

    try:
        payload = await _ragflow_client.call_tool(name=tool_name, arguments=arguments)
        return payload
    except Exception as e:
        logger.error(f"A2A: call_mcp_tool failed - {e}", exc_info=True)
        raise


async def handle_write_plan(request: A2ARequest) -> Dict[str, Any]:
    """写计划到 docs/plans/ 文件夹

    Args:
        request: A2A 请求，params 应包含:
            - title (str): 计划标题
            - content (str): 计划内容（Markdown 格式）
            - tags (str, optional): 标签，逗号分隔

    Returns:
        {
            "file_path": str,
            "status": str
        }
    """
    title = request.params.get("title", "").strip()
    content = request.params.get("content", "").strip()
    tags = request.params.get("tags", "")

    if not title:
        raise ValueError("params.title is required")
    if not content:
        raise ValueError("params.content is required")

    from .agent_tools import write_plan_impl

    result = await write_plan_impl(title=title, content=content, tags=tags)

    return {
        "result": result,
        "title": title,
        "tags": tags,
    }


async def handle_write_learning(request: A2ARequest) -> Dict[str, Any]:
    """写学习笔记到 docs/learning/ 文件夹

    Args:
        request: A2A 请求，params 应包含:
            - topic (str): 学习主题
            - content (str): 学习内容（Markdown 格式）
            - source (str, optional): 知识来源

    Returns:
        {
            "result": str,
            "topic": str
        }
    """
    topic = request.params.get("topic", "").strip()
    content = request.params.get("content", "").strip()
    source = request.params.get("source", "a2a_agent")

    if not topic:
        raise ValueError("params.topic is required")
    if not content:
        raise ValueError("params.content is required")

    from .agent_tools import write_learning_impl

    result = await write_learning_impl(topic=topic, content=content, source=source)

    return {
        "result": result,
        "topic": topic,
    }


# Handler 映射表
A2A_HANDLERS = {
    # === 知识库相关 ===
    "query_knowledge": handle_query_knowledge,
    "rag_chat": handle_rag_chat,
    "semantic_search": handle_semantic_search,
    "get_session_history": handle_get_session_history,

    # === 通用 MCP 工具调用 ===
    "list_mcp_tools": handle_list_mcp_tools,
    "call_mcp_tool": handle_call_mcp_tool,

    # === 文档写入 ===
    "write_plan": handle_write_plan,
    "write_learning": handle_write_learning,

    # === 系统相关 ===
    "health_check": handle_health_check,
}


def get_handler(action: str):
    """获取指定 action 的处理器

    Args:
        action: 动作名称

    Returns:
        处理函数或 None
    """
    return A2A_HANDLERS.get(action)


def list_actions() -> list[str]:
    """列出所有支持的 A2A Actions"""
    return list(A2A_HANDLERS.keys())
