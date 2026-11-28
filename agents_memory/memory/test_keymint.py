"""Tests for the shared key-minting helper (Phase 4)."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner, owner_seed, requires_db

from agents_memory.auth.apikey import DEFAULT_PREFIX, hash_key
from agents_memory.memory import rls
from agents_memory.memory.keymint import (
    KEY_USE_INTERVAL_S,
    MAX_ACTIVE_KEYS_PER_SUB,
    KeyLimitExceeded,
    list_keys,
    mark_used,
    mint_key,
    revoke_key,
    rotate_key,
)

# Fixture alignment for migration 0005 (design §4.2 fallout): the
# api_keys_shared_scope_check trigger rejects any api_keys row with
# tenant != user_id unless a team membership exists, so the personal
# fixtures below must keep tenant == user_id.
TENANT = "u_keymint_test"
USER = TENANT
# The product mints with sub == user, and RLS lists a key to its holder by ``sub = am.user``.
SUB = USER
OTHER_SUB = "u_other_keymint_test"


@pytest.fixture(autouse=True)
def _caller_context(conn: sa.Connection):
    """Key routes run in the caller's personal context; so do these calls."""
    with rls.context(conn, tenant=USER, user=USER):
        yield


@owner_seed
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
    with rls.context(conn, tenant=OTHER_SUB, user=OTHER_SUB):
        other_id = mint_key(conn, sub=OTHER_SUB, tenant=OTHER_SUB, user=OTHER_SUB, host="other")[1]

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

    with rls.context(conn, tenant=cap_sub, user=cap_sub):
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
def test_team_key_appears_in_members_key_list(conn: sa.Connection, team: tuple[str, str]) -> None:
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
    with as_owner(conn):
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
                VALUES (:t, :u, 'member', :c)
                """
            ),
            {"t": team_id, "u": OTHER_SUB, "c": member},
        )
    with rls.context(conn, tenant=team_id, user=OTHER_SUB):
        other_team_key = mint_key(
            conn, sub=OTHER_SUB, tenant=team_id, user=OTHER_SUB, tenant_origin="team"
        )[1]

    rows = list_keys(conn, member)
    assert other_team_key not in {r["key_id"] for r in rows}


@requires_db
def test_team_key_is_revocable_by_member(conn: sa.Connection, team: tuple[str, str]) -> None:
    """revoke_key works on team-origin keys scoped to the owner's sub."""
    team_id, member = team
    _, team_key_id = mint_key(conn, sub=member, tenant=team_id, user=member, tenant_origin="team")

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


# ---------------------------------------------------------------------------
# A key's shape and its last use (I-055, migration 0025)
# ---------------------------------------------------------------------------


def _shape(conn: sa.Connection, *key_ids: str) -> dict[str, tuple]:
    rows = conn.execute(
        sa.text(
            "SELECT id, key_prefix, key_last4, last_used_at FROM agents_memory.api_keys"
            " WHERE id IN (:a, :b)"
        ),
        {"a": key_ids[0], "b": key_ids[-1]},
    ).all()
    return {str(r.id): (r.key_prefix, r.key_last4, r.last_used_at) for r in rows}


@requires_db
def test_mint_key_stores_a_keys_shape_and_never_enough_to_rebuild_it(conn: sa.Connection):
    plaintext, key_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)
    prefix, last4, last_used = _shape(conn, key_id)[key_id]
    assert (prefix, last4) == (plaintext[:10], plaintext[-4:])
    # The middle of the secret is in neither part, and more than half of the key is stored nowhere.
    assert plaintext[10:-4] not in prefix + last4
    assert len(prefix) + len(last4) < len(plaintext) // 2
    assert last_used is None  # minting is not a use


@requires_db
def test_rotate_key_gives_the_new_key_its_own_shape(conn: sa.Connection) -> None:
    old_plaintext, old_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)
    row, new_plaintext = rotate_key(conn, key_id=old_id, sub=SUB)
    assert _shape(conn, old_id, row["key_id"]) == {
        old_id: (old_plaintext[:10], old_plaintext[-4:], None),
        row["key_id"]: (new_plaintext[:10], new_plaintext[-4:], None),
    }


@requires_db
def test_list_keys_returns_the_shape_and_the_last_use(conn: sa.Connection) -> None:
    plaintext, shaped = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)
    _, older = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)
    with as_owner(conn):  # a key minted before 0025 has neither
        conn.execute(
            sa.text(
                "UPDATE agents_memory.api_keys SET key_prefix = NULL, key_last4 = NULL,"
                " last_used_at = NULL WHERE id = :id"
            ),
            {"id": older},
        )
    rows = {r["key_id"]: r for r in list_keys(conn, SUB)}
    assert (
        rows[shaped]["key_prefix"],
        rows[shaped]["key_last4"],
        rows[shaped]["last_used_at"],
    ) == (
        plaintext[:10],
        plaintext[-4:],
        None,
    )
    assert (rows[older]["key_prefix"], rows[older]["key_last4"], rows[older]["last_used_at"]) == (
        None,
        None,
        None,
    )


@requires_db
def test_mark_used_writes_at_most_once_per_interval(conn: sa.Connection) -> None:
    plaintext, key_id = mint_key(conn, sub=SUB, tenant=TENANT, user=USER)
    assert mark_used(conn, hash_key(plaintext)) == 1
    first = _shape(conn, key_id)[key_id][2]
    assert first is not None
    # Inside the interval the statement matches no row: nothing is written.
    assert mark_used(conn, hash_key(plaintext)) == 0
    assert _shape(conn, key_id)[key_id][2] == first
    with as_owner(conn):  # one interval later (now() is one timestamp inside this transaction)
        conn.execute(
            sa.text(
                "UPDATE agents_memory.api_keys SET last_used_at = last_used_at"
                " - make_interval(secs => :s) WHERE id = :id"
            ),
            {"s": KEY_USE_INTERVAL_S + 60, "id": key_id},
        )
    rewound = _shape(conn, key_id)[key_id][2]
    assert mark_used(conn, hash_key(plaintext)) == 1
    assert _shape(conn, key_id)[key_id][2] > rewound
    assert mark_used(conn, "0" * 64) == 0  # an unknown key is nobody's write
