"""Migration 0013: membership lifecycle columns, checks and invite backfill."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from _repo_test_support import requires_db
from sqlalchemy.exc import IntegrityError

from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn

# Schema checks run as the owner on ``conn`` (see conftest.conn_as_owner).
pytestmark = pytest.mark.usefixtures("conn_as_owner")

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

requires_migrate_db = pytest.mark.skipif(
    _MIGRATE_URL is None, reason="requires explicit isolated QA database"
)
MIGRATION = Path(__file__).resolve().parent / "migrations" / "0013_membership_lifecycle.sql"


@pytest.fixture(scope="module")
def migrate_engine():
    assert _MIGRATE_URL
    value = sa.create_engine(_MIGRATE_URL, connect_args={"connect_timeout": 5})
    yield value
    value.dispose()


@pytest.fixture
def migrate_conn(migrate_engine):
    connection = migrate_engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


def _team(conn) -> str:
    team = f"team_{uuid.uuid4().hex}"
    conn.execute(
        sa.text("INSERT INTO agents_memory.teams (tenant, created_by) VALUES (:t, 'sub-o')"),
        {"t": team},
    )
    return team


@requires_db
def test_columns_and_checks(conn):
    key_id = uuid.uuid4()
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (id, key_hash, tenant, user_id, sub, tenant_origin,"
                " status, revoked_reason) VALUES (:id, :h, 's', 's', 's', 'provisioned', 'revoked', 'bogus')"
            ),
            {"id": key_id, "h": uuid.uuid4().hex},
        )
    team = _team(conn)
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.team_policies (tenant, retention_days, set_by, document_retention_days)"
                " VALUES (:t, 30, 'sub-o', 0)"
            ),
            {"t": team},
        )
    archived = conn.execute(
        sa.text("SELECT archived_at, archived_by FROM agents_memory.teams WHERE tenant = :t"),
        {"t": team},
    ).one()
    assert tuple(archived) == (None, None)


@requires_migrate_db
def test_pending_invites_backfilled(migrate_conn):
    team = _team(migrate_conn)
    migrate_conn.exec_driver_sql(
        "ALTER TABLE agents_memory.team_invites ALTER COLUMN expires_at DROP NOT NULL"
    )
    invite = migrate_conn.execute(
        sa.text(
            "INSERT INTO agents_memory.team_invites (tenant, invitee_sub, role, invited_by, created_at,"
            " expires_at) VALUES (:t, 'sub-i', 'member', 'sub-o', now() - interval '3 days', NULL)"
            " RETURNING id"
        ),
        {"t": team},
    ).scalar_one()
    migrate_conn.exec_driver_sql(MIGRATION.read_text())
    gap = migrate_conn.execute(
        sa.text("SELECT expires_at - created_at FROM agents_memory.team_invites WHERE id = :i"),
        {"i": invite},
    ).scalar_one()
    assert gap.days == 14


@requires_migrate_db
def test_reapply_is_noop(migrate_conn):
    sql = MIGRATION.read_text()
    migrate_conn.exec_driver_sql(sql)
    migrate_conn.exec_driver_sql(sql)
