"""Authenticated browser transport for the existing memory tools.

An HTTP caller supplies its own bearer key. Operator aliases and environment
fallback keys are never exposed through this transport. All business operations
still pass through the same MCP guard and scoped repository.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from .keyring import Keyring
from .server import TOOL_ORDER, build_server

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
        raise HTTPException(status_code=401, detail="A bearer API key is required")
    return key.strip()


def _payload(result: Any) -> dict:
    # FastMCP returns (content, structuredContent) for typed dictionary tools.
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if isinstance(result, dict):
        return result
    raise RuntimeError("memory tool did not return a structured result")


def _response(payload: dict) -> JSONResponse:
    code = payload.get("error", {}).get("code")
    if code == "INTERNAL_ERROR":
        payload = {"error": {"code": code, "message": "Memory operation failed"}}
    status = {"UNAUTHORIZED": 401, "NOT_FOUND": 404, "CONFLICT": 409, "VALIDATION_ERROR": 400,
              "MEMORY_STORE_UNAVAILABLE": 503, "INTERNAL_ERROR": 500}.get(code, 200)
    return JSONResponse(payload, status_code=status, headers=PRIVATE_HEADERS)


def create_router(server_factory=None) -> APIRouter:
    """Create a lazily configured router; no database access during imports."""
    router = APIRouter()
    instance = None

    def server():
        nonlocal instance
        if instance is None:
            # Never load an operator keyring for a remote HTTP caller.
            instance = server_factory() if server_factory else build_server(keyring=Keyring())
        return instance

    async def call(name: str, arguments: dict) -> dict:
        try:
            mcp = server()
            # These guarded tools perform synchronous Postgres/RAGFlow I/O.
            # FastMCP validates them but does not offload synchronous functions.
            result = await run_in_threadpool(lambda: asyncio.run(mcp.call_tool(name, arguments)))
            return _payload(result)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail="Memory service is unavailable") from exc
        except Exception as exc:
            # Do not echo keys, raw SQL, DSNs, or invalid argument values.
            raise HTTPException(status_code=400, detail="Invalid memory operation") from exc

    @router.get("/workbench", include_in_schema=False)
    def workbench():
        return FileResponse(WEB / "index.html", headers=PRIVATE_HEADERS)

    @router.get("/workbench/{asset}", include_in_schema=False)
    def asset(asset: str):
        if asset not in {"app.js", "style.css", "favicon.svg", "guide.html"}:
            raise HTTPException(status_code=404)
        return FileResponse(WEB / asset, headers=PRIVATE_HEADERS)

    @router.get("/memory/tools")
    async def tools(request: Request):
        key = _bearer(request)
        authenticated = await call("index_projection_stats", {"api_key": key})
        if "error" in authenticated:
            return _response(authenticated)
        catalog = []
        for tool in await server().list_tools():
            schema = dict(tool.inputSchema)
            schema["properties"] = {k: v for k, v in schema.get("properties", {}).items()
                                    if k not in {"api_key", "key_alias"}}
            schema["required"] = [k for k in schema.get("required", [])
                                  if k not in {"api_key", "key_alias"}]
            catalog.append({"name": tool.name, "description": tool.description or "", "schema": schema})
        return JSONResponse({"tools": catalog}, headers=PRIVATE_HEADERS)

    @router.post("/memory/tools/{name}")
    async def execute(name: str, request: Request):
        key = _bearer(request)
        if name not in TOOL_ORDER:
            raise HTTPException(status_code=404, detail="Unknown memory operation")
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="Request exceeds 16 MiB")
            chunks.append(chunk)
        try:
            arguments = json.loads(b"".join(chunks))
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Expected a JSON object") from exc
        if not isinstance(arguments, dict) or {"api_key", "key_alias"}.intersection(arguments):
            raise HTTPException(status_code=400, detail="Credentials belong in the Authorization header")
        arguments["api_key"] = key
        return _response(await call(name, arguments))

    return router
