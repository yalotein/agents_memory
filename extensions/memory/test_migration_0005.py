"""Migration 0005 — team shared memory schema (design §4.2, M1 stream A).

Covers the SQL-level contract of the shared-scope grant enforcement:

  * direct INSERT of a team-shaped ``api_keys`` row without a membership →
    trigger raises (T1);
  * UPDATE of an existing personal key's ``tenant`` to a team id without a
    membership → trigger raises (T1's re-scope arm — am_app holds UPDATE, so
    INSERT-only enforcement would be bypassable);
  * team-shaped tenant with ``tenant = user_id`` (identity smuggle) and no
    membership → trigger raises;
  * ``tenant <> user_id`` with a NON-team-shaped tenant → trigger raises;
  * both failure arms raise the SAME generic message (no team-existence
    oracle, T2);
  * personal key (``tenant = user_id``, non-team) inserts fine;
  * with teams + memberships seeded, a team key INSERT succeeds;
  * the ``teams`` CHECK rejects malformed team ids;
  * re-applying the migration file twice is a no-op (idempotent DDL, the 0002
    plpgsql precedent) — exercised through the same ``exec_driver_sql``
    mechanism ``migrate.py`` uses.

Isolation contract (same recipe as ``test_repo.py`` / ``test_keymint.py``):
every DB test runs inside ONE outer transaction that is rolled back in
teardown, so the live ``agents_memory`` schema is never mutated.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import hash_key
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

TRIGGER_MESSAGE = "shared-scope key rejected"

MIGRATION_0005 = (
    Path(__file__).resolve().parent / "migrations" / "0005_team_shared_memory.sql"
)


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


def _key_hash() -> str:
    # key_hash is what api_keys stores; any unique text satisfies the column,
    # hashing a synthetic key keeps it realistic (mirrors generate_key()).
    return hash_key(f"sk_am_migr0005test_{uuid.uuid4()}")


def _insert_api_key(
    conn: sa.Connection,
    *,
    tenant: str,
    user_id: str,
    tenant_origin: str = "provisioned",
) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys
                (key_hash, tenant, user_id, sub, status, tenant_origin)
            VALUES
                (:key_hash, :tenant, :user_id, :sub, 'active', :tenant_origin)
            """
        ),
        {
            "key_hash": _key_hash(),
            "tenant": tenant,
            "user_id": user_id,
            "sub": user_id,
            "tenant_origin": tenant_origin,
        },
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


def _seed_team_with_member(
    conn: sa.Connection, *, team_id: str, member: str, creator: str
) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, :display_name, :created_by)
            """
        ),
        {"tenant": team_id, "display_name": "stream-a test team", "created_by": creator},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:tenant, :user_id, 'owner', :created_by)
            """
        ),
        {"tenant": team_id, "user_id": member, "created_by": creator},
    )


# ---------------------------------------------------------------------------
# Trigger: shared-scope grant enforcement (T1) + the T2 message contract
# ---------------------------------------------------------------------------


@requires_db
def test_insert_team_tenant_without_membership_raises(conn: sa.Connection) -> None:
    with pytest.raises(sa.exc.DBAPIError, match=TRIGGER_MESSAGE):
        _insert_api_key(
            conn,
            tenant=_team_id(),
            user_id=f"u_{uuid.uuid4().hex}",
            tenant_origin="team",
        )


@pytest.fixture
def migrate_conn():
    """Owner (am_migrate) connection in a rolled-back transaction: since 0018, am_app
    holds no UPDATE on api_keys.tenant, so the re-scope trigger arm is reached as owner."""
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


def _personal_key_id(conn: sa.Connection) -> str:
    personal_tenant = f"u_{uuid.uuid4().hex}"
    _insert_api_key(conn, tenant=personal_tenant, user_id=personal_tenant)
    return conn.execute(
        sa.text("SELECT id FROM agents_memory.api_keys WHERE tenant = :t"),
        {"t": personal_tenant},
    ).scalar_one()


@requires_migrate_db
def test_update_personal_key_tenant_to_team_without_membership_raises(
    migrate_conn: sa.Connection,
) -> None:
    key_id = _personal_key_id(migrate_conn)
    with pytest.raises(sa.exc.DBAPIError, match=TRIGGER_MESSAGE):
        migrate_conn.execute(
            sa.text(
                "UPDATE agents_memory.api_keys SET tenant = :team WHERE id = :id"
            ),
            {"team": _team_id(), "id": key_id},
        )


@requires_db
def test_app_role_cannot_update_key_tenant(conn: sa.Connection) -> None:
    key_id = _personal_key_id(conn)
    with pytest.raises(sa.exc.ProgrammingError, match="permission denied"):
        conn.execute(
            sa.text("UPDATE agents_memory.api_keys SET tenant = :team WHERE id = :id"),
            {"team": _team_id(), "id": key_id},
        )


