"""Split from ``test_auth_app.py`` (500-line limit); shared helpers in ``_auth_app_support``."""

from __future__ import annotations

import importlib
import uuid as _uuid
from unittest.mock import Mock

import pytest
import sqlalchemy as sa
from _auth_app_support import (
    _cleanup_retention_api_fixture,
    _EmptyRetentionIndex,
    _fake_repo_factory,
    requires_db,
)
from _repo_test_support import _OWNER_URL
from fastapi.testclient import TestClient

from agents_memory.auth.apikey import generate_key
from agents_memory.memory import accounts, teams

app_module = importlib.import_module("agents_memory.platform.app")

# --------------------------------------------------------------------------- #
# Postgres-native sk_am_ Bearer auth (A1) — real api_keys store              #
# --------------------------------------------------------------------------- #


def _closed(resp) -> dict:
    """The error envelope without its per-request ``request_id``."""
    return {k: v for k, v in resp.json()["error"].items() if k != "request_id"}


def _engine() -> sa.Engine:
    """The owner DSN: seeds and cleanup bypass row-level security; the app connects as am_app."""
    return sa.create_engine(
        _OWNER_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )


def _mint_db_key(engine: sa.Engine, tenant: str) -> str:
    """Insert an active sk_am_ key row for ``tenant``; return the plaintext."""
    plaintext, key_hash = generate_key()
    with engine.begin() as conn:
        accounts.ensure_pending(conn, tenant)  # every key holder has an account (0014)
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.api_keys
                    (id, key_hash, tenant, user_id, sub, status, tenant_origin)
                VALUES
                    (:id, :h, :t, :u, :s, 'active', 'provisioned')
                """
            ),
            {"id": str(_uuid.uuid4()), "h": key_hash, "t": tenant, "u": tenant, "s": tenant},
        )
    return plaintext


@pytest.fixture()
def pg_client(monkeypatch) -> TestClient:
    """TestClient over the real ``api_keys`` table.

    The /agent memory seam stays faked (auth focus; the real-repo key path is
    covered in test_orchestrator_slice_e2e).
    """
    monkeypatch.setattr(app_module, "_memory_repo", _fake_repo_factory())
    return TestClient(app_module.create_app())


@requires_db
def test_agent_with_sk_am_key_works(pg_client):
    """Bearer sk_am_… → verified against Postgres → same Principal as the JWT path."""
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    try:
        resp = pg_client.post(
            "/am/v1/agent/messages",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": "hello over api key", "thread_id": "s-1"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # Same response contract the session path returns.
        assert body["workspace_id"] == tenant
        assert body["memory_id"]
    finally:
        with engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant}
            )


@requires_db
def test_agent_with_revoked_sk_am_key_is_401(pg_client):
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE agents_memory.api_keys SET status='revoked' WHERE tenant = :t"),
            {"t": tenant},
        )
    try:
        resp = pg_client.post(
            "/am/v1/agent/messages",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": "hi", "thread_id": "s-1"},
        )
        assert resp.status_code == 401
    finally:
        with engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant}
            )


@requires_db
def test_agent_with_unknown_sk_am_key_is_401(pg_client):
    plaintext, _ = generate_key()  # well-formed, never inserted
    resp = pg_client.post(
        "/am/v1/agent/messages",
        headers={"Authorization": f"Bearer {plaintext}"},
        json={"message": "hi", "thread_id": "s-1"},
    )
    assert resp.status_code == 401


@requires_db
def test_jwt_shaped_bearer_is_clean_401(pg_client):
    """A bearer that is neither ``sk_am_`` nor ``ams_`` → clean closed error, not a crash;
    the sk_am_ path keeps working in the same process."""
    resp = pg_client.get("/am/v1/me", headers={"Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.fake"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"

    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    try:
        ok = pg_client.post(
            "/am/v1/agent/messages",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": "hi", "thread_id": "s-1"},
        )
        assert ok.status_code == 200
    finally:
        with engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant}
            )


@requires_db
def test_me_with_sk_am_key(pg_client):
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    try:
        resp = pg_client.get("/am/v1/me", headers={"Authorization": f"Bearer {key}"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["user_id"] == tenant
        assert (body["auth_method"], body["key_kind"]) == ("key", "personal")
    finally:
        with engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant}
            )


@requires_db
def test_keys_family_lists_but_cannot_mint_with_sk_am_key(pg_client):
    """GET /am/v1/keys works for a key-authenticated identity; POST refuses it (a key cannot mint keys, MSEC-07)."""
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    headers = {"Authorization": f"Bearer {key}"}
    try:
        prov = pg_client.post(
            "/am/v1/keys", json={"label": "sibling", "password": "any-password-1"}, headers=headers
        )
        assert prov.status_code == 403 and prov.json()["error"]["code"] == "SESSION_REQUIRED"

        listed = pg_client.get("/am/v1/keys", headers=headers)
        assert listed.status_code == 200
        assert "sibling" not in {k["label"] for k in listed.json()["keys"]}
    finally:
        with engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant}
            )


@requires_db
def test_sk_am_path_dsn_unset_is_clean_503(pg_client, monkeypatch):
    """DSN down under an sk_am_ bearer → clean STORE_UNAVAILABLE 503, never a crash/traceback."""

    def _boom():
        raise RuntimeError("AGENTS_MEMORY_DSN not configured")

    monkeypatch.setattr(app_module, "_db_engine", lambda: _boom())
    plaintext, _ = generate_key()
    resp = pg_client.post(
        "/am/v1/agent/messages",
        headers={"Authorization": f"Bearer {plaintext}"},
        json={"message": "hi", "thread_id": "s-1"},
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "STORE_UNAVAILABLE"


@requires_db
def test_team_retention_http_uses_authenticated_owner_and_isolates_member(
    pg_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Remote retention management must authenticate, owner-gate, and attribute actions."""
    engine = _engine()
    suffix = _uuid.uuid4().hex[:16]
    owner = f"ret-owner-{suffix}"
    member = f"ret-member-{suffix}"
    with engine.begin() as conn:
        created = teams.create_team(conn, display_name="remote retention QA", created_by=owner)
        team = created["tenant"]
        accounts.ensure_pending(conn, member)  # members need an account (0014)
        teams.add_member(conn, team=team, user_id=member, role="member", created_by=owner)
    owner_key = _mint_db_key(engine, owner)
    member_key = _mint_db_key(engine, member)
    owner_headers = {"Authorization": f"Bearer {owner_key}"}
    member_headers = {"Authorization": f"Bearer {member_key}"}

    class _FakeRagflowIndexFactory:
        @staticmethod
        def from_env() -> _EmptyRetentionIndex:
            return _EmptyRetentionIndex()

    monkeypatch.setattr(app_module, "RagflowIndex", _FakeRagflowIndexFactory)
    try:
        set_response = pg_client.put(
            f"/am/v1/teams/{team}/retention", json={"retention_days": 30}, headers=owner_headers
        )
        assert set_response.status_code == 200, set_response.text
        assert set_response.json() == {
            "team_id": team,
            "retention_days": 30,
            "document_retention_days": None,
        }

        denied_set = pg_client.put(
            f"/am/v1/teams/{team}/retention", json={"retention_days": 1}, headers=member_headers
        )
        unknown_set = pg_client.put(
            f"/am/v1/teams/team_{'0' * 32}/retention",
            json={"retention_days": 1},
            headers=owner_headers,
        )
        assert (
            denied_set.status_code == 403 and denied_set.json()["error"]["code"] == "OWNER_REQUIRED"
        )
        assert unknown_set.status_code == 404
        assert (
            pg_client.put(f"/am/v1/teams/{team}/retention", json={"retention_days": 1}).status_code
            == 401
        )

        enforce_response = pg_client.post(
            f"/am/v1/teams/{team}/retention/runs", json={}, headers=owner_headers
        )
        assert enforce_response.status_code == 200, enforce_response.text
        assert enforce_response.json()["dry_run"] is True  # a run is a dry run unless confirmed
        assert enforce_response.json()["failures"] == 0

        denied = pg_client.post(
            f"/am/v1/teams/{team}/retention/runs", json={}, headers=member_headers
        )
        unknown = pg_client.post(
            f"/am/v1/teams/team_{'0' * 32}/retention/runs", json={}, headers=owner_headers
        )
        assert denied.status_code == 403 and unknown.status_code == 404
    finally:
        _cleanup_retention_api_fixture(engine, team, [owner, member])


