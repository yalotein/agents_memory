"""Migration 0010: document_annotations CHECK constraints and idempotency on Postgres."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from _server_test_support import requires_db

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
MIGRATION = Path(__file__).resolve().parent / "migrations" / "0010_document_annotations.sql"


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


def _insert(
    conn, *, tenant="team_mig0010", visibility="team", quote="q", body="", document_id="doc"
):
    with conn.begin_nested():
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.document_annotations
                    (annotation_id, tenant, author_user_id, dataset_id, document_id,
                     quote, body, visibility)
                VALUES (:id, :tenant, 'u_mig', 'ds', :doc, :quote, :body, :vis)
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "tenant": tenant,
                "doc": document_id,
                "quote": quote,
                "body": body,
                "vis": visibility,
            },
        )


@requires_db
def test_0010_accepts_a_valid_team_row(conn):
    _insert(conn)


@pytest.mark.parametrize(
    "row",
    [
        {"tenant": "u_solo", "visibility": "team"},
        {"visibility": "public"},
        {"quote": None, "body": "   "},
        {"document_id": "x" * 257},
    ],
    ids=[
        "team-outside-team-tenant",
        "unknown-visibility",
        "blank-quote-and-body",
        "long-document-id",
    ],
)
@requires_db
def test_0010_rejects_invalid_rows(conn, row):
    with pytest.raises(sa.exc.IntegrityError) as exc:
        _insert(conn, **row)
    assert exc.value.orig.sqlstate == "23514"


@requires_migrate_db
def test_migration_0010_is_idempotent(migrate_conn):
    sql = MIGRATION.read_text()
    with migrate_conn.begin_nested():
        migrate_conn.exec_driver_sql(sql)
        migrate_conn.exec_driver_sql(sql)
