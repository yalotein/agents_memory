"""
标题: 固定链路（LCEL）- history -> ragflow_sessions_ask -> 写回 memory

Input:
 - memory (SupabaseRlsMemory)
 - ragflow (RagflowMcpClient)
 - default_dataset_ids (list[str])

Output:
 - Runnable 可 `ainvoke()`：{session_id, answer, reference, raw}

Why:
 - 提供一个“稳定、可控”的简化路径（/chat），与真 Agent（/agent）并存。

References:
 - LangChain LCEL - https://python.langchain.com/docs/concepts/lcel/

Calls:
 - SupabaseRlsMemory
 - RagflowMcpClient.call_tool_json
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableLambda

from .ragflow_mcp import RagflowMcpClient
from .supabase_memory import SupabaseRlsMemory


def _format_history_as_text(messages: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for m in messages:
        role = str(m.get("role") or "").strip()
        content = str(m.get("content") or "").strip()
        if not role or not content:
            continue
        if role == "user":
            lines.append(f"User: {content}")
        elif role == "assistant":
            lines.append(f"Assistant: {content}")
        elif role == "system":
            lines.append(f"System: {content}")
        else:
            lines.append(f"{role}: {content}")
    return "\n".join(lines).strip()


def build_chat_chain(*, memory: SupabaseRlsMemory, ragflow: RagflowMcpClient, default_dataset_ids: list[str]) -> RunnableLambda:
    ds_default = [str(x).strip() for x in (default_dataset_ids or []) if str(x).strip()]
    if not ds_default:
        raise ValueError("default_dataset_ids must be non-empty")

    async def _run(inputs: dict[str, Any]) -> dict[str, Any]:
        jwt = str(inputs.get("jwt") or "").strip()
        session_id = (str(inputs.get("session_id")).strip() if inputs.get("session_id") else None)
        message = str(inputs.get("message") or "").strip()
        history_limit = int(inputs.get("history_limit") or 20)
        dataset_ids_in = inputs.get("dataset_ids")

        if not message:
            raise ValueError("message is required")

        dataset_ids = ds_default
        if isinstance(dataset_ids_in, list) and dataset_ids_in:
            dataset_ids = [str(x).strip() for x in dataset_ids_in if str(x).strip()] or ds_default

        if not session_id:
            session_id = await memory.create_session(jwt=jwt, title=None)

        await memory.append_message(jwt=jwt, session_id=session_id, role="user", content=message, metadata={"dataset_ids": dataset_ids})
        history = await memory.get_recent_messages(jwt=jwt, session_id=session_id, limit=history_limit)
        history_text = _format_history_as_text(history)
        question = (
            f"Conversation history:\n{history_text}\n\nCurrent user question:\n{message}".strip()
            if history_text
            else message
        )

        raw = await ragflow.call_tool_json(name="ragflow_sessions_ask", arguments={"question": question, "dataset_ids": dataset_ids})
        data = raw.get("data") if isinstance(raw, dict) else None
        answer = ""
        reference: list[Any] = []
        if isinstance(data, dict):
            answer = str(data.get("answer") or "").strip()
            if isinstance(data.get("reference"), list):
                reference = data["reference"]

        await memory.append_message(
            jwt=jwt,
            session_id=session_id,
            role="assistant",
            content=answer,
            metadata={"dataset_ids": dataset_ids, "ragflow": {"raw": raw}},
        )
        return {"session_id": session_id, "answer": answer, "reference": reference, "raw": raw}

    # RunnableLambda in this version requires `func`; provide a dummy sync func.
    return RunnableLambda(lambda _: None, afunc=_run)

