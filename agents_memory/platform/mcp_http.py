"""The memory MCP tools over authenticated streamable HTTP, mounted at ``/am/v1/mcp/``.

Team mode: a remote agent connects with only a bearer key (personal or pinned);
it holds no DSN and no RAGFlow key. Every request is authenticated with the same
live-principal resolver as the REST routes (a removed member's team key gets the
same 404 envelope), cookies are never read, and tool calls run as that bearer —
a credential passed as a tool argument is stripped by the server with a warning.

The transport is stateless JSON (no sessions, no SSE stream) and serves the
same ``build_server`` registry as stdio, with no operator keyring or env key.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.memory.json_body import parse_json_body
from agents_memory.memory.keyring import Keyring
from agents_memory.memory.server import build_server
from agents_memory.memory.server_auth import acting_as
from agents_memory.memory.web_api import MAX_BODY_BYTES

from .auth import live_principal
from .body_limit import Message, replay
from .error_handlers import _handle, render_error

MCP_IDENTITY_STATE_KEY = "am_identity"


def _default_server() -> FastMCP:
    # Never load an operator keyring or env key for a remote HTTP caller.
    return build_server(keyring=Keyring(), env_credentials=False)


def _install_call_handler(server: FastMCP) -> None:
    """Replace ``tools/call``: run the tool in a worker thread as the request's Identity.

    FastMCP runs sync tools inline on the event loop, and these tools do blocking
    Postgres/RAGFlow I/O — the same ``run_in_threadpool`` + ``asyncio.run`` as the RPC route.
    """
    lowlevel = server._mcp_server

    async def call(name: str, arguments: dict[str, Any]) -> Any:
        identity = lowlevel.request_context.request.scope["state"][MCP_IDENTITY_STATE_KEY]

        def run() -> Any:
            with acting_as(identity):
                return asyncio.run(server.call_tool(name, arguments))

        return await run_in_threadpool(run)

    lowlevel.call_tool(validate_input=False)(call)


async def _hand_off(request: Request, receive: Receive) -> Receive | Response:
    """Buffer a JSON POST body before the package gets it.

    The package's own POST handler answers only ``json.JSONDecodeError``, with its 400. Every
    other body the parser cannot take (JSON nested past its depth, an integer literal past the
    interpreter's digit limit, bytes that are not text) reached its outer handler, which logs the
    traceback and answers HTTP 500. A value the parser takes but that nests deeper than
    ``MAX_JSON_DEPTH`` is refused too: the package's validation fails on it, and its own error
    report needs the value's ``repr``, which the interpreter gives up on first, so the request
    is left with no answer. Such bodies get the platform's 400 here, as the tools RPC answers
    them. Every other body is handed on as it came, so the package parses it and answers as
    before, its own body cap included.
    """
    media_types = [
        part.strip() for part in request.headers.get("content-type", "").split(";")[0].split(",")
    ]
    if request.method != "POST" or "application/json" not in media_types:  # the package's own test
        return receive
    messages: list[Message] = []
    size = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":  # the caller went away mid-body
            return replay(messages, receive)
        size += len(message.get("body", b""))
        if size > MAX_BODY_BYTES or not message.get("more_body", False):
            break
    if size > MAX_BODY_BYTES:
        return replay(messages, receive)  # past the cap the package answers its own 413
    try:
        parse_json_body(b"".join(part.get("body", b"") for part in messages))
    except json.JSONDecodeError:  # malformed JSON, the one body the package answers itself
        pass
    except (ValueError, RecursionError):
        return render_error(
            request, "VALIDATION_ERROR", {"fields": [{"field": "body", "reason": "json_invalid"}]}
        )
    return replay(messages, receive)


class McpHttpTransport:
    """ASGI app: bearer auth in front of FastMCP's stateless streamable-HTTP app."""

    def __init__(self, server_factory: Callable[[], FastMCP] | None = None) -> None:
        self._server_factory = server_factory or _default_server
        self._app: ASGIApp | None = None

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Serve while entered; without a configured store every request is 503."""
        if resolve_dsn(APP_DSN_ENV, required=False) is None:
            yield
            return
        server = self._server_factory()
        server.settings.stateless_http = True
        server.settings.json_response = True
        server.settings.streamable_http_path = "/"
        server.settings.max_request_body_size = MAX_BODY_BYTES
        # Safe: this mount accepts only bearer keys, never cookies, so DNS rebinding gains nothing.
        server.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
        _install_call_handler(server)
        app = server.streamable_http_app()
        async with server.session_manager.run():
            self._app = app
            try:
                yield
            finally:
                self._app = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # running() owns the session manager; no lifespan forwarding
            return
        request = Request(scope, receive)
        if self._app is None:
            response = render_error(request, "STORE_UNAVAILABLE")
        else:
            authorization = request.headers.get("authorization")  # cookies are never read
            if not authorization:
                response = render_error(request, "UNAUTHORIZED", {"reason": "missing"})
            else:
                try:
                    identity = await run_in_threadpool(
                        lambda: live_principal.require_identity(
                            live_principal.require_live_principal(authorization)
                        )
                    )
                except Exception as exc:
                    response = await _handle(request, exc)
                else:
                    scope.setdefault("state", {}).update(
                        {MCP_IDENTITY_STATE_KEY: identity, "authenticated": True}
                    )
                    handed = await _hand_off(request, receive)
                    if isinstance(handed, Response):
                        await handed(scope, receive, send)
                    else:
                        await self._app(scope, handed, send)
                    return  # the answers prepared above are sent by the last line
        await response(scope, receive, send)
