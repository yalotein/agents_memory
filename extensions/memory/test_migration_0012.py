"""Migration 0012: scope_datasets constraints and the annotation index swap."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from extensions.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn
from extensions.memory._repo_test_support import requires_db

# Schema checks run as the owner on ``conn`` (see conftest.conn_as_owner).
pytestmark = pytest.mark.usefixtures("conn_as_owner")

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

requires_migrate_db = pytest.mark.skipif(
    _MIGRATE_URL is None, reason="requires explicit isolated QA database"
)
MIGRATION = Path(__file__).resolve().parent / "migrations" / "0012_scope_datasets.sql"
_INSERT = sa.text(
    "INSERT INTO agents_memory.scope_datasets (scope_id, purpose, dataset_id) VALUES (:s, :p, :d)"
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
def test_dataset_id_unique(conn):
    conn.execute(_INSERT, {"s": "u_a", "p": "documents", "d": "ds-1"})
    with pytest.raises(IntegrityError):
        conn.execute(_INSERT, {"s": "u_b", "p": "documents", "d": "ds-1"})


@requires_db
def test_purpose_check(conn):
    with pytest.raises(IntegrityError):
        conn.execute(_INSERT, {"s": "u_a", "p": "corpus", "d": "ds-1"})


@requires_db
def test_lookup_index_swapped(conn):
    names = set(
        conn.execute(
            sa.text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'agents_memory'"
                " AND tablename = 'document_annotations'"
            )
        ).scalars()
    )
    assert "document_annotations_doc_idx" in names
    assert "document_annotations_lookup_idx" not in names


@requires_migrate_db
def test_reapply_is_noop(migrate_conn):
    sql = MIGRATION.read_text()
    migrate_conn.exec_driver_sql(sql)
    migrate_conn.exec_driver_sql(sql)
