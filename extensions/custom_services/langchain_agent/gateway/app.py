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
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from extensions.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from .datasets import authorize_dataset, authorize_owned_doc, authorize_retrieval
from .ownership import authorize_owned_chat, authorize_owned_search
from .policy import ScopeResult, api_path_for, classify, gateway_error
from .proxy import HOP_HEADERS, LANGUAGE_COOKIE, _ragflow_language_code, forward
from .sessions import (
    SESSION_TTL_S,
    WORKSPACE_COOKIE,
    PgSessionStore,
    WorkspaceSession,
    accessible_workspace,
    account_for_key,
    call_memory_tool,
    current_workspace_session,
    require_store,
    session_from_cookie,
    store_call,
    sweep_loop,
    workspace_directory,
)

ROOT = Path(__file__).resolve().parents[4]
LANGUAGE_CODES = {"en": "en", "zh": "zh", "zh-Hans": "zh"}
# Root platform routes still proxied during the 0.2.x alias window (removed with the aliases in 0.3.0);
# everything under /am/ goes to the platform.
ROOT_PLATFORM_PATHS = {"/tenant", "/keys", "/teams", "/provision-key", "/login", "/refresh", "/magic-link",
                       "/health", "/ready"}
HEALTH_TIMEOUT_S = 3


def _is_ragflow_path(url_path: str) -> bool:
    # lstrip: `//api/...` must reach classify (and its non-canonical deny), not the static files.
    return url_path.lstrip("/").startswith(("api/", "v1/"))


def _cookie_secure(request: Request) -> bool:
    return (
        os.environ.get("AM_COOKIE_SECURE", "").lower() == "true"
        or (not os.environ.get("AM_COOKIE_SECURE") and request.url.scheme == "https")
        or request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip() == "https"
    )


def set_language_cookie(response, request: Request, language: str | None) -> None:
    """Set the Workbench/RAGFlow UI language cookie; ``None`` deletes it."""
    if language is None:
        response.delete_cookie(LANGUAGE_COOKIE, path="/", samesite="strict")
        return
    response.set_cookie(
        LANGUAGE_COOKIE,
        language,
        max_age=365 * 24 * 60 * 60,
        secure=_cookie_secure(request),
        samesite="strict",
        path="/",
    )


def same_origin(request: Request) -> bool:
    """Browser-origin check for state-changing requests; non-browser clients send neither header."""
    if request.method in {"GET", "HEAD"}:
        return True
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site == "same-origin"
    origin = request.headers.get("origin")
    if origin is not None:
        return urlsplit(origin).netloc == request.headers.get("host", "")
    return True


def cross_origin_refusal(request: Request) -> JSONResponse:
    return gateway_error(request, "ROUTE_NOT_ALLOWED", {"reason": "cross_origin"})


AUTHORIZERS = {
    "dataset": authorize_dataset,
    "owned_doc": authorize_owned_doc,
    "retrieval": authorize_retrieval,
    "owned_chat": authorize_owned_chat,
    "owned_search": authorize_owned_search,
}


