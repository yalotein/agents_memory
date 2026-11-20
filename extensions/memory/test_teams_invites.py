"""Unit tests for the team-invite verbs in :mod:`extensions.memory.teams`
(M2, migration 0007).

The invite verbs keep the same shape as the rest of teams.py: plain SQLAlchemy
functions over one connection, raising small domain exceptions the HTTP layer
maps onto closed envelopes. Security contract (design §4.3, T2):

  * every respond/revoke failure — no such invite, wrong invitee, already
    responded, accept colliding with an existing membership — collapses to the
    ONE :class:`teams.InviteNotFoundError`, so an invite id is never an
    existence/status oracle;
  * an unaccepted invite writes NO membership and NO membership_events row —
    the grant exists only once the invitee accepts (the 0005 mint trigger then
    admits a team key for them);
  * an accepted invite's membership carries ``created_by=invited_by`` (the
    audit trail's grant fallback) while the 0006 trigger records the
    PERFORMER via the ``am.actor_sub`` GUC stamped by
    :func:`teams.respond_invite`.

These tests exercise the functions directly on the rolled-back connection
fixture, so nothing is ever committed to the live schema.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.memory import accounts, rls, team_invites, teams
from extensions.memory._repo_test_support import as_owner, owner_seed, requires_db


def _add_member(conn: sa.Connection, **kw):
    """``teams.add_member`` for a fresh test user: members need an account (0014)."""
    accounts.ensure_pending(conn, kw["user_id"])
    with rls.context(conn, tenant=kw["team"], user=kw["created_by"]):
        return teams.add_member(conn, **kw)


# Each product call runs in the context its route sets: the inviter's team context, or the
# responder's personal one.
def _create_invite(conn: sa.Connection, *, team: str, invited_by: str, **kw):
    with rls.context(conn, tenant=team, user=invited_by):
        return teams.create_invite(conn, team=team, invited_by=invited_by, **kw)


def _respond(conn: sa.Connection, *, responder_sub: str, **kw):
    with rls.context(conn, tenant=responder_sub, user=responder_sub):
        return teams.respond_invite(conn, responder_sub=responder_sub, **kw)


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


def _sub() -> str:
    return f"u_{uuid.uuid4().hex}"


@owner_seed
def _seed_team(conn: sa.Connection, *, team_id: str, creator: str) -> None:
    """A team whose creator is its owner member (the shape ``teams.create_team`` writes)."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, 'teams-invites test team', :created_by)
            """
        ),
        {"tenant": team_id, "created_by": creator},
    )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)"
            " VALUES (:tenant, :user_id, 'owner', :user_id)"
        ),
        {"tenant": team_id, "user_id": creator},
    )


@owner_seed
def _invite_row(conn: sa.Connection, *, invite_id: str) -> sa.Row:
    return conn.execute(
        sa.text(
            """
            SELECT tenant, invitee_sub, role, invited_by, status, responded_at
            FROM agents_memory.team_invites
            WHERE id = :id
            """
        ),
        {"id": invite_id},
    ).one()


@owner_seed
def _events(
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


# --------------------------------------------------------------------------- #
# create_invite                                                                #
# --------------------------------------------------------------------------- #


@requires_db
def test_create_invite_inserts_pending_row(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)

    result = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )

    assert result["tenant"] == team_id
    assert result["invitee_sub"] == invitee
    assert result["role"] == "member"
    assert result["invited_by"] == owner
    row = _invite_row(conn, invite_id=result["invite_id"])
    assert row.status == "pending"
    assert row.responded_at is None


@requires_db
def test_create_invite_rejects_existing_member(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    _add_member(conn, team=team_id, user_id=invitee, created_by=owner)

    with pytest.raises(teams.MembershipExistsError):
        _create_invite(
            conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
        )


@requires_db
def test_create_invite_rejects_second_pending_invite(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    _create_invite(conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner)

    with pytest.raises(teams.InviteExistsError):
        _create_invite(
            conn, team=team_id, invitee_sub=invitee, role="owner", invited_by=owner
        )


@requires_db
def test_create_invite_allows_new_pending_after_a_decline(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    first = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )
    _respond(conn, invite_id=first["invite_id"], responder_sub=invitee, accept=False)

    second = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )
    assert second["invite_id"] != first["invite_id"]


@requires_db
def test_create_invite_unknown_team_raises_team_not_found(conn: sa.Connection) -> None:
    with pytest.raises(teams.TeamNotFoundError):
        teams.create_invite(  # no context: nobody belongs to an unknown team
            conn, team=_team_id(), invitee_sub=_sub(), role="member", invited_by=_sub()
        )


@requires_db
def test_create_invite_rejects_bad_role(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)

    with pytest.raises(ValueError):
        _create_invite(
            conn, team=team_id, invitee_sub=invitee, role="admin", invited_by=owner
        )


# --------------------------------------------------------------------------- #
# Unaccepted invites grant nothing                                             #
# --------------------------------------------------------------------------- #


@requires_db
def test_pending_invite_writes_no_membership_and_no_events(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    _create_invite(conn, team=team_id, invitee_sub=invitee, role="owner", invited_by=owner)

    with as_owner(conn):
        membership = conn.execute(
            sa.text(
                """
                SELECT 1 FROM agents_memory.memberships
                WHERE tenant = :t AND user_id = :u
                """
            ),
            {"t": team_id, "u": invitee},
        ).first()
    assert membership is None
    assert _events(conn, tenant=team_id, subject_sub=invitee, action="grant") == []


@requires_db
def test_declined_invite_writes_no_membership_and_no_events(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    invite = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )

    result = _respond(
        conn, invite_id=invite["invite_id"], responder_sub=invitee, accept=False
    )

    assert result["status"] == "declined"
    row = _invite_row(conn, invite_id=invite["invite_id"])
    assert row.status == "declined"
    assert row.responded_at is not None

    with as_owner(conn):
        membership = conn.execute(
            sa.text(
                """
                SELECT 1 FROM agents_memory.memberships
                WHERE tenant = :t AND user_id = :u
                """
            ),
            {"t": team_id, "u": invitee},
        ).first()
    assert membership is None
    assert _events(conn, tenant=team_id, subject_sub=invitee, action="grant") == []


# --------------------------------------------------------------------------- #
# respond_invite — accept                                                      #
# --------------------------------------------------------------------------- #


@requires_db
def test_accept_creates_membership_with_one_grant_event(conn: sa.Connection) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    invite = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="owner", invited_by=owner
    )

    result = _respond(
        conn, invite_id=invite["invite_id"], responder_sub=invitee, accept=True
    )

    assert result["status"] == "accepted"
    row = _invite_row(conn, invite_id=invite["invite_id"])
    assert row.status == "accepted"
    assert row.responded_at is not None

    with as_owner(conn):
        membership = conn.execute(
            sa.text(
                """
                SELECT role, created_by FROM agents_memory.memberships
                WHERE tenant = :t AND user_id = :u
                """
            ),
            {"t": team_id, "u": invitee},
        ).one()
    assert membership.role == "owner"
    assert membership.created_by == owner

    # Exactly one grant; the audit PERFORMER is the invitee (GUC), while the
    # membership's created_by records the inviter.
    events = _events(conn, tenant=team_id, subject_sub=invitee, action="grant")
    assert len(events) == 1
    assert events[0].actor_sub == invitee
    assert events[0].role == "owner"
    assert events[0].old_role is None


@requires_db
def test_accept_membership_collision_maps_to_the_closed_error(conn: sa.Connection) -> None:
    """Invitee became a member through another path before accepting: the
    membership PK collision collapses to the SAME closed error as a missing or
    non-open invite."""
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    invite = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )
    _add_member(conn, team=team_id, user_id=invitee, created_by=owner)

    with pytest.raises(teams.InviteNotFoundError):
        _respond(
            conn, invite_id=invite["invite_id"], responder_sub=invitee, accept=True
        )


# --------------------------------------------------------------------------- #
# respond_invite — closed failures lose identically                            #
# --------------------------------------------------------------------------- #


@requires_db
def test_reversal_non_invitee_and_unknown_id_all_fail_identically(
    conn: sa.Connection,
) -> None:
    team_id, owner = _team_id(), _sub()
    invitee_accepted, invitee_declined, invitee_pending = _sub(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)

    accepted = _create_invite(
        conn, team=team_id, invitee_sub=invitee_accepted, role="member", invited_by=owner
    )
    _respond(
        conn, invite_id=accepted["invite_id"], responder_sub=invitee_accepted, accept=True
    )
    declined = _create_invite(
        conn, team=team_id, invitee_sub=invitee_declined, role="member", invited_by=owner
    )
    _respond(
        conn, invite_id=declined["invite_id"], responder_sub=invitee_declined, accept=False
    )
    pending = _create_invite(
        conn, team=team_id, invitee_sub=invitee_pending, role="member", invited_by=owner
    )

    failures: list[teams.InviteNotFoundError] = []
    # Decline-after-accept (a repeated accept is idempotent, see below).
    with pytest.raises(teams.InviteNotFoundError) as exc:
        _respond(
            conn, invite_id=accepted["invite_id"], responder_sub=invitee_accepted, accept=False
        )
    failures.append(exc.value)
    # Accept-after-decline.
    with pytest.raises(teams.InviteNotFoundError) as exc:
        _respond(
            conn, invite_id=declined["invite_id"], responder_sub=invitee_declined, accept=True
        )
    failures.append(exc.value)
    # Non-invitee accept.
    with pytest.raises(teams.InviteNotFoundError) as exc:
        _respond(
            conn, invite_id=pending["invite_id"], responder_sub=_sub(), accept=True
        )
    failures.append(exc.value)
    # Unknown invite id.
    with pytest.raises(teams.InviteNotFoundError) as exc:
        _respond(conn, invite_id=str(uuid.uuid4()), responder_sub=_sub(), accept=True)
    failures.append(exc.value)
    # Malformed invite id (never reaches the DB).
    with pytest.raises(teams.InviteNotFoundError) as exc:
        _respond(conn, invite_id="not-a-uuid", responder_sub=_sub(), accept=True)
    failures.append(exc.value)

    # Closed-identical: every failure is the SAME exception class — the
    # message echoes the caller-supplied id (no oracle), so the closed
    # property at module level is the type, not the text.
    for failure in failures:
        assert type(failure) is teams.InviteNotFoundError
    # The pending invite survives untouched by the failed attempts.
    row = _invite_row(conn, invite_id=pending["invite_id"])
    assert row.status == "pending"


# --------------------------------------------------------------------------- #
# revoke_invite                                                                #
# --------------------------------------------------------------------------- #


@requires_db
def test_owner_revokes_pending_invite_and_accept_then_fails_closed(
    conn: sa.Connection,
) -> None:
    team_id, owner, invitee = _team_id(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    invite = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )

    with rls.context(conn, tenant=team_id, user=owner):
        result = teams.revoke_invite(
            conn, invite_id=invite["invite_id"], actor_sub=owner, team=team_id
        )

    assert result["status"] == "revoked"
    row = _invite_row(conn, invite_id=invite["invite_id"])
    assert row.status == "revoked"
    assert row.responded_at is not None

    with pytest.raises(teams.InviteNotFoundError):
        _respond(
            conn, invite_id=invite["invite_id"], responder_sub=invitee, accept=True
        )


@requires_db
def test_revoke_by_non_owner_is_rejected_closed(conn: sa.Connection) -> None:
    team_id, owner, other, invitee = _team_id(), _sub(), _sub(), _sub()
    _seed_team(conn, team_id=team_id, creator=owner)
    invite = _create_invite(
        conn, team=team_id, invitee_sub=invitee, role="member", invited_by=owner
    )

    with pytest.raises(teams.TeamNotFoundError):
        teams.revoke_invite(  # no context: a non-member gets none for this team
            conn, invite_id=invite["invite_id"], actor_sub=other, team=team_id
        )

    row = _invite_row(conn, invite_id=invite["invite_id"])
    assert row.status == "pending"


# --------------------------------------------------------------------------- #
# list invites; idempotent respond (P3-9)                                      #
# --------------------------------------------------------------------------- #


@pytest.fixture
def invited(conn: sa.Connection) -> dict[str, str]:
    t1, owner, member, b, c = _team_id(), _sub(), _sub(), _sub(), _sub()
    _seed_team(conn, team_id=t1, creator=owner)
    _add_member(conn, team=t1, user_id=member, role="member", created_by=owner)
    ib = _create_invite(conn, team=t1, invitee_sub=b, role="member", invited_by=owner)
    _create_invite(conn, team=t1, invitee_sub=c, role="member", invited_by=owner)
    return {"t1": t1, "A": owner, "M": member, "B": b, "C": c, "ib": ib["invite_id"]}


@requires_db
def test_invitee_lists_only_own_pending_unexpired(conn: sa.Connection, invited) -> None:
    with rls.context(conn, tenant=invited["B"], user=invited["B"]):
        rows = team_invites.list_invites_for_user(conn, user_id=invited["B"])
    assert [(r["team_id"], r["role"], r["invited_by"]) for r in rows] == [
        (invited["t1"], "member", invited["A"])
    ]
    assert rows[0]["team_name"] == "teams-invites test team"
    # am_app may not UPDATE expires_at (0018 column grants): write an already-expired invite.
    d = _sub()
    with as_owner(conn):
        conn.execute(
            sa.text("INSERT INTO agents_memory.team_invites (tenant, invitee_sub, role, invited_by, expires_at)"
                    " VALUES (:t, :d, 'member', :by, now())"),
            {"t": invited["t1"], "d": d, "by": invited["A"]},
        )
    with rls.context(conn, tenant=d, user=d):
        assert team_invites.list_invites_for_user(conn, user_id=d) == []


@requires_db
def test_owner_lists_team_invites_member_is_refused(conn: sa.Connection, invited) -> None:
    t1, owner, member = invited["t1"], invited["A"], invited["M"]

    def listed(actor: str, **kw) -> list[dict]:
        with rls.context(conn, tenant=t1, user=actor):
            return team_invites.list_team_invites(conn, team_id=t1, actor=actor, **kw)

    assert len(listed(owner)) == 2
    with pytest.raises(teams.OwnerRequiredError):
        listed(member)
    with pytest.raises(teams.TeamNotFoundError):  # no context: a non-member gets none
        team_invites.list_team_invites(conn, team_id=t1, actor=_sub())
    _respond(conn, invite_id=invited["ib"], responder_sub=invited["B"], accept=False)
    assert len(listed(owner)) == 1
    closed = listed(owner, include_closed=True)
    assert sorted(r["status"] for r in closed) == ["declined", "pending"]


@requires_db
def test_accept_twice_is_idempotent(conn: sa.Connection, invited) -> None:
    first = _respond(conn, invite_id=invited["ib"], responder_sub=invited["B"], accept=True)
    assert first["already_responded"] is False
    again = _respond(conn, invite_id=invited["ib"], responder_sub=invited["B"], accept=True)
    assert again["already_responded"] is True
    assert {k: again[k] for k in ("invite_id", "tenant", "status")} == {
        k: first[k] for k in ("invite_id", "tenant", "status")
    }
