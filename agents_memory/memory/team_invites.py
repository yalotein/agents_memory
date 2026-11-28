"""Team invite SQL (0007), moved verbatim from :mod:`agents_memory.memory.teams`.

T2: :func:`respond_invite` and :func:`revoke_invite` failures collapse to ONE
closed :class:`InviteNotFoundError` (see the ``teams`` module docstring).
``teams`` re-exports every name here, so ``teams.create_invite`` keeps working.
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from . import rls
from .teams import (
    ROLES,
    SCHEMA,
    MembershipExistsError,
    OwnerRequiredError,
    TeamNotFoundError,
    _assert_team_exists,
    _set_actor,
)


class InviteNotFoundError(Exception):
    """No OPEN invite for the requested (invite_id, responder) — closed.

    Deliberately carries no distinguishing detail: a missing invite, a
    non-invitee responder, a double-accept, and an accept-after-decline (or
    -revoke) are indistinguishable, so an invite id is never an
    existence/status oracle (design §4.3, T2).
    """

    def __init__(self, invite_id: str) -> None:
        super().__init__(f"invite not found: {invite_id}")
        self.invite_id = invite_id


class InviteExistsError(Exception):
    """A pending invite already exists for (team, invitee_sub)."""

    def __init__(self, team: str, invitee_sub: str) -> None:
        super().__init__(f"an open invite already exists for {invitee_sub} in team {team}")
        self.team = team
        self.invitee_sub = invitee_sub


def _coerce_invite_id(invite_id: str) -> uuid.UUID:
    """Parse a caller-supplied invite id, mapping anything malformed to the
    same closed :class:`InviteNotFoundError` the WHERE clause would raise."""
    try:
        return uuid.UUID(str(invite_id))
    except (ValueError, AttributeError, TypeError):
        raise InviteNotFoundError(str(invite_id)) from None


def create_invite(
    conn: sa.Connection,
    *,
    team: str,
    invitee_sub: str,
    role: str,
    invited_by: str,
) -> dict[str, Any]:
    """Open a pending invite for ``invitee_sub`` (``role`` ∈ {owner, member}).

    Raises :class:`TeamNotFoundError` for an unknown team,
    :class:`MembershipExistsError` when the invitee is already a member, and
    :class:`InviteExistsError` when an open invite for the same pair already
    exists (the 0007 partial unique index is the backstop); an expired pending
    invite for the pair is revoked first, so it never blocks a re-invite. No membership or
    audit row is written — the invite grants nothing until accepted.
    """
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}, got {role!r}")
    _assert_team_exists(conn, team)
    existing = conn.execute(
        text(
            f"""
            SELECT 1 FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id
            """
        ),
        {"team": team, "user_id": invitee_sub},
    ).first()
    if existing is not None:
        raise MembershipExistsError(team, invitee_sub)
    # An expired pending invite would block the partial unique index; close it first.
    conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.team_invites SET status = 'revoked', responded_at = now()
            WHERE tenant = :team AND invitee_sub = :invitee_sub
              AND status = 'pending' AND expires_at <= now()
            """
        ),
        {"team": team, "invitee_sub": invitee_sub},
    )
    open_invite = conn.execute(
        text(
            f"""
            SELECT 1 FROM {SCHEMA}.team_invites
            WHERE tenant = :team AND invitee_sub = :invitee_sub AND status = 'pending'
            """
        ),
        {"team": team, "invitee_sub": invitee_sub},
    ).first()
    if open_invite is not None:
        raise InviteExistsError(team, invitee_sub)
    invite_id = uuid.uuid4()
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.team_invites (id, tenant, invitee_sub, role, invited_by)
            VALUES (:id, :team, :invitee_sub, :role, :invited_by)
            """
        ),
        {
            "id": invite_id,
            "team": team,
            "invitee_sub": invitee_sub,
            "role": role,
            "invited_by": invited_by,
        },
    )
    return {
        "invite_id": str(invite_id),
        "tenant": team,
        "invitee_sub": invitee_sub,
        "role": role,
        "invited_by": invited_by,
    }


def respond_invite(
    conn: sa.Connection, *, invite_id: str, responder_sub: str, accept: bool
) -> dict[str, Any]:
    """Accept or decline one invite — invitee-only, one transaction.

    The status hop is a single UPDATE guarded by ``invitee_sub`` AND
    ``status = 'pending'``: zero rows updated means the invite is missing,
    not the responder's, or no longer open, and raises the ONE closed
    :class:`InviteNotFoundError` — unless the same invitee repeats the decision
    already recorded, which returns the same result with
    ``already_responded: True`` (P3-9). On accept the membership is created with
    ``created_by = invited_by`` and the GUC stamped with ``responder_sub``,
    so the 0006 grant event records the performer (the invitee) while the
    membership names the inviter; a membership PK collision (already a member
    via another path) collapses to the same closed error.

    Like every verb here, the exception contract is all-or-nothing: a caller
    that lets the error propagate rolls the whole transaction back, so a
    failed accept never leaves the invite row half-updated.
    """
    invite_uuid = _coerce_invite_id(invite_id)
    status = "accepted" if accept else "declined"
    row = conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.team_invites
            SET status = :status, responded_at = now()
            WHERE id = :id AND invitee_sub = :responder AND status = 'pending'
              AND expires_at > now()
            RETURNING tenant, role, invited_by
            """
        ),
        {"status": status, "id": invite_uuid, "responder": responder_sub},
    ).first()
    if row is None:
        # Idempotent repeat: the same invitee re-sending the same decision.
        prior = conn.execute(
            text(
                f"""
                SELECT tenant FROM {SCHEMA}.team_invites
                WHERE id = :id AND invitee_sub = :responder AND status = :status
                """
            ),
            {"status": status, "id": invite_uuid, "responder": responder_sub},
        ).first()
        if prior is None:
            raise InviteNotFoundError(str(invite_uuid))
        return {
            "invite_id": str(invite_uuid),
            "tenant": prior.tenant,
            "status": status,
            "already_responded": True,
        }
    if accept:
        # The invitee is not a member yet; the column grants keep ``tenant`` immutable for am_app.
        rls._unchecked_context(conn, tenant=row.tenant, user=responder_sub)
        _set_actor(conn, responder_sub)
        try:
            with conn.begin_nested():
                conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.memberships (tenant, user_id, role, created_by)
                        VALUES (:team, :user_id, :role, :created_by)
                        """
                    ),
                    {
                        "team": row.tenant,
                        "user_id": responder_sub,
                        "role": row.role,
                        "created_by": row.invited_by,
                    },
                )
        except sa.exc.IntegrityError as exc:
            # Membership already exists (concurrent grant, or the invitee was
            # added by another path): same closed error as a missing invite.
            raise InviteNotFoundError(str(invite_uuid)) from exc
    return {
        "invite_id": str(invite_uuid),
        "tenant": row.tenant,
        "status": status,
        "already_responded": False,
    }


def revoke_invite(
    conn: sa.Connection, *, invite_id: str, actor_sub: str, team: str
) -> dict[str, Any]:
    """Cancel one pending invite — owner-only, one transaction.

    ``actor_sub`` must hold an owner membership for ``team``; anything else
    raises the closed :class:`TeamNotFoundError` (T2). A missing or non-open
    invite raises :class:`InviteNotFoundError`.
    """
    invite_uuid = _coerce_invite_id(invite_id)
    owner = conn.execute(
        text(
            f"""
            SELECT 1 FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id AND role = 'owner'
            """
        ),
        {"team": team, "user_id": actor_sub},
    ).first()
    if owner is None:
        raise TeamNotFoundError(team)
    row = conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.team_invites
            SET status = 'revoked', responded_at = now()
            WHERE id = :id AND tenant = :team AND status = 'pending'
              AND expires_at > now()
            RETURNING id
            """
        ),
        {"id": invite_uuid, "team": team},
    ).first()
    if row is None:
        raise InviteNotFoundError(str(invite_uuid))
    return {"invite_id": str(invite_uuid), "tenant": team, "status": "revoked"}


