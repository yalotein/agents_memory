"""Upstream send and response rewrite for platform and RAGFlow requests."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from collections.abc import Awaitable, Callable, Mapping
from contextvars import ContextVar
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from agents_memory.memory.error_catalog import pick_lang
from agents_memory.memory.errors import REQUEST_ID, MemoryError, MemoryErrorCode

from ..rate_limit import _env_str_list, _proxy_nets, client_ip
from .datasets import dataset_names, rewrite_dataset_names
from .ownership import (
    _is_chat_path,
    chat_owner_marker,
    strip_chat_owner,
    strip_search_owner,
    workspace_owner_marker,
)
from .policy import classify, gateway_error
from .sessions import WORKSPACE_COOKIE, store_call

decision_log = logging.getLogger("agents_memory.gateway")
if (
    not decision_log.handlers
):  # uvicorn configures only its own loggers; decisions must reach stdout
    decision_log.addHandler(logging.StreamHandler(sys.stdout))
    decision_log.setLevel(logging.INFO)

LANGUAGE_COOKIE = "am_ui_language"
HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
}
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

# Identity injection allowlist: nothing else ever receives the session credential (root aliases included).
WORKBENCH_HEADER = "x-am-workbench"
IDENTITY_PATH_RE = re.compile(
    r"^/am/v1/(me|workspaces(/[^/]+/datasets(/[^/]+)?)?|keys(/[^/]+(/rotate)?)?"
    r"|teams(/[^/]+(/(members(/[^/]+)?|transfer|retention(/runs)?))?)?"
    r"|tools/[a-z_]+)$"
)


def may_inject_identity(method: str, url_path: str, headers: Mapping[str, str]) -> bool:
    """True iff a same-origin page asked (``X-AM-Workbench: 1``), the path is allowlisted and the caller sent no
    Authorization. The Workbench and the RAGFlow SPA's workspace chip send the header; a cross-site form cannot
    set a custom header, so it never acts as the user."""
    return (
        headers.get(WORKBENCH_HEADER) == "1"
        and "authorization" not in headers
        and IDENTITY_PATH_RE.fullmatch(url_path) is not None
    )


# The browser's address, sent upstream as X-Forwarded-For so the platform keys its per-IP rate
# limit per user (it trusts the header only from AGENT_TRUSTED_PROXIES). Behind a TLS proxy the
# gateway takes it from X-Forwarded-For, but only when the peer is in AM_GATEWAY_TRUSTED_PROXIES.
CLIENT_ADDRESS: ContextVar[str | None] = ContextVar("am_client_address", default=None)


class ClientAddress:
    """ASGI middleware: record the request's client address for ``forward_client_address``."""

    def __init__(self, app) -> None:
        self.app = app
        self.trusted = _proxy_nets(
            _env_str_list("AM_GATEWAY_TRUSTED_PROXIES")
        )  # unset: trust no proxy header

    async def __call__(self, scope, receive, send) -> None:
        token = CLIENT_ADDRESS.set(
            client_ip(Request(scope), self.trusted) if scope["type"] == "http" else None
        )
        try:
            await self.app(scope, receive, send)
        finally:
            CLIENT_ADDRESS.reset(token)


class RequestId:
    """ASGI middleware: one id per gateway request in ``REQUEST_ID``, returned as ``X-Request-ID``.

    ``forward_request_id`` sends it upstream and the platform keeps a well-formed one, so a fault
    the platform logs while serving a gateway request names the id the caller got back."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid4())
        token = REQUEST_ID.set(request_id)

        async def stamped(message) -> None:
            if (
                message["type"] == "http.response.start"
            ):  # replaces the id a forwarded response carried
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"
                ]
                message = {**message, "headers": [*headers, (b"x-request-id", request_id.encode())]}
            await send(message)

        try:
            await self.app(scope, receive, stamped)
        finally:
            REQUEST_ID.reset(token)


async def forward_request_id(outgoing: httpx.Request) -> None:
    """httpx request hook: replace any caller-sent X-Request-ID with this gateway request's id."""
    outgoing.headers.pop("x-request-id", None)
    if REQUEST_ID.get() != "-":
        outgoing.headers["x-request-id"] = REQUEST_ID.get()


