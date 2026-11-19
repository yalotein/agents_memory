"""Shared helpers and fixtures for the split ``test_teams_api.py`` suites (pure move)."""

from __future__ import annotations

import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from extensions.auth.apikey import Identity
from extensions.auth.principal import principal_from_identity
from extensions.custom_services.langchain_agent.app import create_app
from extensions.custom_services.langchain_agent.auth import jwt_verify, live_principal
from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

SUB_A = "sub-teams-api-a"
SUB_B = "sub-teams-api-b"
SUB_C = "sub-teams-api-c"
SUB_D = "sub-teams-api-d"
TOKEN_A = "valid-token-a"
TOKEN_B = "valid-token-b"
TOKEN_C = "valid-token-c"
TOKEN_D = "valid-token-d"
TEAM_KEY = "team_" + "e" * 32  # well-formed team id, never seeded → unknown team

_TEAM_ID_RE = re.compile(r"^team_[0-9a-f]{32}$")
_NOT_FOUND_BODY = {  # the closed team-not-found envelope, minus its per-request id (T2)
    "code": "WORKSPACE_NOT_AVAILABLE",
    "message": "This workspace is not available to this credential.",
    "message_zh": "此凭据无法访问该空间。",
    "details": {"legacy_code": "TEAM_NOT_FOUND"},
}


def _closed(resp: Any) -> dict:
    """The error envelope without its per-request ``request_id``."""
    return {k: v for k, v in resp.json()["error"].items() if k != "request_id"}

_TOKENS = {
    TOKEN_A: SUB_A,
    TOKEN_B: SUB_B,
    TOKEN_C: SUB_C,
    TOKEN_D: SUB_D,
}


def _verify(token: str) -> dict[str, Any]:
    if token not in _TOKENS:
        raise AuthError("invalid token")
    return {"sub": _TOKENS[token], "aud": "authenticated", "role": "authenticated"}


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    """App with the JWT plane patched so tests never call Supabase."""
    monkeypatch.setattr(jwt_verify, "verify_token", _verify)
    # Reset the lazy engine cache so test order doesn't matter.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def team_key_client(app: Any, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Client whose sk_am_ verification resolves ANY key to a shared-scope
    (team) identity — simulates a member presenting a real team key."""
    app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        principal_from_identity(Identity(tenant=TEAM_KEY, user=SUB_A)),
        {"sub": SUB_A, "am_api_key": True},
    )
    return TestClient(app)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}



# --------------------------------------------------------------------------- #
# DB-backed tests — seed/cleanup mirrors test_provision_key.py                 #
# --------------------------------------------------------------------------- #

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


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


def _unique_team() -> str:
    return f"team_{uuid.uuid4().hex}"


def _seed_team(engine: Any, team: str, members: list[tuple[str, str]]) -> None:
    """Commit a team row plus memberships as (sub, role) pairs."""
    import sqlalchemy as sa

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by) "
                "VALUES (:t, 'teams-api test team', :c)"
            ),
            {"t": team, "c": members[0][0] if members else "nobody"},
        )
        for sub, role in members:
            conn.execute(
                sa.text(
                    "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) "
                    "VALUES (:t, :u, :r, :c)"
                ),
                {"t": team, "u": sub, "r": role, "c": members[0][0]},
            )


def _unseed_team(engine: Any, team: str) -> None:
    """Remove a committed test fixture: the full projection set by tenant in
    FK-safe order, then keys/invites/memberships (the memberships DELETE fires
    the 0006 trigger, so membership_events is swept AFTER memberships), then
    the team row. team_policies is swept existence-guarded — 0008 may not be
    applied on every DSN (invites is unguarded: this file's tests require
    0007)."""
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
            sa.text("DELETE FROM agents_memory.team_invites WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
            {"t": team},
        )
        if conn.execute(
            sa.text("SELECT to_regclass('agents_memory.team_policies')")
        ).scalar() is not None:
            conn.execute(
                sa.text("DELETE FROM agents_memory.team_policies WHERE tenant = :t"),
                {"t": team},
            )
        conn.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team}
        )

