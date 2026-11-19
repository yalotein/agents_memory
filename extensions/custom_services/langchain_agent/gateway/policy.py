"""Route-policy table for RAGFlow REST paths behind the gateway.

Paths are relative to ``/api/v1``. The first matching rule wins; anything else,
any OPTIONS request, any ``/v1/*`` path and any non-canonical path is denied.
Not wired into dispatch yet (P0-3 does that).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, NamedTuple

from starlette.responses import Response

Scope = Literal["public", "session", "dataset", "owned_doc", "owned_chat", "owned_search", "retrieval", "deny"]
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
    _rule("POST", r"/(?:retrieval|datasets/search)", "retrieval"),
    _rule("POST", r"/datasets/(?P<dataset_id>ID)/search", "retrieval"),
    _rule("POST", r"/chat/(?:mindmap|recommendation)", "retrieval"),
    _rule("GET", r"/datasets", "dataset"),
    _rule("GET", r"/datasets/(?:tags/aggregation|metadata/flattened)", "dataset"),
    _rule("DELETE", r"/datasets/ID", "deny"),
    _rule(ALL_METHODS, r"/datasets/(?P<dataset_id>ID)(?:/.+)?", "dataset"),
    _rule("GET", r"/documents/images/(?P<image_id>[^/]+)", "owned_doc"),
    _rule("GET", r"/documents/(?P<doc_id>ID)(?:/preview)?", "owned_doc"),
    _rule("GET", r"/thumbnails", "owned_doc"),
    _rule("POST", r"/documents/ingest", "owned_doc"),
    _rule("GET POST", r"/chats", "owned_chat"),
    _rule("POST", r"/chats/ID/completions", "deny"),
    _rule("GET POST PUT PATCH DELETE", r"/chats/(?P<chat_id>ID)(?:/.+)?", "owned_chat"),
    _rule("POST", r"/chat/completions", "owned_chat"),
    _rule("POST", r"/openai/(?P<chat_id>ID)/chat/completions", "owned_chat"),
    _rule("GET POST", r"/searches", "owned_search"),
    _rule("GET PUT DELETE", r"/searches/(?P<search_id>ID)", "owned_search"),
    _rule("POST", r"/searches/(?P<search_id>ID)/completions?", "owned_search"),
)
DENY_RULE = RouteRule(frozenset(), re.compile(r"(?!)"), "deny")


def api_path_for(url_path: str) -> str:
    """Strip only a leading ``/api/v1``; ``/v1/*`` stays as is and is denied."""
    if url_path == "/api/v1" or url_path.startswith("/api/v1/"):
        return url_path[len("/api/v1"):] or "/"
    return url_path


def _non_canonical(api_path: str) -> bool:
    if not api_path.startswith("/") or "//" in api_path:
        return True
    # A `%` left after the server's single decode means double encoding.
    if any(ch in api_path for ch in ("\\", "%", "\x00")):
        return True
    return any(segment in {".", ".."} for segment in api_path.split("/"))


def classify(method: str, api_path: str) -> RouteRule:
    if _non_canonical(api_path):
        return DENY_RULE
    return next(
        (rule for rule in RULES if method in rule.methods and rule.path_regex.fullmatch(api_path)),
        DENY_RULE,
    )
