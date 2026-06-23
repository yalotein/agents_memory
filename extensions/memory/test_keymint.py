"""Tests for the shared key-minting helper (Phase 4)."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import DEFAULT_PREFIX, hash_key
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.keymint import (
    KeyLimitExceeded,
    MAX_ACTIVE_KEYS_PER_SUB,
    list_keys,
    mint_key,
    revoke_key,
)
from extensions.memory.repo import MemoryRepo

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason=f"{APP_DSN_ENV} not configured (env or secrets.env)"
)

TENANT = "t_keymint_test"
USER = "u_keymint_test"
SUB = "sub_keymint_test"
OTHER_SUB = "sub_other_test"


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
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


@pytest.fixture
def repo(conn: sa.Connection) -> MemoryRepo:
    return MemoryRepo.bound(conn)


@requires_db
def test_mint_key_inserts_row_with_identity_and_origin(conn: sa.Connection) -> None:
    plaintext, key_id = mint_key(
        conn,
        sub=SUB,
        tenant=TENANT,
        user=USER,
        label="claude-code",
        host="host-a",
    )

    assert plaintext.startswith(DEFAULT_PREFIX)
    row = conn.execute(
        sa.text(
            """
            SELECT key_hash, tenant, user_id, sub, label, host, status, tenant_origin
            FROM agents_memory.api_keys WHERE id = :id
            """
        ),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.key_hash == hash_key(plaintext)
    assert row.tenant == TENANT
    assert row.user_id == USER
    assert row.sub == SUB
    assert row.label == "claude-code"
    assert row.host == "host-a"
    assert row.status == "active"
    assert row.tenant_origin == "provisioned"


@requires_db
def test_mint_key_agent_id_falls_back_to_label(conn: sa.Connection) -> None:
    plaintext, key_id = mint_key(
        conn,
        sub=SUB,
        tenant=TENANT,
        user=USER,
        agent_id="codex",
    )

    row = conn.execute(
        sa.text("SELECT label FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.label == "codex"


@requires_db
def test_revoke_key_scopes_to_owner_sub(conn: sa.Connection) -> None:
    plaintext, key_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)

    assert revoke_key(conn, key_id, SUB) is True

    row = conn.execute(
        sa.text("SELECT status FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.status == "revoked"


@requires_db
def test_revoke_key_returns_false_for_other_sub(conn: sa.Connection) -> None:
    plaintext, key_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)

    assert revoke_key(conn, key_id, OTHER_SUB) is False
    row = conn.execute(
        sa.text("SELECT status FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.status == "active"


@requires_db
def test_revoke_key_returns_false_for_legacy_or_missing(conn: sa.Connection) -> None:
    key_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys
                (id, key_hash, tenant, user_id, status, tenant_origin)
            VALUES (:id, :hash, :t, :u, 'active', 'legacy')
            """
        ),
        {"id": key_id, "hash": hash_key("sk_am_legacy"), "t": TENANT, "u": USER},
    )

    # Legacy rows have no sub, so a provisioned-owner revoke must not match.
    assert revoke_key(conn, key_id, SUB) is False

    # Missing key also returns False.
    assert revoke_key(conn, str(uuid.uuid4()), SUB) is False


@requires_db
def test_list_keys_isolates_by_sub(conn: sa.Connection) -> None:
    a_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER, host="a1")[1]
    b_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER, host="a2")[1]
    other_id = mint_key(conn, sub=OTHER_SUB, tenant="other_t", user="other_u", host="other")[1]

    rows = list_keys(conn, SUB)
    ids = {r["key_id"] for r in rows}
    assert ids == {a_id, b_id}
    assert other_id not in ids

    # Host metadata is present.
    hosts = {r["host"] for r in rows}
    assert hosts == {"a1", "a2"}


@requires_db
def test_list_keys_honors_include_revoked(conn: sa.Connection) -> None:
    active_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)[1]
    revoked_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)[1]
    revoke_key(conn, revoked_id, SUB)

    active_rows = list_keys(conn, SUB, include_revoked=False)
    assert {r["key_id"] for r in active_rows} == {active_id}

    all_rows = list_keys(conn, SUB, include_revoked=True)
    assert {r["key_id"] for r in all_rows} == {active_id, revoked_id}
    revoked_row = next(r for r in all_rows if r["key_id"] == revoked_id)
    assert revoked_row["status"] == "revoked"
    assert revoked_row["revoked_at"]


@requires_db
def test_mint_key_caps_active_keys_per_sub(conn: sa.Connection) -> None:
    """Minting more than MAX_ACTIVE_KEYS_PER_SUB raises KeyLimitExceeded."""
    # Use a distinct sub so we don't collide with other tests' rows.
    cap_sub = f"sub_cap_{uuid.uuid4().hex}"
    minted = [
        mint_key(conn, sub=cap_sub, tenant=TENANT, user=USER)[1]
        for _ in range(MAX_ACTIVE_KEYS_PER_SUB)
    ]
    assert len(minted) == MAX_ACTIVE_KEYS_PER_SUB

    with pytest.raises(KeyLimitExceeded):
        mint_key(conn, sub=cap_sub, tenant=TENANT, user=USER)

    # Revoking one frees a slot.
    revoke_key(conn, minted[0], cap_sub)
    mint_key(conn, sub=cap_sub, tenant=TENANT, user=USER)  # should not raise


@requires_db
def test_mint_key_cap_counts_only_active_keys(conn: sa.Connection) -> None:
    """Revoked keys do NOT count toward the cap."""
    cap_sub = f"sub_cap_active_{uuid.uuid4().hex}"
    first = mint_key(conn, sub=cap_sub, tenant=TENANT, user=USER)[1]
    revoke_key(conn, first, cap_sub)
    # After revoking the only key, the user should be able to mint again.
    mint_key(conn, sub=cap_sub, tenant=TENANT, user=USER)
