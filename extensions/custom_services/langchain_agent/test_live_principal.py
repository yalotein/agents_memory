"""Live membership on every platform HTTP route (P0-8, REPRO-01).

Real QA Postgres: a team key whose member was removed out of band (the
memberships row deleted directly, so this does not depend on key revocation)
must get the closed 404 on every authenticated route, and a current member's
team key keeps working on the agent routes while management routes stay 403.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

import extensions.custom_services.langchain_agent.app as app_module
from extensions.memory import accounts, db, keymint, teams
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo

from .test_teams_api import _unseed_team

OWNER, ALICE, BOB = "sub-lp-owner", "sub-lp-alice", "sub-lp-bob"
SESSION = "sess-live-principal"
TID, KID, IID = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())

REMOVED_MEMBER_ROUTES = [
    ("GET", "/tenant", None),
    ("POST", "/agent", {"message": "hi", "session_id": SESSION}),
    ("GET", "/prompt-templates", None),
    ("POST", "/prompt-templates", {"name": "n", "prompt": "p"}),
    ("PUT", "/prompt-templates/" + TID, {"name": "n", "prompt": "p"}),
    ("DELETE", "/prompt-templates/" + TID, None),
    ("POST", "/provision-key", {}),
    ("GET", "/keys", None),
    ("DELETE", "/keys/" + KID, None),
    ("POST", "/teams", {}),
    ("GET", "/teams", None),
    ("GET", "/teams/{team}/members", None),
    ("POST", "/teams/{team}/members", {"user_id": "sub-lp-x"}),
    ("POST", "/teams/{team}/invites", {"invitee_sub": "sub-lp-x", "role": "member"}),
    ("POST", "/invites/" + IID + "/accept", None),
    ("POST", "/invites/" + IID + "/decline", None),
    ("POST", "/teams/{team}/members/sub-lp-owner/role", {"role": "member"}),
    ("DELETE", "/teams/{team}/members/sub-lp-owner", None),
    ("GET", "/teams/{team}/retention", None),
    ("POST", "/teams/{team}/retention", {"days": 30}),
    ("POST", "/teams/{team}/retention/enforce", None),
    ("GET", "/a2a/peers", None),
    ("GET", "/a2a/peers/p1/skills", None),
    ("POST", "/a2a/call", {"peer_id": "p1", "action": "a"}),
    ("GET", "/memory/tools", None),
    ("POST", "/memory/tools/list_workspaces", {}),
    ("DELETE", "/am/v1/auth/session", None),
    ("GET", "/am/v1/me", None),
    ("GET", "/am/v1/keys", None),
    ("POST", "/am/v1/keys", {}),
    ("DELETE", "/am/v1/keys/" + KID, None),
    ("POST", "/am/v1/keys/" + KID + "/rotate", None),
    ("GET", "/am/v1/workspaces", None),
    ("GET", "/am/v1/tools", None),
    ("POST", "/am/v1/tools/list_workspaces", {}),
    ("POST", "/am/v1/teams", {"name": "n"}),
    ("GET", "/am/v1/teams", None),
    ("GET", "/am/v1/teams/{team}", None),
    ("DELETE", "/am/v1/teams/{team}", {"confirm_name": "n"}),
    ("GET", "/am/v1/teams/{team}/members", None),
    ("POST", "/am/v1/teams/{team}/members", {"user_id": "sub-lp-x"}),
    ("DELETE", "/am/v1/teams/{team}/members/me", None),
    ("PATCH", "/am/v1/teams/{team}/members/sub-lp-owner", {"role": "member"}),
    ("DELETE", "/am/v1/teams/{team}/members/sub-lp-owner", None),
    ("POST", "/am/v1/teams/{team}/transfer", {"user_id": "sub-lp-x"}),
    ("POST", "/am/v1/teams/{team}/invites", {"user_id": "sub-lp-x"}),
    ("GET", "/am/v1/teams/{team}/invites", None),
    ("GET", "/am/v1/invites", None),
    ("DELETE", "/am/v1/teams/{team}/invites/" + IID, None),
    ("POST", "/am/v1/invites/" + IID + "/accept", None),
    ("POST", "/am/v1/invites/" + IID + "/decline", None),
    ("GET", "/am/v1/teams/{team}/retention", None),
    ("PUT", "/am/v1/teams/{team}/retention", {"retention_days": 30}),
    ("POST", "/am/v1/teams/{team}/retention/runs", {}),
    ("GET", "/am/v1/workspaces/{team}/datasets", None),
    ("POST", "/am/v1/workspaces/{team}/datasets", {"name": "n"}),
    ("PATCH", "/am/v1/workspaces/{team}/datasets/ds-lp", {"name": "n"}),
    ("DELETE", "/am/v1/workspaces/{team}/datasets/ds-lp", {"confirm_name": "n"}),
    ("POST", "/am/v1/agent/messages", {"thread_id": SESSION, "message": "hi"}),
    ("GET", "/am/v1/a2a/peers", None),
    ("GET", "/am/v1/a2a/peers/p1/skills", None),
    ("POST", "/am/v1/a2a/peers/p1/calls", {"action": "a"}),
]

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


@pytest.fixture(scope="module")
def seeded():
    """Team (owner, alice, bob) with real keys; alice's membership deleted out of band."""
    engine = db.create_engine(_APP_URL, pool_pre_ping=True)
    with engine.begin() as conn:
        team = teams.create_team(conn, display_name="live-principal", created_by=OWNER)["tenant"]
        for sub in (ALICE, BOB):
            accounts.ensure_pending(conn, sub)  # members need an account (0014)
            teams.add_member(conn, team=team, user_id=sub, created_by=OWNER)
        alice_team, _ = keymint.mint_key(conn, sub=ALICE, tenant=team, user=ALICE, tenant_origin="team")
        alice_personal, _ = keymint.mint_key(conn, sub=ALICE, tenant=ALICE, user=ALICE)
        bob_team, _ = keymint.mint_key(conn, sub=BOB, tenant=team, user=BOB, tenant_origin="team")
    with engine.begin() as conn:
        conn.execute(
            sa.text(f"DELETE FROM {db.SCHEMA}.memberships WHERE tenant = :t AND user_id = :u"),
            {"t": team, "u": ALICE},
        )
    mp = pytest.MonkeyPatch()
    mp.setattr(app_module, "_db_engine", lambda: engine)
    mp.setattr(app_module, "_memory_repo", lambda: MemoryRepo(engine=engine))
    mp.delenv("AGENTS_MEMORY_AGENT_MODE", raising=False)
    try:
        yield SimpleNamespace(
            team=team, alice_team=alice_team,
            alice_personal=alice_personal, bob_team=bob_team,
        )
    finally:
        mp.undo()
        _unseed_team(engine, team)
        with engine.begin() as conn:
            conn.execute(
                sa.text(f"DELETE FROM {db.SCHEMA}.api_keys WHERE tenant = :t"), {"t": ALICE}
            )
        engine.dispose()


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def app(seeded):
    # A fresh app per test: the in-process rate limiter would 429 a shared one.
    return app_module.create_app()