@requires_db
def test_remote_team_admin_http_scopes_lists_and_owner_mutations(
    pg_client: TestClient,
) -> None:
    """Remote team administration is owner-gated and lists never leak other teams."""
    engine = _engine()
    suffix = _uuid.uuid4().hex[:16]
    owner, member, outsider = (
        f"team-admin-{label}-{suffix}" for label in ("owner", "member", "outsider")
    )
    owner_key = _mint_db_key(engine, owner)
    member_key = _mint_db_key(engine, member)
    outsider_key = _mint_db_key(engine, outsider)
    owner_headers = {"Authorization": f"Bearer {owner_key}"}
    member_headers = {"Authorization": f"Bearer {member_key}"}
    outsider_headers = {"Authorization": f"Bearer {outsider_key}"}
    team = None
    try:
        unauthenticated = pg_client.get("/am/v1/teams")
        assert unauthenticated.status_code == 401

        created = pg_client.post(
            "/am/v1/teams", json={"name": "remote team admin QA"}, headers=owner_headers
        )
        assert created.status_code == 201, created.text
        team = created.json()["team_id"]
        assert created.json()["created_by"] == owner

        owner_teams = pg_client.get("/am/v1/teams", headers=owner_headers)
        member_teams = pg_client.get("/am/v1/teams", headers=member_headers)
        assert owner_teams.status_code == member_teams.status_code == 200
        assert [row["team_id"] for row in owner_teams.json()["teams"]] == [team]
        assert member_teams.json()["teams"] == []

        added = pg_client.post(
            f"/am/v1/teams/{team}/members",
            json={"user_id": member, "role": "member"},
            headers=owner_headers,
        )
        assert added.status_code == 202, added.text  # an existing account is invited (MSEC-08)
        assert {k: added.json()[k] for k in ("user_id", "role")} == {
            "user_id": member,
            "role": "member",
        }
        accepted = pg_client.post(
            f"/am/v1/invites/{added.json()['invite_id']}/accept", headers=member_headers
        )
        assert accepted.status_code == 200, accepted.text
        duplicate = pg_client.post(
            f"/am/v1/teams/{team}/members",
            json={"user_id": member, "role": "member"},
            headers=owner_headers,
        )
        assert duplicate.status_code == 409
        assert (
            pg_client.post(
                f"/am/v1/teams/{team}/members",
                json={"user_id": "   ", "role": "member"},
                headers=owner_headers,
            ).status_code
            == 400
        )
        assert (
            pg_client.post(
                f"/am/v1/teams/{team}/members",
                json={"user_id": "invalid/sub", "role": "member"},
                headers=owner_headers,
            ).status_code
            == 400
        )
        assert (
            pg_client.post(
                f"/am/v1/teams/{team}/members",
                json={"user_id": outsider, "role": "admin"},
                headers=owner_headers,
            ).status_code
            == 400
        )
        assert (
            pg_client.get("/am/v1/teams", headers=member_headers).json()["teams"][0]["team_id"]
            == team
        )

        members = pg_client.get(f"/am/v1/teams/{team}/members", headers=member_headers)
        assert members.status_code == 200, members.text
        assert {row["user_id"] for row in members.json()["members"]} == {owner, member}
        denied_add = pg_client.post(
            f"/am/v1/teams/{team}/members",
            json={"user_id": outsider, "role": "member"},
            headers=member_headers,
        )
        hidden_list = pg_client.get(f"/am/v1/teams/{team}/members", headers=outsider_headers)
        unknown_list = pg_client.get(f"/am/v1/teams/team_{'0' * 32}/members", headers=owner_headers)
        assert denied_add.status_code == 403
        assert hidden_list.status_code == unknown_list.status_code == 404
        assert _closed(hidden_list) == _closed(unknown_list)
        assert pg_client.get(f"/am/v1/teams/{team}/members").status_code == 401

        removed = pg_client.delete(f"/am/v1/teams/{team}/members/{member}", headers=owner_headers)
        assert removed.status_code == 204, removed.text
        assert (
            pg_client.get(f"/am/v1/teams/{team}/members", headers=member_headers).status_code == 404
        )
    finally:
        if team is not None:
            _cleanup_retention_api_fixture(engine, team, [owner, member, outsider])
        else:
            with engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = ANY(:users)"),
                    {"users": [owner, member, outsider]},
                )


