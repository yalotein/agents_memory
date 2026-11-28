"""Migration 0016: ragflow_tenants and ragflow_migration_items; guarded rollback."""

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
MIGRATIONS = Path(__file__).resolve().parent / "migrations"
MIGRATION = (MIGRATIONS / "0016_ragflow_tenants.sql").read_text()
DOWN = (MIGRATIONS / "rollback" / "0016_ragflow_tenants.down.sql").read_text()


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


def _email() -> str:
    return f"am-{uuid.uuid4().hex}@agents-memory.invalid"


def _insert_tenant(
    c,
    scope_id: str,
    *,
    status: str = "pending",
    token_sealed: str | None = None,
    email: str | None = None,
) -> None:
    c.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, status, token_sealed) "
            "VALUES (:s, :e, :st, :t)"
        ),
        {"s": scope_id, "e": email or _email(), "st": status, "t": token_sealed},
    )


def _table_count(c) -> int:
    return c.execute(
        sa.text(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'agents_memory' "
            "AND tablename IN ('ragflow_tenants', 'ragflow_migration_items')"
        )
    ).scalar_one()


@requires_db
def test_status_and_email_checks(conn):
    with pytest.raises(IntegrityError), conn.begin_nested():
        _insert_tenant(conn, "u_live", status="live")
    with pytest.raises(IntegrityError), conn.begin_nested():
        _insert_tenant(conn, "u_mail", email="x@y.z")
    with pytest.raises(IntegrityError), conn.begin_nested():
        _insert_tenant(conn, "")
    _insert_tenant(conn, "u_ok")
    row = conn.execute(
        sa.text(
            "SELECT status, attempts FROM agents_memory.ragflow_tenants WHERE scope_id = 'u_ok'"
        )
    ).one()
    assert tuple(row) == ("pending", 0)


@requires_db
def test_items_accept_deleted_status(conn):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_migration_items (scope_id, kind, source_id, status) "
            "VALUES ('u_items', 'document', 'doc-1', 'deleted')"
        )
    )
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_migration_items (scope_id, kind, source_id, pass) "
                "VALUES ('u_items', 'document', 'doc-2', 3)"
            )
        )
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_migration_items (scope_id, kind, source_id) "
                "VALUES ('u_items', 'memory', 'm-1')"
            )
        )


@requires_db
def test_am_app_cannot_delete_tenants(conn):
    _insert_tenant(conn, "u_del")
    conn.execute(sa.text("SET LOCAL ROLE am_app"))  # a grant check: the module runs as the owner
    conn.execute(
        sa.text(
            "UPDATE agents_memory.ragflow_tenants SET status = 'retired' WHERE scope_id = 'u_del'"
        )
    )
    with pytest.raises(sa.exc.ProgrammingError, match="permission denied"):
        conn.execute(sa.text("DELETE FROM agents_memory.ragflow_tenants WHERE scope_id = 'u_del'"))


@requires_migrate_db
def test_reapply_is_noop(migrate_conn):
    migrate_conn.exec_driver_sql(MIGRATION)
    migrate_conn.exec_driver_sql(MIGRATION)
    assert _table_count(migrate_conn) == 2


@requires_migrate_db
@pytest.mark.parametrize("status,token", [("ready", "k1:x"), ("active", None), ("migrating", None)])
def test_down_refuses_with_tokens(migrate_conn, status, token):
    _insert_tenant(migrate_conn, "u_tok", status=status, token_sealed=token)
    with pytest.raises(sa.exc.DBAPIError, match="0016 rollback refused"):
        migrate_conn.exec_driver_sql(DOWN)


@requires_migrate_db
def test_down_drops_when_clean(migrate_conn):
    _insert_tenant(migrate_conn, "u_gone", status="retired")
    # A live QA database holds active tenants; retire them inside this rolled-back transaction.
    migrate_conn.execute(
        sa.text("UPDATE agents_memory.ragflow_tenants SET token_sealed = NULL, status = 'retired'")
    )
    migrate_conn.exec_driver_sql(DOWN)
    assert _table_count(migrate_conn) == 0
    assert (
        migrate_conn.execute(
            sa.text(
                "SELECT count(*) FROM agents_memory.schema_migrations WHERE filename = '0016_ragflow_tenants.sql'"
            )
        ).scalar_one()
        == 0
    )