@pytest.fixture
def removed_alice(seeded, app):
    return SimpleNamespace(
        client=TestClient(app), team=seeded.team, team_key_headers=_bearer(seeded.alice_team)
    )


@pytest.fixture
def member_bob(seeded, app):
    client = TestClient(app, headers=_bearer(seeded.bob_team))
    client.team = seeded.team
    return client


@requires_db
@pytest.mark.parametrize("method,path,body", REMOVED_MEMBER_ROUTES)
def test_removed_members_team_key_is_not_found_on_every_http_route(removed_alice, method, path, body):
    r = removed_alice.client.request(
        method, path.format(team=removed_alice.team), json=body, headers=removed_alice.team_key_headers
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@requires_db
def test_removed_members_personal_key_still_works(seeded, app):
    r = TestClient(app).get("/tenant", headers=_bearer(seeded.alice_personal))
    assert r.status_code == 200 and r.json()["tenant_id"] == ALICE


@requires_db
def test_current_member_team_key_runs_agent_and_templates(member_bob):  # positive control
    assert member_bob.post("/agent", json={"message": "hi", "session_id": SESSION}).json()["tenant_id"] == member_bob.team
    assert member_bob.post("/prompt-templates", json={"name": "t1", "prompt": "p"}).json()["scope"] == "team"


@requires_db
def test_current_member_team_key_forbidden_on_management(member_bob):
    for m, p in [("GET", "/tenant"), ("GET", "/keys"), ("POST", "/teams")]:
        assert member_bob.request(m, p, json={} if m == "POST" else None).status_code == 403
