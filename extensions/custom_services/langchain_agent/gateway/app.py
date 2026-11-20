"""FastAPI app: config, lifespan, workbench session routes, dispatch, static files."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import time
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from extensions.memory.errors import MemoryError, MemoryErrorCode, invalid_field
from extensions.memory.token_vault import TokenVault

from .datasets import authorize_dataset, authorize_owned_doc, authorize_retrieval
from .ownership import authorize_owned_chat, authorize_owned_search, authorize_tenant
from .policy import ScopeResult, api_path_for, classify, gateway_error
from .proxy import (
    HOP_HEADERS,
    LANGUAGE_COOKIE,
    WORKBENCH_HEADER,
    ClientAddress,
    _ragflow_language_code,
    forward,
    forward_client_address,
    log_session,
    logged_dispatch,
    may_inject_identity,
)
from .sessions import (
    SESSION_TTL_S,
    WORKSPACE_COOKIE,
    PgSessionStore,
    WorkspaceSession,
    credential_for,
    current_workspace_session,
    end_session,
    ends_session_on_401,
    find_workspace,
    platform_json,
    require_store,
    session_from_cookie,
    store_call,
    sweep_loop,
    workspace_directory,
)
from .tenant_tokens import TenantTokens

logger = logging.getLogger(__name__)
NO_STORE = {"Cache-Control": "no-store"}
SESSION_SUCCESSOR = {"Deprecation": "true", "Link": '</workbench/session>; rel="successor-version"'}

ROOT = Path(__file__).resolve().parents[4]
LANGUAGE_CODES = {"en": "en", "zh": "zh", "zh-Hans": "zh"}
# Root platform routes still proxied during the 0.2.x alias window (removed with the aliases in 0.3.0);
# everything under /am/ goes to the platform.
ROOT_PLATFORM_PATHS = {"/tenant", "/keys", "/teams", "/provision-key", "/login", "/magic-link", "/health", "/ready"}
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
    "tenant": lambda state, request, session, match: authorize_tenant(state, request, session, match, session["route"]),
}


def create_app(session_store: PgSessionStore | None = None) -> FastAPI:
    """``session_store=None`` means ``PgSessionStore.from_env()``; with neither, sessions answer 503."""
    web = Path(os.environ.get("AM_RAGFLOW_WEB_DIST", ROOT / "ragflow/web/dist")).resolve()
    if not (web / "index.html").is_file():
        raise RuntimeError("Build the RAGFlow frontend before starting the Web gateway")

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            # Short pool for membership/directory/ownership/platform calls; long pool for forwarded streams.
            limits = httpx.Limits(max_connections=200, max_keepalive_connections=50)
            app.state.client, app.state.stream_client = [await stack.enter_async_context(httpx.AsyncClient(
                timeout=httpx.Timeout(read_s, connect=5), limits=limits, follow_redirects=False,
                event_hooks={"request": [forward_client_address]})) for read_s in (10, 180)]
            store = session_store if session_store is not None else PgSessionStore.from_env()
            app.state.sessions = store
            app.state.tenant_tokens = TenantTokens(store.engine, TokenVault.from_env()) if store is not None else None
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
    app.add_middleware(ClientAddress)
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

    @app.api_route("/workbench/language", methods=["PUT", "POST"])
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
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        if request.method == "POST":  # deprecated alias of PUT
            response.headers["Deprecation"] = "true"
            response.headers["Link"] = '</workbench/language>; rel="successor-version"'
        set_language_cookie(response, request, language)
        return response

    def session_body(request: Request, session: WorkspaceSession, name: str | None = None) -> dict:
        return {
            "workspace_id": session["workspace_id"],
            "workspace_name": name or session["workspace_name"],
            "dataset_id": session["dataset_id"],
            "expires_at": datetime.fromtimestamp(session["expires_at"], UTC).isoformat(),
            "language": request.cookies.get(LANGUAGE_COOKIE),
        }

    @app.get("/workbench/session")
    async def current_session(request: Request):
        session_id = request.cookies.get(WORKSPACE_COOKIE, "")
        session = await session_from_cookie(state, request)
        if not session:
            raise MemoryError(code=MemoryErrorCode.NO_SESSION)
        directory = await ends_session_on_401(
            state, session_id, workspace_directory(state, credential_for(state, session_id, session)))
        if await store_call(state, "get", session_id) is None:  # swept or signed out meanwhile
            raise MemoryError(code=MemoryErrorCode.NO_SESSION)
        workspace = find_workspace(directory, session["workspace_id"])
        if not workspace:  # the session stays, so a PUT can switch
            raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)
        return JSONResponse(session_body(request, session, workspace.get("name")), headers=NO_STORE)

    @app.put("/workbench/session")
    async def open_session(request: Request):
        """Sign in (no ``workspace_id``: personal, no dataset) or enter a workspace. Never mints a key."""
        if not same_origin(request):
            return cross_origin_refusal(request)
        require_store(state)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            refusal = gateway_error(request, "VALIDATION_ERROR",
                                    {"fields": [{"field": "content-type", "reason": "expected_application_json"}]})
            refusal.status_code = 415
            return refusal
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise invalid_field("body", "json_invalid") from exc
        if not isinstance(body, dict):
            raise invalid_field("body", "json_object")
        workspace_id = body.get("workspace_id")
        if workspace_id is not None and (not isinstance(workspace_id, str) or not workspace_id):
            raise invalid_field("workspace_id", "invalid")

        prior_id = request.cookies.get(WORKSPACE_COOKIE, "")
        scheme, _, credential = request.headers.get("authorization", "").partition(" ")
        credential = credential.strip()
        lender = None  # the session whose sealed credential is re-used; its 401 ends it
        if scheme.lower() == "bearer" and credential:
            if not credential.startswith(("sk_am_", "ams_")):
                raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": "credential_kind"})
        elif request.headers.get(WORKBENCH_HEADER) == "1" and prior_id:
            prior = await session_from_cookie(state, request)
            if not prior:
                raise MemoryError(code=MemoryErrorCode.NO_SESSION)
            lender, credential = prior_id, credential_for(state, prior_id, prior)
        else:
            raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": "missing"})

        me = await ends_session_on_401(state, lender, platform_json(state, "GET", "/am/v1/me", credential))
        if me.get("pinned_workspace_id"):
            raise MemoryError(code=MemoryErrorCode.PINNED_KEY_NOT_ALLOWED)
        account_id = me.get("user_id")
        if not isinstance(account_id, str) or not account_id:
            raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": "account_check_failed"})
        directory = await ends_session_on_401(state, lender, workspace_directory(state, credential))
        workspace = find_workspace(directory, workspace_id)
        if not workspace:
            raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)
        dataset_id = workspace.get("dataset_id")
        if workspace_id is not None:
            # Entering a workspace prepares its dataset (list_documents binds it lazily).
            if not state.ragflow_api_key:
                raise MemoryError(
                    code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": "ragflow_not_configured"})
            corpus = await ends_session_on_401(state, lender, platform_json(
                state, "POST", "/am/v1/tools/list_documents", credential, {"workspace_id": workspace_id, "limit": 1}))
            dataset_id = corpus.get("dataset_id")
            if corpus.get("degraded") or corpus.get("warnings") or not dataset_id:
                reason = corpus.get("reason", "")
                known = ("ragflow_not_configured", "ragflow_dataset_unavailable")
                # The operator-facing reason travels in details; the UI shows only catalog text.
                reason = next((k for k in known if k in reason), "dataset_prepare_failed")
                raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": reason})

        session = WorkspaceSession(
            account_id=account_id,
            account_label=me.get("email") or account_id,
            workspace_id=workspace["workspace_id"],
            workspace_name=workspace.get("name") or workspace["workspace_id"],
            workspace_kind="personal" if workspace.get("kind") == "personal" else "team",
            dataset_id=dataset_id,
            credential_kind="session" if credential.startswith("ams_") else "personal_key",
            credential=credential,
            expires_at=time.time() + SESSION_TTL_S,
        )
        session_id = secrets.token_urlsafe(32)
        if prior_id:  # first: the per-account cap must not count the row this one replaces
            await store_call(state, "delete", prior_id)
        await store_call(state, "put", session_id, session)
        log_session("session_open", request, session, 200)
        response = JSONResponse(session_body(request, session), headers=NO_STORE)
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

    @app.post("/workbench/session")
    async def open_session_alias(request: Request):
        """Deprecated alias of PUT (removed in 0.3.0)."""
        try:
            response = await open_session(request)
        except MemoryError as exc:
            response = gateway_error(request, exc.code.value, exc.detail.details)
        response.headers.update(SESSION_SUCCESSOR)
        return response

    @app.delete("/workbench/session")
    async def leave_workspace(request: Request):
        if not same_origin(request):
            return cross_origin_refusal(request)
        session_id = request.cookies.get(WORKSPACE_COOKIE, "")
        session = await session_from_cookie(state, request)
        await end_session(state, session_id, session)
        log_session("session_close", request, session, 204)
        response = Response(status_code=204, headers=NO_STORE)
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
        if _is_ragflow_path(url_path):  # never a platform path; every final decision is logged
            return await logged_dispatch(state, request, api_path_for(url_path), lambda: dispatch_ragflow(url_path, request))
        if request.cookies.get(WORKSPACE_COOKIE) and not same_origin(request):
            return cross_origin_refusal(request)
        is_platform = (
            (url_path in ROOT_PLATFORM_PATHS and (url_path not in {"/login", "/magic-link"} or request.method == "POST"))
            or url_path.startswith(("/am/", "/workbench", "/memory/", "/teams/", "/keys/", "/invites/", "/a2a/"))
            or (url_path == "/agent" and request.method == "POST"))
        if is_platform:
            return await dispatch_platform(url_path, request)
        return await static(path, request)

    async def dispatch_platform(url_path: str, request: Request):
        url = state.platform + url_path
        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
        # The Workbench acts with the session's credential only on allowlisted /am/v1 paths and only
        # when it says so (X-AM-Workbench: 1); a caller's own Authorization header always wins.
        lender = None
        if request.cookies.get(WORKSPACE_COOKIE) and may_inject_identity(request.method, url_path, request.headers):
            session = await session_from_cookie(state, request)
            if session:
                lender = request.cookies[WORKSPACE_COOKIE]
                headers["authorization"] = f"Bearer {credential_for(state, lender, session)}"
        if request.url.query:
            url += "?" + request.url.query
        response = await forward(state, request, url, headers, body=None, workspace_session=None, api_path=None)
        if lender is not None and response.status_code == 401:
            await response.background()  # closes the upstream stream
            await store_call(state, "delete", lender)
            raise MemoryError(code=MemoryErrorCode.NO_SESSION)
        return response

    async def dispatch_ragflow(url_path: str, request: Request):
        """Deny by default: only `policy.RULES` routes reach RAGFlow, each under its scope."""
        if request.cookies.get(WORKSPACE_COOKIE):
            if not same_origin(request):
                return cross_origin_refusal(request)
            require_store(state)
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
        if request.method == "PATCH" and api_path == "/users/me":
            # Answered locally and needs no session: it only sets this browser's language cookie.
            return await local_language_patch(request)
        if not request.cookies.get(WORKSPACE_COOKIE):
            raise MemoryError(code=MemoryErrorCode.NO_SESSION)
        if request.method == "POST" and api_path == "/auth/logout":
            # Before the live workspace check: a removed member's ams_ token must still be revoked.
            await end_session(state, request.cookies[WORKSPACE_COOKIE], await session_from_cookie(state, request))
            response = JSONResponse({"code": 0, "data": True}, headers={"Cache-Control": "no-store"})
            response.delete_cookie(WORKSPACE_COOKIE, path="/", httponly=True, samesite="strict")
            return response
        workspace_session = request.state.workspace_session = await current_workspace_session(state, request)
        route = workspace_session["route"] = await state.tenant_tokens.route_for(
            workspace_session["workspace_id"], dataset_id=workspace_session["dataset_id"], method=request.method)
        if route.mode == "preparing":  # no upstream call: never the service key for an unready scope
            return gateway_error(request, "WORKSPACE_PREPARING", headers={"Retry-After": "5"})
        result = (
            ScopeResult(True)
            if rule.scope == "session"
            else await AUTHORIZERS[rule.scope](state, request, workspace_session, rule.path_regex.fullmatch(api_path))
        )
        if result.response is not None:
            return result.response
        if not result.allowed:
            raise MemoryError(code=MemoryErrorCode.OUTSIDE_WORKSPACE)
        if result.query is not None:
            url += "?" + urlencode(result.query)
        elif request.url.query:
            url += "?" + request.url.query
        document_list_match = re.fullmatch(r"/datasets/([^/]+)/documents", api_path)
        if document_list_match and request.method in {"POST", "DELETE"}:
            state.dataset_document_cache.pop(document_list_match.group(1), None)
        return await forward(state, request, url, headers, body=result.body, workspace_session=workspace_session,
                             api_path=api_path, route=route)

    async def local_language_patch(request: Request):
        """`PATCH /users/me` is never forwarded: only a language change is answered, locally."""
        if not same_origin(request):
            return cross_origin_refusal(request)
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

    async def static(path: str, request: Request):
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
                    cookie = request.cookies.get(WORKSPACE_COOKIE)
                    session = await store_call(state, "get", cookie) if cookie and state.sessions else None
                    if session:
                        config.update(workspaceName=session["workspace_name"], workspaceKind=session["workspace_kind"])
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
