"""The two invite lists carry the emails their pages need (I-048 b), read as am_app under RLS.

A team's invites each carry the invitee's ``email``; a user's own invites carry the inviter's
``invited_by_email``. Both come from the account row, so an account with no email leaves the
field ``None`` (``None``, never another person's address).
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db

from agents_memory.memory import accounts, rls, team_invites, teams

pytestmark = requires_db


def _email() -> str:
    return f"inv-{uuid.uuid4().hex[:10]}@example.test"


def _seed_team_with_invites(conn: sa.Connection, *, invitees: list[str]) -> dict[str, str]:
    """An owner with an email whose team has one pending invite per ``invitees`` id."""
    owner_email = _email()
    with as_owner(conn):
        owner = accounts.create_account(conn, email=owner_email)["user_id"]
        made = teams.create_team(conn, display_name="Invite lists", created_by=owner)
        for invitee in invitees:
            accounts.ensure_pending(conn, invitee)
            team_invites.create_invite(
                conn, team=made["tenant"], invitee_sub=invitee, role="member", invited_by=owner
            )
    return {"owner": owner, "owner_email": owner_email, "team": made["tenant"]}


def test_team_invites_carry_the_invitee_email(rls_conn: sa.Connection) -> None:
    with_email, without_email = _email(), f"u_{uuid.uuid4().hex}"
    with as_owner(rls_conn):
        with_id = accounts.create_account(rls_conn, email=with_email)["user_id"]
    world = _seed_team_with_invites(rls_conn, invitees=[with_id, without_email])
    owner = world["owner"]

    with rls.context(rls_conn, tenant=world["team"], user=owner):
        rows = team_invites.list_team_invites(rls_conn, team_id=world["team"], actor=owner)

    assert {r["user_id"]: r["email"] for r in rows} == {with_id: with_email, without_email: None}
    # The owner's own address is not an invitee's: it is on no team invite.
    assert world["owner_email"] not in [r["email"] for r in rows]


def test_a_users_invites_carry_the_inviter_email(rls_conn: sa.Connection) -> None:
    invited = f"u_{uuid.uuid4().hex}"
    world = _seed_team_with_invites(rls_conn, invitees=[invited])

    with rls.context(rls_conn, tenant=invited, user=invited):
        rows = team_invites.list_invites_for_user(rls_conn, user_id=invited)

    assert [(r["invited_by"], r["invited_by_email"]) for r in rows] == [
        (world["owner"], world["owner_email"])
    ]
    # An invitee has no email of their own to leak into this list, and nobody else is named.
    assert set(rows[0]) == {
        "invite_id",
        "team_id",
        "team_name",
        "role",
        "invited_by",
        "invited_by_email",
        "created_at",
        "expires_at",
    }


def test_an_inviter_without_an_email_leaves_the_field_none(rls_conn: sa.Connection) -> None:
    """A backfilled account (0014) has no email: the field is ``None``, not the account id."""
    invited, owner = f"u_{uuid.uuid4().hex}", f"u_{uuid.uuid4().hex}"
    with as_owner(rls_conn):
        accounts.ensure_pending(rls_conn, owner)
        accounts.ensure_pending(rls_conn, invited)
        made = teams.create_team(rls_conn, display_name="No email", created_by=owner)
        team_invites.create_invite(
            rls_conn, team=made["tenant"], invitee_sub=invited, role="member", invited_by=owner
        )
    with rls.context(rls_conn, tenant=invited, user=invited):
        rows = team_invites.list_invites_for_user(rls_conn, user_id=invited)
    assert [(r["invited_by"], r["invited_by_email"]) for r in rows] == [(owner, None)]
