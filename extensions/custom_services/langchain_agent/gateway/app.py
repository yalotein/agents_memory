"""FastAPI app: config, lifespan, workbench session routes, dispatch, static files."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from .datasets import (
    _workspace_dataset_ids_query,
    _workspace_dataset_query_params,
    _workspace_retrieval_body,
    scoped_dataset_request,
    scoped_document_ingest,
)
from .ownership import _is_chat_path, prepare_personal_chat_request, prepare_personal_search_request
from .proxy import HOP_HEADERS, LANGUAGE_COOKIE, PLATFORM_PATHS, _ragflow_language_code, forward
from .sessions import (
    WORKSPACE_COOKIE,
    WORKSPACE_SESSION_TTL,
    InMemorySessionStore,
    accessible_workspace,
    account_id_for_key,
    call_memory_tool,
    current_workspace_session,
    invalidate_workspace_directory,
    session_from_cookie,
    workspace_directory,
)

ROOT = Path(__file__).resolve().parents[4]


def _cookie_secure(request: Request) -> bool:
    return (
        os.environ.get("AM_COOKIE_SECURE", "").lower() == "true"
        or (not os.environ.get("AM_COOKIE_SECURE") and request.url.scheme == "https")
        or request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip() == "https"
    )


def create_app() -> FastAPI:
    web = Path(os.environ.get("AM_RAGFLOW_WEB_DIST", ROOT / "ragflow/web/dist")).resolve()
    if not (web / "index.html").is_file():
        raise RuntimeError("Build the RAGFlow frontend before starting the Web gateway")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(180, connect=5), follow_redirects=False
        ) as client:
            app.state.client = client
            # Opaque browser cookies resolve to server-side credentials. They
            # are intentionally process-local and expire on restart.
            app.state.sessions = InMemorySessionStore()
            app.state.dataset_document_cache = {}
            app.state.workspace_directory_cache = {}
            app.state.workspace_directory_lock = asyncio.Lock()
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    state = app.state
    state.platform = os.environ.get("AM_PLATFORM_URL", "http://127.0.0.1:18080").rstrip("/")
    state.ragflow = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
    state.ragflow_api_key = os.environ.get("RAGFLOW_API_KEY", "").strip()

    @app.exception_handler(HTTPException)
    async def workspace_error_response(request: Request, exc: HTTPException):
        # RAGFlow's axios layer reads `message`; FastAPI's default `detail`
        # shape produces the confusing “Request error … undefined” toast.
        if request.url.path.startswith(("/api/", "/v1/")):
            return JSONResponse(
                {"code": exc.status_code, "message": str(exc.detail), "data": False},
                status_code=exc.status_code,
                headers=exc.headers,
            )
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.post("/workbench/language")
    async def set_workbench_language(request: Request):
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Expected a language") from exc
        language = body.get("language") if isinstance(body, dict) else None
        if language not in {"zh", "en"}:
            raise HTTPException(status_code=400, detail="Language must be 'zh' or 'en'")
        response = JSONResponse({"language": language}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            LANGUAGE_COOKIE,
            language,
            max_age=365 * 24 * 60 * 60,
            secure=_cookie_secure(request),
            samesite="lax",
            path="/",
        )
        return response

    @app.get("/workbench/session")
    async def current_session_directory(request: Request):
        session = await session_from_cookie(state, request)
        if not session:
            raise HTTPException(status_code=401, detail="No active workspace session")
        directory = await workspace_directory(state, session["api_key"], force_refresh=True)
        selected = next(
            (item for item in directory.get("workspaces", []) if item.get("workspace_id") == session["workspace_id"]),
            None,
        )
        if not selected or selected.get("dataset_id") != session["dataset_id"]:
            raise HTTPException(status_code=403, detail="Workspace membership or dataset binding changed")
        return JSONResponse(directory, headers={"Cache-Control": "no-store"})

    @app.post("/workbench/session")
    async def enter_workspace(request: Request):
        if not state.ragflow_api_key:
            raise HTTPException(status_code=503, detail="RAGFlow workspace access is not configured")
        authorization = request.headers.get("authorization", "")
        scheme, _, api_key = authorization.partition(" ")
        if scheme.lower() != "bearer" or not api_key.strip():
            prior_session = await session_from_cookie(state, request)
            api_key = prior_session["api_key"] if prior_session else ""
        if not api_key:
            raise HTTPException(status_code=401, detail="A personal agents-memory key is required")
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Expected a workspace_id") from exc
        workspace_id = body.get("workspace_id") if isinstance(body, dict) else None
        if not isinstance(workspace_id, str) or not workspace_id:
            raise HTTPException(status_code=400, detail="Expected a workspace_id")

        api_key = api_key.strip()
        workspace = await accessible_workspace(state, api_key, workspace_id, force_refresh=True)
        if not workspace:
            raise HTTPException(status_code=403, detail="The selected workspace is not accessible")
        account_id = await account_id_for_key(state, api_key)

        # This is an explicit enter action, so using the existing corpus tool
        # may lazily create the workspace's deterministic, server-bound dataset.
        corpus = await call_memory_tool(
            state, "corpus_documents", api_key, {"workspace_id": workspace_id, "page": 1, "page_size": 1}
        )
        dataset_id = corpus.get("dataset_id")
        if corpus.get("degraded") or not dataset_id:
            reason = corpus.get("reason", "")
            if "ragflow_not_configured" in reason:
                detail = "RAGFlow document service is not configured. Ask an administrator to connect it."
            elif "ragflow_dataset_unavailable" in reason:
                detail = (
                    "RAGFlow could not find or create this workspace's dataset. "
                    "No manual dataset registration is needed; an administrator should check "
                    "the server-side RAGFlow connection and service credential."
                )
            else:
                detail = "Could not prepare this workspace's RAGFlow dataset."
            raise HTTPException(status_code=503, detail=detail)

        # corpus_documents may have just created the workspace's first dataset.
        # The directory read above is cached for a few seconds, so invalidate it
        # before the first RAGFlow page request validates this new session.
        invalidate_workspace_directory(state, api_key)

        state.sessions.delete(request.cookies.get(WORKSPACE_COOKIE, ""))
        session_id = secrets.token_urlsafe(32)
        state.sessions.put(session_id, {
            "api_key": api_key,
            "workspace_id": workspace_id,
            "workspace_name": workspace.get("name") or workspace_id,
            "dataset_id": dataset_id,
            "account_id": account_id,
            "expires_at": time.time() + WORKSPACE_SESSION_TTL,
        })
        response = JSONResponse({"redirect": f"/dataset/files/{dataset_id}"}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            WORKSPACE_COOKIE,
            session_id,
            max_age=WORKSPACE_SESSION_TTL,
            httponly=True,
            secure=_cookie_secure(request),
            samesite="lax",
            path="/",
        )
        return response

    @app.delete("/workbench/session")
    async def leave_workspace(request: Request):
        state.sessions.delete(request.cookies.get(WORKSPACE_COOKIE, ""))
        response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(WORKSPACE_COOKIE, path="/", httponly=True, samesite="lax")
        return response

    @app.api_route(
        "/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    )
    async def route(path: str, request: Request):
        url_path = "/" + path
        is_platform = (
            (
                url_path in PLATFORM_PATHS
                and (
                    url_path not in {"/login", "/refresh", "/magic-link"}
                    or request.method == "POST"
                )
            )
            or url_path.startswith(("/workbench", "/memory/", "/teams/", "/keys/", "/invites/", "/a2a/"))
            or (url_path == "/agent" and request.method == "POST")
        )
        is_ragflow = url_path.startswith(("/api/", "/v1/"))
        if is_ragflow and not request.cookies.get(WORKSPACE_COOKIE):
            raise HTTPException(status_code=401, detail="Choose a workspace in agents-memory before using RAGFlow")
        if is_platform or is_ragflow:
            return await dispatch(path, url_path, is_platform, request)
        return static(path, request)

    async def dispatch(path: str, url_path: str, is_platform: bool, request: Request):
        base = state.platform if is_platform else state.ragflow
        url = base + url_path
        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
        # Team administration is performed with the member's agents-memory
        # identity. After a full-page trip through RAGFlow, the browser's
        # in-memory key is gone; recover it only from the HttpOnly server
        # session and leave the platform's existing owner/member checks in
        # charge of each operation.
        if is_platform and url_path.startswith(("/teams", "/invites/", "/memory/")):
            identity_session = await session_from_cookie(state, request)
            if identity_session:
                headers["authorization"] = f"Bearer {identity_session['api_key']}"
        if is_platform:
            if request.url.query:
                url += "?" + request.url.query
            return await forward(state, request, url, headers, body=None, workspace_session=None, api_path=None)

        chat_body = search_body = retrieval_body = metadata_dataset_query = None
        workspace_session = await current_workspace_session(state, request)
        api_path = "/" + path.removeprefix("api/v1/")
        is_chat_path = _is_chat_path(api_path)
        if is_chat_path:
            chat_allowed, chat_body, chat_response = await prepare_personal_chat_request(
                state, path, request, workspace_session
            )
            if chat_response is not None:
                return chat_response
        else:
            chat_allowed = False
        retrieval_path = api_path in {"/datasets/search", "/retrieval"}
        if request.method == "POST" and retrieval_path:
            try:
                body = await request.json()
            except (ValueError, UnicodeDecodeError):
                raise HTTPException(status_code=400, detail="Expected a retrieval request") from None
            if not isinstance(body, dict):
                raise HTTPException(status_code=400, detail="Expected a retrieval request")
            retrieval_body = _workspace_retrieval_body(body, workspace_session["dataset_id"])
            if retrieval_body is None:
                raise HTTPException(status_code=403, detail="Retrieval is outside the selected workspace")
        is_search_path = api_path == "/searches" or api_path.startswith("/searches/")
        if is_search_path:
            search_allowed, search_body, search_response = await prepare_personal_search_request(
                state, path, request, workspace_session
            )
            if search_response is not None:
                return search_response
        else:
            search_allowed = False
        if request.method == "POST" and api_path == "/auth/logout":
            state.sessions.delete(request.cookies.get(WORKSPACE_COOKIE, ""))
            response = JSONResponse({"code": 0, "data": True}, headers={"Cache-Control": "no-store"})
            response.delete_cookie(WORKSPACE_COOKIE, path="/", httponly=True, samesite="lax")
            return response
        scoped_request = await scoped_dataset_request(
            state, path, request.method, workspace_session["dataset_id"]
        )
        scoped_request = scoped_request or retrieval_body is not None
        metadata_dataset_path = api_path in {
            "/datasets/metadata/flattened",
            "/datasets/tags/aggregation",
        }
        if request.method == "GET" and metadata_dataset_path:
            metadata_dataset_query = _workspace_dataset_ids_query(
                request.query_params, workspace_session["dataset_id"]
            )
            if metadata_dataset_query is None:
                raise HTTPException(status_code=403, detail="Dataset metadata is outside the selected workspace")
            scoped_request = True
        scoped_request = scoped_request or chat_allowed
        scoped_request = scoped_request or search_allowed
        if request.method == "POST" and api_path == "/documents/ingest":
            scoped_request = await scoped_document_ingest(
                state, request, workspace_session["dataset_id"]
            )
        # Agents-memory is the entry point, not a replacement RAGFlow
        # feature allowlist. Once membership and the workspace session
        # are valid, pass native RAGFlow operations through by default.
        # Keep explicit authorization only where the product has a
        # confirmed private/shared boundary: workspace datasets,
        # account-private chats, and account-private saved searches.
        dataset_resource_path = (
            api_path == "/datasets"
            or api_path.startswith(("/datasets/", "/chunks/", "/documents/"))
        ) and api_path != "/documents/upload"
        if (
            (dataset_resource_path and not scoped_request)
            or (is_chat_path and not chat_allowed)
            or (is_search_path and not search_allowed)
        ):
            raise HTTPException(status_code=403, detail="This RAGFlow operation is outside the selected workspace")
        headers["authorization"] = f"Bearer {state.ragflow_api_key}"
        headers.pop("cookie", None)
        if path == "api/v1/datasets":
            query = _workspace_dataset_query_params(
                request.query_params, workspace_session["dataset_id"]
            )
            url += "?" + urlencode(query)
        elif metadata_dataset_query is not None:
            url += "?" + urlencode(metadata_dataset_query)
        elif request.url.query:
            url += "?" + request.url.query
        document_list_match = re.match(
            r"^api/v1/datasets/([^/]+)/documents$", path
        )
        if document_list_match and request.method in {"POST", "DELETE"}:
            state.dataset_document_cache.pop(document_list_match.group(1), None)
        body = (
            chat_body if chat_body is not None else
            search_body if search_body is not None else
            json.dumps(retrieval_body).encode("utf-8") if retrieval_body is not None else
            None
        )
        return await forward(
            state, request, url, headers, body=body, workspace_session=workspace_session, api_path=api_path
        )

    def static(path: str, request: Request):
        if request.method not in {"GET", "HEAD"}:
            raise HTTPException(status_code=405)
        if path in {"login", "login-next"}:
            return RedirectResponse("/workbench", status_code=307, headers={"Cache-Control": "no-store"})
        if (
            not request.cookies.get(WORKSPACE_COOKIE)
            and (not path or not Path(path).suffix)
            and path != "workbench"
            and not path.startswith("workbench/")
        ):
            return RedirectResponse("/workbench", status_code=307, headers={"Cache-Control": "no-store"})
        if path == "conf.json":
            config_path = web / "conf.json"
            if config_path.is_file():
                try:
                    config = json.loads(config_path.read_text())
                except (OSError, json.JSONDecodeError):
                    config = {}
                if isinstance(config, dict):
                    config.setdefault("workbenchUrl", "/workbench")
                    return JSONResponse(config, headers={"Cache-Control": "no-store"})
        target = (web / path).resolve()
        if not target.is_relative_to(web):
            raise HTTPException(status_code=404)
        if target.is_file():
            return FileResponse(target)
        if path and Path(path).suffix:
            raise HTTPException(status_code=404)
        index_html = (web / "index.html").read_text()
        language = _ragflow_language_code(request.cookies.get(LANGUAGE_COOKIE))
        if language:
            bootstrap = f'<script>localStorage.setItem("lng", "{language}")</script>'
            index_html = index_html.replace("</head>", f"{bootstrap}</head>", 1)
        return HTMLResponse(index_html, headers={"Cache-Control": "no-store"})

    return app
