"""
标题: ragflow MCP integration test（端到端工具回归）

Input:
  - 参数（通过环境变量）:
      - RAGFLOW_MCP_URL (str, optional, default="http://localhost:9382/mcp/"): MCP streamable-http 端点
      - RAGFLOW_MCP_TEST_WEB_AUTHORIZATION (str, optional): Web API Authorization header value（用于 annotation 测试）
      - RAGFLOW_MCP_TEST_CREATE_DATASET (str, optional, default="true"): 是否创建独立测试 dataset（推荐 true）
      - RAGFLOW_MCP_TEST_DATASET_ID (str, optional): 若不创建 dataset，则使用指定 dataset_id
      - RAGFLOW_MCP_TEST_EMBEDDING_MODEL (str, optional): 若创建 dataset，显式指定 embedding_model（形如 "<model_name>@<provider>"）。
        - 默认不传：交给后端使用 tenant 默认 embedding 配置（更贴近真实部署）。
      - RAGFLOW_MCP_TEST_TIMEOUT_SECONDS (int, optional, default=180): 等待 parse 完成的超时
      - RAGFLOW_MCP_TEST_CLEANUP (str, optional, default="false"): 是否尝试清理（需要 MCP server 允许 destructive tools）
      - RAGFLOW_MCP_TEST_SKIP_ANNOTATIONS (str, optional, default="false"): 是否跳过 annotation 测试（如果没有 web_auth）
  - 上下文:
      - 需要 ragflow backend 已启动并可从 MCP server 访问（base_url 指向 ragflow 后端）
      - 需要 MCP server 已启动（streamable-http: `/mcp`）

Output:
  - stdout:
      - tool 清单校验结果
      - dataset / document / chunks / retrieval / chat_assistant / session / download 的关键回执
  - side effects:
      - 网络请求：MCP list_tools / call_tool
      - 若开启 cleanup：可能触发 ragflow delete（不可逆）
  - errors:
      - RuntimeError: 任一关键 tool 不可用、返回不可解析、或 parse 超时

Why:
  - "全部包装成 MCP"后必须能一键验证各工具链路可运行，避免手工点击/前端依赖。
  - 测试逻辑与 ragflow/test/testcases/test_http_api 完全一致，只是走 MCP 接口而非直接调用后端 route。
  - Annotation 测试需要 Web API Authorization（通过 /v1/user/login 获取），如果未提供则跳过。

References:
  - Model Context Protocol (MCP) - `https://modelcontextprotocol.io/`

Calls:
  - MCP tools:
      - ragflow_create_dataset
      - ragflow_list_datasets
      - ragflow_upload_documents
      - ragflow_parse_documents
      - ragflow_list_documents
      - ragflow_list_chunks
      - ragflow_add_chunk
      - ragflow_update_chunk
      - ragflow_retrieval
      - ragflow_download_document
      - ragflow_create_chat_assistant
      - ragflow_list_chat_assistants
      - ragflow_create_session_with_chat_assistant
      - ragflow_list_sessions_with_chat_assistant
      - ragflow_update_session_with_chat_assistant
      - (optional) ragflow_web_create_annotation / ragflow_web_list_annotations / ragflow_web_update_annotation / ragflow_web_delete_annotation
      - (optional) ragflow_delete_documents / ragflow_delete_datasets

Example:
  - 运行:
      - RAGFLOW_MCP_URL=http://localhost:9382/mcp/ python ragflow/mcp/client/integration_test.py
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

import anyio
import requests
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


def _get_test_file_paths() -> list[str]:
    """
    标题: 获取集成测试用的四种文件路径（test_files）

    Input:
      - 参数: 无
      - 上下文:
          - 本脚本路径: `ragflow/mcp/client/integration_test.py`
          - 测试文件目录: `<Projects>/test_files/`
      - 依赖:
          - 文件系统可读

    Output:
      - return (list[str]): 4 个绝对路径，顺序固定：csv/png/pdf/docx
      - errors:
          - RuntimeError: 任一测试文件不存在

    Why:
      - 保持测试逻辑不变（上传/解析/检索/下载/annotation 仍是同一条链路），仅替换“临时创建 txt 文件”为“复用固定测试样例文件”。

    References:
      - pathlib.Path - `https://docs.python.org/3/library/pathlib.html`

    Calls:
      - Path.exists: 校验文件存在
      - Path.resolve: 生成绝对路径

    Example:
      - 输出: ["/home/.../test_files/csv.csv", "/home/.../test_files/figure.png", ...]
    """
    # File: <Projects>/ragflow/mcp/client/integration_test.py
    projects_dir = Path(__file__).resolve().parents[3]  # <Projects> (sibling of `ragflow/` and `test_files/`)
    test_files_dir = projects_dir / "test_files"
    names = ("csv.csv", "figure.png", "pdf.pdf", "word.docx")
    paths = [(test_files_dir / n).resolve() for n in names]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise RuntimeError(f"Missing test files in {test_files_dir}: {missing}")
    return [str(p) for p in paths]


def _parse_bool_env(key: str, default: bool) -> bool:
    v = os.environ.get(key, str(default)).strip().lower()
    return v in ("1", "true", "yes", "on")


def _extract_json_text(result: Any) -> dict:
    # result is a CallToolResult; we rely on the first TextContent being JSON.
    text = ""
    if getattr(result, "content", None):
        for item in result.content:
            if getattr(item, "type", None) == "text":
                text = (item.text or "").strip()
                break
    if not text:
        raise RuntimeError(f"Empty text content: {getattr(result, 'model_dump', lambda: result)()}")
    try:
        return json.loads(text)
    except Exception as e:
        raise RuntimeError(f"Non-JSON text content: {text[:200]}... ({e})") from e


def _find_embedded_blob(result: Any) -> tuple[str, dict] | None:
    if not getattr(result, "content", None):
        return None
    for item in result.content:
        if getattr(item, "type", None) == "resource":
            res = getattr(item, "resource", None)
            meta = getattr(item, "meta", None) or {}
            if res and hasattr(res, "blob"):
                return res.blob, meta
    return None


def _write_file(path: str, content: str) -> None:
    """
    标题: 写入测试输出文件（mcp_test 目录）

    Input:
      - 参数:
          - path (str, required): 输出文件路径
          - content (str, required): 文件内容（UTF-8）
      - 上下文:
          - 运行机器可写入文件系统

    Output:
      - side effects:
          - fs: 创建父目录并写入文件
      - errors:
          - OSError: 无权限/磁盘错误

    Why:
      - 集成测试需要可审计的落盘证据（便于回归、对比与定位失败）。

    Calls:
      - Path.mkdir: 创建父目录
      - Path.write_text: 写文件

    Example:
      - 输入: path="ragflow/mcp_test/latest_integration.md", content="..." -> 输出: 文件写入成功
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def _extract_auth_header(resp: requests.Response) -> str:
    """
    标题: 从 Web API 响应中提取 Authorization token

    Input:
      - 参数:
          - resp (requests.Response, required): /v1/user/login 或 /v1/user/register 的响应

    Output:
      - return (str): Authorization 头值；若不存在返回空字符串

    Why:
      - RAGFlow Web API 的登录/注册通过响应头返回 token（而不是 body），与前端实现对齐。

    Calls:
      - requests.Response.headers.get
    """
    return (resp.headers.get("authorization") or resp.headers.get("Authorization") or "").strip()


