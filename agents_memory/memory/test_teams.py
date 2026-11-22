"""Unit tests for :mod:`agents_memory.memory.teams` — the local-DSN team admin
SQL (M1 stream E, design §4.2/§5 T12).

The module is the ``keymint``-shaped counterpart for the 0005 tables: plain
SQLAlchemy functions over a connection, raising small domain exceptions the
CLI maps onto closed envelopes. These tests exercise the functions directly on
the rolled-back connection fixture, so nothing is ever committed to the live
schema (the CLI-level commit/cleanup cycle is covered in ``test_cli.py``).
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from agents_memory.memory import accounts, teams
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


def _add_member(conn: sa.Connection, **kw):
    """``teams.add_member`` for a fresh test user: members need an account (0014)."""
    accounts.ensure_pending(conn, kw["user_id"])
    return teams.add_member(conn, **kw)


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


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


def _sub() -> str:
    return f"u_{uuid.uuid4().hex}"


# --------------------------------------------------------------------------- #
# Team id shape                                                                #
# --------------------------------------------------------------------------- #


def test_team_id_re_matches_the_0005_check() -> None:
    assert teams.TEAM_ID_RE.match(_team_id())
    for bad in ("team_", "team_xyz", f"team_{'A' * 32}", f"team_{uuid.uuid4().hex}x"):
        assert not teams.TEAM_ID_RE.match(bad)


# --------------------------------------------------------------------------- #
# create_team                                                                  #
# --------------------------------------------------------------------------- #


@requires_db
def test_create_team_inserts_team_and_owner_membership(conn: sa.Connection) -> None:
    creator = _sub()
    result = teams.create_team(conn, display_name="Wedge Crew", created_by=creator)

    assert teams.TEAM_ID_RE.match(result["tenant"])
    row = conn.execute(
        sa.text(
            "SELECT display_name, created_by FROM agents_memory.teams WHERE tenant = :t"
        ),
        {"t": result["tenant"]},
    ).one()
    assert row.display_name == "Wedge Crew"
    assert row.created_by == creator

    membership = conn.execute(
        sa.text(
            """
            SELECT role, created_by FROM agents_memory.memberships
            WHERE tenant = :t AND user_id = :u
            """
        ),
        {"t": result["tenant"], "u": creator},
    ).one()
    assert membership.role == "owner"
    assert membership.created_by == creator


@requires_db
def test_create_team_mints_distinct_ids_and_allows_null_display(
    conn: sa.Connection,
) -> None:
    creator = _sub()
    first = teams.create_team(conn, display_name=None, created_by=creator)
    second = teams.create_team(conn, display_name="Other", created_by=creator)

    assert first["tenant"] != second["tenant"]
    row = conn.execute(
        sa.text("SELECT display_name FROM agents_memory.teams WHERE tenant = :t"),
        {"t": first["tenant"]},
    ).one()
    assert row.display_name is None


# --------------------------------------------------------------------------- #
# list_teams / list_members                                                    #
# --------------------------------------------------------------------------- #


@requires_db
def test_list_teams_reports_member_counts(conn: sa.Connection) -> None:
    creator = _sub()
    member = _sub()
    solo = teams.create_team(conn, display_name="Solo", created_by=creator)
    pair = teams.create_team(conn, display_name="Pair", created_by=creator)
    _add_member(
        conn, team=pair["tenant"], user_id=member, created_by=creator
    )

    rows = {row["tenant"]: row for row in teams.list_teams(conn)}

    assert rows[solo["tenant"]]["member_count"] == 1
    assert rows[pair["tenant"]]["member_count"] == 2
    assert rows[pair["tenant"]]["display_name"] == "Pair"
    assert rows[pair["tenant"]]["created_by"] == creator
    assert rows[pair["tenant"]]["created_at"]


@requires_db
def test_list_members_returns_roles_in_deterministic_order(conn: sa.Connection) -> None:
    creator = _sub()
    member = _sub()
    team = teams.create_team(conn, display_name="Ordered", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    rows = teams.list_members(conn, team["tenant"])

    # Ordering is (created_at, user_id): rows written in one transaction tie on
    # created_at (now() is transaction time) and fall back to user_id.
    assert [row["user_id"] for row in rows] == sorted([creator, member])
    by_user = {row["user_id"]: row for row in rows}
    assert by_user[creator]["role"] == "owner"
    assert by_user[member]["role"] == "member"
    assert by_user[creator]["created_at"]


@requires_db
def test_list_members_unknown_team_raises(conn: sa.Connection) -> None:
    with pytest.raises(teams.TeamNotFoundError):
        teams.list_members(conn, _team_id())


# --------------------------------------------------------------------------- #
# add_member                                                                   #
# --------------------------------------------------------------------------- #


@requires_db
def test_add_member_inserts_role_and_granter(conn: sa.Connection) -> None:
    creator, granter, member = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Roles", created_by=creator)
    _add_member(
        conn,
        team=team["tenant"],
        user_id=member,
        role="owner",
        created_by=granter,
    )

    rows = {row["user_id"]: row for row in teams.list_members(conn, team["tenant"])}
    # The creator's own membership is the owner row from create_team.
    assert rows[creator]["role"] == "owner"
    assert rows[member]["role"] == "owner"
    assert rows[member]["created_by"] == granter


@requires_db
def test_add_member_defaults_to_member_role(conn: sa.Connection) -> None:
    creator, member = _sub(), _sub()
    team = teams.create_team(conn, display_name="Default Role", created_by=creator)
    result = _add_member(
        conn, team=team["tenant"], user_id=member, created_by=creator
    )

    assert result["role"] == "member"
    rows = {row["user_id"]: row for row in teams.list_members(conn, team["tenant"])}
    assert rows[member]["role"] == "member"


@requires_db
def test_add_member_unknown_team_raises(conn: sa.Connection) -> None:
    with pytest.raises(teams.TeamNotFoundError):
        _add_member(conn, team=_team_id(), user_id=_sub(), created_by=_sub())


@requires_db
def test_add_member_duplicate_raises(conn: sa.Connection) -> None:
    creator, member = _sub(), _sub()
    team = teams.create_team(conn, display_name="Dup", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    with pytest.raises(teams.MembershipExistsError):
        _add_member(
            conn, team=team["tenant"], user_id=member, created_by=creator
        )


# --------------------------------------------------------------------------- #
# remove_member + the T12 last-owner guard                                     #
# --------------------------------------------------------------------------- #


@requires_db
def test_remove_member_deletes_the_row(conn: sa.Connection) -> None:
    creator, member = _sub(), _sub()
    team = teams.create_team(conn, display_name="Leave", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    teams.remove_member(conn, team=team["tenant"], user_id=member, actor=creator)

    remaining = [row["user_id"] for row in teams.list_members(conn, team["tenant"])]
    assert remaining == [creator]


@requires_db
def test_remove_member_unknown_team_raises(conn: sa.Connection) -> None:
    with pytest.raises(teams.TeamNotFoundError):
        teams.remove_member(conn, team=_team_id(), user_id=_sub(), actor=_sub())


@requires_db
def test_remove_member_unknown_membership_raises(conn: sa.Connection) -> None:
    team = teams.create_team(conn, display_name="Ghost", created_by=_sub())

    with pytest.raises(teams.MembershipNotFoundError):
        teams.remove_member(conn, team=team["tenant"], user_id=_sub(), actor=_sub())


@requires_db
def test_remove_last_owner_is_rejected_and_row_remains(conn: sa.Connection) -> None:
    creator = _sub()
    team = teams.create_team(conn, display_name="Last Owner", created_by=creator)

    with pytest.raises(teams.LastOwnerError):
        teams.remove_member(conn, team=team["tenant"], user_id=creator, actor=creator)

    rows = teams.list_members(conn, team["tenant"])
    assert [row["user_id"] for row in rows] == [creator]
    assert rows[0]["role"] == "owner"


@requires_db
def test_remove_one_of_two_owners_is_allowed(conn: sa.Connection) -> None:
    creator, co_owner = _sub(), _sub()
    team = teams.create_team(conn, display_name="Two Owners", created_by=creator)
    _add_member(
        conn,
        team=team["tenant"],
        user_id=co_owner,
        role="owner",
        created_by=creator,
    )

    teams.remove_member(conn, team=team["tenant"], user_id=creator, actor=co_owner)

    rows = teams.list_members(conn, team["tenant"])
    assert [(row["user_id"], row["role"]) for row in rows] == [(co_owner, "owner")]


# --------------------------------------------------------------------------- #
# assert_membership — the mint-time grant check (T2: one closed envelope)      #
# --------------------------------------------------------------------------- #


@requires_db
def test_assert_membership_passes_for_member(conn: sa.Connection) -> None:
    creator, member = _sub(), _sub()
    team = teams.create_team(conn, display_name="Mint", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    teams.assert_membership(conn, team=team["tenant"], user_id=member)
    teams.assert_membership(conn, team=team["tenant"], user_id=creator)


@requires_db
def test_assert_membership_raises_not_found_for_outsider_and_unknown_team(
    conn: sa.Connection,
) -> None:
    creator, outsider = _sub(), _sub()
    team = teams.create_team(conn, display_name="Closed", created_by=creator)
    unknown = _team_id()

    # T2: "no such team" and "team exists, you are not in it" are
    # indistinguishable — both collapse to the resolver's WORKSPACE_NOT_AVAILABLE shape.
    for team_id in (team["tenant"], unknown):
        with pytest.raises(MemoryError) as excinfo:
            teams.assert_membership(conn, team=team_id, user_id=outsider)
        detail = excinfo.value.detail.to_dict()
        assert detail["code"] == MemoryErrorCode.WORKSPACE_NOT_AVAILABLE.value
        assert detail["message"] == "This workspace is not available to this credential."
        assert detail["details"] == {}


# --------------------------------------------------------------------------- #
# change_role + the T12 last-owner demote guard (M1 follow-up)                 #
# --------------------------------------------------------------------------- #


@requires_db
def test_change_role_updates_role_and_returns_result(conn: sa.Connection) -> None:
    creator, member, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Promote", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    result = teams.change_role(
        conn, team=team["tenant"], user_id=member, role="owner", actor=actor
    )

    assert result == {"tenant": team["tenant"], "user_id": member, "role": "owner"}
    row = conn.execute(
        sa.text(
            """
            SELECT role FROM agents_memory.memberships
            WHERE tenant = :t AND user_id = :u
            """
        ),
        {"t": team["tenant"], "u": member},
    ).one()
    assert row.role == "owner"


@requires_db
def test_change_role_round_trip_writes_two_role_change_events(
    conn: sa.Connection,
) -> None:
    creator, member, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Round Trip", created_by=creator)
    _add_member(
        conn, team=team["tenant"], user_id=member, role="owner", created_by=creator
    )

    teams.change_role(
        conn, team=team["tenant"], user_id=member, role="member", actor=actor
    )
    teams.change_role(
        conn, team=team["tenant"], user_id=member, role="owner", actor=actor
    )

    rows = _audit_events(
        conn, tenant=team["tenant"], subject_sub=member, action="role_change"
    )
    # Same-transaction rows tie on created_at (now() is transaction time) and
    # id is a random uuid, so ordering is nondeterministic — compare as a set.
    assert sorted((row.role, row.old_role) for row in rows) == [
        ("member", "owner"),
        ("owner", "member"),
    ]


@requires_db
@pytest.mark.parametrize("bad_role", ["admin", "", "OWNER"])
def test_change_role_rejects_unknown_role(conn: sa.Connection, bad_role: str) -> None:
    creator, member = _sub(), _sub()
    team = teams.create_team(conn, display_name="Bad Role", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    with pytest.raises(ValueError, match="role"):
        teams.change_role(
            conn, team=team["tenant"], user_id=member, role=bad_role, actor=creator
        )


@requires_db
def test_change_role_unknown_team_raises(conn: sa.Connection) -> None:
    with pytest.raises(teams.TeamNotFoundError):
        teams.change_role(
            conn, team=_team_id(), user_id=_sub(), role="owner", actor=_sub()
        )


@requires_db
def test_change_role_unknown_membership_raises(conn: sa.Connection) -> None:
    team = teams.create_team(conn, display_name="Ghost Role", created_by=_sub())

    with pytest.raises(teams.MembershipNotFoundError):
        teams.change_role(
            conn, team=team["tenant"], user_id=_sub(), role="owner", actor=_sub()
        )


@requires_db
def test_change_role_last_owner_demotion_is_rejected_and_row_remains(
    conn: sa.Connection,
) -> None:
    """T12: demoting the team's last owner is rejected, like removing them."""
    creator, actor = _sub(), _sub()
    team = teams.create_team(conn, display_name="Last Owner Demote", created_by=creator)

    with pytest.raises(teams.LastOwnerError):
        teams.change_role(
            conn, team=team["tenant"], user_id=creator, role="member", actor=actor
        )

    rows = teams.list_members(conn, team["tenant"])
    assert [(row["user_id"], row["role"]) for row in rows] == [(creator, "owner")]
    # The guard runs before the mutation: no audit row for the rejected demote.
    assert (
        _audit_events(
            conn, tenant=team["tenant"], subject_sub=creator, action="role_change"
        )
        == []
    )


