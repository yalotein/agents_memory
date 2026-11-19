"""Tests for the orchestrator's provisioned-key auth seam (Phase 4)."""

from __future__ import annotations

import os
import re
import uuid
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

import extensions.custom_services.langchain_agent.app as app_module
from extensions.auth.apikey import AuthError as ApiKeyAuthError
from extensions.auth.apikey import Identity
from extensions.auth.principal import principal_from_identity
from extensions.custom_services.langchain_agent.app import create_app
from extensions.custom_services.langchain_agent.auth import jwt_verify, live_principal
from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory import keymint
from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import KeyResolver

SUB = "sub-provision-test"
ACCESS_TOKEN = "valid-test-token"
TEAM_KEY = "team_" + "d" * 32  # well-formed team id, never seeded → unknown team


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    """App with auth and keymint patched so tests never call Supabase or Postgres."""
    monkeypatch.setattr(
        jwt_verify,
        "verify_token",
        lambda token: _claims(token),
    )
    mint_mock = Mock(
        return_value=("sk_am_test_plaintext_key", "key-id-1"),
    )
    monkeypatch.setattr(keymint, "mint_key", mint_mock)

    revoke_mock = Mock(side_effect=lambda conn, key_id, sub: key_id == "key-id-1")
    monkeypatch.setattr(keymint, "revoke_key", revoke_mock)

    list_keys_mock = Mock(
        return_value=[
            {
                "key_id": "key-id-1",
                "tenant": SUB,
                "user_id": SUB,
                "label": "test",
                "host": None,
                "status": "active",
                "created_at": "2026-06-23T00:00:00+00:00",
                "revoked_at": None,
            }
        ],
    )
    monkeypatch.setattr(keymint, "list_keys", list_keys_mock)

    # Reset the lazy engine cache so the DSN-unset tests can exercise the
    # misconfig path, and so test order doesn't matter.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )

    # Stash the mocks on the fixture object for ergonomic assertions in tests.
    app_obj = create_app()
    app_obj.state.mint_mock = mint_mock
    app_obj.state.revoke_mock = revoke_mock
    app_obj.state.list_keys_mock = list_keys_mock
    return app_obj


@pytest.fixture
def client(app):
    return TestClient(app)


def _claims(token: str) -> dict[str, Any]:
    if token != ACCESS_TOKEN:
        raise AuthError("invalid token")
    return {
        "sub": SUB,
        "email": "provision-test@example.com",
        "aud": "authenticated",
        "role": "authenticated",
    }


# --------------------------------------------------------------------------- #
# /provision-key
# --------------------------------------------------------------------------- #


