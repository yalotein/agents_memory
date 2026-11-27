"""Route-policy table for RAGFlow REST paths behind the gateway.

Paths are relative to ``/api/v1``. The first matching rule wins; anything else,
any OPTIONS request, any ``/v1/*`` path and any non-canonical path is denied.
`gateway.app.route` dispatches every RAGFlow request through `classify`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, NamedTuple
from uuid import uuid4

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from agents_memory.memory.error_catalog import error_body, http_status, pick_lang
from agents_memory.memory.errors import REQUEST_ID, MemoryError, MemoryErrorCode, invalid_field

MAX_BODY_BYTES = 1024 * 1024  # bodies the gateway parses itself
Scope = Literal["public", "session", "tenant", "dataset", "owned_chat", "owned_search", "deny"]
ID = r"[^/]+"


@dataclass(frozen=True)
class RouteRule:
    methods: frozenset[str]
    path_regex: re.Pattern[str]
    scope: Scope


class ScopeResult(NamedTuple):
    allowed: bool
    body: bytes | None = None
    response: Response | None = None
    query: dict[str, str] | None = None


def _rule(methods: str, regex: str, scope: Scope) -> RouteRule:
    return RouteRule(frozenset(methods.split()), re.compile(regex.replace("ID", ID)), scope)


ALL_METHODS = "GET HEAD POST PUT PATCH DELETE"
RULES: tuple[RouteRule, ...] = (
    _rule("GET", r"/language", "public"),
    _rule("GET PATCH", r"/users/me", "session"),
    _rule("GET", r"/users/me/models", "session"),
    _rule("POST", r"/auth/logout", "session"),
    _rule("GET", r"/system/(?:version|config)", "session"),
    _rule("GET", r"/models(?:/default)?", "session"),
    _rule("POST", r"/documents/upload", "session"),
    _rule("POST", r"/chat/audio/(?:speech|transcription)", "session"),
    # Every non-public row is forwarded with the workspace's own token; RAGFlow tenant-checks the ids
    # (P10-1). `tenant` rows also check team members' private chat and search ids (`authorize_tenant`).
    _rule("POST", r"/(?:retrieval|datasets/search)", "tenant"),
    _rule("POST", r"/datasets/ID/search", "tenant"),
    _rule("POST", r"/chat/(?:mindmap|recommendation)", "tenant"),
    _rule("GET", r"/datasets", "tenant"),
    _rule("GET", r"/datasets/(?:tags/aggregation|metadata/flattened)", "tenant"),
    _rule("DELETE", r"/datasets/ID", "deny"),
    # `dataset`: the PUT strip and the `?type=web` upload deny only.
    _rule(ALL_METHODS, r"/datasets/(?P<dataset_id>ID)(?:/.+)?", "dataset"),
    _rule("GET", r"/documents/images/[^/]+", "tenant"),
    _rule("GET", r"/documents/ID(?:/preview)?", "tenant"),
    _rule("GET", r"/thumbnails", "tenant"),
    _rule("POST", r"/documents/ingest", "tenant"),
    _rule("GET POST", r"/chats", "owned_chat"),
    _rule("POST", r"/chats/ID/completions", "deny"),
    _rule("GET POST PUT PATCH DELETE", r"/chats/(?P<chat_id>ID)(?:/.+)?", "owned_chat"),
    _rule("POST", r"/chat/completions", "owned_chat"),
    _rule("POST", r"/openai/(?P<chat_id>ID)/chat/completions", "owned_chat"),
    _rule("GET POST", r"/searches", "owned_search"),
    _rule("GET PUT DELETE", r"/searches/(?P<search_id>ID)", "owned_search"),
    _rule("POST", r"/searches/(?P<search_id>ID)/completions?", "owned_search"),
    _rule(ALL_METHODS, r"/agents/ID/webhook(?:/.*)?", "deny"),
    _rule("POST", r"/agents/test_db_connection", "deny"),
    _rule("GET POST PUT DELETE", r"/agents(?:/.+)?", "tenant"),
    _rule("GET POST PUT DELETE", r"/memories(?:/.+)?", "tenant"),
    _rule("GET POST PUT DELETE", r"/messages(?:/.+)?", "tenant"),
    _rule("GET POST DELETE", r"/files(?:/.+)?", "tenant"),
    _rule("GET", r"/workspace-files/ID/versions", "tenant"),
)
DENY_RULE = RouteRule(frozenset(), re.compile(r"(?!)"), "deny")


def api_path_for(url_path: str) -> str:
    """Strip only a leading ``/api/v1``; ``/v1/*`` stays as is and is denied."""
    if url_path == "/api/v1" or url_path.startswith("/api/v1/"):
        return url_path[len("/api/v1") :] or "/"
    return url_path


async def read_json(request: Request):
    """``request.json()`` with the 1 MiB cap counted before parsing (B14, ADV-06).

    For every body the gateway parses itself; streamed forwards (uploads, /am/v1) never come here.
    A body the parser cannot take is the caller's ``VALIDATION_ERROR``: JSON nested far deeper
    than it allows raises ``RecursionError``, which passed the routes' ``ValueError`` handlers and
    came out as a bare 500.
    """
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise MemoryError(
                code=MemoryErrorCode.PAYLOAD_TOO_LARGE, details={"limit_bytes": MAX_BODY_BYTES}
            )
        chunks.append(chunk)
    request._body = b"".join(
        chunks
    )  # Starlette's own cache: request.json() and a later forward reuse it
    try:
        return await request.json()
    except RecursionError as exc:
        raise invalid_field("body", "json_invalid") from exc


def gateway_error(
    request: Request, code: str, details: dict | None = None, headers=None
) -> JSONResponse:
    """The catalog envelope in the ``am_ui_language`` cookie's language.

    On ``/api`` and ``/v1`` paths RAGFlow's axios layer reads ``code``/``message``,
    so those bodies keep RAGFlow's ``{code, message, data}`` plus the ``error`` object.
    """
    lang = pick_lang(None, request.cookies.get("am_ui_language"))
    body = error_body(
        code, lang, details, REQUEST_ID.get() if REQUEST_ID.get() != "-" else str(uuid4())
    )
    status = http_status(body["error"]["code"])
    if request.url.path.lstrip("/").startswith(("api/", "v1/")):
        body["error"]["details"].update(method=request.method, path=api_path_for(request.url.path))
        body = {"code": status, "message": body["error"]["message"], "data": False, **body}
    return JSONResponse(body, status_code=status, headers=headers)


def _non_canonical(api_path: str) -> bool:
    # A trailing slash would let `(?:/.+)?` rules match a path RAGFlow routes differently.
    if (
        not api_path.startswith("/")
        or "//" in api_path
        or (api_path != "/" and api_path.endswith("/"))
    ):
        return True
    # A `%` left after the server's single decode means double encoding. A decoded `?`, `#` or `;`
    # would split the path again upstream, and control characters have no place in a route.
    if any(ch in "\\%?#;" or ord(ch) < 0x21 or ord(ch) == 0x7F for ch in api_path):
        return True
    return any(segment in {".", ".."} for segment in api_path.split("/"))


def classify(method: str, api_path: str) -> RouteRule:
    if _non_canonical(api_path):
        return DENY_RULE
    return next(
        (rule for rule in RULES if method in rule.methods and rule.path_regex.fullmatch(api_path)),
        DENY_RULE,
    )


# One (method, path) probe per denied RAGFlow family; the tests and the route audit use it.
DENIED_FAMILIES: tuple[tuple[str, str], ...] = (
    ("POST", "/api/v1/file/rm"),
    ("GET", "/api/v1/document/get/doc-a"),
    ("GET", "/api/v1/system/tokens"),
    ("POST", "/api/v1/system/tokens"),
    ("DELETE", "/api/v1/system/tokens/t1"),
    ("GET", "/api/v1/tenants"),
    ("GET", "/api/v1/providers"),
    ("PATCH", "/api/v1/models/default"),
    ("POST", "/api/v1/mcp/servers"),
    ("GET", "/api/v1/connectors"),
    ("POST", "/api/v1/agents_openai/a1/chat/completions"),
    ("POST", "/api/v1/chats_openai/c1/chat/completions"),
    ("POST", "/api/v1/dify/retrieval"),
    ("GET", "/api/v1/admin/users"),
    ("POST", "/api/v1/datasets"),
    ("DELETE", "/api/v1/datasets/ds-a"),
    ("GET", "/v1/document/download/x"),
    ("GET", "/api/v1/datasets/ds-a/%2e%2e/%2e%2e/system/tokens"),
    ("GET", "//api/v1/datasets"),
    # An encoded `?` or `#` must not walk a denied route past its rule (R11).
    ("POST", "/api/v1/agents/test_db_connection%3F"),
    ("POST", "/api/v1/agents/a1/webhook%3F"),
    ("POST", "/api/v1/agents/a1/webhook%23"),
    ("POST", "/api/v1/chats/c1/completions%3F"),
    ("DELETE", "/api/v1/datasets/ds-a%3F/x"),
    ("POST", "/api/v1/datasets/ds-a/documents%3Ftype=web%26x="),
)
