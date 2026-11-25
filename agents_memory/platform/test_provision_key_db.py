"""Split from ``test_provision_key.py`` (500-line limit); shared helpers and fixtures in ``_provision_key_support``."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import Mock

import _provision_key_support
import pytest
from _provision_key_support import (
    ACCESS_TOKEN,
    PASSWORD,
    SUB,
    _session,
    requires_db,
    trust_password,
)
from fastapi.testclient import TestClient

from agents_memory.auth.apikey import AuthError as ApiKeyAuthError
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.server import KeyResolver
from agents_memory.platform.app import create_app
from agents_memory.platform.auth import live_principal

# Shared fixtures, re-bound so pytest collects them in this module.
app = _provision_key_support.app
client = _provision_key_support.client
use_explicit_qa_dsn = _provision_key_support.use_explicit_qa_dsn
engine = _provision_key_support.engine
db_conn = _provision_key_support.db_conn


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
    monkeypatch.setattr(live_principal, "_resolve_session", _session)
    trust_password(monkeypatch)

    app = create_app()
    test_client = TestClient(app)

    resp = test_client.post(
        "/am/v1/keys",
        json={"label": "integration", "host": "test-host", "password": PASSWORD},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 201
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

    # The plaintext resolves through the real KeyResolver to Identity(sub, sub), as the platform
    # resolves it: on a connection of its own. Resolving also stamps the key's last use (0025), so a
    # resolver bound to db_conn would keep the row locked until db_conn's transaction ends, and the
    # cleanup DELETE below (another connection) would wait for it.
    resolver = KeyResolver(MemoryRepo(engine=engine))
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
    monkeypatch.setattr(live_principal, "_resolve_session", _session)
    trust_password(monkeypatch)
    test_client = TestClient(create_app())
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    key_id: str | None = None
    try:
        minted = test_client.post(
            "/am/v1/keys",
            json={"label": "http-lifecycle", "password": PASSWORD},
            headers=headers,
        )
        assert minted.status_code == 201
        body = minted.json()
        plaintext = body["api_key"]
        key_id = body["key_id"]

        listed = test_client.get("/am/v1/keys", headers=headers)
        assert listed.status_code == 200
        active_keys = listed.json()["keys"]
        key_record = next(item for item in active_keys if item["key_id"] == key_id)
        assert key_record["status"] == "active"
        assert "api_key" not in key_record
        assert plaintext not in listed.text

        revoked = test_client.delete(f"/am/v1/keys/{key_id}", headers=headers)
        assert revoked.status_code == 204

        active_after = test_client.get("/am/v1/keys", headers=headers)
        assert active_after.status_code == 200
        assert all(item["key_id"] != key_id for item in active_after.json()["keys"])

        history = test_client.get("/am/v1/keys?include_revoked=true", headers=headers)
        assert history.status_code == 200
        revoked_record = next(item for item in history.json()["keys"] if item["key_id"] == key_id)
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


def _closed(resp: Any) -> dict:
    """The error envelope without its per-request ``request_id``."""
    return {k: v for k, v in resp.json()["error"].items() if k != "request_id"}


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
        # FK-safe projection order (mirrors scripts/acceptance/cleanup.py):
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
        conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": team})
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
            if (
                conn.execute(
                    sa.text("SELECT to_regclass(:rel)"),
                    {"rel": f"agents_memory.{table}"},
                ).scalar()
                is not None
            ):
                conn.execute(
                    sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                    {"t": team},
                )
        conn.execute(sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team})


def _trigger_dbapi_error() -> Any:
    """A SQLAlchemy error carrying the 0005 trigger's generic message."""
    import sqlalchemy as sa

    return sa.exc.DBAPIError(
        "INSERT INTO agents_memory.api_keys ...",
        {},
        Exception("shared-scope key rejected"),
    )


_SESSION_HEADERS = {"Authorization": f"Bearer {ACCESS_TOKEN}"}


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
        member_resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": team, "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )
        unknown_resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": unknown_team, "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )

        assert member_resp.status_code == 404
        assert unknown_resp.status_code == 404
        assert _closed(member_resp) == _closed(unknown_resp)
        assert _closed(member_resp)["code"] == "WORKSPACE_NOT_AVAILABLE"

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
            "/am/v1/keys",
            json={"workspace_id": team, "label": "team-key", "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )

        assert resp.status_code == 201
        assert resp.json()["pinned_workspace_id"] == team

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
        member_resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": team, "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )
        unknown_resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": _unique_team(), "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )

        assert member_resp.status_code == 404
        assert _closed(member_resp) == _closed(unknown_resp)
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
    mint_mock.side_effect = sa.exc.OperationalError("INSERT ...", {}, Exception("connection reset"))
    try:
        resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": team, "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )
        # Any other database error is the store being unavailable (no SQL text leaks).
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "STORE_UNAVAILABLE"
        assert "connection reset" not in resp.text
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
    monkeypatch.setattr(live_principal, "_resolve_session", _session)
    trust_password(monkeypatch)
    import sqlalchemy as sa

    team = _unique_team()
    _seed_team(engine, team, members=[SUB])
    key_id = None
    try:
        test_client = TestClient(create_app())
        resp = test_client.post(
            "/am/v1/keys",
            json={"workspace_id": team, "password": PASSWORD},
            headers=_SESSION_HEADERS,
        )
        assert resp.status_code == 201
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

        # Resolved on a connection of its own, as the platform does: a resolver bound to db_conn
        # would stamp the row (0025) and keep it locked from the cleanup DELETE below.
        resolver = KeyResolver(MemoryRepo(engine=engine))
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