async def forward_client_address(outgoing: httpx.Request) -> None:
    """httpx request hook: replace any caller-sent X-Forwarded-For with the recorded peer."""
    address = CLIENT_ADDRESS.get()
    outgoing.headers.pop("x-forwarded-for", None)
    if address:
        outgoing.headers["x-forwarded-for"] = address


def _ragflow_language_code(language: str | None) -> str | None:
    if language == "zh":
        return "zh-Hans"
    if language == "en":
        return "en"
    return None


def _profile_nickname(workspace_session: dict, language: str | None) -> str:
    """``<account_label> · <workspace name>``; a personal workspace is named in the UI language."""
    name = workspace_session["workspace_name"]
    if workspace_session["workspace_kind"] == "personal":
        name = "个人空间" if language == "zh" else "Personal workspace"
    return f"{workspace_session['account_label']} · {name}"


def log_decision(
    *,
    decision: Literal["allow", "deny", "session_open", "session_close"],
    code: str | None,
    scope: str,
    method: str,
    api_path: str,
    workspace_id: str | None,
    account_id: str | None,
    status: int,
    request_id: str,
) -> None:
    """One INFO line per final decision: never a query string, header, body, cookie or key.

    A personal workspace is named by its owner's account id (``list_workspaces``), so it is not
    printed as the workspace either: that would put in clear the id the same line hashes.
    """
    account = hashlib.sha256(account_id.encode()).hexdigest()[:12] if account_id else "-"
    personal = workspace_id is not None and workspace_id == account_id
    decision_log.info(
        "gateway decision=%s code=%s scope=%s method=%s path=%s workspace=%s account=%s status=%s request_id=%s",
        decision,
        code or "-",
        scope,
        method,
        api_path.encode("unicode_escape").decode(),  # no log-line injection
        "personal" if personal else (workspace_id or "-"),
        account,
        status,
        request_id,
    )


def log_session(
    decision: Literal["session_open", "session_close"], request: Request, session, status: int
) -> None:
    log_decision(
        decision=decision,
        code=None,
        scope="session",
        method=request.method,
        api_path=request.url.path,
        workspace_id=session["workspace_id"] if session else None,
        account_id=session["account_id"] if session else None,
        status=status,
        request_id=REQUEST_ID.get(),
    )


async def logged_dispatch(
    state, request: Request, api_path: str, dispatch: Callable[[], Awaitable[Response]]
) -> Response:
    """Run one ``/api`` or ``/v1`` dispatch and log its final decision (errors become the envelope here)."""
    try:
        response = await dispatch()
    except MemoryError as exc:
        response = gateway_error(request, exc.code.value, exc.detail.details)
    error: dict = {}
    if response.status_code >= 400 and isinstance(response, JSONResponse):
        try:
            body = json.loads(response.body)
        except ValueError:
            body = None
        error = (
            body.get("error")
            if isinstance(body, dict) and isinstance(body.get("error"), dict)
            else {}
        )
    session = getattr(request.state, "workspace_session", None)
    cookie = request.cookies.get(WORKSPACE_COOKIE)
    if (
        session is None and cookie and state.sessions is not None
    ):  # denied before the session was read
        try:
            session = await store_call(state, "get", cookie)
        except MemoryError:
            session = None
    forwarded = getattr(request.state, "forwarded", False)
    log_decision(
        decision="deny" if error.get("code") and not forwarded else "allow",
        code=error.get("code"),
        scope=classify(request.method, api_path).scope,
        method=request.method,
        api_path=api_path,
        workspace_id=session["workspace_id"] if session else None,
        account_id=session["account_id"] if session else None,
        status=response.status_code,
        request_id=REQUEST_ID.get(),
    )
    return response


