"""Migration 0006 — membership audit trail (design §5, M1 follow-up).

Covers the SQL-level contract of the membership audit trigger:

  * the trigger on ``agents_memory.memberships`` is the ONLY writer to
    ``membership_events`` — teams.py never INSERTs into it directly;
  * an out-of-band INSERT (no ``am.actor_sub`` GUC) writes a ``grant``
    backstop row whose actor falls back to the membership's ``created_by``;
  * an out-of-band UPDATE OF ``role`` writes a ``role_change`` row carrying
    old/new roles, with ``actor_sub`` NULL (GUC unset);
  * an out-of-band DELETE writes a ``revoke`` row (role = old_role), with
    ``actor_sub`` NULL;
  * the trigger is ``UPDATE OF role`` only: mutating another column
    (``created_by`` — mutable per the schema, immutable by convention) writes
    no event row;
  * re-applying the migration file twice is a no-op (idempotent DDL, the 0002
    plpgsql precedent) — exercised through the same ``exec_driver_sql``
    mechanism ``migrate.py`` uses.

Isolation contract (same recipe as ``test_migration_0005.py``): every DB test
runs inside ONE outer transaction that is rolled back in teardown, so the live
``agents_memory`` schema is never mutated.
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

MIGRATION_0006 = (
    Path(__file__).resolve().parent / "migrations" / "0006_membership_events.sql"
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
            VALUES (:tenant, 'migr-0006 test team', :created_by)
            """
        ),
        {"tenant": team_id, "created_by": creator},
    )


def _insert_membership(
    conn: sa.Connection, *, team_id: str, user_id: str, role: str, created_by: str
) -> None:
    """Out-of-band membership INSERT: no am.actor_sub GUC is set."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:tenant, :user_id, :role, :created_by)
            """
        ),
        {"tenant": team_id, "user_id": user_id, "role": role, "created_by": created_by},
    )


def _events(
    conn: sa.Connection, *, tenant: str, subject_sub: str, action: str
) -> list[sa.Row]:
    return conn.execute(
        sa.text(
            """
            SELECT actor_sub, role, old_role
            FROM agents_memory.membership_events
            WHERE tenant = :tenant AND subject_sub = :subject_sub AND action = :action
            ORDER BY created_at, id
            """
        ),
        {"tenant": tenant, "subject_sub": subject_sub, "action": action},
    ).all()


