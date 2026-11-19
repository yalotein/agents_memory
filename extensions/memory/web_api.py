"""Authenticated browser transport for the existing memory tools.

An HTTP caller supplies its own bearer key. Operator aliases and environment
fallback keys are never exposed through this transport. All business operations
still pass through the same MCP guard and scoped repository.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from extensions.auth.apikey import AuthError

from .error_catalog import error_body, http_status, pick_lang
from .errors import MemoryError, MemoryErrorCode, invalid_field
from .keyring import Keyring
from .server import build_server
from .server_auth import acting_as
from .verbs import ALIASES, CREDENTIAL_ARGS, TOOL_ORDER, tool_result

WEB = Path(__file__).with_name("web")
MAX_BODY_BYTES = 16 * 1024 * 1024
PRIVATE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def _bearer(request: Request) -> str:
    authorization = request.headers.get("authorization", "")
    scheme, _, key = authorization.partition(" ")
    if scheme.lower() != "bearer" or not key.strip():
        raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": "missing"})
    return key.strip()


def _response(payload: dict, request: Request) -> JSONResponse:
    """A tool result, or its catalog envelope re-rendered in the caller's language."""
    error = payload.get("error")
    if not isinstance(error, dict):
        return JSONResponse(payload, headers=PRIVATE_HEADERS)
    code = str(error.get("code"))
    lang = pick_lang(request.headers.get("accept-language"), request.cookies.get("am_ui_language"))
    body = error_body(code, lang, error.get("details"), getattr(request.state, "request_id", None))
    return JSONResponse(body, status_code=http_status(body["error"]["code"]), headers=PRIVATE_HEADERS)


def create_router(server_factory=None) -> APIRouter:
    """Create a lazily configured router; no database access during imports."""
    router = APIRouter()
    instance = None

    def server():
        nonlocal instance
        if instance is None:
            # Never load an operator keyring or env key for a remote HTTP caller.
            instance = server_factory() if server_factory else build_server(
                keyring=Keyring(), env_credentials=False)
        return instance

    async def caller(key: str):
        """Resolve the bearer to an identity; failures raise the catalog error."""
        try:
            resolver = server().resolver
        except RuntimeError as exc:  # e.g. AGENTS_MEMORY_DSN unset
            raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE) from exc
        try:
            return await run_in_threadpool(resolver.resolve, key)
        except AuthError as exc:
            raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": exc.reason}) from exc

    async def call(name: str, arguments: dict, identity) -> dict:
        def run():
            with acting_as(identity):
                return asyncio.run(mcp.call_tool(name, arguments))

        try:
            mcp = server()
            # These guarded tools perform synchronous Postgres/RAGFlow I/O.
            # FastMCP validates them but does not offload synchronous functions.
            return tool_result(await run_in_threadpool(run))
        except RuntimeError as exc:
            raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE) from exc
        except Exception as exc:
            # Do not echo keys, raw SQL, DSNs, or invalid argument values.
            raise MemoryError(code=MemoryErrorCode.VALIDATION_ERROR, details={"tool": name}) from exc

    @router.get("/workbench", include_in_schema=False)
    def workbench():
        return FileResponse(WEB / "index.html", headers=PRIVATE_HEADERS)

    @router.get("/workbench/{asset}", include_in_schema=False)
    def asset(asset: str):
        if asset not in {"app.js", "style.css", "favicon.svg", "guide.html"}:
            raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "route"})
        return FileResponse(WEB / asset, headers=PRIVATE_HEADERS)

    @router.get("/memory/tools")
    async def tools(request: Request):
        await caller(_bearer(request))
        catalog = []
        for tool in await server().list_tools():
            catalog.append({"name": tool.name, "description": tool.description or "", "schema": tool.inputSchema})
        return JSONResponse({"tools": catalog}, headers=PRIVATE_HEADERS)

    @router.post("/memory/tools/{name}")
    async def execute(name: str, request: Request):
        key = _bearer(request)
        if name not in TOOL_ORDER and name not in ALIASES:  # aliases answer DEPRECATED_NAME
            raise MemoryError(code=MemoryErrorCode.UNKNOWN_TOOL, details={"tool": name})
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                raise MemoryError(code=MemoryErrorCode.PAYLOAD_TOO_LARGE)
            chunks.append(chunk)
        try:
            arguments = json.loads(b"".join(chunks))
        except (ValueError, UnicodeDecodeError) as exc:
            raise invalid_field("body", "json_object") from exc
        if not isinstance(arguments, dict):
            raise invalid_field("body", "json_object")
        if CREDENTIAL_ARGS.intersection(arguments):
            # Credentials belong in the Authorization header; values are never echoed.
            fields = [{"field": k, "reason": "credential_in_body"}
                      for k in sorted(CREDENTIAL_ARGS.intersection(arguments))]
            raise MemoryError(code=MemoryErrorCode.VALIDATION_ERROR, details={"fields": fields})
        return _response(await call(name, arguments, await caller(key)), request)

    return router