async def forward(
    state,
    request: Request,
    url: str,
    headers: dict,
    *,
    body: bytes | None,
    workspace_session: dict | None,
    api_path: str | None,
    route=None,
) -> Response:
    """Send to the upstream; ``workspace_session`` and ``route`` are set only for scoped RAGFlow requests.

    A route always carries the workspace's own token; the gateway holds no RAGFlow service key.
    """
    if route is not None:
        headers["authorization"] = f"Bearer {route.token}"
    # Raw streaming responses are forwarded without decompression.
    headers["accept-encoding"] = "identity"
    if workspace_session is not None and body is not None:
        headers.pop("content-length", None)
        headers.pop("content-encoding", None)
        headers["content-type"] = "application/json"
    request.state.forwarded = (
        True  # the policy allowed it; a failure from here on is the upstream's
    )
    outgoing = state.stream_client.build_request(
        request.method,
        url,
        headers=headers,
        content=body if body is not None else request.stream(),
    )
    try:
        upstream = await state.stream_client.send(outgoing, stream=True)
    except httpx.RequestError as exc:
        # The platform being down means the memory store is out of reach for this user.
        ragflow = url.startswith(state.ragflow)
        code = MemoryErrorCode.RAGFLOW_UNAVAILABLE if ragflow else MemoryErrorCode.STORE_UNAVAILABLE
        raise MemoryError(code=code) from exc
    response_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS}
    if workspace_session is not None:
        response_headers.pop("set-cookie", None)
        is_chat_path = _is_chat_path(api_path)
        is_search_path = api_path == "/searches" or api_path.startswith("/searches/")
        if (
            is_chat_path
            and upstream.status_code == 200
            and api_path not in {"/chat/completions"}
            and not api_path.endswith("/chat/completions")
        ):
            try:
                payload = json.loads(await upstream.aread())
            except (ValueError, UnicodeDecodeError):
                payload = None
            if isinstance(payload, dict):
                strip_chat_owner(payload, chat_owner_marker(workspace_session["account_id"]))
                await upstream.aclose()
                return JSONResponse(payload, status_code=upstream.status_code, headers=_NO_STORE)
        if is_search_path and upstream.status_code == 200 and request.method in {"GET", "PUT"}:
            try:
                payload = json.loads(await upstream.aread())
            except (ValueError, UnicodeDecodeError):
                payload = None
            if isinstance(payload, dict):
                strip_search_owner(
                    payload, workspace_owner_marker("search", workspace_session["account_id"])
                )
                await upstream.aclose()
                return JSONResponse(payload, status_code=upstream.status_code, headers=_NO_STORE)
        if api_path == "/users/me" and request.method == "GET":
            try:
                payload = json.loads(await upstream.aread())
            except (ValueError, UnicodeDecodeError):
                await upstream.aclose()
                reason = {"reason": "invalid_profile"}
                raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details=reason)
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                data.update(
                    {
                        "id": workspace_session["workspace_id"],
                        "nickname": _profile_nickname(
                            workspace_session, request.cookies.get(LANGUAGE_COOKIE)
                        ),
                        "email": "",
                        "access_token": "",
                        "password": "",
                        "is_superuser": False,
                        "language": _ragflow_language_code(request.cookies.get(LANGUAGE_COOKIE))
                        or data.get("language"),
                    }
                )
            await upstream.aclose()
            return JSONResponse(payload, status_code=upstream.status_code, headers=_NO_STORE)
        if (
            request.method == "GET"
            and upstream.status_code == 200
            and (api_path == "/datasets" or re.fullmatch(r"/datasets/[^/]+", api_path))
        ):
            try:
                payload = json.loads(await upstream.aread())
            except (ValueError, UnicodeDecodeError):
                payload = None
            if isinstance(payload, dict):
                await upstream.aclose()
                if payload.get("code") == 0:  # names come from Postgres; RAGFlow's are opaque keys
                    lang = pick_lang(None, request.cookies.get(LANGUAGE_COOKIE))
                    rewrite_dataset_names(
                        payload, await dataset_names(state, request, workspace_session), lang
                    )
                return JSONResponse(payload, status_code=upstream.status_code, headers=_NO_STORE)
    response = StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        headers=response_headers,
        background=BackgroundTask(upstream.aclose),
    )
    # Preserve repeated cookies rather than folding them into one header.
    cookies = upstream.headers.get_list("set-cookie")
    if cookies and workspace_session is None:
        del response.headers["set-cookie"]
        for cookie in cookies:
            response.headers.append("set-cookie", cookie)
    return response
