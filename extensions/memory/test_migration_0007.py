"""Migration 0007 — team invites (M2).

Covers the SQL-level contract of ``agents_memory.team_invites``:

  * DDL shape — columns, types, nullability;
  * the ``status`` CHECK rejects anything outside
    ``('pending', 'accepted', 'declined', 'revoked')``;
  * the ``role`` CHECK rejects anything outside ``('owner', 'member')``;
  * the partial unique index allows ONE pending invite per
    ``(tenant, invitee_sub)`` — a second pending invite for the same pair is
    rejected, while a declined (responded) invite frees the pair;
  * ``tenant REFERENCES teams ON DELETE CASCADE`` — deleting a team removes
    its invites;
  * re-applying the migration file twice is a no-op (idempotent DDL, the
    0002/0005/0006 precedent) — exercised through the same ``exec_driver_sql``
    mechanism ``migrate.py`` uses.

Isolation contract (same recipe as ``test_migration_0005/0006.py``): every DB
test runs inside ONE outer transaction that is rolled back in teardown, so the
live ``agents_memory`` schema is never mutated.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from extensions.memory._dsn import (
    APP_DSN_ENV,
    MIGRATE_DSN_ENV,
    resolve_dsn,
)

# Skip the whole module cleanly unless the root pytest policy supplied an explicit
# loopback QA DSN; never infer a writable test target from secrets.env.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)
requires_migrate_db = pytest.mark.skipif(
    _MIGRATE_URL is None,
    reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)",
)

MIGRATION_0007 = (
    Path(__file__).resolve().parent / "migrations" / "0007_team_invites.sql"
)


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


def _sub() -> str:
    return f"u_{uuid.uuid4().hex}"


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
    """A connection wrapped in an outer transaction that is rolled back.

    Nothing this test writes is ever committed to the live schema.
    """
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


def _seed_team(conn: sa.Connection, *, team_id: str, creator: str) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, 'migr-0007 test team', :created_by)
            """
        ),
        {"tenant": team_id, "created_by": creator},
    )


def _insert_invite(
    conn: sa.Connection,
    *,
    team_id: str,
    invitee_sub: str,
    role: str,
    invited_by: str,
    status: str = "pending",
) -> None:
    """Out-of-band invite INSERT: plain DDL-level fixture, no GUC semantics."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.team_invites
                (tenant, invitee_sub, role, invited_by, status)
            VALUES (:tenant, :invitee_sub, :role, :invited_by, :status)
            """
        ),
        {
            "tenant": team_id,
            "invitee_sub": invitee_sub,
            "role": role,
            "invited_by": invited_by,
            "status": status,
        },
    )


def _invite_count(conn: sa.Connection, *, team_id: str, status: str | None = None) -> int:
    if status is None:
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM agents_memory.team_invites WHERE tenant = :t"
            ),
            {"t": team_id},
        )
    else:
        row = conn.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM agents_memory.team_invites
                WHERE tenant = :t AND status = :s
                """
            ),
            {"t": team_id, "s": status},
        )
    return int(row.scalar_one())


def _columns(conn: sa.Connection, table: str) -> dict[str, dict[str, str]]:
    rows = conn.execute(
        sa.text(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'agents_memory' AND table_name = :t
            ORDER BY ordinal_position
            """
        ),
        {"t": table},
    ).all()
    return {
        r.column_name: {
            "data_type": r.data_type,
            "is_nullable": r.is_nullable,
        }
        for r in rows
    }


# ---------------------------------------------------------------------------
# DDL shape
# ---------------------------------------------------------------------------