@requires_db
def test_change_role_demote_with_co_owner_is_allowed(conn: sa.Connection) -> None:
    creator, co_owner, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Demote", created_by=creator)
    _add_member(
        conn, team=team["tenant"], user_id=co_owner, role="owner", created_by=creator
    )

    teams.change_role(
        conn, team=team["tenant"], user_id=creator, role="member", actor=actor
    )

    rows = {row["user_id"]: row["role"] for row in teams.list_members(conn, team["tenant"])}
    assert rows == {creator: "member", co_owner: "owner"}


# --------------------------------------------------------------------------- #
# membership audit — the 0006 trigger is the only writer; each teams.py verb   #
# sets am.actor_sub on the same connection so exactly one event row lands per  #
# mutation. Counts are scoped by (tenant, subject_sub, action): direct-SQL     #
# seeds elsewhere also write backstop rows, so table-wide counts are never     #
# asserted.                                                                    #
# --------------------------------------------------------------------------- #


def _audit_events(
    conn: sa.Connection, *, tenant: str, subject_sub: str, action: str
) -> list[sa.Row]:
    return conn.execute(
        sa.text(
            """
            SELECT actor_sub, role, old_role
            FROM agents_memory.membership_events
            WHERE tenant = :tenant AND subject_sub = :subject_sub AND action = :action
            ORDER BY created_at, id
            """
        ),
        {"tenant": tenant, "subject_sub": subject_sub, "action": action},
    ).all()