@requires_db
def test_team_shaped_tenant_equal_user_id_without_membership_raises(
    conn: sa.Connection,
) -> None:
    # The smuggle: tenant = user_id short-circuits nothing — a team-shaped
    # tenant requires a membership REGARDLESS of the tenant = user_id match.
    team_id = _team_id()
    with pytest.raises(sa.exc.DBAPIError, match=TRIGGER_MESSAGE):
        _insert_api_key(conn, tenant=team_id, user_id=team_id)


@requires_db
def test_non_team_shaped_tenant_mismatch_raises(conn: sa.Connection) -> None:
    # Any other tenant <> user_id row is rejected outright (not a team id).
    with pytest.raises(sa.exc.DBAPIError, match=TRIGGER_MESSAGE):
        _insert_api_key(
            conn,
            tenant=f"t_not_a_team_{uuid.uuid4().hex}",
            user_id=f"u_{uuid.uuid4().hex}",
        )


@requires_db
def test_both_failure_arms_raise_the_same_generic_message(
    conn: sa.Connection,
) -> None:
    # T2: if a route ever surfaces the DB error, "no such team" must be
    # indistinguishable from "team exists, you are not in it" — and the
    # non-team-shaped arm must read identically too. Each arm runs in its own
    # SAVEPOINT so the aborted sub-transaction does not poison the next arm.
    arm_messages: list[str] = []

    for tenant in (_team_id(), f"t_plain_{uuid.uuid4().hex}"):
        sp = conn.begin_nested()
        try:
            _insert_api_key(
                conn, tenant=tenant, user_id=f"u_{uuid.uuid4().hex}"
            )
        except sa.exc.DBAPIError as exc:
            # Compare the raised message itself; the driver-appended CONTEXT
            # (which plpgsql line raised) differs by arm but is a function of
            # the caller's own tenant string, not of team existence (T2).
            arm_messages.append(str(exc).splitlines()[0])
            # The sub-transaction is aborted; roll back to the SAVEPOINT so
            # the outer transaction stays usable for the next arm.
            sp.rollback()
        else:
            sp.commit()
            pytest.fail("expected the shared-scope trigger to reject the INSERT")

    assert len(arm_messages) == 2
    assert TRIGGER_MESSAGE in arm_messages[0]
    assert arm_messages[0] == arm_messages[1]


@requires_db
def test_personal_key_inserts_fine(conn: sa.Connection) -> None:
    personal_tenant = f"u_{uuid.uuid4().hex}"
    _insert_api_key(conn, tenant=personal_tenant, user_id=personal_tenant)

    row = conn.execute(
        sa.text(
            "SELECT tenant, user_id FROM agents_memory.api_keys WHERE tenant = :t"
        ),
        {"t": personal_tenant},
    ).first()
    assert row is not None
    assert row.tenant == row.user_id


@requires_db
def test_team_key_inserts_with_membership(conn: sa.Connection) -> None:
    team_id = _team_id()
    member = f"u_{uuid.uuid4().hex}"
    _seed_team_with_member(conn, team_id=team_id, member=member, creator=member)

    _insert_api_key(conn, tenant=team_id, user_id=member, tenant_origin="team")

    row = conn.execute(
        sa.text(
            """
            SELECT tenant, user_id, tenant_origin
            FROM agents_memory.api_keys
            WHERE tenant = :t AND user_id = :u
            """
        ),
        {"t": team_id, "u": member},
    ).first()
    assert row is not None
    assert row.tenant == team_id
    assert row.user_id == member
    assert row.tenant_origin == "team"


# ---------------------------------------------------------------------------
# teams CHECK constraint: strict team id shape
# ---------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize(
    "bad_tenant",
    [
        "team_",  # prefix only, no hex
        "team_xyz",  # non-hex, wrong length
        f"team_{'A' * 32}",  # uppercase hex is not [0-9a-f]
        f"team_{uuid.uuid4().hex}x",  # 33 chars, too long
    ],
)
def test_teams_check_rejects_malformed_tenant(
    conn: sa.Connection, bad_tenant: str
) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.teams (tenant, created_by)
                VALUES (:tenant, :created_by)
                """
            ),
            {"tenant": bad_tenant, "created_by": f"u_{uuid.uuid4().hex}"},
        )


# ---------------------------------------------------------------------------
# Idempotent re-apply — the same whole-file mechanism migrate.py uses
# ---------------------------------------------------------------------------


@requires_migrate_db
def test_migration_reapply_is_idempotent() -> None:
    """Running 0005's file twice via ``exec_driver_sql`` must be a no-op.

    Mirrors ``migrate.py``: read the file, send it as one multi-statement
    script to psycopg (supports dollar-quoted plpgsql bodies). Runs inside a
    rolled-back transaction so the live schema is never mutated — CREATE TABLE
    IF NOT EXISTS / OR REPLACE / DROP TRIGGER IF EXISTS mean the second pass
    lands nothing new, and any non-idempotent statement would raise.
    """
    assert _MIGRATE_URL is not None
    sql = MIGRATION_0005.read_text()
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
