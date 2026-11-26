"""The platform's request body limit (final review AMDOOR-1).

A JSON route reads the whole body before it validates anything. Without a limit one
unauthenticated sign-in request made the platform buffer a body of any size, and only then
answer 400. ``body_limit.BodyLimit``, added just ahead of the routers, reads at most 1 MiB
itself: a larger body is ``413 PAYLOAD_TOO_LARGE`` and no route runs.
"""

from __future__ import annotations

import resource
import sys

import pytest
from fastapi.testclient import TestClient

from agents_memory.platform.app import create_app
from agents_memory.platform.body_limit import MAX_BODY_BYTES, _limited

MIB = 1024 * 1024
CHUNK = 65536
SESSION = "/am/v1/auth/session"


def _peak_rss_bytes() -> int:
    """The process's high-water RSS in bytes (macOS reports bytes, Linux kilobytes)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def _json(extra_bytes: int) -> bytes:
    """A sign-in body whose email holds ``extra_bytes`` characters."""
    return b'{"email": "' + b"a" * extra_bytes + b'", "password": "throwaway-pass-123"}'


@pytest.mark.parametrize(
    ("path", "limited"),
    [
        (SESSION, True),
        ("/am/v1/agent/messages", True),
        ("/am/v1/teams/team_a/retention/runs", True),
        ("/am/v1/tools", True),  # ``GET /tools`` takes no body
        ("/am/v1/tools/recall", False),  # caps its own body at 16 MiB
        ("/am/v1/mcp", False),
        ("/am/v1/mcp/", False),
        ("/health", False),
        ("/ready", False),
        ("/workbench/session", False),
    ],
)
def test_only_the_platform_json_routes_are_limited(path: str, limited: bool) -> None:
    assert _limited(path) is limited


def test_an_oversized_sign_in_body_is_413_before_any_route_reads_it() -> None:
    response = TestClient(create_app()).post(
        SESSION,
        content=_json(MAX_BODY_BYTES),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "PAYLOAD_TOO_LARGE"
    assert error["details"] == {"limit_bytes": MAX_BODY_BYTES}
    # The refusal is an answer of the platform: it carries the request id the caller sent.
    sent = "0b6f2b1e-8a43-4a51-9a3c-2f1d5c6e7a80"
    response = TestClient(create_app()).post(
        SESSION, content=_json(MAX_BODY_BYTES), headers={"X-Request-ID": sent}
    )
    assert response.status_code == 413
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"] == sent


def test_a_body_within_the_limit_reaches_its_route() -> None:
    """One byte under the limit: the route runs and validates, as before the limit existed."""
    body = _json(MAX_BODY_BYTES - len(_json(0)) - 1)
    assert len(body) == MAX_BODY_BYTES - 1
    response = TestClient(create_app()).post(SESSION, content=body)
    assert response.status_code == 400  # the route's own VALIDATION_ERROR (email too long)
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_a_get_on_a_limited_route_is_untouched() -> None:
    """Most routes take no body: a GET passes the limit and reaches its own auth dependency."""
    response = TestClient(create_app()).get("/am/v1/keys")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    ("path", "code"),  # what the route itself answers here, with no credential and no store
    [
        ("/am/v1/tools/recall", "UNAUTHORIZED"),
        ("/am/v1/mcp", "STORE_UNAVAILABLE"),
        ("/am/v1/mcp/", "STORE_UNAVAILABLE"),
    ],
)
def test_the_self_capped_routes_are_left_to_their_own_limit(path: str, code: str) -> None:
    """Two MiB is past the platform's 1 MiB and within the 16 MiB these routes allow themselves."""
    response = TestClient(create_app()).post(
        path, content=b"a" * (2 * MIB), headers={"Content-Type": "application/json"}
    )
    assert response.status_code != 413
    assert response.json()["error"]["code"] == code


async def test_a_192_mib_sign_in_body_is_refused_with_a_flat_peak_rss() -> None:
    """The reviewer's case: 192 MiB of JSON, handed to the app in 64 KiB pieces made on demand, so
    the caller holds no copy. The app stops reading past the limit and its peak RSS stays flat."""
    app = create_app()
    before = _peak_rss_bytes()

    status, handed = await _post_sign_in(app, extra_bytes=192 * MIB)

    growth = _peak_rss_bytes() - before
    assert status == 413
    assert handed <= MAX_BODY_BYTES + CHUNK, "the app kept reading past its limit"
    assert growth < 64 * MIB, f"peak RSS grew by {growth // MIB} MiB on one request"


async def _post_sign_in(app, *, extra_bytes: int, chunk: int = CHUNK) -> tuple[int, int]:
    """POST one sign-in body to ``app`` as a server would; ``(status, bytes handed to the app)``."""
    path = SESSION
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json"), (b"host", b"testserver")],
        "client": ("127.0.0.1", 40000),
        "server": ("testserver", 80),
    }
    pieces = _sign_in_pieces(extra_bytes, chunk)
    handed = 0
    out = {"status": None}

    async def receive():
        nonlocal handed
        piece = next(pieces, None)
        if piece is None:
            return {"type": "http.request", "body": b"", "more_body": False}
        handed += len(piece)
        return {"type": "http.request", "body": piece, "more_body": True}

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]

    await app(scope, receive, send)
    return out["status"], handed


def _sign_in_pieces(extra_bytes: int, chunk: int):
    """The sign-in body as ``chunk``-byte pieces, each made when it is asked for."""
    yield b'{"email": "'
    remaining = extra_bytes
    while remaining > 0:
        size = min(chunk, remaining)
        remaining -= size
        yield b"a" * size
    yield b'", "password": "throwaway-pass-123"}'
