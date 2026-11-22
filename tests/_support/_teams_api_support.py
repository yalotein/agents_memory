"""Shared helpers and fixtures for the split ``test_teams_api.py`` suites (pure move)."""

from __future__ import annotations

import re
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agents_memory.auth.apikey import Identity
from agents_memory.auth.principal import principal_from_account, principal_from_identity
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.platform.app import create_app
from agents_memory.platform.auth import live_principal

SUB_A = "sub-teams-api-a"
SUB_B = "sub-teams-api-b"
SUB_C = "sub-teams-api-c"
SUB_D = "sub-teams-api-d"
TOKEN_A = "ams_valid-token-a"  # native session tokens, resolved by _verify
TOKEN_B = "ams_valid-token-b"
TOKEN_C = "ams_valid-token-c"
TOKEN_D = "ams_valid-token-d"
TEAM_KEY = "team_" + "e" * 32  # well-formed team id, never seeded → unknown team

_TEAM_ID_RE = re.compile(r"^team_[0-9a-f]{32}$")
_NOT_FOUND_BODY = {  # the closed team-not-found envelope, minus its per-request id (T2)
    "code": "WORKSPACE_NOT_AVAILABLE",
    "message": "This workspace is not available to this credential.",
    "message_zh": "此凭据无法访问该空间。",
    "details": {},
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


def _verify(token: str) -> tuple:
    """``live_principal._resolve_session`` over the fixed tokens above."""
    if token not in _TOKENS:
        raise live_principal._unauthorized("session")
    return principal_from_account(_TOKENS[token]), {
        "sub": _TOKENS[token],
        "email": None,
        "am_session": True,
    }


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    """App whose session lookup resolves the fixed test tokens."""
    monkeypatch.setattr(live_principal, "_resolve_session", _verify)
    # Reset the lazy engine cache so test order doesn't matter.
    monkeypatch.delattr(
        "agents_memory.platform.app._db_engine._engine",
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


@pytest.fixture(scope="module")
def owner_engine() -> Any:
    """The owner DSN: committed seeds, checks and cleanup bypass row-level security."""
    import sqlalchemy as sa
    from _repo_test_support import _OWNER_URL

    assert _OWNER_URL is not None
    eng = sa.create_engine(
        _OWNER_URL, connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5}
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
            sa.text("DELETE FROM agents_memory.team_invites WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
            {"t": team},
        )
        if (
            conn.execute(sa.text("SELECT to_regclass('agents_memory.team_policies')")).scalar()
            is not None
        ):
            conn.execute(
                sa.text("DELETE FROM agents_memory.team_policies WHERE tenant = :t"),
                {"t": team},
            )
        conn.execute(sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team})


# --------------------------------------------------------------------------- #
# /am/v1 team administration (P4-6): native accounts with personal keys       #
# --------------------------------------------------------------------------- #

PW = "pw-0123456789"


@pytest.fixture
def v1_app(monkeypatch: pytest.MonkeyPatch):
    """A fresh app over the QA Postgres; the lifespan disposes the engine at exit."""
    from agents_memory.platform import app as app_module

    monkeypatch.delattr(app_module._db_engine, "_engine", raising=False)
    monkeypatch.delattr(app_module._memory_repo, "_repo", raising=False)
    application = create_app()
    with TestClient(application):
        yield application


class World:
    """Accounts, personal-key clients and teams made by one test; removed at teardown."""

    def __init__(self, app: Any, engine: Any) -> None:
        self.app, self.engine = app, engine
        self.users: list[str] = []
        self.teams: list[str] = []
        self.emails: list[str] = []

    def email(self, label: str) -> str:
        email = f"{label}-{uuid.uuid4().hex[:10]}@example.com"
        self.emails.append(email)
        return email

    def account(self, label: str, *, status: str = "active") -> SimpleNamespace:
        from agents_memory.memory import accounts

        email = self.email(label)
        with self.engine.begin() as conn:
            user = accounts.create_account(
                conn, email=email, password=PW if status != "pending" else None
            )
            if status == "disabled":
                accounts.disable(conn, user["user_id"])
        self.users.append(user["user_id"])
        return SimpleNamespace(user_id=user["user_id"], email=email)

    def client(self, label: str) -> TestClient:
        """A client presenting a fresh personal key of a new active account."""
        from agents_memory.memory import keymint

        acct = self.account(label)
        with self.engine.begin() as conn:
            key, _ = keymint.mint_key(
                conn, sub=acct.user_id, tenant=acct.user_id, user=acct.user_id
            )
        client = TestClient(self.app, headers={"Authorization": f"Bearer {key}"})
        client.user_id, client.email = acct.user_id, acct.email
        return client

    def team(self, owner: Any, name: str = "Acme Pilot", members: tuple = ()) -> str:
        from agents_memory.memory import teams

        with self.engine.begin() as conn:
            team = teams.create_team(conn, display_name=name, created_by=owner.user_id)["tenant"]
            for member in members:
                teams.add_member(
                    conn, team=team, user_id=member.user_id, role="member", created_by=owner.user_id
                )
        self.teams.append(team)
        return team

    def cleanup(self) -> None:
        import sqlalchemy as sa

        for team in self.teams:
            _unseed_team(self.engine, team)
        with self.engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE sub = ANY(:u)"), {"u": self.users}
            )
            conn.execute(
                sa.text("DELETE FROM agents_memory.team_invites WHERE invited_by = ANY(:u)"),
                {"u": self.users},
            )
            conn.execute(
                sa.text(
                    "DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u) OR email = ANY(:e)"
                ),
                {"u": self.users, "e": self.emails},
            )
            conn.execute(
                sa.text("DELETE FROM agents_memory.auth_mail_log WHERE email_norm = ANY(:e)"),
                {"e": self.emails},
            )


@pytest.fixture
def world(v1_app: Any, engine: Any):
    """Seeds and cleanup commit as the owner (row-level security); the app under test uses am_app."""
    import sqlalchemy as sa
    from _repo_test_support import _OWNER_URL

    assert _OWNER_URL is not None
    owner = sa.create_engine(
        _OWNER_URL, connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5}
    )
    made = World(v1_app, owner)
    yield made
    made.cleanup()
    owner.dispose()


@pytest.fixture
def mail_recorder(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The recording mail backend: ``messages()`` lists ``(to, body)`` of every message sent."""
    from agents_memory.memory import mail

    raw: list = []
    monkeypatch.setitem(mail.BACKENDS, "record", raw.append)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no-reply@example.com>")
    return SimpleNamespace(
        raw=raw, messages=lambda: [SimpleNamespace(to=m["To"], body=m.get_content()) for m in raw]
    )