def _event_count(conn: sa.Connection, *, tenant: str, subject_sub: str) -> int:
    return int(
        conn.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM agents_memory.membership_events
                WHERE tenant = :tenant AND subject_sub = :subject_sub
                """
            ),
            {"tenant": tenant, "subject_sub": subject_sub},
        ).scalar_one()
    )


# ---------------------------------------------------------------------------
# Trigger matrix — out-of-band mutations with the GUC unset
# ---------------------------------------------------------------------------


@requires_db
def test_out_of_band_insert_writes_grant_backstop_with_created_by_actor(
    conn: sa.Connection,
) -> None:
    team_id, creator, member = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=creator)
    _insert_membership(
        conn, team_id=team_id, user_id=member, role="owner", created_by=creator
    )

    rows = _events(conn, tenant=team_id, subject_sub=member, action="grant")
    assert len(rows) == 1
    # No GUC: the actor falls back to the membership's created_by.
    assert rows[0].actor_sub == creator
    assert rows[0].role == "owner"
    assert rows[0].old_role is None


@requires_db
def test_out_of_band_role_update_writes_role_change_with_null_actor(
    conn: sa.Connection,
) -> None:
    team_id, creator, member = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=creator)
    _insert_membership(
        conn, team_id=team_id, user_id=member, role="member", created_by=creator
    )

    conn.execute(
        sa.text(
            """
            UPDATE agents_memory.memberships SET role = 'owner'
            WHERE tenant = :tenant AND user_id = :user_id
            """
        ),
        {"tenant": team_id, "user_id": member},
    )

    rows = _events(conn, tenant=team_id, subject_sub=member, action="role_change")
    assert len(rows) == 1
    # Out-of-band: no GUC, and UPDATE has no created_by fallback — NULL actor.
    assert rows[0].actor_sub is None
    assert rows[0].role == "owner"
    assert rows[0].old_role == "member"


@requires_db
def test_out_of_band_delete_writes_revoke_with_null_actor(
    conn: sa.Connection,
) -> None:
    team_id, creator, member = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=creator)
    _insert_membership(
        conn, team_id=team_id, user_id=member, role="owner", created_by=creator
    )

    conn.execute(
        sa.text(
            """
            DELETE FROM agents_memory.memberships
            WHERE tenant = :tenant AND user_id = :user_id
            """
        ),
        {"tenant": team_id, "user_id": member},
    )

    rows = _events(conn, tenant=team_id, subject_sub=member, action="revoke")
    assert len(rows) == 1
    assert rows[0].actor_sub is None
    assert rows[0].role == "owner"
    assert rows[0].old_role == "owner"


@pytest.fixture
def owner_conn():
    """Owner (am_migrate) connection in a rolled-back transaction: since 0018, am_app may
    update only memberships.role, so the created_by update runs as owner."""
    assert _MIGRATE_URL is not None
    eng = sa.create_engine(_MIGRATE_URL, future=True, connect_args={"connect_timeout": 5})
    connection = eng.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()
        eng.dispose()


@requires_migrate_db
def test_update_of_non_role_column_writes_no_event(owner_conn: sa.Connection) -> None:
    conn = owner_conn
    # The trigger is UPDATE OF role only. created_by is mutable per the schema
    # (immutability is a teams.py convention, not a constraint), so this proves
    # the column granularity holds.
    team_id, creator, member, other = _team_id(), _sub(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=creator)
    _insert_membership(
        conn, team_id=team_id, user_id=member, role="member", created_by=creator
    )

    conn.execute(
        sa.text(
            """
            UPDATE agents_memory.memberships SET created_by = :other
            WHERE tenant = :tenant AND user_id = :user_id
            """
        ),
        {"other": other, "tenant": team_id, "user_id": member},
    )

    row = conn.execute(
        sa.text(
            """
            SELECT created_by FROM agents_memory.memberships
            WHERE tenant = :tenant AND user_id = :user_id
            """
        ),
        {"tenant": team_id, "user_id": member},
    ).one()
    assert row.created_by == other  # sanity: the UPDATE really happened
    # Only the seed INSERT's grant backstop exists — the UPDATE wrote nothing.
    assert _event_count(conn, tenant=team_id, subject_sub=member) == 1


@requires_db
def test_defined_but_empty_guc_placeholder_falls_back(engine: sa.Engine) -> None:
    """Regression: a stamped, ended transaction leaves the custom GUC
    placeholder defined-but-empty on the session, so a later transaction on
    the same (pooled) session reads ``''`` — not NULL — from
    ``current_setting('am.actor_sub', true)``. The trigger must NULLIF that
    to NULL: out-of-band mutations then record actor_sub NULL, and grants
    still fall back to created_by.

    A savepoint-released nested transaction does NOT reproduce the quirk
    (the SET LOCAL effect persists to the outer transaction's end), so this
    test commits a stamped mutation on its own connection and deletes the
    tenant's rows afterwards — zero residue, like the CLI commit tests.
    """
    team_id, creator, member, member2 = _team_id(), _sub(), _sub(), _sub()
    conn = engine.connect()
    try:
        # (a) A stamped mutation whose transaction COMMITS — exactly the
        # app-pool lifecycle (a verb tx commits; later maintenance reuses the
        # same pooled session).
        with conn.begin():
            _seed_team(conn, team_id=team_id, creator=creator)
            conn.execute(
                sa.text("SELECT set_config('am.actor_sub', :actor, true)"),
                {"actor": creator},
            )
            _insert_membership(
                conn, team_id=team_id, user_id=member, role="member", created_by=creator
            )

        # (b) + (c) The placeholder is now defined-but-empty on this session,
        # and a raw UPDATE OF role must still record actor_sub NULL — not ''.
        with conn.begin():
            placeholder = conn.execute(
                sa.text("SELECT current_setting('am.actor_sub', true)")
            ).scalar()
            assert placeholder == ""
            conn.execute(
                sa.text(
                    """
                    UPDATE agents_memory.memberships SET role = 'owner'
                    WHERE tenant = :tenant AND user_id = :user_id
                    """
                ),
                {"tenant": team_id, "user_id": member},
            )
            role_changes = _events(
                conn, tenant=team_id, subject_sub=member, action="role_change"
            )
        assert len(role_changes) == 1
        assert role_changes[0].actor_sub is None

        # (d) A raw INSERT still falls back to created_by — not ''.
        with conn.begin():
            _insert_membership(
                conn, team_id=team_id, user_id=member2, role="member", created_by=creator
            )
            grants = _events(conn, tenant=team_id, subject_sub=member2, action="grant")
        assert len(grants) == 1
        assert grants[0].actor_sub == creator
    finally:
        try:
            conn.close()
        finally:
            _delete_team_rows(engine, team_id)


def _delete_team_rows(engine: sa.Engine, tenant: str) -> None:
    """Remove a committed test fixture, mirroring ``test_cli.py``'s helper.

    Runs after the test connection closes. The audit trigger fires on
    membership/team deletions, so membership_events is swept LAST.
    """
    with engine.begin() as c:
        c.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"),
            {"t": tenant},
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
            {"t": tenant},
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
            {"t": tenant},
        )


# ---------------------------------------------------------------------------
# Idempotent re-apply — the same whole-file mechanism migrate.py uses
# ---------------------------------------------------------------------------


@requires_migrate_db
def test_migration_reapply_is_idempotent() -> None:
    """Running 0006's file twice via ``exec_driver_sql`` must be a no-op.

    Mirrors ``migrate.py``: read the file, send it as one multi-statement
    script to psycopg (supports dollar-quoted plpgsql bodies). Runs inside a
    rolled-back transaction so the live schema is never mutated — CREATE TABLE
    IF NOT EXISTS / CREATE OR REPLACE FUNCTION / DROP TRIGGER IF EXISTS mean
    the second pass lands nothing new, and any non-idempotent statement would
    raise.
    """
    assert _MIGRATE_URL is not None
    sql = MIGRATION_0006.read_text()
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