def _web_encrypt_password(password: str) -> str:
    """
    标题: 生成 Web API 登录/注册所需的加密密码（RSA + Base64）

    Input:
      - 参数:
          - password (str, required, non-empty): 明文密码
      - 依赖:
          - `api.utils.crypt.crypt`：与前端一致的加密实现（读取 conf/public.pem）

    Output:
      - return (str): 加密后的字符串，可直接作为 /v1/user/login|register 的 password 字段
      - errors:
          - RuntimeError: 密码为空或加密失败

    Why:
      - 后端 `api.utils.crypt.decrypt()` 要求前端先按固定公钥加密，再提交。

    References:
      - `ragflow/knowledge/frontend-vue/src/lib/crypto.ts#rsaEncryptPassword`
      - `ragflow/api/utils/crypt.py#crypt`
    """
    pw = (password or "").strip()
    if not pw:
        raise RuntimeError("password is required")
    # Import lazily to avoid import side effects when not needed.
    from api.utils.crypt import crypt as _crypt  # type: ignore

    return _crypt(pw)


def _get_or_create_web_authorization(*, web_base_url: str, email: str | None = None, password: str | None = None) -> str:
    """
    标题: 获取用于 annotation 测试的 Web Authorization token（必要时自动注册/登录）

    Input:
      - 参数:
          - web_base_url (str, required): RAGFlow Web API base url，例如 "http://127.0.0.1:9380"
          - email (str|None, optional): 指定登录邮箱；不提供则生成随机测试邮箱
          - password (str|None, optional): 指定登录密码；不提供则生成随机密码
      - 上下文:
          - 后端允许登录；若允许注册则会自动注册测试用户

    Output:
      - return (str): Web API Authorization header value（直接放到 header 的 Authorization）
      - side effects:
          - 网络请求: POST /v1/user/register（可选）/ POST /v1/user/login
      - errors:
          - RuntimeError: 注册关闭且无法登录获取 token

    Why:
      - annotation MCP tools 走 Web API（/v1/document/annotations），必须提供 Authorization。
      - 将“获取 token”内置到集成测试，避免手工复制 localStorage。

    Calls:
      - `_web_encrypt_password`: 生成后端可解密的密码字段
      - `requests.post`: 调用 /v1/user/register 与 /v1/user/login

    Example:
      - 输入: web_base_url="http://127.0.0.1:9380" -> 输出: "158a1dbeba3711f0bb69ac1f6b488f57"
    """
    base = (web_base_url or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("web_base_url is required")

    ts = int(time.time())
    test_email = (email or "").strip() or f"mcp-integration-{ts}-{secrets.token_hex(4)}@example.com"
    test_password = (password or "").strip() or f"mcp-test-{secrets.token_hex(8)}"
    enc = _web_encrypt_password(test_password)

    # 1) Try register (best effort; may be disabled).
    reg_url = f"{base}/v1/user/register"
    try:
        reg_resp = requests.post(
            reg_url,
            json={"nickname": f"mcp_{ts}", "email": test_email, "password": enc},
            timeout=15,
        )
        token = _extract_auth_header(reg_resp)
        if token:
            return token
    except Exception:
        # ignore and fallback to login
        pass

    # 2) Login (works if user exists; required when registration disabled).
    login_url = f"{base}/v1/user/login"
    login_resp = requests.post(login_url, json={"email": test_email, "password": enc}, timeout=15)
    token = _extract_auth_header(login_resp)
    if token:
        return token

    # best-effort error message
    body = ""
    try:
        body = (login_resp.text or "")[:300]
    except Exception:
        body = ""
    raise RuntimeError(
        "Failed to obtain Web Authorization for annotation tests. "
        "Either registration is disabled or credentials are invalid. "
        f"email={test_email} status={getattr(login_resp, 'status_code', None)} body={body}"
    )


async def main() -> None:
    mcp_url = os.environ.get("RAGFLOW_MCP_URL", "http://localhost:9382/mcp/").strip()
    web_base_url = os.environ.get("RAGFLOW_WEB_BASE_URL", "http://127.0.0.1:9380").strip()
    web_auth = os.environ.get("RAGFLOW_MCP_TEST_WEB_AUTHORIZATION", "").strip()
    web_email = os.environ.get("RAGFLOW_MCP_TEST_WEB_EMAIL", "").strip()
    web_password = os.environ.get("RAGFLOW_MCP_TEST_WEB_PASSWORD", "").strip()
    create_dataset = _parse_bool_env("RAGFLOW_MCP_TEST_CREATE_DATASET", True)
    fixed_dataset_id = os.environ.get("RAGFLOW_MCP_TEST_DATASET_ID", "").strip()
    embedding_model = os.environ.get("RAGFLOW_MCP_TEST_EMBEDDING_MODEL", "").strip()
    timeout_seconds = int(os.environ.get("RAGFLOW_MCP_TEST_TIMEOUT_SECONDS", "180").strip() or "180")
    cleanup = _parse_bool_env("RAGFLOW_MCP_TEST_CLEANUP", False)
    skip_annotations = _parse_bool_env("RAGFLOW_MCP_TEST_SKIP_ANNOTATIONS", False)
    out_json = os.environ.get("RAGFLOW_MCP_TEST_OUT_JSON", "ragflow/mcp_test/latest_integration.json").strip()
    out_md = os.environ.get("RAGFLOW_MCP_TEST_OUT_MD", "ragflow/mcp_test/latest_integration.md").strip()

    test_file_paths = _get_test_file_paths()

    # Result recorder
    context: dict[str, Any] = {
        "mcp_url": mcp_url,
        "web_base_url": web_base_url,
        "ts": int(time.time()),
        "create_dataset": create_dataset,
        "fixed_dataset_id": fixed_dataset_id,
        "cleanup": cleanup,
        "skip_annotations": skip_annotations,
        "test_files": test_file_paths,
    }
    records: list[dict[str, Any]] = []

    def _rec(*, name: str, ok: bool, latency_ms: int | None = None, detail: Any | None = None, error: str | None = None) -> None:
        records.append(
            {
                "name": name,
                "ok": ok,
                "latency_ms": latency_ms,
                "detail": detail,
                "error": error,
            }
        )

    required_tools = {
        "ragflow_list_datasets",
        "ragflow_list_documents",
        "ragflow_upload_documents",
        "ragflow_update_document",
        "ragflow_parse_documents",
        "ragflow_list_chunks",
        "ragflow_add_chunk",
        "ragflow_update_chunk",
        "ragflow_retrieval",
        "ragflow_download_document",
        "ragflow_create_chat_assistant",
        "ragflow_list_chat_assistants",
        "ragflow_create_session_with_chat_assistant",
        "ragflow_list_sessions_with_chat_assistant",
        "ragflow_update_session_with_chat_assistant",
    }
    if create_dataset:
        required_tools.add("ragflow_create_dataset")
    if cleanup:
        required_tools.update({"ragflow_delete_documents", "ragflow_delete_datasets"})
    # Always attempt to run annotation tests unless explicitly skipped. We will auto-get web_auth.
    if not skip_annotations:
        required_tools.update(
            {
                # Web doc pre-req (create/upload) to ensure doc ownership matches web_auth user
                "ragflow_web_create_kb",
                "ragflow_web_upload_documents",
                # Generic CRUD
                "ragflow_web_create_annotation",
                "ragflow_web_list_annotations",
                "ragflow_web_update_annotation",
                "ragflow_web_delete_annotation",
                # Comment/highlight convenience tools (must be present after wrapping)
                "ragflow_web_create_highlight_annotation",
                "ragflow_web_create_comment_annotation",
            }
        )

    try:
        if not skip_annotations and not web_auth:
            t0 = time.time()
            web_auth = _get_or_create_web_authorization(
                web_base_url=web_base_url,
                email=(web_email or None),
                password=(web_password or None),
            )
            _rec(name="web_get_or_create_authorization", ok=True, latency_ms=int((time.time() - t0) * 1000), detail={"has_token": bool(web_auth)})
            context["web_auth_obtained"] = True
        else:
            context["web_auth_obtained"] = bool(web_auth)

        async with streamablehttp_client(mcp_url) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                t0 = time.time()
                tools = await session.list_tools()
                tool_names = {t.name for t in tools.tools}
                context["tools_count"] = len(tool_names)
                missing = sorted(required_tools - tool_names)
                if missing:
                    _rec(name="mcp_list_tools", ok=False, latency_ms=int((time.time() - t0) * 1000), detail={"missing": missing})
                    raise RuntimeError(f"Missing required MCP tools: {missing}")
                _rec(name="mcp_list_tools", ok=True, latency_ms=int((time.time() - t0) * 1000), detail={"tools_count": len(tool_names)})
                print("[ok] tools available:", sorted(required_tools))

                dataset_id = fixed_dataset_id
                if create_dataset:
                    name = f"mcp-integration-{int(time.time())}"
                    create_args: dict[str, Any] = {"name": name, "description": "created by mcp integration test"}
                    if embedding_model:
                        create_args["embedding_model"] = embedding_model
                    t1 = time.time()
                    created = await session.call_tool(name="ragflow_create_dataset", arguments=create_args)
                    created_json = _extract_json_text(created)
                    dataset_id = ((created_json.get("data") or {}).get("id") if isinstance(created_json.get("data"), dict) else "") or ""
                    _rec(name="ragflow_create_dataset", ok=bool(dataset_id), latency_ms=int((time.time() - t1) * 1000), detail=created_json)
                    if not dataset_id:
                        raise RuntimeError(f"Failed to extract dataset_id from create_dataset: {created_json}")
                    print("[ok] created dataset:", dataset_id)

                if not dataset_id:
                    t1 = time.time()
                    datasets = await session.call_tool(name="ragflow_list_datasets", arguments={"page": 1, "page_size": 30})
                    datasets_json = _extract_json_text(datasets)
                    ids = [d.get("id") for d in (datasets_json.get("data") or []) if isinstance(d, dict) and d.get("id")]
                    _rec(name="ragflow_list_datasets", ok=bool(ids), latency_ms=int((time.time() - t1) * 1000), detail=datasets_json)
                    if not ids:
                        raise RuntimeError(
                            "No datasets found and dataset creation disabled. Provide RAGFLOW_MCP_TEST_DATASET_ID or enable creation."
                        )
                    dataset_id = ids[0]
                    print("[ok] using existing dataset:", dataset_id)
                context["dataset_id"] = dataset_id

                uploaded_document_ids: list[str] = []

                for test_file in test_file_paths:
                    context["test_file"] = test_file

                    # Upload document (matching test_file_management_within_dataset/test_upload_documents.py)
                    t1 = time.time()
                    uploaded = await session.call_tool(name="ragflow_upload_documents", arguments={"dataset_id": dataset_id, "paths": [test_file]})
                    uploaded_json = _extract_json_text(uploaded)
                    docs = uploaded_json.get("data") or []
                    if not isinstance(docs, list) or not docs:
                        _rec(
                            name="ragflow_upload_documents",
                            ok=False,
                            latency_ms=int((time.time() - t1) * 1000),
                            detail={"test_file": test_file, "json": uploaded_json},
                        )
                        raise RuntimeError(f"Upload returned no documents: {uploaded_json}")
                    document_id = str(docs[0].get("id") or "").strip()
                    _rec(
                        name="ragflow_upload_documents",
                        ok=bool(document_id),
                        latency_ms=int((time.time() - t1) * 1000),
                        detail={"test_file": test_file, "json": uploaded_json},
                    )
                    if not document_id:
                        raise RuntimeError(f"Failed to extract document_id from upload: {uploaded_json}")
                    uploaded_document_ids.append(document_id)
                    context["document_id"] = document_id
                    context["document_ids"] = uploaded_document_ids
                    print("[ok] uploaded document:", document_id, "file:", Path(test_file).name)

                    # List documents (matching test_file_management_within_dataset/test_list_documents.py)
                    t1 = time.time()
                    listed = await session.call_tool(
                        name="ragflow_list_documents",
                        arguments={"dataset_id": dataset_id, "document_id": document_id, "page": 1, "page_size": 10},
                    )
                    listed_json = _extract_json_text(listed)
                    data = listed_json.get("data") or {}
                    docs_list = data.get("docs") if isinstance(data, dict) else None
                    ok_list = isinstance(docs_list, list) and bool(docs_list)
                    _rec(name="ragflow_list_documents", ok=ok_list, latency_ms=int((time.time() - t1) * 1000), detail=listed_json)
                    if not ok_list:
                        raise RuntimeError(f"List documents failed: {listed_json}")
                    print("[ok] listed documents, count:", len(docs_list))

                    # Some ragflow deployments may auto-start parsing on upload; handle both cases:
                    listed0 = await session.call_tool(
                        name="ragflow_list_documents",
                        arguments={"dataset_id": dataset_id, "document_id": document_id, "page": 1, "page_size": 10},
                    )
                    listed0_json = _extract_json_text(listed0)
                    data0 = listed0_json.get("data") or {}
                    docs0 = data0.get("docs") if isinstance(data0, dict) else None
                    run0 = (docs0[0].get("run") if isinstance(docs0, list) and docs0 else None)
                    if run0 != "RUNNING":
                        t1 = time.time()
                        parsed = await session.call_tool(name="ragflow_parse_documents", arguments={"dataset_id": dataset_id, "document_ids": [document_id]})
                        parsed_json = _extract_json_text(parsed)
                        _rec(name="ragflow_parse_documents", ok=True, latency_ms=int((time.time() - t1) * 1000), detail=parsed_json)
                        print("[ok] parse started")
                    else:
                        print("[ok] parse already running (auto-run on upload)")

                    # Poll until DONE or timeout.
                    deadline = time.time() + max(10, timeout_seconds)
                    last_state = None
                    last_doc: dict[str, Any] | None = None
                    last_listed_json: dict[str, Any] | None = None
                    while time.time() < deadline:
                        listed = await session.call_tool(
                            name="ragflow_list_documents",
                            arguments={"dataset_id": dataset_id, "document_id": document_id, "page": 1, "page_size": 10},
                        )
                        listed_json = _extract_json_text(listed)
                        last_listed_json = listed_json
                        data = listed_json.get("data") or {}
                        docs = data.get("docs") if isinstance(data, dict) else None
                        if isinstance(docs, list) and docs:
                            doc0 = docs[0] if isinstance(docs[0], dict) else None
                            if isinstance(doc0, dict):
                                last_doc = doc0
                                last_state = doc0.get("run") or doc0.get("progress")
                                if doc0.get("run") == "DONE":
                                    break
                            else:
                                last_state = None
                        await anyio.sleep(2)

                    if last_state != "DONE":
                        # Record the last observable state for auditing/debugging.
                        _rec(
                            name="ragflow_parse_poll_final",
                            ok=False,
                            detail={
                                "test_file": test_file,
                                "dataset_id": dataset_id,
                                "document_id": document_id,
                                "last_state": last_state,
                                "last_doc": last_doc,
                                "last_listed_json": last_listed_json,
                            },
                        )
                        run_state = (last_doc or {}).get("run") if isinstance(last_doc, dict) else None
                        progress = (last_doc or {}).get("progress") if isinstance(last_doc, dict) else None
                        progress_msg = (last_doc or {}).get("progress_msg") if isinstance(last_doc, dict) else None
                        raise RuntimeError(
                            f"Parse not DONE after {timeout_seconds}s. "
                            f"last_state={last_state} run={run_state} progress={progress} progress_msg={progress_msg}"
                        )
                    print("[ok] parse done")

                    # List chunks (matching test_chunk_management_within_dataset/test_list_chunks.py)
                    t1 = time.time()
                    chunks_listed = await session.call_tool(
                        name="ragflow_list_chunks",
                        arguments={"dataset_id": dataset_id, "document_id": document_id, "page": 1, "page_size": 30},
                    )
                    chunks_listed_json = _extract_json_text(chunks_listed)
                    _rec(name="ragflow_list_chunks", ok=True, latency_ms=int((time.time() - t1) * 1000), detail=chunks_listed_json)
                    chunks_data = chunks_listed_json.get("data") or {}
                    doc_info = chunks_data.get("doc") if isinstance(chunks_data, dict) else None
                    if doc_info:
                        chunk_count = doc_info.get("chunk_count", 0)
                        print("[ok] listed chunks, count:", chunk_count)

                    # Add chunk (matching test_chunk_management_within_dataset/test_add_chunk.py)
                    chunk_content = "chunk test 0"
                    t1 = time.time()
                    added_chunk = await session.call_tool(
                        name="ragflow_add_chunk",
                        arguments={"dataset_id": dataset_id, "document_id": document_id, "content": chunk_content},
                    )
                    added_chunk_json = _extract_json_text(added_chunk)
                    chunk_data = added_chunk_json.get("data") or {}
                    chunk = chunk_data.get("chunk") if isinstance(chunk_data, dict) else None
                    chunk_id = str((chunk or {}).get("id") or "").strip() if isinstance(chunk, dict) else ""
                    _rec(name="ragflow_add_chunk", ok=bool(chunk_id), latency_ms=int((time.time() - t1) * 1000), detail=added_chunk_json)
                    if not chunk_id:
                        raise RuntimeError(f"Failed to add chunk: {added_chunk_json}")
                    context["chunk_id"] = chunk_id
                    print("[ok] added chunk:", chunk_id)

                    # List chunks again to verify the chunk was added
                    chunks_listed2 = await session.call_tool(
                        name="ragflow_list_chunks",
                        arguments={"dataset_id": dataset_id, "document_id": document_id, "page": 1, "page_size": 30},
                    )
                    chunks_listed2_json = _extract_json_text(chunks_listed2)
                    chunks_data2 = chunks_listed2_json.get("data") or {}
                    doc_info2 = chunks_data2.get("doc") if isinstance(chunks_data2, dict) else None
                    if doc_info2:
                        chunk_count2 = doc_info2.get("chunk_count", 0)
                        print("[ok] listed chunks after add, count:", chunk_count2)

                    # Update chunk (matching test_chunk_management_within_dataset/test_update_chunk.py)
                    t1 = time.time()
                    updated_chunk = await session.call_tool(
                        name="ragflow_update_chunk",
                        arguments={
                            "dataset_id": dataset_id,
                            "document_id": document_id,
                            "chunk_id": chunk_id,
                            "patch": {"content": "chunk test 0 updated"},
                        },
                    )
                    updated_chunk_json = _extract_json_text(updated_chunk)
                    ok_uc = updated_chunk_json.get("code") in (0, "0", None)
                    _rec(name="ragflow_update_chunk", ok=ok_uc, latency_ms=int((time.time() - t1) * 1000), detail=updated_chunk_json)
                    if not ok_uc:
                        raise RuntimeError(f"Update chunk failed: {updated_chunk_json}")
                    print("[ok] updated chunk")

                    # Retrieval chunks (matching test_chunk_management_within_dataset/test_retrieval_chunks.py)
                    t1 = time.time()
                    retrieved = await session.call_tool(
                        name="ragflow_retrieval",
                        arguments={"question": "chunk", "dataset_ids": [dataset_id]},
                    )
                    retrieved_json = _extract_json_text(retrieved)
                    ok_ret = retrieved_json.get("code") in (0, "0", None)
                    _rec(name="ragflow_retrieval", ok=ok_ret, latency_ms=int((time.time() - t1) * 1000), detail=retrieved_json)
                    if not ok_ret:
                        raise RuntimeError(f"Retrieval failed: {retrieved_json}")
                    # NOTE:
                    # - Some MCP tools return the raw RAGFlow JSON shape: {"code":0,"data":{"chunks":[...]}}
                    # - Our `ragflow_retrieval` MCP tool returns a simplified shape: {"chunks":[...], "pagination":..., "query_info":...}
                    # Support both to keep the test stable across implementations.
                    retrieved_chunks = None
                    retrieved_data = retrieved_json.get("data") if isinstance(retrieved_json, dict) else None
                    if isinstance(retrieved_data, dict):
                        retrieved_chunks = retrieved_data.get("chunks")
                    if retrieved_chunks is None and isinstance(retrieved_json, dict):
                        retrieved_chunks = retrieved_json.get("chunks")
                    if not isinstance(retrieved_chunks, list):
                        raise RuntimeError(f"Retrieval returned unexpected chunks shape: {retrieved_json}")
                    print("[ok] retrieved chunks, count:", len(retrieved_chunks))

                    # Update document (matching test_file_management_within_dataset/test_update_document.py)
                    updated_name = f"{Path(test_file).stem}_updated{Path(test_file).suffix}"
                    t1 = time.time()
                    updated_doc = await session.call_tool(
                        name="ragflow_update_document",
                        arguments={
                            "dataset_id": dataset_id,
                            "document_id": document_id,
                            "patch": {"name": updated_name},
                        },
                    )
                    updated_doc_json = _extract_json_text(updated_doc)
                    ok_ud = updated_doc_json.get("code") in (0, "0", None)
                    _rec(name="ragflow_update_document", ok=ok_ud, latency_ms=int((time.time() - t1) * 1000), detail=updated_doc_json)
                    if not ok_ud:
                        raise RuntimeError(f"Update document failed: {updated_doc_json}")
                    print("[ok] updated document")

                    # Download document (matching test_file_management_within_dataset/test_download_document.py)
                    t1 = time.time()
                    downloaded = await session.call_tool(
                        name="ragflow_download_document",
                        arguments={"dataset_id": dataset_id, "document_id": document_id},
                    )
                    dl_json = _extract_json_text(downloaded)
                    blob = _find_embedded_blob(downloaded)
                    ok_dl = bool(blob and blob[0])
                    _rec(
                        name="ragflow_download_document",
                        ok=ok_dl,
                        latency_ms=int((time.time() - t1) * 1000),
                        detail={"json": dl_json, "has_blob": bool(blob), "meta": (blob[1] if blob else None)},
                    )
                    if not blob:
                        raise RuntimeError(f"Download did not return embedded blob: {downloaded.model_dump()}")
                    blob_b64, meta = blob
                    if not blob_b64:
                        raise RuntimeError("Download embedded blob is empty")
                    print("[ok] downloaded document, size:", len(blob_b64))

                    # Create chat assistant (matching test_chat_assistant_management/test_create_chat_assistant.py)
                    chat_assistant_payload = {"name": f"test_chat_assistant_{int(time.time())}", "dataset_ids": [dataset_id]}
                    t1 = time.time()
                    created_chat = await session.call_tool(name="ragflow_create_chat_assistant", arguments={"payload": chat_assistant_payload})
                    created_chat_json = _extract_json_text(created_chat)
                    chat_data = created_chat_json.get("data") or {}
                    chat_assistant_id = str(chat_data.get("id") or "").strip() if isinstance(chat_data, dict) else ""
                    _rec(
                        name="ragflow_create_chat_assistant",
                        ok=bool(chat_assistant_id),
                        latency_ms=int((time.time() - t1) * 1000),
                        detail={"test_file": test_file, "json": created_chat_json},
                    )
                    if not chat_assistant_id:
                        raise RuntimeError(f"Failed to extract chat_assistant_id from create_chat_assistant: {created_chat_json}")
                    context["chat_assistant_id"] = chat_assistant_id
                    print("[ok] created chat assistant:", chat_assistant_id)

                    # List chat assistants (matching test_chat_assistant_management/test_list_chat_assistants.py)
                    t1 = time.time()
                    listed_chats = await session.call_tool(name="ragflow_list_chat_assistants", arguments={"page": 1, "page_size": 30})
                    listed_chats_json = _extract_json_text(listed_chats)
                    _rec(name="ragflow_list_chat_assistants", ok=True, latency_ms=int((time.time() - t1) * 1000), detail=listed_chats_json)
                    print("[ok] listed chat assistants")

                    # Create session with chat assistant (matching test_session_management/test_create_session_with_chat_assistant.py)
                    session_payload = {"name": f"test_session_{int(time.time())}"}
                    t1 = time.time()
                    created_session = await session.call_tool(
                        name="ragflow_create_session_with_chat_assistant",
                        arguments={"chat_id": chat_assistant_id, "payload": session_payload},
                    )
                    created_session_json = _extract_json_text(created_session)
                    session_data = created_session_json.get("data") or {}
                    session_id = str(session_data.get("id") or "").strip() if isinstance(session_data, dict) else ""
                    _rec(
                        name="ragflow_create_session_with_chat_assistant",
                        ok=bool(session_id),
                        latency_ms=int((time.time() - t1) * 1000),
                        detail={"test_file": test_file, "json": created_session_json},
                    )
                    if not session_id:
                        raise RuntimeError(f"Failed to extract session_id from create_session: {created_session_json}")
                    context["session_id"] = session_id
                    print("[ok] created session:", session_id)

                    # List sessions with chat assistant (matching test_session_management/test_list_sessions_with_chat_assistant.py)
                    t1 = time.time()
                    listed_sessions = await session.call_tool(
                        name="ragflow_list_sessions_with_chat_assistant",
                        arguments={"chat_id": chat_assistant_id, "page": 1, "page_size": 30},
                    )
                    listed_sessions_json = _extract_json_text(listed_sessions)
                    _rec(name="ragflow_list_sessions_with_chat_assistant", ok=True, latency_ms=int((time.time() - t1) * 1000), detail=listed_sessions_json)
                    print("[ok] listed sessions")

                    # Update session with chat assistant (matching test_session_management/test_update_session_with_chat_assistant.py)
                    t1 = time.time()
                    updated_session = await session.call_tool(
                        name="ragflow_update_session_with_chat_assistant",
                        arguments={
                            "chat_id": chat_assistant_id,
                            "session_id": session_id,
                            "patch": {"name": f"test_session_updated_{int(time.time())}"},
                        },
                    )
                    updated_session_json = _extract_json_text(updated_session)
                    ok_us = updated_session_json.get("code") in (0, "0", None)
                    _rec(name="ragflow_update_session_with_chat_assistant", ok=ok_us, latency_ms=int((time.time() - t1) * 1000), detail=updated_session_json)
                    if not ok_us:
                        raise RuntimeError(f"Update session failed: {updated_session_json}")
                    print("[ok] updated session")

                    # Ask a question (sessions_ask) - testing the chat-like behavior
                    t1 = time.time()
                    asked = await session.call_tool(
                        name="ragflow_sessions_ask",
                        arguments={"dataset_ids": [dataset_id], "question": "summarize the file"},
                    )
                    asked_json = _extract_json_text(asked)
                    answer = ((asked_json.get("data") or {}).get("answer") if isinstance(asked_json.get("data"), dict) else "") or ""
                    ok_ask = bool(str(answer).strip())
                    _rec(name="ragflow_sessions_ask", ok=ok_ask, latency_ms=int((time.time() - t1) * 1000), detail={"answer_len": len(answer), "json": asked_json})
                    if not ok_ask:
                        raise RuntimeError(f"Ask returned empty answer: {asked_json}")
                    print("[ok] summarize answer length:", len(answer))

                    # Annotation tests (highlight + comment)
                    if not skip_annotations:
                        if not web_auth:
                            raise RuntimeError("Missing web_auth for annotation tests (auto login failed).")

                        # Create a dedicated KB + document under the web user, so annotations won't fail
                        # due to tenant/user mismatch with `/api/v1/*` dataset documents.
                        t1 = time.time()
                        kb_name = f"mcp-anno-{int(time.time())}"
                        kb_created = await session.call_tool(
                            name="ragflow_web_create_kb",
                            arguments={"authorization": web_auth, "payload": {"name": kb_name}},
                        )
                        kb_created_json = _extract_json_text(kb_created)
                        kb_data = kb_created_json.get("data")
                        kb_id = ""
                        if isinstance(kb_data, dict):
                            kb_id = str(kb_data.get("id") or kb_data.get("kb_id") or "").strip()
                        elif isinstance(kb_data, str):
                            kb_id = kb_data.strip()
                        _rec(
                            name="ragflow_web_create_kb",
                            ok=bool(kb_id),
                            latency_ms=int((time.time() - t1) * 1000),
                            detail=kb_created_json,
                        )
                        if not kb_id:
                            raise RuntimeError(f"Failed to create web kb for annotations: {kb_created_json}")

                        t1 = time.time()
                        web_uploaded = await session.call_tool(
                            name="ragflow_web_upload_documents",
                            arguments={"authorization": web_auth, "payload": {"kb_id": kb_id}, "paths": [test_file]},
                        )
                        web_uploaded_json = _extract_json_text(web_uploaded)
                        web_docs = web_uploaded_json.get("data") or []
                        anno_doc_id = ""
                        if isinstance(web_docs, list) and web_docs and isinstance(web_docs[0], dict):
                            anno_doc_id = str(web_docs[0].get("id") or "").strip()
                        _rec(
                            name="ragflow_web_upload_documents",
                            ok=bool(anno_doc_id),
                            latency_ms=int((time.time() - t1) * 1000),
                            detail={"test_file": test_file, "json": web_uploaded_json},
                        )
                        if not anno_doc_id:
                            raise RuntimeError(f"Failed to upload web document for annotations: {web_uploaded_json}")

                        # Create highlight annotation (preferred tool)
                        t1 = time.time()
                        ann_hl = await session.call_tool(
                            name="ragflow_web_create_highlight_annotation",
                            arguments={
                                "authorization": web_auth,
                                "doc_id": anno_doc_id,
                                "text": "highlight by mcp integration test",
                                "color": "#ffeb3b",
                                "page": 1,
                                "positions": [[0, 0, 0, 0, 0]],
                            },
                        )
                        ann_hl_json = _extract_json_text(ann_hl)
                        ann_hl_id = str(((ann_hl_json.get("data") or {}).get("id") if isinstance(ann_hl_json.get("data"), dict) else "") or "").strip()
                        _rec(name="ragflow_web_create_highlight_annotation", ok=bool(ann_hl_id), latency_ms=int((time.time() - t1) * 1000), detail=ann_hl_json)
                        if not ann_hl_id:
                            raise RuntimeError(f"Failed to create highlight annotation: {ann_hl_json}")
                        print("[ok] highlight annotation created:", ann_hl_id)

                        # Create comment annotation (preferred tool)
                        t1 = time.time()
                        ann_cmt = await session.call_tool(
                            name="ragflow_web_create_comment_annotation",
                            arguments={
                                "authorization": web_auth,
                                "doc_id": anno_doc_id,
                                "content": "comment by mcp integration test",
                                "page": 1,
                                "positions": [[0, 0, 0, 0, 0]],
                            },
                        )
                        ann_cmt_json = _extract_json_text(ann_cmt)
                        ann_cmt_id = str(((ann_cmt_json.get("data") or {}).get("id") if isinstance(ann_cmt_json.get("data"), dict) else "") or "").strip()
                        _rec(name="ragflow_web_create_comment_annotation", ok=bool(ann_cmt_id), latency_ms=int((time.time() - t1) * 1000), detail=ann_cmt_json)
                        if not ann_cmt_id:
                            raise RuntimeError(f"Failed to create comment annotation: {ann_cmt_json}")
                        print("[ok] comment annotation created:", ann_cmt_id)

                        # List annotations
                        # NOTE: docStore (ES) may not be immediately searchable after insert due to refresh interval.
                        # Retry briefly to avoid flaky tests.
                        ann_list_json = None
                        anns = None
                        ok_list_ann = False
                        t1 = time.time()
                        for _attempt in range(6):
                            ann_list = await session.call_tool(
                                name="ragflow_web_list_annotations",
                                arguments={"authorization": web_auth, "params": {"doc_id": anno_doc_id, "page": 1, "page_size": 50}},
                            )
                            ann_list_json = _extract_json_text(ann_list)
                            data = ann_list_json.get("data") if isinstance(ann_list_json, dict) else None
                            anns = (data or {}).get("annotations") if isinstance(data, dict) else None
                            ok_list_ann = isinstance(anns, list) and len(anns) >= 2
                            if ok_list_ann:
                                break
                            await anyio.sleep(1)
                        _rec(
                            name="ragflow_web_list_annotations",
                            ok=ok_list_ann,
                            latency_ms=int((time.time() - t1) * 1000),
                            detail=ann_list_json,
                        )
                        if not ok_list_ann:
                            raise RuntimeError(f"Annotation list unexpected: {ann_list_json}")
                        print("[ok] annotations listed:", len(anns))

                        # Update annotation (comment)
                        t1 = time.time()
                        ann_upd = await session.call_tool(
                            name="ragflow_web_update_annotation",
                            arguments={
                                "authorization": web_auth,
                                "annotation_id": ann_cmt_id,
                                "payload": {"doc_id": anno_doc_id, "content": "comment updated by mcp integration test"},
                            },
                        )
                        ann_upd_json = _extract_json_text(ann_upd)
                        ok_upd_ann = ann_upd_json.get("code") in (0, "0", None)
                        _rec(name="ragflow_web_update_annotation", ok=ok_upd_ann, latency_ms=int((time.time() - t1) * 1000), detail=ann_upd_json)
                        if not ok_upd_ann:
                            raise RuntimeError(f"Annotation update failed: {ann_upd_json}")
                        print("[ok] annotation updated")

                        # Delete highlight annotation
                        t1 = time.time()
                        ann_del = await session.call_tool(
                            name="ragflow_web_delete_annotation",
                            arguments={"authorization": web_auth, "annotation_id": ann_hl_id, "payload": {"doc_id": anno_doc_id}},
                        )
                        ann_del_json = _extract_json_text(ann_del)
                        ok_del_ann = ann_del_json.get("code") in (0, "0", None)
                        _rec(name="ragflow_web_delete_annotation", ok=ok_del_ann, latency_ms=int((time.time() - t1) * 1000), detail=ann_del_json)
                        if not ok_del_ann:
                            raise RuntimeError(f"Annotation delete failed: {ann_del_json}")
                        print("[ok] annotation deleted")

            if cleanup:
                # Best-effort cleanup; may be rejected if destructive tools are disabled on server.
                try:
                    _ = await session.call_tool(
                        name="ragflow_delete_documents",
                        arguments={"dataset_id": dataset_id, "document_ids": uploaded_document_ids, "confirm": "DELETE_DOCUMENTS"},
                    )
                    print("[ok] cleanup: deleted document")
                except Exception as e:
                    print("[skip] cleanup delete_documents:", e)
                try:
                    _ = await session.call_tool(
                        name="ragflow_delete_datasets",
                        arguments={"dataset_ids": [dataset_id], "confirm": "DELETE_DATASETS"},
                    )
                    print("[ok] cleanup: deleted dataset")
                except Exception as e:
                    print("[skip] cleanup delete_datasets:", e)
        # If we reached here, overall PASS
        context["ok"] = True
    except Exception as e:
        context["ok"] = False
        _rec(name="exception", ok=False, error=repr(e))
        raise
    finally:
        payload = {"context": context, "records": records}
        _write_file(out_json, json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n")

        lines: list[str] = []
        lines.append("## MCP Integration Test")
        lines.append("")
        lines.append(f"- **mcp_url**: `{context.get('mcp_url')}`")
        lines.append(f"- **web_base_url**: `{context.get('web_base_url')}`")
        lines.append(f"- **dataset_id**: `{context.get('dataset_id', '')}`")
        lines.append(f"- **document_id**: `{context.get('document_id', '')}`")
        lines.append(f"- **ok**: `{context.get('ok')}`")
        lines.append("")
        lines.append("### Steps")
        lines.append("")
        for r in records:
            status = "PASS" if r.get("ok") else "FAIL"
            lines.append(f"- **{r.get('name')}**: {status} ({r.get('latency_ms')}ms)")
            if r.get("error"):
                lines.append(f"  - error: `{r.get('error')}`")
        lines.append("")
        lines.append("### Raw JSON output")
        lines.append("")
        lines.append(f"- `{out_json}`")
        _write_file(out_md, "\n".join(lines) + "\n")


if __name__ == "__main__":
    from anyio import run

    run(main)
