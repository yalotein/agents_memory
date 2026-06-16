"""
标题: ragflow MCP tool matrix test（逐个 tool 验证 + 记录）

Input:
  - 参数（环境变量）:
      - RAGFLOW_MCP_URL (str, optional, default="http://127.0.0.1:9382/mcp/"): MCP streamable-http 端点
      - RAGFLOW_MCP_TEST_DATASET_ID (str, optional): 指定 dataset_id；不提供则使用 list_datasets 的第一个
      - RAGFLOW_MCP_TEST_EMBEDDING_MODEL (str, optional): 若创建 dataset，显式指定 embedding_model（形如 "<model_name>@<provider>"）。
        - 默认不传：由后端使用 tenant 默认 embedding 配置。
      - RAGFLOW_MCP_TEST_WEB_AUTHORIZATION (str, optional): Web API (/v1/*) 的 Authorization 头原始值。
        - 若提供：会额外测试 `ragflow_web_*` 工具（如 create_kb/upload_documents 等）。
      - RAGFLOW_MCP_TEST_OUT_JSON (str, optional, default="ragflow/mcp_test/latest_tool_matrix.json"): 输出 JSON 路径
      - RAGFLOW_MCP_TEST_OUT_MD (str, optional, default="ragflow/mcp_test/latest_tool_matrix.md"): 输出 Markdown 路径
  - 上下文:
      - MCP server 已启动且可访问
      - ragflow backend 已启动且 MCP server base_url 指向它

Output:
  - 文件:
      - 输出 JSON：每个 tool 的调用参数、返回摘要、错误信息
      - 输出 Markdown：PASS/FAIL 汇总与关键证据
  - side effects:
      - 可能创建 dataset / 上传文档 / 写入 chunk（若相关 tool 可用）
  - errors:
      - 脚本本身尽量不抛异常；将错误记录到输出中并继续后续工具测试

Why:
  - 为 MCP 的“全量工具可运行性”提供可重复的回归矩阵，便于定位是单个 tool 失败还是整条链路失败。

References:
  - Model Context Protocol (MCP) - `https://modelcontextprotocol.io/`

Calls:
  - MCP tools: ragflow_*（按可用性逐个调用）
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


def _first_text(result: Any) -> str:
    if getattr(result, "content", None):
        for item in result.content:
            if getattr(item, "type", None) == "text":
                return (item.text or "").strip()
    return ""


def _has_resource_blob(result: Any) -> bool:
    if getattr(result, "content", None):
        for item in result.content:
            if getattr(item, "type", None) == "resource":
                res = getattr(item, "resource", None)
                if res and hasattr(res, "blob") and getattr(res, "blob"):
                    return True
    return False


def _safe_json_loads(s: str) -> dict | list | None:
    if not s:
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


async def _call(session: ClientSession, name: str, arguments: dict) -> dict:
    start = time.time()
    record: dict = {
        "tool": name,
        "arguments": arguments,
        "ok": False,
        "latency_ms": None,
        "text": None,
        "json": None,
        "has_blob": False,
        "is_error": None,
        "raw": None,
        "error": None,
    }
    try:
        res = await session.call_tool(name=name, arguments=arguments)
        record["latency_ms"] = int((time.time() - start) * 1000)
        record["raw"] = res.model_dump()
        record["is_error"] = bool(getattr(res, "isError", False))
        text = _first_text(res)
        record["text"] = text
        record["json"] = _safe_json_loads(text)
        record["has_blob"] = _has_resource_blob(res)
        record["ok"] = not record["is_error"]
    except Exception as e:
        record["latency_ms"] = int((time.time() - start) * 1000)
        record["error"] = repr(e)
    return record


def _write_file(path: str, content: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


async def main() -> None:
    mcp_url = os.environ.get("RAGFLOW_MCP_URL", "http://127.0.0.1:9382/mcp/").strip()
    fixed_dataset_id = os.environ.get("RAGFLOW_MCP_TEST_DATASET_ID", "").strip()
    embedding_model = os.environ.get("RAGFLOW_MCP_TEST_EMBEDDING_MODEL", "").strip()
    web_auth = os.environ.get("RAGFLOW_MCP_TEST_WEB_AUTHORIZATION", "").strip()
    out_json = os.environ.get("RAGFLOW_MCP_TEST_OUT_JSON", "ragflow/mcp_test/latest_tool_matrix.json").strip()
    out_md = os.environ.get("RAGFLOW_MCP_TEST_OUT_MD", "ragflow/mcp_test/latest_tool_matrix.md").strip()

    results: list[dict] = []
    context: dict = {"mcp_url": mcp_url, "ts": int(time.time())}

    async with streamablehttp_client(mcp_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool_names = [t.name for t in tools.tools]
            context["tools"] = tool_names

            # Pick dataset_id
            dataset_id = fixed_dataset_id
            if not dataset_id:
                rec = await _call(session, "ragflow_list_datasets", {"page": 1, "page_size": 30})
                results.append(rec)
                j = rec.get("json") if isinstance(rec.get("json"), dict) else None
                ids = [d.get("id") for d in (j.get("data") or [])] if j else []
                ids = [x for x in ids if isinstance(x, str) and x]
                dataset_id = ids[0] if ids else ""
            context["dataset_id"] = dataset_id

            # Basic dataset ops
            if "ragflow_create_dataset" in tool_names:
                name = f"mcp-matrix-{int(time.time())}"
                create_args: dict[str, Any] = {"name": name, "description": "created by mcp tool matrix test"}
                if embedding_model:
                    create_args["embedding_model"] = embedding_model
                results.append(await _call(session, "ragflow_create_dataset", create_args))
            if "ragflow_update_dataset" in tool_names and dataset_id:
                results.append(await _call(session, "ragflow_update_dataset", {"dataset_id": dataset_id, "patch": {"description": f"updated by mcp matrix at {int(time.time())}"}}))

            # List documents
            if "ragflow_list_documents" in tool_names and dataset_id:
                results.append(await _call(session, "ragflow_list_documents", {"dataset_id": dataset_id, "page": 1, "page_size": 10}))

            # Upload a file
            document_id = ""
            if "ragflow_upload_documents" in tool_names and dataset_id:
                with tempfile.NamedTemporaryFile("w", delete=False, prefix="ragflow-mcp-matrix-", suffix=".txt") as f:
                    f.write("hello from ragflow MCP tool matrix test\n")
                    f.flush()
                    local_path = f.name
                rec = await _call(session, "ragflow_upload_documents", {"dataset_id": dataset_id, "paths": [local_path]})
                results.append(rec)
                j = rec.get("json") if isinstance(rec.get("json"), dict) else None
                doc_list = (j.get("data") if j else None)
                if isinstance(doc_list, list) and doc_list and isinstance(doc_list[0], dict):
                    document_id = str(doc_list[0].get("id") or "").strip()
            context["document_id"] = document_id

            # Update document
            if "ragflow_update_document" in tool_names and dataset_id and document_id:
                results.append(await _call(session, "ragflow_update_document", {"dataset_id": dataset_id, "document_id": document_id, "patch": {"name": f"updated-{int(time.time())}.txt"}}))

            # Download document (does not require parsing)
            if "ragflow_download_document" in tool_names and dataset_id and document_id:
                results.append(await _call(session, "ragflow_download_document", {"dataset_id": dataset_id, "document_id": document_id}))

            # Parse/stop parsing
            if "ragflow_parse_documents" in tool_names and dataset_id and document_id:
                results.append(await _call(session, "ragflow_parse_documents", {"dataset_id": dataset_id, "document_ids": [document_id]}))
            if "ragflow_stop_parsing_documents" in tool_names and dataset_id and document_id:
                results.append(await _call(session, "ragflow_stop_parsing_documents", {"dataset_id": dataset_id, "document_ids": [document_id]}))

            # Chunk tools (may depend on embedding availability)
            if "ragflow_list_chunks" in tool_names and dataset_id and document_id:
                results.append(await _call(session, "ragflow_list_chunks", {"dataset_id": dataset_id, "document_id": document_id, "page": 1, "page_size": 5}))
            chunk_id = ""
            if "ragflow_add_chunk" in tool_names and dataset_id and document_id:
                rec = await _call(session, "ragflow_add_chunk", {"dataset_id": dataset_id, "document_id": document_id, "content": "test chunk from mcp matrix"})
                results.append(rec)
                j = rec.get("json") if isinstance(rec.get("json"), dict) else None
                # ragflow add_chunk returns {"data":{"chunk":{...}}} or similar
                try:
                    chunk_id = (((j.get("data") or {}).get("chunk") or {}).get("id") if j else "") or ""
                except Exception:
                    chunk_id = ""
            context["chunk_id"] = chunk_id
            if "ragflow_update_chunk" in tool_names and dataset_id and document_id and chunk_id:
                results.append(await _call(session, "ragflow_update_chunk", {"dataset_id": dataset_id, "document_id": document_id, "chunk_id": chunk_id, "patch": {"content": "updated chunk content"}}))
            if "ragflow_delete_chunks" in tool_names and dataset_id and document_id:
                # delete the single chunk if we have one; otherwise just record expected failure without confirm
                args = {"dataset_id": dataset_id, "document_id": document_id}
                if chunk_id:
                    args["chunk_ids"] = [chunk_id]
                results.append(await _call(session, "ragflow_delete_chunks", args))

            # Retrieval (typically requires parsed chunks)
            if "ragflow_retrieval" in tool_names and dataset_id:
                results.append(await _call(session, "ragflow_retrieval", {"dataset_ids": [dataset_id], "question": "What does this dataset contain?"}))

            # Chat assistant + session (http_api/sdk_api)
            chat_id = ""
            if "ragflow_create_chat_assistant" in tool_names:
                rec = await _call(session, "ragflow_create_chat_assistant", {"payload": {"name": f"mcp-matrix-chat-{int(time.time())}", "dataset_ids": []}})
                results.append(rec)
                j = rec.get("json") if isinstance(rec.get("json"), dict) else None
                if isinstance(j, dict):
                    chat_id = str((j.get("data") or {}).get("id") or "").strip()
            if "ragflow_list_chat_assistants" in tool_names:
                results.append(await _call(session, "ragflow_list_chat_assistants", {"page": 1, "page_size": 10}))

            session_id = ""
            if "ragflow_create_session_with_chat_assistant" in tool_names and chat_id:
                rec = await _call(session, "ragflow_create_session_with_chat_assistant", {"chat_id": chat_id, "payload": {"name": "valid_name"}})
                results.append(rec)
                j = rec.get("json") if isinstance(rec.get("json"), dict) else None
                if isinstance(j, dict):
                    session_id = str((j.get("data") or {}).get("id") or "").strip()
            if "ragflow_list_sessions_with_chat_assistant" in tool_names and chat_id:
                results.append(await _call(session, "ragflow_list_sessions_with_chat_assistant", {"chat_id": chat_id, "page": 1, "page_size": 10}))
            if "ragflow_update_session_with_chat_assistant" in tool_names and chat_id and session_id:
                results.append(await _call(session, "ragflow_update_session_with_chat_assistant", {"chat_id": chat_id, "session_id": session_id, "patch": {"name": "case insensitive"}}))

            # Web API tools (optional)
            if web_auth and "ragflow_web_create_kb" in tool_names:
                results.append(await _call(session, "ragflow_web_create_kb", {"authorization": web_auth, "payload": {"name": f"kb_{int(time.time())}"}}))

            # Destructive tools (expected disabled by default)
            if "ragflow_delete_documents" in tool_names and dataset_id:
                results.append(await _call(session, "ragflow_delete_documents", {"dataset_id": dataset_id, "document_ids": ([document_id] if document_id else []), "confirm": "DELETE_DOCUMENTS"}))
            if "ragflow_delete_datasets" in tool_names:
                results.append(await _call(session, "ragflow_delete_datasets", {"dataset_ids": ([dataset_id] if dataset_id else []), "confirm": "DELETE_DATASETS"}))

    # Write JSON
    payload = {"context": context, "results": results}
    _write_file(out_json, json.dumps(payload, ensure_ascii=False, indent=2, default=str))

    # Write MD summary
    lines: list[str] = []
    lines.append(f"## MCP Tool Matrix Test")
    lines.append("")
    lines.append(f"- **mcp_url**: `{context.get('mcp_url')}`")
    lines.append(f"- **dataset_id**: `{context.get('dataset_id')}`")
    lines.append(f"- **document_id**: `{context.get('document_id')}`")
    lines.append(f"- **chunk_id**: `{context.get('chunk_id')}`")
    lines.append("")
    lines.append("### Results")
    lines.append("")
    for r in results:
        status = "PASS" if r.get("ok") else "FAIL"
        lines.append(f"- **{r.get('tool')}**: {status} ({r.get('latency_ms')}ms)")
        if r.get("error"):
            lines.append(f"  - error: `{r.get('error')}`")
        elif r.get("is_error"):
            # show first line of text
            t = (r.get('text') or '').replace('\n', ' ')
            lines.append(f"  - isError: true")
            lines.append(f"  - text: `{t[:240]}`")
        else:
            t = (r.get('text') or '').replace('\n', ' ')
            if t:
                lines.append(f"  - text: `{t[:240]}`")
            if r.get("has_blob"):
                lines.append("  - embedded_blob: yes")
    lines.append("")
    lines.append("### Raw JSON output")
    lines.append("")
    lines.append(f"- `{out_json}`")
    _write_file(out_md, "\n".join(lines) + "\n")


if __name__ == "__main__":
    from anyio import run

    run(main)

