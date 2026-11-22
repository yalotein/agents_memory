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
        sa.text("SELECT display_name, created_by FROM agents_memory.teams WHERE tenant = :t"),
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
    _add_member(conn, team=pair["tenant"], user_id=member, created_by=creator)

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
    result = _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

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
        _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)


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
