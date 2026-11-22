"""Migration 0014: native accounts, auth tokens, mail log; pending backfill and checks."""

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
MIGRATION = Path(__file__).resolve().parent / "migrations" / "0014_native_accounts.sql"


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


@pytest.fixture
def pending_user(conn) -> str:
    user = f"sub-pending-{uuid.uuid4().hex[:12]}"
    conn.execute(sa.text("INSERT INTO agents_memory.accounts (user_id) VALUES (:u)"), {"u": user})
    return user


@requires_migrate_db
def test_backfill_makes_every_member_and_key_holder_pending(migrate_conn):
    tag = uuid.uuid4().hex[:12]
    owner, keyholder, team = f"sub-o-{tag}", f"sub-k-{tag}", f"team_{uuid.uuid4().hex}"
    migrate_conn.execute(
        sa.text("INSERT INTO agents_memory.teams (tenant, created_by) VALUES (:t, :o)"),
        {"t": team, "o": owner},
    )
    migrate_conn.execute(
        sa.text(
            "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) VALUES (:t, :o, 'owner', :o)"
        ),
        {"t": team, "o": owner},
    )
    migrate_conn.execute(
        sa.text(
            "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status) VALUES (:h, :u, :u, 'active')"
        ),
        {"h": uuid.uuid4().hex, "u": keyholder},
    )
    # Simulate rows that predate 0014: no account rows for either user.
    migrate_conn.execute(
        sa.text("DELETE FROM agents_memory.accounts WHERE user_id IN (:o, :k)"),
        {"o": owner, "k": keyholder},
    )
    migrate_conn.exec_driver_sql(MIGRATION.read_text())
    rows = migrate_conn.execute(
        sa.text(
            "SELECT user_id, status, email FROM agents_memory.accounts WHERE user_id IN (:o, :k) ORDER BY user_id"
        ),
        {"o": owner, "k": keyholder},
    ).all()
    assert [tuple(r) for r in rows] == [(keyholder, "pending", None), (owner, "pending", None)]


@requires_db
def test_checks(conn, pending_user):
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.accounts (user_id, email, status) VALUES (:u, :e, 'active')"
            ),
            {"u": f"sub-a-{uuid.uuid4().hex}", "e": f"{uuid.uuid4().hex}@example.com"},
        )
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(sa.text("INSERT INTO agents_memory.accounts (user_id) VALUES ('')"))
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.auth_tokens (token_hash, user_id, purpose, expires_at) "
                "VALUES ('not-hex', :u, 'invite', now() + interval '1 hour')"
            ),
            {"u": pending_user},
        )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status, revoked_reason) "
            "VALUES (:h, :u, :u, 'revoked', 'account_disabled')"
        ),
        {"h": uuid.uuid4().hex, "u": pending_user},
    )


@requires_db
def test_auth_tokens_rejects_unknown_purpose(conn, pending_user):
    with pytest.raises(IntegrityError):
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.auth_tokens (token_hash, user_id, purpose, expires_at) "
                "VALUES (:h, :u, 'login', now() + interval '1 hour')"
            ),
            {"h": "0" * 64, "u": pending_user},
        )


@requires_db
def test_app_role_can_write_the_mail_log(conn):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.auth_mail_log (email_norm, ip, purpose) VALUES "
            "('m@example.com', '127.0.0.1', 'reset')"
        )
    )
    assert (
        conn.execute(
            sa.text("DELETE FROM agents_memory.auth_mail_log WHERE email_norm = 'm@example.com'")
        ).rowcount
        == 1
    )


@requires_migrate_db
def test_reapply_is_noop(migrate_conn):
    sql = MIGRATION.read_text()
    migrate_conn.exec_driver_sql(sql)
    migrate_conn.exec_driver_sql(sql)
