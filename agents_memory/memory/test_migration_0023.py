"""Migration 0023: accounts.language, en or zh or NULL (NEW-059), and its rollback."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa

from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

pytestmark = pytest.mark.skipif(
    _MIGRATE_URL is None, reason="requires explicit isolated QA database"
)
_DIR = Path(__file__).resolve().parent / "migrations"


@pytest.fixture
def migrate_conn():
    assert _MIGRATE_URL
    engine = sa.create_engine(_MIGRATE_URL, connect_args={"connect_timeout": 5})
    connection = engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()
        engine.dispose()


def _insert(conn, user, language):
    conn.execute(
        sa.text("INSERT INTO agents_memory.accounts (user_id, language) VALUES (:u, :l)"),
        {"u": user, "l": language},
    )


def test_language_holds_en_zh_or_null(migrate_conn):
    for user, language in (("u-0023-en", "en"), ("u-0023-zh", "zh"), ("u-0023-none", None)):
        _insert(migrate_conn, user, language)
    with pytest.raises(sa.exc.IntegrityError), migrate_conn.begin_nested():
        _insert(migrate_conn, "u-0023-fr", "fr")


def test_rollback_drops_the_column(migrate_conn):
    migrate_conn.exec_driver_sql((_DIR / "rollback" / "0023_account_language.down.sql").read_text())
    columns = (
        migrate_conn.execute(
            sa.text("""SELECT column_name FROM information_schema.columns
        WHERE table_schema = 'agents_memory' AND table_name = 'accounts'""")
        )
        .scalars()
        .all()
    )
    assert "language" not in columns