# --------------------------------------------------------------------------- #
# Lifespan disposal (REL-05)
# --------------------------------------------------------------------------- #


@pytest.fixture()
def seeded_singletons(request):
    """Seed the lazy ``_db_engine`` / ``_memory_repo`` caches with spies.

    Returns ``(engine_spy, repo_spy)``; the caches are cleared in a finalizer
    whether or not the app under test disposes them (assertions read call
    counts, so a non-disposing app cannot poison later tests).
    """
    engine_spy = Mock()
    repo_spy = Mock()
    vars(app_module._db_engine)["_engine"] = engine_spy
    vars(app_module._memory_repo)["_repo"] = repo_spy

    def _clear():
        vars(app_module._db_engine).pop("_engine", None)
        vars(app_module._memory_repo).pop("_repo", None)

    request.addfinalizer(_clear)
    return engine_spy, repo_spy


def test_lifespan_shutdown_disposes_lazy_singletons(seeded_singletons) -> None:
    """Exiting the TestClient context (lifespan shutdown) must dispose the
    cached SQLAlchemy engine and memory repo, and clear both caches so a
    later app instance can rebuild them (no pool leaks across boundaries)."""
    engine_spy, repo_spy = seeded_singletons

    with TestClient(app_module.create_app()) as client:
        assert client.get("/health").status_code == 200

    repo_spy.dispose.assert_called_once_with()
    engine_spy.dispose.assert_called_once_with()
    assert vars(app_module._db_engine).get("_engine") is None
    assert vars(app_module._memory_repo).get("_repo") is None


def test_lifespan_shutdown_is_noop_when_nothing_cached(monkeypatch) -> None:
    """Shutdown with no DB touch since boot: nothing to dispose, no error."""
    monkeypatch.delattr("agents_memory.platform.app._db_engine._engine", raising=False)
    monkeypatch.delattr("agents_memory.platform.app._memory_repo._repo", raising=False)

    with TestClient(app_module.create_app()) as client:
        assert client.get("/health").status_code == 200

    assert vars(app_module._db_engine).get("_engine") is None
    assert vars(app_module._memory_repo).get("_repo") is None
