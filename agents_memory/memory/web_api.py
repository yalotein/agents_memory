"""Authenticated browser transport for the existing memory tools.

An HTTP caller supplies its own bearer credential. Operator aliases and environment
fallback keys are never exposed through this transport. All business operations
still pass through the same MCP guard and scoped repository.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from agents_memory.auth.apikey import Identity

from .error_catalog import error_body, http_status, pick_lang
from .errors import MemoryError, MemoryErrorCode, invalid_field, note_dead_store
from .json_body import parse_json_body
from .keyring import Keyring
from .server import build_server
from .server_auth import acting_as
from .verbs import TOOL_ORDER, tool_result

logger = logging.getLogger(__name__)
WEB = Path(__file__).with_name("web")
# Every shipped file under web/ except the page itself and node's package.json.
WORKBENCH_ASSETS = frozenset(
    p.relative_to(WEB).as_posix() for p in WEB.rglob("*") if p.is_file()
) - {"index.html", "package.json"}
MAX_BODY_BYTES = 16 * 1024 * 1024
PRIVATE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def _response(payload: dict, request: Request) -> JSONResponse:
    """A tool result, or its catalog envelope re-rendered in the caller's language.

    A tool's dead-store envelope is rendered here rather than by the error handlers, so the route's
    breaker learns of it from the flag this raises on the request."""
    error = payload.get("error")
    if not isinstance(error, dict):
        return JSONResponse(payload, headers=PRIVATE_HEADERS)
    code = str(error.get("code"))
    note_dead_store(request.state, code)
    lang = pick_lang(request.headers.get("accept-language"), request.cookies.get("am_ui_language"))
    body = error_body(code, lang, error.get("details"), getattr(request.state, "request_id", None))
    headers = {**PRIVATE_HEADERS, **({"Retry-After": "5"} if code == "WORKSPACE_PREPARING" else {})}
    return JSONResponse(body, status_code=http_status(body["error"]["code"]), headers=headers)


def create_assets_router() -> APIRouter:
    """The Workbench page and its assets (``/workbench*``), same-origin and unversioned."""
    router = APIRouter()

    @router.api_route("/workbench", methods=["GET", "HEAD"], include_in_schema=False)
    def workbench():
        return FileResponse(WEB / "index.html", headers=PRIVATE_HEADERS)

    @router.api_route("/workbench/{asset:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def asset(asset: str):
        if not asset:  # `/workbench/` is the page itself, so the gateway never redirects off-origin
            return workbench()
        if asset not in WORKBENCH_ASSETS:
            raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "route"})
        return FileResponse(WEB / asset, headers=PRIVATE_HEADERS)

    return router


def create_tools_router(
    require_identity: Callable[..., Identity | Awaitable[Identity]],
    server_factory: Callable[[], Any] | None = None,
) -> APIRouter:
    """``/tools``, ``/tools/{mcp}`` and ``/workspaces``; mounted under ``/am/v1``.

    ``require_identity`` is the FastAPI dependency that authenticates the
    bearer (live membership included). The server is built lazily, so imports
    never touch the database.
    """
    router = APIRouter()
    instance = None
    both = {"x-am-credentials": ["personal", "pinned"]}

    def server():
        nonlocal instance
        if server_factory:  # the factory owns caching (the app keeps one per shared repo)
            return server_factory()
        if instance is None:
            # Never load an operator keyring or env key for a remote HTTP caller.
            instance = build_server(keyring=Keyring(), env_credentials=False)
        return instance

    async def call(name: str, arguments: dict, identity: Identity, request: Request) -> dict:
        def run():
            with acting_as(identity):
                return asyncio.run(mcp.call_tool(name, arguments))

        # Do not echo keys, raw SQL, DSNs, or invalid argument values.
        try:
            mcp = server()
            # These guarded tools perform synchronous Postgres/RAGFlow I/O.
            # FastMCP validates them but does not offload synchronous functions.
            return tool_result(await run_in_threadpool(run))
        except RuntimeError as exc:
            raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE) from exc
        except Exception as exc:
            rid = getattr(request.state, "request_id", None)
            logger.exception("memory tool %s failed request_id=%s", name, rid)
            raise MemoryError(code=MemoryErrorCode.INTERNAL_ERROR) from exc

    @router.get("/tools", openapi_extra=both)
    async def list_tools(identity: Identity = Depends(require_identity)):
        """The canonical tool catalog; authenticates the caller, runs no tool."""
        try:
            listed = await server().list_tools()
        except RuntimeError as exc:  # e.g. AGENTS_MEMORY_DSN unset
            raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE) from exc
        catalog = [
            {"name": t.name, "description": t.description or "", "input_schema": t.inputSchema}
            for t in listed
        ]
        return JSONResponse({"tools": catalog}, headers=PRIVATE_HEADERS)

    @router.post("/tools/{mcp}", openapi_extra=both)
    async def call_tool(mcp: str, request: Request, identity: Identity = Depends(require_identity)):
        """Run one tool with the JSON body as its arguments (16 MiB max)."""
        if mcp not in TOOL_ORDER:
            raise MemoryError(code=MemoryErrorCode.UNKNOWN_TOOL, details={"tool": mcp})
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                raise MemoryError(
                    code=MemoryErrorCode.PAYLOAD_TOO_LARGE, details={"limit_bytes": MAX_BODY_BYTES}
                )
            chunks.append(chunk)
        try:
            arguments = parse_json_body(b"".join(chunks))
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            # Not JSON, bytes that are not text, an integer literal past the interpreter's digit
            # limit, JSON nested past the parser's depth or past MAX_JSON_DEPTH: the caller's body
            # like a malformed one, and left alone it reached the handlers as a 500.
            raise invalid_field("body", "json_object") from exc
        if not isinstance(arguments, dict):
            raise invalid_field("body", "json_object")
        # Credentials (and every other argument outside the tool schema) are rejected by call_tool,
        # with the argument name only; values are never echoed.
        return _response(await call(mcp, arguments, identity, request), request)

    @router.get("/workspaces", openapi_extra=both)
    async def list_workspaces(request: Request, identity: Identity = Depends(require_identity)):
        """The ``list_workspaces`` tool result (one implementation, run as the caller)."""
        return _response(await call("list_workspaces", {}, identity, request), request)

    return router
