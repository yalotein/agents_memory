"""Team lifecycle: removing a member revokes their team keys (P0-9, IX-DOMA-02),
and migration 0011 backfills keys orphaned by pre-0.1.1 removals.

Runs against the real QA Postgres on a rolled-back connection.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import text

from extensions.memory import keymint, teams
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

MIGRATIONS = Path(teams.__file__).parent / "migrations"

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def conn(engine: sa.Engine):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


def _row(conn: sa.Connection, key_id: str):
    return conn.execute(
        text("SELECT status, revoked_at FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).one()


def _status(conn: sa.Connection, key_id: str) -> str:
    return _row(conn, key_id).status


def _revoked_at(conn: sa.Connection, key_id: str):
    return _row(conn, key_id).revoked_at


def _subs(prefix: str) -> tuple[str, str, str]:
    tag = uuid.uuid4().hex[:12]
    return (f"sub-{prefix}-owner-{tag}", f"sub-{prefix}-alice-{tag}", f"sub-{prefix}-bob-{tag}")


@requires_db
def test_remove_member_revokes_only_that_members_team_keys(conn: sa.Connection) -> None:
    owner, alice, bob = _subs("rk")
    team = teams.create_team(conn, display_name="rk", created_by=owner)["tenant"]
    teams.add_member(conn, team=team, user_id=alice, created_by=owner)
    teams.add_member(conn, team=team, user_id=bob, created_by=owner)
    _, alice_team = keymint.mint_key(conn, sub=alice, tenant=team, user=alice, tenant_origin="team")
    _, alice_personal = keymint.mint_key(conn, sub=alice, tenant=alice, user=alice)
    _, bob_team = keymint.mint_key(conn, sub=bob, tenant=team, user=bob, tenant_origin="team")

    teams.remove_member(conn, team=team, user_id=alice, actor=owner)

    assert _status(conn, alice_team) == "revoked" and _revoked_at(conn, alice_team) is not None
    assert _status(conn, alice_personal) == "active" and _status(conn, bob_team) == "active"


@requires_db
def test_backfill_revokes_orphans_and_is_idempotent(conn: sa.Connection) -> None:
    owner, alice, bob = _subs("bf")
    team = teams.create_team(conn, display_name="bf", created_by=owner)["tenant"]
    teams.add_member(conn, team=team, user_id=alice, created_by=owner)
    teams.add_member(conn, team=team, user_id=bob, created_by=owner)
    _, orphan = keymint.mint_key(conn, sub=alice, tenant=team, user=alice, tenant_origin="team")
    _, other_member_key = keymint.mint_key(conn, sub=bob, tenant=team, user=bob, tenant_origin="team")
    # Pre-0.1.1 removal: the memberships row is deleted, the key is left active.
    conn.execute(
        text("DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"),
        {"t": team, "u": alice},
    )

    sql = (MIGRATIONS / "0011_revoke_removed_member_keys.sql").read_text()
    assert conn.execute(text(sql)).rowcount >= 1 and _status(conn, orphan) == "revoked"
    assert _status(conn, other_member_key) == "active"
    assert conn.execute(text(sql)).rowcount == 0


def test_teams_module_under_500_lines() -> None:
    assert len(Path(teams.__file__).read_text().splitlines()) <= 500
