"""Migration 0025: a key's shape and its last use (I-055): three nullable columns, the one
column the runtime role may update, and the rollback."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from agents_memory.auth.apikey import hash_key
from agents_memory.memory._dsn import APP_DSN_ENV, MIGRATE_DSN_ENV, resolve_dsn

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = _APP_URL = None

pytestmark = pytest.mark.skipif(
    _MIGRATE_URL is None or _APP_URL is None,
    reason="requires explicit isolated QA database (AGENTS_MEMORY_TEST_QA_DSN)",
)
_DIR = Path(__file__).resolve().parent / "migrations"
COLUMNS = ("key_prefix", "key_last4", "last_used_at")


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


def _key_columns(conn) -> set[str]:
    return set(
        conn.execute(
            sa.text("""SELECT column_name FROM information_schema.columns
        WHERE table_schema = 'agents_memory' AND table_name = 'api_keys'""")
        )
        .scalars()
        .all()
    )


def _insert_key(conn, **columns) -> str:
    """A key row as one from before 0025 was written (only what 0020 knew); returns its id."""
    key_id = str(uuid.uuid4())
    params = {"p": None, "l": None, "u": None} | columns
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.api_keys (id, key_hash, tenant, user_id, sub, status,"
            " tenant_origin, key_prefix, key_last4, last_used_at)"
            " VALUES (:id, :h, 'u_0025', 'u_0025', 'u_0025', 'active', 'provisioned',"
            " :p, :l, :u)"
        ),
        {"id": key_id, "h": hash_key("sk_am_" + key_id), **params},
    )
    return key_id


def _shape_of(conn, key_id: str):
    return conn.execute(
        sa.text(
            "SELECT key_prefix, key_last4, last_used_at FROM agents_memory.api_keys WHERE id = :id"
        ),
        {"id": key_id},
    ).one()


def test_the_three_columns_take_a_shape_a_stamp_or_nothing(migrate_conn):
    assert set(COLUMNS) <= _key_columns(migrate_conn)
    shaped = _insert_key(migrate_conn, p="sk_am_ab12", l="9f2c")
    bare = _insert_key(migrate_conn)
    assert tuple(_shape_of(migrate_conn, shaped)) == ("sk_am_ab12", "9f2c", None)
    assert tuple(_shape_of(migrate_conn, bare)) == (None, None, None)  # a key from before 0025


def test_the_runtime_role_may_update_the_last_use_and_not_the_shape(migrate_conn):
    key_id = _insert_key(migrate_conn)
    migrate_conn.exec_driver_sql("SET LOCAL ROLE am_app")
    # Under RLS a row is visible in its holder's context only (the policy reads am.user).
    migrate_conn.execute(
        sa.text("SELECT set_config('am.user', 'u_0025', true), set_config('am.tenant', '', true)")
    )
    stamped = migrate_conn.execute(
        sa.text("UPDATE agents_memory.api_keys SET last_used_at = now() WHERE id = :id"),
        {"id": key_id},
    )
    assert stamped.rowcount == 1
    for column in ("key_prefix", "key_last4"):
        with pytest.raises(sa.exc.ProgrammingError) as refused, migrate_conn.begin_nested():
            migrate_conn.execute(
                sa.text(f"UPDATE agents_memory.api_keys SET {column} = 'x' WHERE id = :id"),
                {"id": key_id},
            )
        assert refused.value.orig.sqlstate == "42501"
    assert _shape_of(migrate_conn, key_id).last_used_at is not None


def test_the_columns_refuse_more_than_a_key_may_show(migrate_conn):
    """Even a mistaken writer cannot put a whole key into its shape: 10 and 4 characters at most."""
    for too_long in ({"p": "sk_am_abcde"}, {"l": "abcde"}):
        with pytest.raises(sa.exc.IntegrityError), migrate_conn.begin_nested():
            _insert_key(migrate_conn, **too_long)


def test_rollback_drops_the_three_columns(migrate_conn):
    migrate_conn.exec_driver_sql((_DIR / "rollback" / "0025_key_shape.down.sql").read_text())
    assert not set(COLUMNS) & _key_columns(migrate_conn)