@requires_db
def test_team_invites_ddl_shape(conn: sa.Connection) -> None:
    cols = _columns(conn, "team_invites")

    assert cols["id"]["data_type"] == "uuid"
    assert cols["id"]["is_nullable"] == "NO"
    assert cols["tenant"]["data_type"] == "text"
    assert cols["tenant"]["is_nullable"] == "NO"
    assert cols["invitee_sub"]["data_type"] == "text"
    assert cols["invitee_sub"]["is_nullable"] == "NO"
    assert cols["role"]["data_type"] == "text"
    assert cols["role"]["is_nullable"] == "NO"
    assert cols["invited_by"]["data_type"] == "text"
    assert cols["invited_by"]["is_nullable"] == "NO"
    assert cols["status"]["data_type"] == "text"
    assert cols["status"]["is_nullable"] == "NO"
    assert cols["created_at"]["data_type"] == "timestamp with time zone"
    assert cols["created_at"]["is_nullable"] == "NO"
    assert cols["responded_at"]["data_type"] == "timestamp with time zone"
    assert cols["responded_at"]["is_nullable"] == "YES"

    # id is the primary key.
    pk = conn.execute(
        sa.text(
            """
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON kcu.constraint_name = tc.constraint_name
            WHERE tc.table_schema = 'agents_memory'
              AND tc.table_name = 'team_invites'
              AND tc.constraint_type = 'PRIMARY KEY'
            """
        )
    ).all()
    assert [r.column_name for r in pk] == ["id"]


@requires_db
def test_status_check_rejects_bad_status(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)

    with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
        _insert_invite(
            conn,
            team_id=team_id,
            invitee_sub=invitee,
            role="member",
            invited_by=owner,
            status="bogus",
        )


@requires_db
def test_role_check_rejects_bad_role(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)

    with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
        _insert_invite(
            conn,
            team_id=team_id,
            invitee_sub=invitee,
            role="admin",
            invited_by=owner,
        )


# ---------------------------------------------------------------------------
# Partial unique index — one open invite per (team, invitee)
# ---------------------------------------------------------------------------


@requires_db
def test_second_pending_invite_for_same_pair_is_rejected(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    _insert_invite(conn, team_id=team_id, invitee_sub=invitee, role="member", invited_by=owner)

    with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
        _insert_invite(
            conn, team_id=team_id, invitee_sub=invitee, role="owner", invited_by=owner
        )

    assert _invite_count(conn, team_id=team_id) == 1


@requires_db
def test_responded_invite_frees_the_pair_for_a_new_pending(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    for status in ("declined", "revoked", "accepted"):
        _insert_invite(
            conn,
            team_id=team_id,
            invitee_sub=invitee,
            role="member",
            invited_by=owner,
            status=status,
        )

    # A fresh pending invite for the same (tenant, invitee) is allowed: the
    # unique index is partial — only 'pending' rows collide.
    _insert_invite(conn, team_id=team_id, invitee_sub=invitee, role="member", invited_by=owner)
    assert _invite_count(conn, team_id=team_id, status="pending") == 1
    assert _invite_count(conn, team_id=team_id) == 4


# ---------------------------------------------------------------------------
# Foreign key — team deletion cascades
# ---------------------------------------------------------------------------


@requires_db
def test_team_delete_cascades_invites(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    _insert_invite(conn, team_id=team_id, invitee_sub=invitee, role="member", invited_by=owner)
    assert _invite_count(conn, team_id=team_id) == 1

    conn.execute(
        sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team_id}
    )

    assert _invite_count(conn, team_id=team_id) == 0


# ---------------------------------------------------------------------------
# Idempotent re-apply — the same whole-file mechanism migrate.py uses
# ---------------------------------------------------------------------------


@requires_migrate_db
def test_migration_reapply_is_idempotent() -> None:
    """Running 0007's file twice via ``exec_driver_sql`` must be a no-op.

    Mirrors ``migrate.py``: read the file, send it as one multi-statement
    script to psycopg. Runs inside a rolled-back transaction so the live
    schema is never mutated — CREATE TABLE IF NOT EXISTS / CREATE UNIQUE
    INDEX IF NOT EXISTS mean the second pass lands nothing new, and any
    non-idempotent statement would raise.
    """
    assert _MIGRATE_URL is not None
    sql = MIGRATION_0007.read_text()
    eng = sa.create_engine(
        _MIGRATE_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    try:
        migrate_conn = eng.connect()
        trans = migrate_conn.begin()
        try:
            migrate_conn.exec_driver_sql(sql)
            migrate_conn.exec_driver_sql(sql)
        finally:
            trans.rollback()
            migrate_conn.close()
    finally:
        eng.dispose()