def list_invites_for_user(conn: sa.Connection, *, user_id: str) -> list[dict[str, Any]]:
    """The caller's own pending, unexpired invites, oldest first.

    Each carries the inviter's ``invited_by_email`` beside ``invited_by`` (the account
    id): the address of the inviter's account row, or ``None`` when it has none (I-048 b).
    """
    rows = conn.execute(
        text(
            f"""
            SELECT i.id, i.tenant, t.display_name, i.role, i.invited_by,
                   inviter.email AS invited_by_email,
                   i.created_at, i.expires_at
            FROM {SCHEMA}.team_invites i JOIN {SCHEMA}.teams t ON t.tenant = i.tenant
            LEFT JOIN {SCHEMA}.accounts inviter ON inviter.user_id = i.invited_by
            WHERE i.invitee_sub = :user_id AND i.status = 'pending' AND i.expires_at > now()
            ORDER BY i.created_at, i.id
            """
        ),
        {"user_id": user_id},
    ).all()
    return [
        {
            "invite_id": str(r.id),
            "team_id": r.tenant,
            "team_name": r.display_name,
            "role": r.role,
            "invited_by": r.invited_by,
            "invited_by_email": r.invited_by_email,
            "created_at": r.created_at,
            "expires_at": r.expires_at,
        }
        for r in rows
    ]


def list_team_invites(
    conn: sa.Connection, *, team_id: str, actor: str, include_closed: bool = False
) -> list[dict[str, Any]]:
    """A team's invites for its owner: open ones, or every one with ``include_closed``.

    Each carries the invitee's ``email``: the address of their account row, or ``None``
    when it has none (I-048 b). Only the owner may read the list, so only the owner
    reads these addresses.
    A member raises :class:`OwnerRequiredError`; a non-member (or unknown team)
    the closed :class:`TeamNotFoundError` (T2).
    """
    role = conn.execute(
        text(f"SELECT role FROM {SCHEMA}.memberships WHERE tenant = :team AND user_id = :u"),
        {"team": team_id, "u": actor},
    ).scalar()
    if role is None:
        raise TeamNotFoundError(team_id)
    if role != "owner":
        raise OwnerRequiredError(team_id, actor)
    open_only = "" if include_closed else "AND i.status = 'pending' AND i.expires_at > now()"
    rows = conn.execute(
        text(
            f"""
            SELECT i.id, i.invitee_sub, invitee.email, i.role, i.invited_by, i.status,
                   i.created_at, i.expires_at
            FROM {SCHEMA}.team_invites i
            LEFT JOIN {SCHEMA}.accounts invitee ON invitee.user_id = i.invitee_sub
            WHERE i.tenant = :team {open_only}
            ORDER BY i.created_at, i.id
            """
        ),
        {"team": team_id},
    ).all()
    return [
        {
            "invite_id": str(r.id),
            "user_id": r.invitee_sub,
            "email": r.email,
            "role": r.role,
            "invited_by": r.invited_by,
            "status": r.status,
            "created_at": r.created_at,
            "expires_at": r.expires_at,
        }
        for r in rows
    ]