@requires_db
def test_create_team_writes_one_grant_event(conn: sa.Connection) -> None:
    creator = _sub()
    team = teams.create_team(conn, display_name="Audit Create", created_by=creator)

    rows = _audit_events(
        conn, tenant=team["tenant"], subject_sub=creator, action="grant"
    )
    assert len(rows) == 1
    assert rows[0].actor_sub == creator
    assert rows[0].role == "owner"
    assert rows[0].old_role is None


@requires_db
def test_add_member_writes_one_grant_event_with_granter_as_actor(
    conn: sa.Connection,
) -> None:
    creator, granter, member = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Audit Add", created_by=creator)
    _add_member(
        conn,
        team=team["tenant"],
        user_id=member,
        role="owner",
        created_by=granter,
    )

    rows = _audit_events(
        conn, tenant=team["tenant"], subject_sub=member, action="grant"
    )
    assert len(rows) == 1
    assert rows[0].actor_sub == granter
    assert rows[0].role == "owner"
    assert rows[0].old_role is None


@requires_db
def test_audit_events_record_each_actor_within_one_transaction(
    conn: sa.Connection,
) -> None:
    # The GUC is re-set before every mutation on the shared connection, so two
    # grants by different granters in one transaction keep their own actors.
    creator, granter_a, granter_b, member_a, member_b = (
        _sub(),
        _sub(),
        _sub(),
        _sub(),
        _sub(),
    )
    team = teams.create_team(conn, display_name="Audit Actors", created_by=creator)
    _add_member(
        conn, team=team["tenant"], user_id=member_a, created_by=granter_a
    )
    _add_member(
        conn, team=team["tenant"], user_id=member_b, created_by=granter_b
    )

    rows_a = _audit_events(
        conn, tenant=team["tenant"], subject_sub=member_a, action="grant"
    )
    rows_b = _audit_events(
        conn, tenant=team["tenant"], subject_sub=member_b, action="grant"
    )
    assert [row.actor_sub for row in rows_a] == [granter_a]
    assert [row.actor_sub for row in rows_b] == [granter_b]


