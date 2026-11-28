"""P6-7: the memory tools over authenticated streamable HTTP at ``/am/v1/mcp/`` (real QA Postgres).

The last four tests need no store: the mount over the real ``mcp`` package with a tool-less
server and a stand-in for the bearer check.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import _teams_api_support
import pytest
import sqlalchemy as sa
from _teams_api_support import requires_db
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.server.fastmcp import FastMCP

from agents_memory.auth.apikey import AuthError, Identity
from agents_memory.memory import keymint
from agents_memory.memory._dsn import APP_DSN_ENV
from agents_memory.memory.json_body import MAX_JSON_DEPTH
from agents_memory.memory.verbs import VERBS
from agents_memory.platform import mcp_http
from agents_memory.platform.error_handlers import add_error_handlers
from agents_memory.platform.mcp_http import McpHttpTransport

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world

RPC = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
HDR = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def _key(client: Any) -> str:
    return client.headers["Authorization"].removeprefix("Bearer ")


@pytest.fixture
def platform(world: Any) -> SimpleNamespace:
    """An unauthenticated client plus two personal keys of two new accounts."""
    alice, bob = world.client("mcp-a"), world.client("mcp-b")
    return SimpleNamespace(client=TestClient(world.app), alice=alice, bob=bob)


@pytest.fixture
def removed_member_pinned_key(world: Any) -> str:
    """A team key whose member was removed out of band (the key itself stays active)."""
    owner, member = world.client("mcp-owner"), world.client("mcp-member")
    team = world.team(owner, members=(member,))
    with world.engine.begin() as conn:  # the owner: seeds bypass RLS
        key, _ = keymint.mint_key(
            conn, sub=member.user_id, tenant=team, user=member.user_id, tenant_origin="team"
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"),
            {"t": team, "u": member.user_id},
        )
    return key


def _bearer(key: str) -> dict[str, str]:
    return {**HDR, "Authorization": f"Bearer {key}"}


@requires_db
def test_tools_list_needs_bearer_and_matches_registry(platform):
    r = platform.client.post("/am/v1/mcp/", json=RPC, headers=HDR)
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    assert r.json()["error"]["code"] == "UNAUTHORIZED"
    r = platform.client.post("/am/v1/mcp/", json=RPC, headers=_bearer(_key(platform.alice)))
    tools = r.json()["result"]["tools"]
    assert {t["name"] for t in tools} == {v.mcp for v in VERBS if v.mcp} and len(tools) == 26
    assert not any(
        {"api_key", "key_alias"} & t["inputSchema"].get("properties", {}).keys() for t in tools
    )


@requires_db
def test_call_runs_as_the_bearer_not_an_argument(platform):
    alice, bob = _key(platform.alice), _key(platform.bob)
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "list_workspaces", "arguments": {"api_key": bob}},
    }
    out = platform.client.post("/am/v1/mcp/", json=call, headers=_bearer(alice)).json()
    # 0.3.0: a credential argument is rejected outright (no longer ignored), never used.
    error = out["result"]["structuredContent"]["error"]
    assert error["code"] == "VALIDATION_ERROR" and error["details"] == {
        "fields": [{"field": "api_key", "reason": "unknown_argument"}]
    }
    assert platform.bob.user_id not in str(out) and bob not in str(out)
    call["params"]["arguments"] = {}
    out = platform.client.post("/am/v1/mcp/", json=call, headers=_bearer(alice)).json()
    workspaces = {w["workspace_id"] for w in out["result"]["structuredContent"]["workspaces"]}
    assert platform.alice.user_id in workspaces and platform.bob.user_id not in workspaces


@requires_db
def test_removed_member_pinned_key_gets_the_live_principal_answer(
    platform, removed_member_pinned_key
):
    key = removed_member_pinned_key
    me = platform.client.get("/am/v1/me", headers={"Authorization": f"Bearer {key}"})
    r = platform.client.post("/am/v1/mcp/", json=RPC, headers=_bearer(key))
    assert (
        r.status_code == me.status_code == 404
        and r.json()["error"]["code"] == me.json()["error"]["code"]
    )


@requires_db
def test_a_tool_call_runs_under_the_request_id_the_caller_gets_back(platform, monkeypatch):
    """A provider fault a tool logs names the request (scripts/acceptance/release.py attributes
    faults by it), so the tool must run in the request's context, not the session manager's."""
    from agents_memory.memory import server_auth
    from agents_memory.memory.errors import REQUEST_ID

    seen, guarded = [], server_auth._guarded
    monkeypatch.setattr(
        server_auth, "_guarded", lambda *a, **kw: seen.append(REQUEST_ID.get()) or guarded(*a, **kw)
    )
    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "list_workspaces", "arguments": {}},
    }
    r = platform.client.post("/am/v1/mcp/", json=call, headers=_bearer(_key(platform.alice)))
    assert r.status_code == 200 and seen == [r.headers["x-request-id"]]


# ---- The mount's body hand-off: the real package, a tool-less server, no store ----

STAND_IN_BEARER = "Bearer sk_am_" + "x" * 43  # a throwaway: the stand-in accepts any bearer


def _mount(monkeypatch) -> McpHttpTransport:
    """The mount over the real ``mcp`` package: a tool-less server and a stand-in for the
    bearer check, so no store is needed."""
    # A throwaway: the mount only checks that a DSN is configured, nothing connects.
    monkeypatch.setenv(APP_DSN_ENV, "postgresql://u:p@127.0.0.1:1/x")
    monkeypatch.setattr(
        mcp_http.live_principal, "require_live_principal", lambda authorization: authorization
    )
    monkeypatch.setattr(
        mcp_http.live_principal,
        "require_identity",
        lambda principal: Identity(tenant="u_test", user="u_test"),
    )
    return mcp_http.McpHttpTransport(lambda: FastMCP("stand-in"))


def _app_with(mount: McpHttpTransport) -> FastAPI:
    app = FastAPI()
    add_error_handlers(app)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mount.running():
            yield

    app.router.lifespan_context = lifespan
    app.mount("/am/v1/mcp", mount)
    return app


def test_a_bearer_the_live_check_refuses_gets_its_answer_at_the_mount(monkeypatch):
    """Checked before the body is read. Over the store a removed member's key is a 404 and an
    unknown key a 401, from the error handlers, and the mount must send that answer. An early
    return placed on this path once left the request with no answer at all (a 500): the tests
    with a store caught it, and these could not, since their stand-in accepts every bearer."""

    def refused(authorization: str):
        raise AuthError("bad key", reason="unknown")

    mount = _mount(monkeypatch)  # its stand-in accepts every bearer: this one refuses
    monkeypatch.setattr(mcp_http.live_principal, "require_live_principal", refused)
    with TestClient(_app_with(mount), raise_server_exceptions=False) as client:
        refused_bearer = client.post(
            "/am/v1/mcp/", json=RPC, headers={**HDR, "Authorization": STAND_IN_BEARER}
        )
        no_bearer = client.post("/am/v1/mcp/", json=RPC, headers=HDR)

    assert refused_bearer.status_code == 401
    assert refused_bearer.json()["error"]["code"] == "UNAUTHORIZED"
    assert refused_bearer.headers["www-authenticate"] == "Bearer"
    assert no_bearer.status_code == 401
    assert no_bearer.json()["error"]["details"] == {"reason": "missing"}


def _tools_call_with_title_nested(depth: int) -> bytes:
    return (
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"start_investigation",'
        b'"arguments":{"title":' + b"[" * depth + b"1" + b"]" * depth + b"}}}"
    )


def test_a_body_the_parser_cannot_take_is_a_400_at_the_mount(monkeypatch, caplog):
    """The package's POST handler answers ``JSONDecodeError`` alone. Everything else the parser
    refuses (JSON nested past its depth, bytes that are not text, an integer literal past the
    interpreter's digit limit, a plain ``ValueError``) reached its outer handler, which logged a
    traceback and answered HTTP 500. A value the parser takes but that nests deeper than
    ``MAX_JSON_DEPTH`` went further still: the package's validation fails on it and its own error
    report needs the value's ``repr``, which the interpreter gives up on first, so the request
    was left with no answer at all. The mount answers the platform's 400 to each of them and the
    package never sees the body; the tools RPC answers the same."""
    bodies = [
        b"[" * 100_000 + b"]" * 100_000,  # past the parser's depth
        b'{"a":"\xff"}',  # bytes that are not text
        b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"x":' + b"9" * 5000 + b"}}",
        _tools_call_with_title_nested(MAX_JSON_DEPTH + 1),  # one level past the bound
        _tools_call_with_title_nested(35_000),  # taken by the parser; the package cannot report it
        _tools_call_with_title_nested(70_000),
    ]
    with TestClient(_app_with(_mount(monkeypatch))) as client:
        for body in bodies:
            answered = client.post(
                "/am/v1/mcp/", content=body, headers={**HDR, "Authorization": STAND_IN_BEARER}
            )
            assert answered.status_code == 400, body[:70]
            assert answered.json()["error"]["code"] == "VALIDATION_ERROR"
            assert answered.json()["error"]["details"] == {
                "fields": [{"field": "body", "reason": "json_invalid"}]
            }
            assert answered.headers["x-request-id"] == answered.json()["error"]["request_id"]
    assert [
        record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR
    ] == []


def test_every_other_body_is_handed_on_as_it_came(monkeypatch):
    """A malformed body keeps the package's own 400, a body past the cap its own 413, a request
    that is not JSON its own refusal, and an ordinary request is parsed and answered by the
    package."""
    headers = {**HDR, "Authorization": STAND_IN_BEARER}
    with TestClient(_app_with(_mount(monkeypatch))) as client:
        malformed = client.post("/am/v1/mcp/", content=b"{not json", headers=headers)
        assert malformed.status_code == 400 and malformed.json()["error"]["code"] == -32700
        plain = client.post(
            "/am/v1/mcp/", content=b"[", headers={**headers, "content-type": "text/plain"}
        )
        assert plain.status_code == 400 and plain.text == "Invalid Content-Type header"
        ordinary = client.post("/am/v1/mcp/", json=RPC, headers=headers)
        assert ordinary.status_code == 200
        assert ordinary.json() == {"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}

    monkeypatch.setattr(mcp_http, "MAX_BODY_BYTES", 8)  # the mount reads the cap when it starts
    with TestClient(_app_with(_mount(monkeypatch))) as small:
        too_big = small.post("/am/v1/mcp/", content=b"[" * 9, headers=headers)
        assert too_big.status_code == 413 and too_big.text == "Request body too large"


async def test_a_body_that_arrives_in_pieces_is_handed_on_whole(monkeypatch):
    """The hand-off keeps each piece's framing. The package's own cap middleware reads the stream
    the buffer hands on, so it must see the same pieces, ``more_body`` flags included."""
    mount = _mount(monkeypatch)
    request = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
    cut = request.index(b'"method"')
    pieces = iter(
        [
            {"type": "http.request", "body": request[:cut], "more_body": True},
            {"type": "http.request", "body": request[cut:], "more_body": False},
        ]
    )
    sent: list[dict] = []

    async def receive() -> dict:
        return next(pieces, {"type": "http.disconnect"})

    async def send(message: dict) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/am/v1/mcp/",
        "raw_path": b"/am/v1/mcp/",
        "query_string": b"",
        "root_path": "/am/v1/mcp",
        "headers": [
            (b"authorization", STAND_IN_BEARER.encode()),
            (b"content-type", b"application/json"),
            (b"accept", b"application/json, text/event-stream"),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
    }

    async with mount.running():
        await mount(scope, receive, send)

    status = sent[0]["status"]
    body = b"".join(message.get("body", b"") for message in sent[1:])
    assert status == 200 and json.loads(body) == {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"tools": []},
    }
