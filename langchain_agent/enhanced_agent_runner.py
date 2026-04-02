"""
增强版 Agent 执行器 - 使用 LangGraph 替代 AgentExecutor

相比原始 agent_runner.py 的改进:
- 使用 LangGraph StateGraph 替代 AgentExecutor
- 集成 Checkpointer 支持断点续传
- 支持查询预处理、响应验证、降级策略
- 支持向量缓存（Phase 3）
- 更好的可观测性和调试能力

Input:
 - settings (Settings): 配置
 - memory (SupabaseRlsMemory): Supabase RLS memory
 - ragflow (RagflowMcpClient): MCP client
 - 单次调用输入:
   - jwt (str): Supabase access_token
   - session_id (str|None)
   - message (str)

Output:
 - run_agent_turn() -> {session_id, answer, trace?}

Why:
 - LangGraph 提供更好的状态管理和可观测性
 - 支持复杂的优化流程（预处理、验证、缓存）
 - 符合 LangChain 生态的最新最佳实践

References:
 - LangGraph docs - https://langchain-ai.github.io/langgraph/
 - Enhanced Phase 1-3 implementation
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from langchain_agent.agent_tools import build_ragflow_langchain_tools
from langchain_agent.checkpointer import create_checkpointer
from langchain_agent.config import Settings
from langchain_agent.enhanced_agent_graph import EnhancedRagflowAgentGraph
from langchain_agent.ragflow_mcp import RagflowMcpClient
from langchain_agent.supabase_memory import SupabaseRlsMemory


def _history_to_messages(rows: list[dict[str, Any]]) -> list[Any]:
    """
    将 Supabase 历史记录转换为 LangChain 消息格式
    """
    msgs: list[Any] = []
    for r in rows:
        role = str(r.get("role") or "").strip()
        content = str(r.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            msgs.append(HumanMessage(content=content))
        elif role == "assistant":
            msgs.append(AIMessage(content=content))
        elif role == "system":
            msgs.append(SystemMessage(content=content))
    return msgs


def _truncate_str(s: str, *, max_len: int = 4000) -> str:
    """截断长字符串用于调试存储"""
    try:
        if max_len > 0 and len(s) > max_len:
            return s[:max_len] + "…(truncated)"
    except Exception:
        pass
    return s


def _json_safe(x: Any) -> Any:
    """将任意对象转换为 JSON 可序列化结构"""
    if x is None or isinstance(x, (str, int, float, bool)):
        return x
    if isinstance(x, bytes):
        return _truncate_str(x.decode("utf-8", errors="replace"))
    if isinstance(x, (list, tuple)):
        return [_json_safe(i) for i in x]
    if isinstance(x, dict):
        out: dict[str, Any] = {}
        for k, v in x.items():
            out[str(k)] = _json_safe(v)
        return out

    # Generic objects
    if hasattr(x, "__dict__"):
        try:
            return _json_safe(vars(x))
        except Exception:
            pass

    return _truncate_str(str(x))


@dataclass(frozen=True)
class EnhancedTrueAgent:
    """
    增强版 Agent 执行器

    使用 LangGraph 替代 AgentExecutor，提供更强大的功能和更好的可观测性。

    Attributes:
        settings: 配置对象
        memory: Supabase RLS memory
        ragflow: RAGFlow MCP client
        use_cache: 是否启用向量缓存（Phase 3）
        use_postgres: 是否使用 PostgreSQL Checkpointer（False 则使用内存模式）

    Example:
        ```python
        agent = EnhancedTrueAgent(
            settings=settings,
            memory=memory,
            ragflow=ragflow,
            use_cache=True,
            use_postgres=True
        )
        result = await agent.run_agent_turn(
            jwt=token,
            session_id="session-123",
            message="如何使用 Python?"
        )
        ```
    """

    settings: Settings
    memory: SupabaseRlsMemory
    ragflow: RagflowMcpClient
    use_cache: bool = True
    use_postgres: bool = True

    def __post_init__(self):
        """初始化后创建 Graph 和 Checkpointer"""
        # 创建 Checkpointer
        checkpointer = create_checkpointer(use_postgres=self.use_postgres)

        # 创建增强 Graph
        object.__setattr__(
            self,
            "_graph",
            EnhancedRagflowAgentGraph(
                checkpointer=checkpointer,
                enable_cache=self.use_cache,
            ),
        )

    async def run_agent_turn(
        self,
        *,
        jwt: str,
        session_id: Optional[str],
        message: str,
        history_limit: int = 20,
        debug: bool = False,
    ) -> dict[str, Any]:
        """
        运行 Agent 对话轮次

        Args:
            jwt: Supabase JWT token
            session_id: 会话 ID（可选，首次对话时自动创建）
            message: 用户消息
            history_limit: 历史消息数量限制
            debug: 是否返回调试信息

        Returns:
            {
                "session_id": str,
                "answer": str,
                "trace": dict | None,  # 仅当 debug=True 时
                "cache_hit": bool,     # 缓存命中状态（Phase 3）
                "optimization": dict   # 优化信息（Phase 2）
            }
        """
        text = (message or "").strip()
        if not text:
            raise ValueError("message is required")

        # 创建或获取 session
        sid = session_id
        if not sid:
            sid = await self.memory.create_session(jwt=jwt, title=None)

        # 保存用户消息
        await self.memory.append_message(
            jwt=jwt, session_id=sid, role="user", content=text, metadata={}
        )

        # 获取历史消息
        history_rows = await self.memory.get_recent_messages(
            jwt=jwt, session_id=sid, limit=history_limit
        )
        chat_history = _history_to_messages(history_rows)

        # 运行增强 Graph
        result = await self._graph.run(
            query=text,
            thread_id=sid,
            dataset_ids=self.settings.ragflow_dataset_ids,
            chat_history=chat_history,
            ragflow_client=self.ragflow,
            debug=debug,
        )

        # 提取答案
        answer = result.get("agent_output", "").strip()

        # 构建返回结果
        response: dict[str, Any] = {
            "session_id": sid,
            "answer": answer,
            "cache_hit": result.get("cache_hit", False),
            "optimization": {
                "preprocessed": result.get("preprocessed_query", ""),
                "validated": result.get("response_validated", False),
            },
        }

        # 添加调试信息（如果启用）
        if debug:
            response["trace"] = {
                "retrieved_docs": result.get("retrieved_docs", []),
                "steps": result.get("steps", []),
                "state": _json_safe(result.get("state", {})),
            }

        # 保存助手消息
        await self.memory.append_message(
            jwt=jwt,
            session_id=sid,
            role="assistant",
            content=answer,
            metadata={
                "agent": {
                    "mode": "langgraph",
                    "cache_hit": response["cache_hit"],
                    "optimization": response["optimization"],
                    "trace": response.get("trace"),
                }
            },
        )

        return response

    async def get_thread_state(self, thread_id: str) -> dict[str, Any]:
        """
        获取线程的当前状态（用于调试）

        Args:
            thread_id: 线程 ID

        Returns:
            线程状态字典
        """
        return await self._graph.get_state(thread_id)

    async def list_thread_checkpoints(
        self, thread_id: str, limit: int = 10
    ) -> list[dict[str, Any]]:
        """
        列出线程的所有 Checkpoint

        Args:
            thread_id: 线程 ID
            limit: 返回的最大数量

        Returns:
            Checkpoint 列表
        """
        return await self._graph.list_checkpoints(thread_id, limit=limit)


# 便捷工厂函数
def create_enhanced_agent(
    settings: Settings,
    memory: SupabaseRlsMemory,
    ragflow: RagflowMcpClient,
    *,
    use_cache: bool = True,
    use_postgres: bool = True,
) -> EnhancedTrueAgent:
    """
    创建增强版 Agent 实例

    Args:
        settings: 配置对象
        memory: Supabase RLS memory
        ragflow: RAGFlow MCP client
        use_cache: 是否启用向量缓存
        use_postgres: 是否使用 PostgreSQL Checkpointer

    Returns:
        EnhancedTrueAgent 实例
    """
    return EnhancedTrueAgent(
        settings=settings,
        memory=memory,
        ragflow=ragflow,
        use_cache=use_cache,
        use_postgres=use_postgres,
    )


# 兼容层：提供与原始 TrueAgent 相同的接口
class TrueAgentV2(EnhancedTrueAgent):
    """
    TrueAgent V2 - 使用 LangGraph 的增强版本

    完全兼容原始 TrueAgent 接口，便于迁移。
    """

    pass  # 直接继承 EnhancedTrueAgent