@requires_db
def test_change_role_writes_one_role_change_event(conn: sa.Connection) -> None:
    creator, member, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Audit Role", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    teams.change_role(
        conn, team=team["tenant"], user_id=member, role="owner", actor=actor
    )

    rows = _audit_events(
        conn, tenant=team["tenant"], subject_sub=member, action="role_change"
    )
    assert len(rows) == 1
    assert rows[0].actor_sub == actor
    assert rows[0].role == "owner"
    assert rows[0].old_role == "member"


@requires_db
def test_remove_member_writes_one_revoke_event(conn: sa.Connection) -> None:
    creator, member, remover = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Audit Remove", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    teams.remove_member(conn, team=team["tenant"], user_id=member, actor=remover)

    rows = _audit_events(
        conn, tenant=team["tenant"], subject_sub=member, action="revoke"
    )
    assert len(rows) == 1
    assert rows[0].actor_sub == remover
    assert rows[0].role == "member"
    assert rows[0].old_role == "member"


@requires_db
def test_remove_member_last_owner_guard_writes_no_revoke_event(
    conn: sa.Connection,
) -> None:
    creator, actor = _sub(), _sub()
    team = teams.create_team(conn, display_name="Audit Guard", created_by=creator)

    with pytest.raises(teams.LastOwnerError):
        teams.remove_member(conn, team=team["tenant"], user_id=creator, actor=actor)

    assert (
        _audit_events(
            conn, tenant=team["tenant"], subject_sub=creator, action="revoke"
        )
        == []
    )
