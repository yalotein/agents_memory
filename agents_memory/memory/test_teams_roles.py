"""Unit tests for :mod:`agents_memory.memory.teams`: ``change_role`` and the membership audit trail.

Split from ``test_teams.py`` by topic (500-line rule). Same rolled-back connection fixture: nothing
is ever committed to the live schema.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from agents_memory.memory import accounts, teams
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn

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
# change_role + the T12 last-owner demote guard (M1 follow-up)                 #
# --------------------------------------------------------------------------- #


@requires_db
def test_change_role_updates_role_and_returns_result(conn: sa.Connection) -> None:
    creator, member, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Promote", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    result = teams.change_role(conn, team=team["tenant"], user_id=member, role="owner", actor=actor)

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
    _add_member(conn, team=team["tenant"], user_id=member, role="owner", created_by=creator)

    teams.change_role(conn, team=team["tenant"], user_id=member, role="member", actor=actor)
    teams.change_role(conn, team=team["tenant"], user_id=member, role="owner", actor=actor)

    rows = _audit_events(conn, tenant=team["tenant"], subject_sub=member, action="role_change")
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
        teams.change_role(conn, team=team["tenant"], user_id=member, role=bad_role, actor=creator)


@requires_db
def test_change_role_unknown_team_raises(conn: sa.Connection) -> None:
    with pytest.raises(teams.TeamNotFoundError):
        teams.change_role(conn, team=_team_id(), user_id=_sub(), role="owner", actor=_sub())


@requires_db
def test_change_role_unknown_membership_raises(conn: sa.Connection) -> None:
    team = teams.create_team(conn, display_name="Ghost Role", created_by=_sub())

    with pytest.raises(teams.MembershipNotFoundError):
        teams.change_role(conn, team=team["tenant"], user_id=_sub(), role="owner", actor=_sub())


@requires_db
def test_change_role_last_owner_demotion_is_rejected_and_row_remains(
    conn: sa.Connection,
) -> None:
    """T12: demoting the team's last owner is rejected, like removing them."""
    creator, actor = _sub(), _sub()
    team = teams.create_team(conn, display_name="Last Owner Demote", created_by=creator)

    with pytest.raises(teams.LastOwnerError):
        teams.change_role(conn, team=team["tenant"], user_id=creator, role="member", actor=actor)

    rows = teams.list_members(conn, team["tenant"])
    assert [(row["user_id"], row["role"]) for row in rows] == [(creator, "owner")]
    # The guard runs before the mutation: no audit row for the rejected demote.
    assert (
        _audit_events(conn, tenant=team["tenant"], subject_sub=creator, action="role_change") == []
    )


@requires_db
def test_change_role_demote_with_co_owner_is_allowed(conn: sa.Connection) -> None:
    creator, co_owner, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Demote", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=co_owner, role="owner", created_by=creator)

    teams.change_role(conn, team=team["tenant"], user_id=creator, role="member", actor=actor)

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

    rows = _audit_events(conn, tenant=team["tenant"], subject_sub=creator, action="grant")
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

    rows = _audit_events(conn, tenant=team["tenant"], subject_sub=member, action="grant")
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
    _add_member(conn, team=team["tenant"], user_id=member_a, created_by=granter_a)
    _add_member(conn, team=team["tenant"], user_id=member_b, created_by=granter_b)

    rows_a = _audit_events(conn, tenant=team["tenant"], subject_sub=member_a, action="grant")
    rows_b = _audit_events(conn, tenant=team["tenant"], subject_sub=member_b, action="grant")
    assert [row.actor_sub for row in rows_a] == [granter_a]
    assert [row.actor_sub for row in rows_b] == [granter_b]


@requires_db
def test_change_role_writes_one_role_change_event(conn: sa.Connection) -> None:
    creator, member, actor = _sub(), _sub(), _sub()
    team = teams.create_team(conn, display_name="Audit Role", created_by=creator)
    _add_member(conn, team=team["tenant"], user_id=member, created_by=creator)

    teams.change_role(conn, team=team["tenant"], user_id=member, role="owner", actor=actor)

    rows = _audit_events(conn, tenant=team["tenant"], subject_sub=member, action="role_change")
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

    rows = _audit_events(conn, tenant=team["tenant"], subject_sub=member, action="revoke")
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

    assert _audit_events(conn, tenant=team["tenant"], subject_sub=creator, action="revoke") == []
