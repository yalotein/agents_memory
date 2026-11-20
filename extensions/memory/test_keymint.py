"""Tests for the shared key-minting helper (Phase 4)."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import DEFAULT_PREFIX, hash_key
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.keymint import (
    MAX_ACTIVE_KEYS_PER_SUB,
    KeyLimitExceeded,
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
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

# Fixture alignment for migration 0005 (design §4.2 fallout): the
# api_keys_shared_scope_check trigger rejects any api_keys row with
# tenant != user_id unless a team membership exists, so the personal
# fixtures below must keep tenant == user_id.
TENANT = "u_keymint_test"
USER = TENANT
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


def _seed_team(conn: sa.Connection, team_id: str, member_sub: str) -> None:
    """Insert a team + owner membership so team-key mints pass the 0005 trigger."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:t, 'keymint test team', :c)
            """
        ),
        {"t": team_id, "c": member_sub},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:t, :u, 'owner', :c)
            """
        ),
        {"t": team_id, "u": member_sub, "c": member_sub},
    )


@pytest.fixture
def team(conn: sa.Connection) -> tuple[str, str]:
    """A seeded team with SUB as owner member; returns (team_id, member_sub)."""
    team_id = f"team_{uuid.uuid4().hex}"
    _seed_team(conn, team_id, SUB)
    return team_id, SUB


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
    _plaintext, key_id = mint_key(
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
    _plaintext, key_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)

    assert revoke_key(conn, key_id, SUB) is True

    row = conn.execute(
        sa.text("SELECT status FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.status == "revoked"


@requires_db
def test_revoke_key_returns_false_for_other_sub(conn: sa.Connection) -> None:
    _plaintext, key_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)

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
    other_id = mint_key(conn, sub=OTHER_SUB, tenant="other_u", user="other_u", host="other")[1]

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


@requires_db
def test_team_key_counts_against_active_key_cap(conn: sa.Connection) -> None:
    """A team-origin key shares the member's cap (design §4.3)."""
    cap_sub = f"sub_team_cap_{uuid.uuid4().hex}"
    team_id = f"team_{uuid.uuid4().hex}"
    _seed_team(conn, team_id, cap_sub)

    # Fill all but one cap slot with personal keys.
    for _ in range(MAX_ACTIVE_KEYS_PER_SUB - 1):
        mint_key(conn, sub=cap_sub, tenant=cap_sub, user=cap_sub)
    # The team key occupies the last slot, so the next personal mint is capped.
    team_key_id = mint_key(
        conn, sub=cap_sub, tenant=team_id, user=cap_sub, tenant_origin="team"
    )[1]
    with pytest.raises(KeyLimitExceeded):
        mint_key(conn, sub=cap_sub, tenant=cap_sub, user=cap_sub)

    # Revoking the team key frees a slot just like a personal key.
    assert revoke_key(conn, team_key_id, cap_sub) is True
    mint_key(conn, sub=cap_sub, tenant=cap_sub, user=cap_sub)


@requires_db
def test_team_key_appears_in_members_key_list(
    conn: sa.Connection, team: tuple[str, str]
) -> None:
    """Team keys are listed for the member with their pinned workspace visible."""
    team_id, member = team
    personal_id = mint_key(conn, sub=member, tenant=member, user=member)[1]
    team_key_id = mint_key(
        conn,
        sub=member,
        tenant=team_id,
        user=member,
        tenant_origin="team",
        label="team-a",
    )[1]

    rows = list_keys(conn, member)
    ids = {r["key_id"] for r in rows}
    assert {personal_id, team_key_id} <= ids
    team_row = next(r for r in rows if r["key_id"] == team_key_id)
    assert team_row["pinned_workspace_id"] == team_id
    assert next(r for r in rows if r["key_id"] == personal_id)["pinned_workspace_id"] is None
    assert team_row["label"] == "team-a"


@requires_db
def test_team_key_listing_is_scoped_to_owner_sub(
    conn: sa.Connection, team: tuple[str, str]
) -> None:
    """A teammate's team key never shows up in another member's list."""
    team_id, member = team
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:t, :u, 'member', :c)
            """
        ),
        {"t": team_id, "u": OTHER_SUB, "c": member},
    )
    other_team_key = mint_key(
        conn, sub=OTHER_SUB, tenant=team_id, user=OTHER_SUB, tenant_origin="team"
    )[1]

    rows = list_keys(conn, member)
    assert other_team_key not in {r["key_id"] for r in rows}


@requires_db
def test_team_key_is_revocable_by_member(
    conn: sa.Connection, team: tuple[str, str]
) -> None:
    """revoke_key works on team-origin keys scoped to the owner's sub."""
    team_id, member = team
    _, team_key_id = mint_key(
        conn, sub=member, tenant=team_id, user=member, tenant_origin="team"
    )

    assert revoke_key(conn, team_key_id, member) is True

    row = conn.execute(
        sa.text("SELECT status FROM agents_memory.api_keys WHERE id = :id"),
        {"id": team_key_id},
    ).first()
    assert row is not None
    assert row.status == "revoked"

    # Revoked team keys drop out of the active list...
    assert team_key_id not in {r["key_id"] for r in list_keys(conn, member)}
    # ...and reappear with include_revoked.
    all_ids = {r["key_id"] for r in list_keys(conn, member, include_revoked=True)}
    assert team_key_id in all_ids


@requires_db
def test_personal_mint_default_origin_unchanged(conn: sa.Connection) -> None:
    """Without tenant_origin, mint_key still writes 'provisioned'."""
    _, key_id = mint_key(conn, sub=SUB, tenant=USER, user=USER)

    row = conn.execute(
        sa.text("SELECT tenant_origin FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.tenant_origin == "provisioned"
