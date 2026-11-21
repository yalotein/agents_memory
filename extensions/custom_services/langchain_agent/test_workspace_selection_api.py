"""``POST /am/v1/agent/messages`` follows the selected workspace (P4-7).

Real QA Postgres: bob owns a team; his personal key selects it with ``workspace_id``, his key
pinned to the team cannot leave it, and a team prompt template needs model-backed mode.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

import extensions.custom_services.langchain_agent.app as app_module
from extensions.auth.apikey import Identity
from extensions.memory import accounts, db, keymint, prompt_templates, teams
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo

from ._teams_api_support import _unseed_team

SESSION = "sess-workspace-selection"

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(_APP_URL is None, reason="requires explicit loopback QA database")


@pytest.fixture(scope="module")
def seeded():
    """Bob owns ``team`` (with a team template); ``other`` is a team bob is not in."""
    engine = db.create_engine(_APP_URL, pool_pre_ping=True)
    bob, owner = f"sub-ws-bob-{uuid.uuid4().hex[:8]}", f"sub-ws-owner-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        for sub in (bob, owner):
            accounts.ensure_pending(conn, sub)
        team = teams.create_team(conn, display_name="ws-select", created_by=bob)["tenant"]
        other = teams.create_team(conn, display_name="ws-other", created_by=owner)["tenant"]
        personal, _ = keymint.mint_key(conn, sub=bob, tenant=bob, user=bob)
        pinned, _ = keymint.mint_key(conn, sub=bob, tenant=team, user=bob, tenant_origin="team")
        template = prompt_templates.create_template(conn, Identity(tenant=team, user=bob), "ws-t", "Be brief.")
    mp = pytest.MonkeyPatch()
    mp.setattr(app_module, "_db_engine", lambda: engine)
    mp.setattr(app_module, "_memory_repo", lambda: MemoryRepo(engine=engine))
    mp.delenv("AGENTS_MEMORY_AGENT_MODE", raising=False)
    try:
        yield SimpleNamespace(team=team, other=other, personal=personal, pinned=pinned,
                              template=template["template_id"])
    finally:
        mp.undo()
        with engine.begin() as conn:
            conn.execute(sa.text(f"DELETE FROM {db.SCHEMA}.prompt_templates WHERE tenant = ANY(:t)"),
                         {"t": [team, other]})
        for tenant in (team, other):
            _unseed_team(engine, tenant)
        with engine.begin() as conn:
            conn.execute(sa.text(f"DELETE FROM {db.SCHEMA}.api_keys WHERE sub = ANY(:u)"), {"u": [bob, owner]})
            conn.execute(sa.text(f"DELETE FROM {db.SCHEMA}.accounts WHERE user_id = ANY(:u)"), {"u": [bob, owner]})
        engine.dispose()


@pytest.fixture
def member_bob(seeded):
    app = app_module.create_app()  # fresh per test: the in-process rate limiter would 429 a shared app

    def client(key: str) -> TestClient:
        return TestClient(app, headers={"Authorization": f"Bearer {key}"})

    return SimpleNamespace(personal=client(seeded.personal), pinned=client(seeded.pinned), team=seeded.team)


@pytest.fixture
def other_team(seeded):
    return seeded.other


@pytest.fixture
def team_template_id(seeded):
    return seeded.template


@requires_db
def test_personal_key_selects_team_workspace(member_bob):
    r = member_bob.personal.post("/am/v1/agent/messages",
                                 json={"thread_id": SESSION, "message": "hi", "workspace_id": member_bob.team})
    assert r.status_code == 200 and r.json()["workspace_id"] == member_bob.team and "reply" in r.json()
    assert r.json()["thread_id"] == SESSION and r.json()["memory_id"]


@requires_db
def test_personal_key_cannot_select_a_foreign_team(member_bob, other_team):
    r = member_bob.personal.post("/am/v1/agent/messages",
                                 json={"thread_id": SESSION, "message": "hi", "workspace_id": other_team})
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@requires_db
def test_pinned_key_is_bound_to_its_workspace(member_bob, other_team):
    r = member_bob.pinned.post("/am/v1/agent/messages",
                               json={"thread_id": SESSION, "message": "hi", "workspace_id": other_team})
    assert r.status_code == 403 and r.json()["error"]["code"] == "PINNED_KEY_NOT_ALLOWED"


@requires_db
def test_template_requires_model_mode(member_bob, team_template_id, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    r = member_bob.personal.post("/am/v1/agent/messages", json={"thread_id": SESSION, "message": "hi",
                                 "workspace_id": member_bob.team, "prompt_template_id": team_template_id})
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "agent_mode"


@requires_db
def test_missing_thread_id_is_400(member_bob):
    r = member_bob.personal.post("/am/v1/agent/messages", json={"message": "hi"})
    assert r.status_code == 400 and r.json()["error"]["details"]["fields"][0]["field"] == "thread_id"


@requires_db
def test_root_agent_alias_keeps_legacy_body(member_bob):
    r = member_bob.pinned.post("/agent", json={"message": "hi", "session_id": SESSION})
    body = r.json()
    assert r.status_code == 200 and r.headers["deprecation"] == "true"
    assert r.headers["link"] == '</am/v1/agent/messages>; rel="successor-version"'
    assert body["tenant_id"] == body["workspace_id"] == member_bob.team and body["status"] == "accepted"
    assert body["session_id"] == SESSION and body["response"] == body["reply"]
    assert body["recorded_memory_id"] == body["memory_id"]