def test_provision_key_returns_plaintext_once(client: TestClient) -> None:
    resp = client.post(
        "/provision-key",
        json={"label": "claude-code", "host": "host-a"},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["api_key"] == "sk_am_test_plaintext_key"
    assert body["key_id"] == "key-id-1"
    assert body["tenant_id"] == SUB
    assert body["user_id"] == SUB

    # Mint was called with the right identity and metadata.
    mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
    assert mint_mock.call_count == 1
    _args, kwargs = mint_mock.call_args
    # mint_key(conn, sub=..., tenant=..., user=..., label=..., host=...) — sub/tenant/user are kwargs.
    assert kwargs["sub"] == SUB
    assert kwargs["tenant"] == SUB
    assert kwargs["user"] == SUB
    assert kwargs["label"] == "claude-code"
    assert kwargs["host"] == "host-a"
    # Personal mints keep the keymint default origin ('provisioned').
    assert "tenant_origin" not in kwargs


def test_provision_key_requires_auth(client: TestClient) -> None:
    resp = client.post("/provision-key", json={})
    assert resp.status_code == 401


def test_provision_key_rejects_invalid_token(client: TestClient) -> None:
    resp = client.post(
        "/provision-key",
        json={},
        headers={"Authorization": "Bearer bad-token"},
    )
    assert resp.status_code == 401


def test_provision_key_returns_409_when_per_user_cap_hit(
    client: TestClient,
) -> None:
    """A user who has already minted MAX_ACTIVE_KEYS_PER_SUB keys gets a 409."""
    mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
    mint_mock.side_effect = keymint.KeyLimitExceeded(
        f"user {SUB} already has 10 active keys (cap 10); revoke one before provisioning another"
    )
    try:
        resp = client.post(
            "/provision-key",
            json={},
            headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
        )
        assert resp.status_code == 409
        assert "cap" in resp.json()["detail"].lower()
    finally:
        mint_mock.side_effect = None
        mint_mock.return_value = ("sk_am_test_plaintext_key", "key-id-1")


# --------------------------------------------------------------------------- #
# Front door: shared-scope (team) identities — the M3 two-dependency split     #
# require_personal_identity rejects team keys with 403 at /tenant, /keys and #
# /provision-key; /agent binds require_live_principal and admits them (a     #
# shared-scope step over the team namespace).                                 #
# --------------------------------------------------------------------------- #


class _FakeAgentRepo:
    """Minimal in-memory stand-in for the MemoryRepo seam behind /agent."""

    def __init__(self) -> None:
        self.memories: list[dict] = []

    def recall_memories(self, scope, *, query=None, kind=None, limit=10):
        return [
            {"memory_id": m["memory_id"], "kind": m["kind"], "content": m["content"]}
            for m in self.memories
        ][:limit]

    def record_memory(self, scope, content, *, kind="note", tags=None, **kw):
        memory = {
            "memory_id": f"mem-{len(self.memories) + 1}",
            "kind": kind,
            "content": content,
        }
        self.memories.append(memory)
        return memory


@pytest.fixture
def team_key_client(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    """Client whose sk_am_ verification resolves ANY key to a shared-scope
    (team) identity — simulates a member presenting a real team key. The
    /agent memory seam is faked so the admitted step never touches a store."""
    app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        principal_from_identity(Identity(tenant=TEAM_KEY, user=SUB)),
        {"sub": SUB, "am_api_key": True},
    )
    monkeypatch.setattr(app_module, "_memory_repo", lambda: _FakeAgentRepo())
    return TestClient(app)


def test_team_key_rejected_with_403_at_provision_key(
    team_key_client: TestClient,
) -> None:
    resp = team_key_client.post(
        "/provision-key",
        json={},
        headers={"Authorization": "Bearer sk_am_team_key"},
    )
    assert resp.status_code == 403


def test_team_key_admitted_at_agent_with_team_principal(
    team_key_client: TestClient,
) -> None:
    """M3: /agent binds require_live_principal — a team
    key is admitted and runs a shared-scope step; the response echoes the
    diverging dimensions: tenant_id is the team, sub/principal_id the member."""
    resp = team_key_client.post(
        "/agent",
        json={"message": "hi", "session_id": str(uuid.uuid4())},
        headers={"Authorization": "Bearer sk_am_team_key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == TEAM_KEY
    assert body["sub"] == SUB
    assert body["principal_id"] == SUB
    assert body["recorded_memory_id"]


def test_team_key_rejected_with_403_at_keys_and_tenant(
    team_key_client: TestClient,
) -> None:
    headers = {"Authorization": "Bearer sk_am_team_key"}
    assert team_key_client.get("/keys", headers=headers).status_code == 403
    assert team_key_client.get("/tenant", headers=headers).status_code == 403


def test_personal_key_still_authenticates_at_provision_key(
    client: TestClient,
) -> None:
    """The 403 gate is scoped to shared identities: personal keys mint as before."""
    resp = client.post(
        "/provision-key",
        json={"label": "personal"},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )
    assert resp.status_code == 200


# --------------------------------------------------------------------------- #
# /keys
# --------------------------------------------------------------------------- #


def test_list_keys_returns_callers_keys(client: TestClient) -> None:
    resp = client.get("/keys", headers={"Authorization": f"Bearer {ACCESS_TOKEN}"})

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["keys"]) == 1
    assert body["keys"][0]["key_id"] == "key-id-1"

    list_keys_mock: Mock = client.app.state.list_keys_mock  # type: ignore[attr-defined]
    assert list_keys_mock.call_count == 1
    # list_keys(conn, sub, *, include_revoked=...) — sub is positional, include_revoked is kw.
    args, kwargs = list_keys_mock.call_args
    assert args[1] == SUB
    assert kwargs["include_revoked"] is False


def test_list_keys_can_include_revoked(client: TestClient) -> None:
    resp = client.get(
        "/keys?include_revoked=true",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    list_keys_mock: Mock = client.app.state.list_keys_mock  # type: ignore[attr-defined]
    _args, kwargs = list_keys_mock.call_args
    assert kwargs["include_revoked"] is True


def test_list_keys_requires_auth(client: TestClient) -> None:
    resp = client.get("/keys")
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# DELETE /keys/{key_id}
# --------------------------------------------------------------------------- #


def test_revoke_key_returns_success_when_revoked(client: TestClient) -> None:
    resp = client.delete(
        "/keys/key-id-1",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    assert resp.json() == {"revoked": True}

    revoke_mock: Mock = client.app.state.revoke_mock  # type: ignore[attr-defined]
    assert revoke_mock.call_count == 1
    args, _kwargs = revoke_mock.call_args
    # revoke_key(conn, key_id, sub) — all positional.
    assert args[1] == "key-id-1"
    assert args[2] == SUB


def test_revoke_key_returns_404_when_not_owned_or_missing(client: TestClient) -> None:
    resp = client.delete(
        "/keys/key-id-other",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 404


def test_revoke_key_requires_auth(client: TestClient) -> None:
    resp = client.delete("/keys/key-id-1")
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# /magic-link
# --------------------------------------------------------------------------- #


def test_magic_link_returns_sent_ack(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from extensions.custom_services.langchain_agent.auth import gotrue

    calls: list[str] = []

    def _fake_magic_link(email: str) -> dict:
        calls.append(email)
        return {"message": "ok"}

    monkeypatch.setattr(gotrue, "magic_link", _fake_magic_link)

    resp = client.post("/magic-link", json={"email": "user@example.com"})

    assert resp.status_code == 200
    assert resp.json() == {"sent": True}
    assert calls == ["user@example.com"]


def test_magic_link_returns_error_on_auth_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from extensions.custom_services.langchain_agent.auth import gotrue

    def _fake_magic_link(email: str) -> dict:
        raise AuthError("invalid email", status_code=400)

    monkeypatch.setattr(gotrue, "magic_link", _fake_magic_link)

    resp = client.post("/magic-link", json={"email": "bad"})

    assert resp.status_code == 400
    assert "error" in resp.json()


# --------------------------------------------------------------------------- #
# DSN misconfiguration
# --------------------------------------------------------------------------- #


def test_provision_key_returns_500_when_dsn_is_unset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Clear the cached engine and force resolve_dsn to raise so the DB path
    # raises a clean 500 envelope.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )
    monkeypatch.setattr(
        "extensions.custom_services.langchain_agent.app.resolve_dsn",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("DSN unset")),
    )

    resp = client.post(
        "/provision-key",
        json={},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 500
    assert "memory store not configured" in resp.json()["detail"]


def test_list_keys_returns_500_when_dsn_is_unset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )
    monkeypatch.setattr(
        "extensions.custom_services.langchain_agent.app.resolve_dsn",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("DSN unset")),
    )

    resp = client.get("/keys", headers={"Authorization": f"Bearer {ACCESS_TOKEN}"})

    assert resp.status_code == 500
    assert "memory store not configured" in resp.json()["detail"]


# --------------------------------------------------------------------------- #
# Full DB integration: ensure /provision-key actually writes to api_keys.
# This is separate from the auth-layer mocks above and needs a real DSN.
# --------------------------------------------------------------------------- #

_TEST_QA_DSN = os.environ.get("AGENTS_MEMORY_TEST_QA_DSN", "").strip()
if _TEST_QA_DSN:
    try:
        _test_qa_url = make_url(_TEST_QA_DSN)
    except Exception as exc:
        raise RuntimeError("AGENTS_MEMORY_TEST_QA_DSN is not a valid SQLAlchemy URL") from exc
    if _test_qa_url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("key endpoint DB tests require a loopback QA database")
    if not re.search(
        r"(?:^|[_-])(qa|test)(?:$|[_-])",
        _test_qa_url.database or "",
        re.IGNORECASE,
    ):
        raise RuntimeError("key endpoint DB tests require a database named with qa/test")
    _APP_URL = to_sqlalchemy_url(_TEST_QA_DSN)
else:
    # Never inherit a writable target from AGENTS_MEMORY_DSN or secrets.env.
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None,
    reason="requires explicit loopback AGENTS_MEMORY_TEST_QA_DSN (database name contains qa/test)",
)


@pytest.fixture(autouse=True)
def use_explicit_qa_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep route-created engines on the explicitly opted-in QA database."""
    if _TEST_QA_DSN:
        monkeypatch.setenv(APP_DSN_ENV, _TEST_QA_DSN)


@pytest.fixture(scope="module")
def engine() -> Any:
    assert _APP_URL is not None
    import sqlalchemy as sa

    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def db_conn(engine: Any):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


@requires_db
def test_provision_key_integration_creates_verifiable_key(
    monkeypatch: pytest.MonkeyPatch,
    engine: Any,
    db_conn: Any,
) -> None:
    """End-to-end: /provision-key mints a row that the MCP resolver can verify."""
    import sqlalchemy as sa

    # KeyResolver and MemoryRepo are imported at module top.

    # Restore real keymint for this test.
    monkeypatch.undo()
    monkeypatch.setattr(
        jwt_verify,
        "verify_token",
        lambda token: _claims(token),
    )

    app = create_app()
    test_client = TestClient(app)

    resp = test_client.post(
        "/provision-key",
        json={"label": "integration", "host": "test-host"},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    plaintext = body["api_key"]
    key_id = body["key_id"]

    # Row exists with the expected identity.
    row = db_conn.execute(
        sa.text("SELECT key_hash, sub, tenant_origin FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.sub == SUB
    assert row.tenant_origin == "provisioned"

    # The plaintext resolves through the real KeyResolver to Identity(sub, sub).
    repo = MemoryRepo.bound(db_conn)
    resolver = KeyResolver(repo)
    identity = resolver.resolve(plaintext)
    assert identity.tenant == SUB
    assert identity.user == SUB

    # Clean up the committed row so later tests see a clean table. The
    # endpoint committed via a separate connection, so we use a fresh
    # connection here (committing the row's DELETE) — leaving db_conn's
    # transaction untouched for the fixture to roll back.
    with engine.connect() as cleanup_conn:
        cleanup_conn.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE id = :id"),
            {"id": key_id},
        )
        cleanup_conn.commit()


@requires_db
def test_key_http_lifecycle_uses_real_database(
    monkeypatch: pytest.MonkeyPatch,
    engine: Any,
) -> None:
    """Exercise the real HTTP list/revoke routes around a persisted key."""
    import sqlalchemy as sa

    monkeypatch.undo()
    monkeypatch.setattr(jwt_verify, "verify_token", lambda token: _claims(token))
    test_client = TestClient(create_app())
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    key_id: str | None = None
    try:
        minted = test_client.post(
            "/provision-key",
            json={"label": "http-lifecycle"},
            headers=headers,
        )
        assert minted.status_code == 200
        body = minted.json()
        plaintext = body["api_key"]
        key_id = body["key_id"]

        listed = test_client.get("/keys", headers=headers)
        assert listed.status_code == 200
        active_keys = listed.json()["keys"]
        key_record = next(item for item in active_keys if item["key_id"] == key_id)
        assert key_record["status"] == "active"
        assert "api_key" not in key_record
        assert plaintext not in listed.text

        revoked = test_client.delete(f"/keys/{key_id}", headers=headers)
        assert revoked.status_code == 200
        assert revoked.json() == {"revoked": True}

        active_after = test_client.get("/keys", headers=headers)
        assert active_after.status_code == 200
        assert all(item["key_id"] != key_id for item in active_after.json()["keys"])

        history = test_client.get("/keys?include_revoked=true", headers=headers)
        assert history.status_code == 200
        revoked_record = next(
            item for item in history.json()["keys"] if item["key_id"] == key_id
        )
        assert revoked_record["status"] == "revoked"
        with engine.connect() as conn:
            resolver = KeyResolver(MemoryRepo.bound(conn))
            with pytest.raises(ApiKeyAuthError):
                resolver.resolve(plaintext)
    finally:
        if key_id is not None:
            with engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM agents_memory.api_keys WHERE id = :id"),
                    {"id": key_id},
                )


# --------------------------------------------------------------------------- #
# Team-key minting: /provision-key?team= (design §4.3, threat T2)             #
# Failure shapes — unknown team, non-membership, SQL trigger violation — must #
# be ONE indistinguishable 404 envelope, never a 500-with-detail.             #
# --------------------------------------------------------------------------- #


def _unique_team() -> str:
    return f"team_{uuid.uuid4().hex}"


def _seed_team(engine: Any, team: str, members: list[str]) -> None:
    """Commit a team row plus memberships (mirrors `am teams add-member`)."""
    import sqlalchemy as sa

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by) "
                "VALUES (:t, :n, :c)"
            ),
            {"t": team, "n": "stream-c-test", "c": members[0] if members else SUB},
        )
        for member in members:
            conn.execute(
                sa.text(
                    "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) "
                    "VALUES (:t, :u, 'member', :c)"
                ),
                {"t": team, "u": member, "c": member},
            )


def _unseed_team(engine: Any, team: str) -> None:
    import sqlalchemy as sa

    with engine.begin() as conn:
        # FK-safe projection order (mirrors scripts/ci/smoke_live_stdio.py):
        # every projection references investigation_events(id);
        # claim_provenance also references sources(id) and claim_content(id);
        # memories references claim_content(id). Projections first, the
        # event log last.
        content_ids = [
            row[0]
            for row in conn.execute(
                sa.text(
                    "SELECT content_id FROM agents_memory.memories "
                    "WHERE tenant = :t AND content_id IS NOT NULL "
                    "UNION "
                    "SELECT content_id FROM agents_memory.claim_provenance "
                    "WHERE tenant = :t AND content_id IS NOT NULL"
                ),
                {"t": team},
            )
        ]
        for table in (
            "claim_provenance",
            "sources",
            "findings",
            "ruled_out",
            "memories",
            "investigation_events",
        ):
            conn.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                {"t": team},
            )
        if content_ids:
            # Orphans only: never touch a claim_content row that any
            # surviving claim_provenance or memories row still references.
            conn.execute(
                sa.text(
                    "DELETE FROM agents_memory.claim_content c "
                    "WHERE c.id = ANY(:ids) "
                    "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
                    "                WHERE p.content_id = c.id) "
                    "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
                    "                WHERE m.content_id = c.id)"
                ),
                {"ids": content_ids},
            )
        conn.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
        )
        # The 0006 memberships-audit trigger writes a backstop
        # membership_events row on the memberships DELETE itself, so the
        # events sweep must come AFTER it (and before the team row drops).
        conn.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
            {"t": team},
        )
        # Existence-guarded: migrations 0007/0008 may not be applied on every
        # DSN these tests run against.
        for table in ("team_invites", "team_policies"):
            if conn.execute(
                sa.text("SELECT to_regclass(:rel)"),
                {"rel": f"agents_memory.{table}"},
            ).scalar() is not None:
                conn.execute(
                    sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                    {"t": team},
                )
        conn.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team}
        )


def _trigger_dbapi_error() -> Any:
    """A SQLAlchemy error carrying the 0005 trigger's generic message."""
    import sqlalchemy as sa

    return sa.exc.DBAPIError(
        "INSERT INTO agents_memory.api_keys ...",
        {},
        Exception("shared-scope key requires membership"),
    )


_JWT_HEADERS = {"Authorization": f"Bearer {ACCESS_TOKEN}"}


@requires_db
def test_provision_key_team_non_member_gets_same_404_as_unknown_team(
    client: TestClient,
    engine: Any,
) -> None:
    """T2: an existing team the caller does not belong to is indistinguishable
    from a team that does not exist at all — same status, same body."""
    team = _unique_team()
    _seed_team(engine, team, members=[])  # team exists; SUB is NOT a member
    try:
        unknown_team = _unique_team()  # never seeded
        member_resp = client.post("/provision-key", json={"team": team}, headers=_JWT_HEADERS)
        unknown_resp = client.post(
            "/provision-key", json={"team": unknown_team}, headers=_JWT_HEADERS
        )

        assert member_resp.status_code == 404
        assert unknown_resp.status_code == 404
        assert member_resp.json() == unknown_resp.json()

        # Neither failure may reach keymint.
        mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
        assert mint_mock.call_count == 0
    finally:
        _unseed_team(engine, team)


@requires_db
def test_provision_key_team_member_mints_team_key(
    client: TestClient,
    engine: Any,
) -> None:
    """A member's ?team= mint calls keymint with the team namespace and the
    member as sub/user, and reports both dimensions in the response."""
    team = _unique_team()
    _seed_team(engine, team, members=[SUB])
    try:
        resp = client.post(
            "/provision-key",
            json={"team": team, "label": "team-key"},
            headers=_JWT_HEADERS,
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["tenant_id"] == team
        assert body["user_id"] == SUB

        mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
        _args, kwargs = mint_mock.call_args
        assert kwargs["sub"] == SUB
        assert kwargs["tenant"] == team
        assert kwargs["user"] == SUB
        assert kwargs["tenant_origin"] == "team"
    finally:
        _unseed_team(engine, team)


@requires_db
def test_provision_key_team_trigger_violation_maps_to_same_404(
    client: TestClient,
    engine: Any,
) -> None:
    """If the INSERT still trips the SQL trigger (backstop behind the route
    pre-check), the route maps it to the IDENTICAL 404 envelope — never a
    500-with-detail that would distinguish or leak."""
    team = _unique_team()
    _seed_team(engine, team, members=[SUB])  # pre-check passes; DB backstop fires
    mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
    mint_mock.side_effect = _trigger_dbapi_error()
    try:
        member_resp = client.post("/provision-key", json={"team": team}, headers=_JWT_HEADERS)
        unknown_resp = client.post(
            "/provision-key", json={"team": _unique_team()}, headers=_JWT_HEADERS
        )

        assert member_resp.status_code == 404
        assert member_resp.json() == unknown_resp.json()
    finally:
        mint_mock.side_effect = None
        _unseed_team(engine, team)


@requires_db
def test_provision_key_unrelated_db_error_stays_500(
    client: TestClient,
    engine: Any,
) -> None:
    """Only trigger violations map to 404; an unrelated store error is the
    existing closed 500 envelope."""
    team = _unique_team()
    _seed_team(engine, team, members=[SUB])
    import sqlalchemy as sa

    mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
    mint_mock.side_effect = sa.exc.DBAPIError("INSERT ...", {}, Exception("connection reset"))
    try:
        resp = client.post("/provision-key", json={"team": team}, headers=_JWT_HEADERS)
        assert resp.status_code == 500
        assert resp.json()["detail"] == "failed to provision key"
    finally:
        mint_mock.side_effect = None
        _unseed_team(engine, team)


@requires_db
def test_provision_key_team_integration_mints_resolvable_team_key(
    monkeypatch: pytest.MonkeyPatch,
    engine: Any,
    db_conn: Any,
) -> None:
    """End-to-end member mint: the committed row carries tenant=team /
    user=member / tenant_origin='team' and the wedge KeyResolver resolves the
    plaintext to Identity(tenant=team, user=member)."""
    # Restore real keymint for this test.
    monkeypatch.undo()
    monkeypatch.setattr(jwt_verify, "verify_token", lambda token: _claims(token))
    import sqlalchemy as sa

    team = _unique_team()
    _seed_team(engine, team, members=[SUB])
    key_id = None
    try:
        test_client = TestClient(create_app())
        resp = test_client.post("/provision-key", json={"team": team}, headers=_JWT_HEADERS)
        assert resp.status_code == 200
        body = resp.json()
        plaintext = body["api_key"]
        key_id = body["key_id"]

        row = db_conn.execute(
            sa.text(
                "SELECT tenant, user_id, tenant_origin FROM agents_memory.api_keys WHERE id = :id"
            ),
            {"id": key_id},
        ).first()
        assert row is not None
        assert row.tenant == team
        assert row.user_id == SUB
        assert row.tenant_origin == "team"

        repo = MemoryRepo.bound(db_conn)
        resolver = KeyResolver(repo)
        identity = resolver.resolve(plaintext)
        assert identity.tenant == team
        assert identity.user == SUB
    finally:
        with engine.connect() as cleanup_conn:
            cleanup_conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE id = :id"),
                {"id": key_id},
            )
            cleanup_conn.commit()
        _unseed_team(engine, team)
