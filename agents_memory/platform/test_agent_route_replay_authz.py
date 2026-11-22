"""``POST /am/v1/agent/messages``: replay only after authorization, key rules, MODEL_UNAVAILABLE (P8-6).

Real QA Postgres; every caller is a native account presenting a personal key.
"""

from __future__ import annotations

from types import SimpleNamespace

import _teams_api_support
import pytest
from _teams_api_support import requires_db

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world


@pytest.fixture
def team_with_member(world, monkeypatch):
    for name in ("RAGFLOW_API_KEY", "AGENTS_MEMORY_AGENT_DEADLINE_S"):
        monkeypatch.delenv(name, raising=False)
    owner, member = world.client("p86-owner"), world.client("p86-member")
    team = world.team(owner, name="P86 Team", members=(member,))
    return SimpleNamespace(
        owner=owner,
        member=member,
        member_id=member.user_id,
        team=team,
        fmt=lambda path: path.replace("{t}", team),
    )


@requires_db
def test_removed_member_replay_is_closed(team_with_member, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    body = {"thread_id": "t", "message": "secret plan", "workspace_id": team_with_member.team}
    ok = team_with_member.member.post(
        "/am/v1/agent/messages", json=body, headers={"Idempotency-Key": "K"}
    )
    assert ok.status_code == 200 and ok.json()["replayed"] is False and "usage" in ok.json()
    again = team_with_member.member.post(
        "/am/v1/agent/messages", json=body, headers={"Idempotency-Key": "K"}
    )
    assert again.json()["replayed"] is True and again.json()["memory_id"] == ok.json()["memory_id"]
    other = team_with_member.member.post(
        "/am/v1/agent/messages", json={**body, "message": "other"}, headers={"Idempotency-Key": "K"}
    )
    assert (
        other.status_code == 409 and other.json()["error"]["details"]["object"] == "idempotency_key"
    )
    team_with_member.owner.delete(
        team_with_member.fmt("/am/v1/teams/{t}/members/") + team_with_member.member_id
    )
    r = team_with_member.member.post(
        "/am/v1/agent/messages", json=body, headers={"Idempotency-Key": "K"}
    )
    assert (
        r.status_code == 404
        and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
        and "secret plan" not in r.text
    )


@requires_db
def test_bad_key_and_model_failure_codes(team_with_member, monkeypatch):
    r = team_with_member.member.post(
        "/am/v1/agent/messages",
        json={"thread_id": "t", "message": "m"},
        headers={"Idempotency-Key": "has space"},
    )
    assert (
        r.status_code == 400
        and r.json()["error"]["details"]["fields"][0]["field"] == "idempotency_key"
    )
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "llm")
    for n in ("OPENAI_API_KEY", "RAGFLOW_LLM_API_KEY"):
        monkeypatch.delenv(n, raising=False)
    r = team_with_member.member.post(
        "/am/v1/agent/messages", json={"thread_id": "t", "message": "m"}
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "MODEL_UNAVAILABLE"
    assert (
        r.json()["error"]["details"]["reason"] == "not_configured"
        and r.headers["retry-after"] == "30"
    )
