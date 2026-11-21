"""Migration 0008 — per-team retention policies (M6).

Covers the SQL-level contract of ``agents_memory.team_policies``:

  * the DDL shape: ``tenant`` text PRIMARY KEY with an FK to
    ``agents_memory.teams(tenant) ON DELETE CASCADE``, ``retention_days``
    integer NOT NULL with a ``retention_days > 0`` CHECK, ``set_by`` text
    NOT NULL, ``updated_at`` timestamptz NOT NULL DEFAULT now();
  * the CHECK is a real backstop: 0 and negative retention windows raise
    ``IntegrityError`` (the call-site ValidationError is the friendly layer);
  * the 0002 ``agents_memory.set_updated_at()`` trigger function is reused:
    an UPDATE to the policy bumps ``updated_at`` exactly like every other
    agents_memory table;
  * deleting the team cascades to its policy row (the retention AUDIT trail
    in ``investigation_events`` is deliberately not tied to the team row —
    the ledger survives the purge by design);
  * re-applying the migration file twice is a no-op (idempotent DDL, the
    0002/0005/0006 precedent) — exercised through the same
    ``exec_driver_sql`` mechanism ``migrate.py`` uses.

Isolation contract (same recipe as ``test_migration_0005.py`` /
``test_migration_0006.py``): every DB test runs inside ONE outer transaction
that is rolled back in teardown, so the live ``agents_memory`` schema is
never mutated. The one exception — the trigger-firing UPDATE — is a plain
DML row inside that same rolled-back transaction.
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

MIGRATION_0008 = (
    Path(__file__).resolve().parent / "migrations" / "0008_team_policies.sql"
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
            VALUES (:tenant, 'migr-0008 test team', :created_by)
            """
        ),
        {"tenant": team_id, "created_by": creator},
    )


def _insert_policy(
    conn: sa.Connection, *, team_id: str, days: int, set_by: str
) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.team_policies (tenant, retention_days, set_by)
            VALUES (:tenant, :days, :set_by)
            """
        ),
        {"tenant": team_id, "days": days, "set_by": set_by},
    )


# ---------------------------------------------------------------------------
# DDL shape
# ---------------------------------------------------------------------------


@requires_db
def test_team_policies_ddl_shape(conn: sa.Connection) -> None:
    columns = {
        row.column_name: row
        for row in conn.execute(
            sa.text(
                """
                SELECT column_name, data_type, is_nullable, column_default
                FROM information_schema.columns
                WHERE table_schema = 'agents_memory' AND table_name = 'team_policies'
                ORDER BY ordinal_position
                """
            )
        )
    }
    # 0013 adds document_retention_days (nullable); 0008 owns the other four.
    assert set(columns) == {"tenant", "retention_days", "set_by", "updated_at", "document_retention_days"}
    assert columns["tenant"].data_type == "text"
    assert columns["tenant"].is_nullable == "NO"
    assert columns["retention_days"].data_type == "integer"
    assert columns["retention_days"].is_nullable == "NO"
    assert columns["set_by"].data_type == "text"
    assert columns["set_by"].is_nullable == "NO"
    assert columns["updated_at"].data_type == "timestamp with time zone"
    assert columns["updated_at"].is_nullable == "NO"
    assert "now()" in (columns["updated_at"].column_default or "")

    # PRIMARY KEY on tenant.
    pk = conn.execute(
        sa.text(
            """
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'agents_memory.team_policies'::regclass
              AND contype = 'p'
            """
        )
    ).scalar()
    assert pk is not None

    # Exactly one FK, to teams(tenant), ON DELETE CASCADE ('c'). regclass
    # renders relative to the pinned search_path, so resolve the expected
    # name through the same session.
    expected_target = conn.execute(
        sa.text("SELECT 'agents_memory.teams'::regclass::text")
    ).scalar()
    fk_rows = conn.execute(
        sa.text(
            """
            SELECT confdeltype, confrelid::regclass::text AS target
            FROM pg_constraint
            WHERE conrelid = 'agents_memory.team_policies'::regclass
              AND contype = 'f'
            """
        )
    ).all()
    assert len(fk_rows) == 1
    assert fk_rows[0].target == expected_target
    assert fk_rows[0].confdeltype == "c"

    # The retention_days > 0 CHECK exists as a real database backstop.
    check_defs = [
        row.check_def
        for row in conn.execute(
            sa.text(
                """
                SELECT pg_get_constraintdef(oid) AS check_def
                FROM pg_constraint
                WHERE conrelid = 'agents_memory.team_policies'::regclass
                  AND contype = 'c'
                """
            )
        )
    ]
    assert any("retention_days > 0" in d for d in check_defs)


# ---------------------------------------------------------------------------
# CHECK backstop + trigger + cascade
# ---------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize("bad_days", [0, -1])
def test_retention_days_check_rejects_non_positive(
    conn: sa.Connection, bad_days: int
) -> None:
    team_id, owner = _team_id(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
        # Savepoint: a failed statement aborts the enclosing transaction.
        _insert_policy(conn, team_id=team_id, days=bad_days, set_by=owner)


@requires_db
def test_updated_at_trigger_fires_on_update(conn: sa.Connection) -> None:
    team_id, owner = _team_id(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.team_policies
                (tenant, retention_days, set_by, updated_at)
            VALUES (:tenant, 30, :set_by, now() - interval '10 days')
            """
        ),
        {"tenant": team_id, "set_by": owner},
    )
    before = conn.execute(
        sa.text(
            "SELECT updated_at FROM agents_memory.team_policies WHERE tenant = :t"
        ),
        {"t": team_id},
    ).scalar_one()
    assert (before is not None) and before.tzinfo is not None

    conn.execute(
        sa.text(
            """
            UPDATE agents_memory.team_policies
            SET retention_days = 45
            WHERE tenant = :t
            """
        ),
        {"t": team_id},
    )

    after = conn.execute(
        sa.text(
            "SELECT retention_days, updated_at FROM agents_memory.team_policies "
            "WHERE tenant = :t"
        ),
        {"t": team_id},
    ).one()
    assert after.retention_days == 45
    # The 0002 set_updated_at() function bumped the stamp on UPDATE.
    assert after.updated_at > before


@requires_db
def test_team_delete_cascades_policy_row(conn: sa.Connection) -> None:
    team_id, owner = _team_id(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    _insert_policy(conn, team_id=team_id, days=30, set_by=owner)
    assert (
        conn.execute(
            sa.text(
                "SELECT 1 FROM agents_memory.team_policies WHERE tenant = :t"
            ),
            {"t": team_id},
        ).first()
        is not None
    )

    conn.execute(
        sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
        {"t": team_id},
    )

    assert (
        conn.execute(
            sa.text(
                "SELECT 1 FROM agents_memory.team_policies WHERE tenant = :t"
            ),
            {"t": team_id},
        ).first()
        is None
    )


# ---------------------------------------------------------------------------
# Idempotent re-apply — the same whole-file mechanism migrate.py uses
# ---------------------------------------------------------------------------


@requires_migrate_db
def test_migration_reapply_is_idempotent() -> None:
    """Running 0008's file twice via ``exec_driver_sql`` must be a no-op.

    Mirrors ``migrate.py``: read the file, send it as one multi-statement
    script to psycopg (supports the trigger DDL). Runs inside a rolled-back
    transaction so the live schema is never mutated — CREATE TABLE IF NOT
    EXISTS / DROP TRIGGER IF EXISTS + CREATE TRIGGER mean the second pass
    lands nothing new, and any non-idempotent statement would raise.
    """
    assert _MIGRATE_URL is not None
    sql = MIGRATION_0008.read_text()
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
