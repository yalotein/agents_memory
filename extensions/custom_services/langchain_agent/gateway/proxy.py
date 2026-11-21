"""Upstream send and response rewrite for platform and RAGFlow requests."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from extensions.memory.errors import MemoryError, MemoryErrorCode

from .ownership import (
    _is_chat_path,
    chat_owner_marker,
    strip_chat_owner,
    strip_search_owner,
    workspace_owner_marker,
)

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
    r"^/am/v1/(me|workspaces|keys(/[^/]+(/rotate)?)?"
    r"|teams(/[^/]+(/(members(/[^/]+)?|transfer|retention(/runs)?))?)?"
    r"|tools/[a-z_]+)$"
)


def may_inject_identity(method: str, url_path: str, headers: Mapping[str, str]) -> bool:
    """True iff the Workbench asked (``X-AM-Workbench: 1``), the path is allowlisted and the caller sent no
    Authorization; a cross-site form or the RAGFlow SPA cannot set the header, so they never act as the user."""
    return (headers.get(WORKBENCH_HEADER) == "1" and "authorization" not in headers
            and IDENTITY_PATH_RE.fullmatch(url_path) is not None)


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


async def forward(
    state,
    request: Request,
    url: str,
    headers: dict,
    *,
    body: bytes | None,
    workspace_session: dict | None,
    api_path: str | None,
) -> Response:
    """Send to the upstream; ``workspace_session`` is set only for scoped RAGFlow requests."""
    # Raw streaming responses are forwarded without decompression.
    headers["accept-encoding"] = "identity"
    if workspace_session is not None and body is not None:
        headers.pop("content-length", None)
        headers.pop("content-encoding", None)
        headers["content-type"] = "application/json"
    outgoing = state.client.build_request(
        request.method,
        url,
        headers=headers,
        content=body if body is not None else request.stream(),
    )
    try:
        upstream = await state.client.send(outgoing, stream=True)
    except httpx.RequestError as exc:
        # The platform being down means the memory store is out of reach for this user.
        ragflow = url.startswith(state.ragflow)
        code = MemoryErrorCode.RAGFLOW_UNAVAILABLE if ragflow else MemoryErrorCode.STORE_UNAVAILABLE
        raise MemoryError(code=code) from exc
    response_headers = {
        k: v for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS
    }
    if workspace_session is not None:
        response_headers.pop("set-cookie", None)
        is_chat_path = _is_chat_path(api_path)
        is_search_path = api_path == "/searches" or api_path.startswith("/searches/")
        if is_chat_path and upstream.status_code == 200 and api_path not in {"/chat/completions"} and not api_path.endswith("/chat/completions"):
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
                strip_search_owner(payload, workspace_owner_marker("search", workspace_session["account_id"]))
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
                        "nickname": _profile_nickname(workspace_session, request.cookies.get(LANGUAGE_COOKIE)),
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
        dataset_detail = re.fullmatch(
            rf"/datasets/{re.escape(workspace_session['dataset_id'])}", api_path
        )
        if request.method == "GET" and (api_path == "/datasets" or dataset_detail):
            try:
                payload = json.loads(await upstream.aread())
            except (ValueError, UnicodeDecodeError):
                payload = None
            if isinstance(payload, dict):
                data = payload.get("data")
                datasets = data if isinstance(data, list) else [data]
                for dataset in datasets:
                    if isinstance(dataset, dict) and dataset.get("id") == workspace_session["dataset_id"]:
                        dataset["name"] = workspace_session["workspace_name"]
                await upstream.aclose()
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
