"""Request body limit for the platform's JSON routes.

A JSON route reads the whole body before it validates anything, so without a limit one
unauthenticated request made the platform hold a body of any size (several times its size by
the time it was parsed). :class:`BodyLimit` sits just ahead of the routers and reads at most
``MAX_BODY_BYTES`` of every ``/am/v1`` request body itself; past that it answers ``413
PAYLOAD_TOO_LARGE`` and no route runs. A body within the limit is handed on unchanged.

The limit reads the body first and refuses it with a normal answer, so the refusal is
rate limited and traced like any other ``4xx`` and is never a failure to a route's circuit
breaker. The ``/am/v1/mcp`` mount (either spelling) and ``/am/v1/tools/`` are left alone: they
cap their own bodies at ``web_api.MAX_BODY_BYTES``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request

from .error_handlers import render_error

MAX_BODY_BYTES = 1024 * 1024
LIMITED_PREFIX = "/am/v1/"
# The MCP mount (either spelling) and the tools RPC cap their own bodies at 16 MiB.
SELF_CAPPED_PREFIXES = ("/am/v1/mcp", "/am/v1/tools/")

Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


def _limited(path: str) -> bool:
    return path.startswith(LIMITED_PREFIX) and not path.startswith(SELF_CAPPED_PREFIXES)


def replay(messages: list[Message], receive: Receive) -> Receive:
    """A ``receive`` that yields the buffered messages as they came, then answers whatever the
    real one does. The framing (each message's ``more_body``) is kept, so an app that caps bodies
    itself, as the MCP package does, reads the same stream it would have (also used by
    :mod:`agents_memory.platform.mcp_http`)."""
    left = iter(messages)

    async def replayed() -> Message:
        message = next(left, None)
        return await receive() if message is None else message

    return replayed


class BodyLimit:
    """Pure ASGI middleware: ``413 PAYLOAD_TOO_LARGE`` past ``limit_bytes`` on the limited routes."""

    def __init__(
        self, app: Callable[..., Awaitable[None]], limit_bytes: int = MAX_BODY_BYTES
    ) -> None:
        self.app = app
        self.limit_bytes = limit_bytes

    async def __call__(self, scope: Message, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _limited(scope["path"]):
            await self.app(scope, receive, send)
            return
        buffered: list[Message] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":  # the caller went away mid-body
                await self.app(scope, receive, send)
                return
            size += len(message.get("body", b""))
            if size > self.limit_bytes:
                response = render_error(
                    Request(scope), "PAYLOAD_TOO_LARGE", {"limit_bytes": self.limit_bytes}
                )
                await response(scope, receive, send)
                return
            buffered.append(message)
            if not message.get("more_body", False):
                break
        await self.app(scope, replay(buffered, receive), send)
