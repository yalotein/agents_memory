"""Migration 0017: named document datasets per workspace (DDL in a rolled-back transaction)."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from _repo_test_support import requires_db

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
_DIR = Path(__file__).resolve().parent / "migrations"
UP = (_DIR / "0017_workspace_datasets.sql").read_text()
DOWN = (_DIR / "rollback" / "0017_workspace_datasets.down.sql").read_text()
T = "team_" + "a" * 32
K = "0123456789ab"


def _ins(conn, scope_id, purpose, dataset_id, name=None):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.scope_datasets (scope_id, purpose, dataset_id, name)"
            " VALUES (:s, :p, :d, :n)"
        ),
        {"s": scope_id, "p": purpose, "d": dataset_id, "n": name},
    )


def _cols(conn, dataset_id):
    row = conn.execute(
        sa.text(
            "SELECT workspace_id, is_default FROM agents_memory.scope_datasets WHERE dataset_id = :d"
        ),
        {"d": dataset_id},
    ).one()
    return (row.workspace_id, row.is_default)


def _has_column(conn, column):
    return (
        conn.execute(
            sa.text(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = 'agents_memory'"
                " AND table_name = 'scope_datasets' AND column_name = :c"
            ),
            {"c": column},
        ).first()
        is not None
    )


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


@requires_db
def test_generated_columns(conn):
    _ins(conn, T, "documents", "ds-def")
    _ins(conn, T, "memory", "ds-mem")
    _ins(conn, f"{T}::ds::{K}", "documents", "ds-n")
    assert _cols(conn, "ds-def") == (T, True)
    assert _cols(conn, "ds-mem") == (T, False)
    assert _cols(conn, "ds-n") == (T, False)


@requires_db
def test_named_row_must_be_documents(conn):
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, f"{T}::ds::{K}", "memory", "ds-x")


@requires_db
@pytest.mark.parametrize(
    "scope_id",
    [f"{T}::memory", f"{T}::ds::NOTHEX123456", f"{T}::ds::{K}::x", f"::ds::{K}", f"{T}::xx::{K}"],
)
def test_key_shape_rejected(conn, scope_id):
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, scope_id, "documents", "ds-bad")


@requires_db
def test_single_colon_tenant_classified(conn):
    _ins(conn, "org:a", "documents", "d1")
    _ins(conn, f"org:a::ds::{K}", "documents", "d2")
    assert {_cols(conn, d)[0] for d in ("d1", "d2")} == {"org:a"}


@requires_db
@pytest.mark.parametrize("name", [" x", "x ", "", "a" * 65, "a\tb"])
def test_name_check(conn, name):
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, f"{T}::ds::{K}", "documents", "ds-n", name=name)


@requires_db
def test_name_with_nul_never_stored(conn):
    # Postgres text cannot hold NUL; the driver refuses it before the CHECK runs.
    with pytest.raises((sa.exc.DBAPIError, ValueError)):
        _ins(conn, f"{T}::ds::{K}", "documents", "ds-n", name="a\x00b")


@requires_db
def test_name_unique_per_workspace_case_insensitive(conn):
    _ins(conn, f"{T}::ds::{K}", "documents", "ds-1", name="Contracts")
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, f"{T}::ds::ba9876543210", "documents", "ds-2", name="contracts")


@requires_migrate_db
def test_reapply_is_noop(migrate_conn):
    migrate_conn.exec_driver_sql(UP)
    migrate_conn.exec_driver_sql(UP)


@requires_migrate_db
def test_down_refuses_while_named_rows_exist(migrate_conn):
    _ins(migrate_conn, f"{T}::ds::{K}", "documents", "ds-n")
    with pytest.raises(sa.exc.DBAPIError, match="named datasets exist"):
        migrate_conn.exec_driver_sql(DOWN)


@requires_migrate_db
def test_down_is_rerunnable_and_reapplies(migrate_conn):
    # 0018's scope_datasets policy depends on workspace_id: roll 0019 and 0018 back first when applied.
    has_0018, has_0019 = (
        migrate_conn.execute(
            sa.text("SELECT 1 FROM agents_memory.schema_migrations WHERE filename = :f"), {"f": f}
        ).first()
        for f in ("0018_rls_prepare.sql", "0019_rls_enable.sql")
    )
    if has_0019:
        migrate_conn.exec_driver_sql((_DIR / "rollback" / "0019_rls_enable.down.sql").read_text())
    if has_0018:
        migrate_conn.exec_driver_sql((_DIR / "rollback" / "0018_rls_prepare.down.sql").read_text())
    # A live QA database holds committed named datasets; drop them inside this rolled-back transaction.
    migrate_conn.execute(
        sa.text("DELETE FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0")
    )
    migrate_conn.exec_driver_sql(DOWN)
    migrate_conn.exec_driver_sql(DOWN)
    assert not _has_column(migrate_conn, "workspace_id")
    migrate_conn.exec_driver_sql(UP)
    assert _has_column(migrate_conn, "workspace_id")
    if has_0018:
        migrate_conn.exec_driver_sql((_DIR / "0018_rls_prepare.sql").read_text())
        # The 0018 down drops every am_ policy, 0021's too; 0019's preflight needs it back.
        if migrate_conn.execute(
            sa.text("SELECT to_regclass('agents_memory.index_outbox')")
        ).scalar():
            migrate_conn.exec_driver_sql((_DIR / "0021_index_outbox.sql").read_text())
    if has_0019:
        migrate_conn.exec_driver_sql((_DIR / "0019_rls_enable.sql").read_text())
