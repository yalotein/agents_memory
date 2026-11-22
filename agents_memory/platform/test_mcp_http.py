"""P6-7: the memory tools over authenticated streamable HTTP at ``/am/v1/mcp/`` (real QA Postgres)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import _teams_api_support
import pytest
import sqlalchemy as sa
from _teams_api_support import requires_db
from fastapi.testclient import TestClient

from agents_memory.memory import keymint
from agents_memory.memory.verbs import VERBS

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
