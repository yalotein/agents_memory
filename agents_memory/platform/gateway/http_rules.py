"""Gateway request rules: origin and cookie checks, path tests, authorizers and settings (split from app.py)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.token_vault import TokenVault

from .datasets import authorize_dataset
from .ownership import authorize_owned_chat, authorize_owned_search, authorize_tenant
from .policy import gateway_error
from .proxy import LANGUAGE_COOKIE

LANGUAGE_CODES = {"en": "en", "zh": "zh", "zh-Hans": "zh"}
# The platform's unversioned routes; everything under /am/ and /workbench goes to the platform too.
ROOT_PLATFORM_PATHS = {"/health", "/ready"}
HEALTH_TIMEOUT_S = 3
NOT_BUILT_PAGE = (
    '<!doctype html><html><head><meta charset="utf-8"><title>Documents are not set up</title></head><body>'
    "<h1>Documents are not set up on this server</h1><p>The RAGFlow web app is not built here. "
    'Memory, workspaces and access keys work in the <a href="/workbench">Workbench</a>.</p>'
    '<p lang="zh">此服务器未设置文档：这里没有构建 RAGFlow 网页应用。记忆、空间和访问密钥请在 '
    '<a href="/workbench">Workbench</a> 中使用。</p></body></html>'
)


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
    "owned_chat": authorize_owned_chat,
    "owned_search": authorize_owned_search,
    "tenant": authorize_tenant,
}


def _vault_from_env() -> TokenVault | None:
    """The workspace-token key ring; ``None`` when ``AM_RAGFLOW_TOKEN_KEYS`` is missing or does not parse."""
    try:
        return TokenVault.from_env()
    except ValueError:  # the message names the variable only; /healthz reports `token_keys`
        return None


async def check_health(state, web: Path) -> None:
    """Raise ``RAGFLOW_UNAVAILABLE`` naming every failed check (the gateway's ``/healthz``)."""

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
    checks = {
        "dist": (web / "index.html").is_file(),
        "token_keys": _vault_from_env() is not None,
        "ragflow": ragflow_ok,
        "platform": platform_ok,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"failed": failed})