def create_app(session_store: PgSessionStore | None = None) -> FastAPI:
    """``session_store=None`` means ``PgSessionStore.from_env()``; with neither, sessions answer 503."""
    web = Path(os.environ.get("AM_RAGFLOW_WEB_DIST", ROOT / "ragflow/web/dist")).resolve()
    if not (web / "index.html").is_file():
        raise RuntimeError("Build the RAGFlow frontend before starting the Web gateway")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(180, connect=5), follow_redirects=False
        ) as client:
            app.state.client = client
            store = session_store if session_store is not None else PgSessionStore.from_env()
            app.state.sessions = store
            app.state.dataset_document_cache = {}
            app.state.workspace_directory_inflight = {}
            sweeper = asyncio.create_task(sweep_loop(store)) if store is not None else None
            try:
                yield
            finally:
                if sweeper is not None:
                    sweeper.cancel()
                    await asyncio.gather(sweeper, return_exceptions=True)
                    store.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    state = app.state
    state.platform = os.environ.get("AM_PLATFORM_URL", "http://127.0.0.1:18080").rstrip("/")
    state.ragflow = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
    state.ragflow_api_key = os.environ.get("RAGFLOW_API_KEY", "").strip()

    @app.exception_handler(MemoryError)
    async def workspace_error_response(request: Request, exc: MemoryError):
        return gateway_error(request, exc.code.value, exc.detail.details)

    @app.exception_handler(StarletteHTTPException)
    async def framework_error_response(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 405:
            return gateway_error(request, "METHOD_NOT_ALLOWED")
        return gateway_error(request, "NOT_FOUND" if exc.status_code == 404 else "INTERNAL_ERROR",
                             {"object": "route"} if exc.status_code == 404 else None)

    @app.post("/workbench/language")
    async def set_workbench_language(request: Request):
        if not same_origin(request):
            return cross_origin_refusal(request)
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise invalid_field("language", "json_invalid") from exc
        language = body.get("language") if isinstance(body, dict) else None
        if language not in {"zh", "en"}:
            raise invalid_field("language", "enum", allowed=["zh", "en"])
        response = JSONResponse({"language": language}, headers={"Cache-Control": "no-store"})
        set_language_cookie(response, request, language)
        return response

    @app.get("/workbench/session")
    async def current_session_directory(request: Request):
        session = await session_from_cookie(state, request)
        if not session:
            raise MemoryError(code=MemoryErrorCode.NO_SESSION)
        directory = await workspace_directory(state, session["credential"])
        selected = next(
            (item for item in directory.get("workspaces", []) if item.get("workspace_id") == session["workspace_id"]),
            None,
        )
        if not selected or selected.get("dataset_id") != session["dataset_id"]:
            raise MemoryError(code=MemoryErrorCode.OUTSIDE_WORKSPACE)
        return JSONResponse(directory, headers={"Cache-Control": "no-store"})

    @app.post("/workbench/session")
    async def enter_workspace(request: Request):
        if not same_origin(request):
            return cross_origin_refusal(request)
        require_store(state)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise invalid_field("content-type", "expected_application_json")
        if not state.ragflow_api_key:
            raise MemoryError(
                code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": "ragflow_not_configured"}
            )
        authorization = request.headers.get("authorization", "")
        scheme, _, api_key = authorization.partition(" ")
        if scheme.lower() != "bearer" or not api_key.strip():
            prior_session = await session_from_cookie(state, request)
            api_key = prior_session["credential"] if prior_session else ""
        if not api_key:
            raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": "missing"})
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise invalid_field("workspace_id", "json_invalid") from exc
        workspace_id = body.get("workspace_id") if isinstance(body, dict) else None
        if not isinstance(workspace_id, str) or not workspace_id:
            raise invalid_field("workspace_id", "missing")

        api_key = api_key.strip()
        workspace = await accessible_workspace(state, api_key, workspace_id)
        if not workspace:
            raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)
        account_id, account_label = await account_for_key(state, api_key)

        # This is an explicit enter action, so using the existing corpus tool
        # may lazily create the workspace's deterministic, server-bound dataset.
        corpus = await call_memory_tool(
            state, "list_documents", api_key, {"workspace_id": workspace_id, "offset": 0, "limit": 1}
        )
        dataset_id = corpus.get("dataset_id")
        if corpus.get("degraded") or not dataset_id:
            reason = corpus.get("reason", "")
            known = ("ragflow_not_configured", "ragflow_dataset_unavailable")
            # The operator-facing reason travels in details; the UI shows only catalog text.
            reason = next((k for k in known if k in reason), "dataset_prepare_failed")
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": reason})

        await store_call(state, "delete", request.cookies.get(WORKSPACE_COOKIE, ""))
        session_id = secrets.token_urlsafe(32)
        await store_call(state, "put", session_id, WorkspaceSession(
            account_id=account_id,
            account_label=account_label,
            workspace_id=workspace_id,
            workspace_name=workspace.get("name") or workspace_id,
            workspace_kind="personal" if workspace.get("kind") == "personal" else "team",
            dataset_id=dataset_id,
            credential_kind="session" if api_key.startswith("ams_") else "personal_key",
            credential=api_key,
            expires_at=time.time() + SESSION_TTL_S,
        ))
        response = JSONResponse({"redirect": f"/dataset/files/{dataset_id}"}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            WORKSPACE_COOKIE,
            session_id,
            max_age=SESSION_TTL_S,
            httponly=True,
            secure=_cookie_secure(request),
            samesite="strict",
            path="/",
        )
        return response

    @app.delete("/workbench/session")
    async def leave_workspace(request: Request):
        if not same_origin(request):
            return cross_origin_refusal(request)
        await store_call(state, "delete", request.cookies.get(WORKSPACE_COOKIE, ""))
        response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(WORKSPACE_COOKIE, path="/", httponly=True, samesite="strict")
        return response

    @app.get("/healthz")
    async def healthz():
        """Gateway health: dist, the RAGFlow service key, RAGFlow ping and platform ``/ready``, 3 s each."""

        async def answers(url: str) -> bool:
            try:
                response = await state.client.get(url, timeout=HEALTH_TIMEOUT_S)
                await response.aclose()
            except httpx.HTTPError:
                return False
            return response.status_code == 200

        ragflow_ok, platform_ok = await asyncio.gather(
            answers(f"{state.ragflow}/api/v1/system/ping"), answers(f"{state.platform}/ready")
        )
        checks = {"dist": (web / "index.html").is_file(), "ragflow_api_key": bool(state.ragflow_api_key),
                  "ragflow": ragflow_ok, "platform": platform_ok}
        failed = [name for name, ok in checks.items() if not ok]
        if failed:
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"failed": failed})
        return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})

    @app.api_route(
        "/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    )
    async def route(path: str, request: Request):
        url_path = "/" + path
        if request.cookies.get(WORKSPACE_COOKIE) and not same_origin(request):
            return cross_origin_refusal(request)
        if request.cookies.get(WORKSPACE_COOKIE) and _is_ragflow_path(url_path):
            require_store(state)
        is_platform = (
            (
                url_path in ROOT_PLATFORM_PATHS
                and (
                    url_path not in {"/login", "/refresh", "/magic-link"}
                    or request.method == "POST"
                )
            )
            or url_path.startswith(("/am/", "/workbench", "/memory/", "/teams/", "/keys/", "/invites/", "/a2a/"))
            or (url_path == "/agent" and request.method == "POST")
        )
        if is_platform:
            return await dispatch_platform(url_path, request)
        if _is_ragflow_path(url_path):
            return await dispatch_ragflow(url_path, request)
        return static(path, request)

    async def dispatch_platform(url_path: str, request: Request):
        url = state.platform + url_path
        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
        # Team administration is performed with the member's agents-memory
        # identity. After a full-page trip through RAGFlow, the browser's
        # in-memory key is gone; recover it only from the HttpOnly server
        # session and leave the platform's existing owner/member checks in
        # charge of each operation.
        # A caller-supplied Authorization header always wins over the cookie session.
        if (url_path.startswith(("/teams", "/invites/", "/memory/", "/am/v1/tools", "/am/v1/workspaces"))
                and "authorization" not in request.headers and request.cookies.get(WORKSPACE_COOKIE)):
            identity_session = await session_from_cookie(state, request)
            if identity_session:
                headers["authorization"] = f"Bearer {identity_session['credential']}"
        if request.url.query:
            url += "?" + request.url.query
        return await forward(state, request, url, headers, body=None, workspace_session=None, api_path=None)

    async def dispatch_ragflow(url_path: str, request: Request):
        """Deny by default: only `policy.RULES` routes reach RAGFlow, each under its scope."""
        api_path = api_path_for(url_path)
        rule = classify(request.method, api_path)
        if rule.scope == "deny":
            return gateway_error(request, "ROUTE_NOT_ALLOWED")
        url = state.ragflow + url_path
        headers = {
            k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS | {"authorization", "cookie"}
        }
        if rule.scope == "public":
            if request.url.query:
                url += "?" + request.url.query
            response = await forward(state, request, url, headers, body=None, workspace_session=None, api_path=None)
            if "set-cookie" in response.headers:
                del response.headers["set-cookie"]
            return response
        if not request.cookies.get(WORKSPACE_COOKIE):
            raise MemoryError(code=MemoryErrorCode.NO_SESSION)
        workspace_session = await current_workspace_session(state, request)
        if request.method == "PATCH" and api_path == "/users/me":
            return await local_language_patch(request)
        if request.method == "POST" and api_path == "/auth/logout":
            await store_call(state, "delete", request.cookies.get(WORKSPACE_COOKIE, ""))
            response = JSONResponse({"code": 0, "data": True}, headers={"Cache-Control": "no-store"})
            response.delete_cookie(WORKSPACE_COOKIE, path="/", httponly=True, samesite="strict")
            return response
        result = (
            ScopeResult(True)
            if rule.scope == "session"
            else await AUTHORIZERS[rule.scope](state, request, workspace_session, rule.path_regex.fullmatch(api_path))
        )
        if result.response is not None:
            return result.response
        if not result.allowed:
            raise MemoryError(code=MemoryErrorCode.OUTSIDE_WORKSPACE)
        headers["authorization"] = f"Bearer {state.ragflow_api_key}"
        if result.query is not None:
            url += "?" + urlencode(result.query)
        elif request.url.query:
            url += "?" + request.url.query
        document_list_match = re.fullmatch(r"/datasets/([^/]+)/documents", api_path)
        if document_list_match and request.method in {"POST", "DELETE"}:
            state.dataset_document_cache.pop(document_list_match.group(1), None)
        return await forward(
            state, request, url, headers, body=result.body, workspace_session=workspace_session, api_path=api_path
        )

    async def local_language_patch(request: Request):
        """`PATCH /users/me` is never forwarded: only a language change is answered, locally."""
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict) or set(body) != {"language"}:
            return gateway_error(request, "ROUTE_NOT_ALLOWED")
        language = body["language"]
        response = JSONResponse({"code": 0, "data": True}, headers={"Cache-Control": "no-store"})
        set_language_cookie(response, request, LANGUAGE_CODES.get(language) if isinstance(language, str) else None)
        return response

    def static(path: str, request: Request):
        if request.method not in {"GET", "HEAD"}:
            raise MemoryError(code=MemoryErrorCode.METHOD_NOT_ALLOWED)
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
            raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "route"})
        if target.is_file():
            return FileResponse(target)
        if path and Path(path).suffix:
            raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "route"})
        index_html = (web / "index.html").read_text()
        language = _ragflow_language_code(request.cookies.get(LANGUAGE_COOKIE))
        if language:
            bootstrap = f'<script>localStorage.setItem("lng", "{language}")</script>'
            index_html = index_html.replace("</head>", f"{bootstrap}</head>", 1)
        return HTMLResponse(index_html, headers={"Cache-Control": "no-store"})

    return app
