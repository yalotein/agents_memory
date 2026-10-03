"""Team admin SQL for the local-DSN ``am teams`` verbs (M1 stream E).

The ``keymint``-shaped counterpart for the 0005 team tables
(design §4.2): plain SQLAlchemy functions over a connection, raising small
domain exceptions the CLI maps onto closed envelopes. Every mutating function
assumes the connection is the admin (local-DSN) connection — the CLI's
``_local_store`` — so all statements of one verb commit or roll back together.

Security notes (design §5):

* T12 — ``remove_member`` refuses to delete the team's last *owner* and
  ``change_role`` refuses to demote them: the owner count is read on the same
  connection/transaction as the mutation, so the guard cannot race a
  concurrent demote.
* Audit (0006) — every membership mutation stamps the ``am.actor_sub`` GUC on
  the same connection before writing (:func:`_set_actor`); the
  ``memberships_audit`` trigger is the ONLY writer to ``membership_events``,
  so exactly one audit row lands per mutation and out-of-band SQL still gets
  a backstop row (actor NULL, or ``created_by`` for grants).
* T2 — ``assert_membership`` (the mint-time grant check behind
  ``am keys mint --team``) raises the *same* ``NOT_FOUND`` envelope the
  ``KeyResolver`` membership exchange raises, with no distinguishing detail —
  "no such team" and "not a member" are indistinguishable.
* T2 (invites, 0007) — :func:`respond_invite` and :func:`revoke_invite`
  failures collapse to ONE closed :class:`InviteNotFoundError`: a missing
  invite, a non-invitee responder, a double-accept, an accept-after-decline
  or -revoke, and a membership collision on accept are deliberately
  indistinguishable. An unaccepted invite writes NO membership and NO
  membership_events row — the grant exists only once the invitee accepts and
  the 0006 trigger fires on the membership INSERT (actor stamped from the
  GUC: the performer, i.e. the invitee; ``created_by`` records the inviter).
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from .errors import MemoryError, MemoryErrorCode

SCHEMA = "agents_memory"

# Strict team id shape — the same pattern the 0005 CHECK constraint enforces
# in the database (kept as a regex, not LIKE/ESCAPE, per the migration notes).
TEAM_ID_RE = re.compile(r"^team_[0-9a-f]{32}$")

# Membership roles — mirrored by the 0005 CHECK constraint on memberships.role.
ROLES = ("owner", "member")


class TeamNotFoundError(Exception):
    """No ``agents_memory.teams`` row for the requested team id."""

    def __init__(self, team: str) -> None:
        super().__init__(f"team not found: {team}")
        self.team = team


class MembershipNotFoundError(Exception):
    """No ``agents_memory.memberships`` row for (team, user_id)."""

    def __init__(self, team: str, user_id: str) -> None:
        super().__init__(f"no membership for {user_id} in team {team}")
        self.team = team
        self.user_id = user_id


class MembershipExistsError(Exception):
    """The (team, user_id) membership row already exists."""

    def __init__(self, team: str, user_id: str) -> None:
        super().__init__(f"{user_id} is already a member of team {team}")
        self.team = team
        self.user_id = user_id


class LastOwnerError(Exception):
    """T12: removing (or demoting) the team's last owner is rejected."""

    def __init__(self, team: str, user_id: str) -> None:
        super().__init__(
            f"cannot remove the team's last owner: {user_id} (team {team})"
        )
        self.team = team
        self.user_id = user_id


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


def _set_actor(conn: sa.Connection, actor: str) -> None:
    """Stamp the audit actor on this connection before a membership mutation.

    ``set_config(name, value, is_local=true)`` is the bind-parameter-safe form
    of ``SET LOCAL`` — a plain ``SET LOCAL name = :param`` does not accept
    bind params. The 0006 ``memberships_audit`` trigger reads
    ``am.actor_sub``; the setting is transaction-local, so it can never leak
    into another verb's transaction on a pooled connection.
    """
    conn.execute(
        text("SELECT set_config('am.actor_sub', :actor, true)"),
        {"actor": actor},
    )


def _assert_team_exists(conn: sa.Connection, team: str) -> None:
    row = conn.execute(
        text(f"SELECT 1 FROM {SCHEMA}.teams WHERE tenant = :team"),
        {"team": team},
    ).first()
    if row is None:
        raise TeamNotFoundError(team)


def create_team(
    conn: sa.Connection, *, display_name: str | None, created_by: str
) -> dict[str, Any]:
    """Insert a team plus the creator's owner membership — one transaction.

    The team id is ``'team_' + uuid4().hex`` (the 0005 CHECK shape), which
    keeps team ids unguessable, non-colliding with GoTrue UUID subs, and
    self-describing (design §4.1).
    """
    team = f"team_{uuid.uuid4().hex}"
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.teams (tenant, display_name, created_by)
            VALUES (:team, :display_name, :created_by)
            """
        ),
        {"team": team, "display_name": display_name, "created_by": created_by},
    )
    _set_actor(conn, created_by)
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.memberships (tenant, user_id, role, created_by)
            VALUES (:team, :user_id, 'owner', :created_by)
            """
        ),
        {"team": team, "user_id": created_by, "created_by": created_by},
    )
    return {"tenant": team, "display_name": display_name, "created_by": created_by}


def list_teams(conn: sa.Connection) -> list[dict[str, Any]]:
    """List every team with its live membership count."""
    rows = conn.execute(
        text(
            f"""
            SELECT t.tenant, t.display_name, t.created_by, t.created_at,
                   COUNT(m.user_id) AS member_count
            FROM {SCHEMA}.teams t
            LEFT JOIN {SCHEMA}.memberships m ON m.tenant = t.tenant
            GROUP BY t.tenant, t.display_name, t.created_by, t.created_at
            ORDER BY t.created_at, t.tenant
            """
        )
    ).all()
    return [
        {
            "tenant": row.tenant,
            "display_name": row.display_name,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "member_count": int(row.member_count),
        }
        for row in rows
    ]


def list_members(conn: sa.Connection, team: str) -> list[dict[str, Any]]:
    """List the memberships of one team (creation order).

    Raises :class:`TeamNotFoundError` for an unknown team so the CLI can map
    it to a clean ``NOT_FOUND`` instead of surfacing a driver error.
    """
    _assert_team_exists(conn, team)
    rows = conn.execute(
        text(
            f"""
            SELECT user_id, role, created_by, created_at
            FROM {SCHEMA}.memberships
            WHERE tenant = :team
            ORDER BY created_at, user_id
            """
        ),
        {"team": team},
    ).all()
    return [
        {
            "user_id": row.user_id,
            "role": row.role,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


def add_member(
    conn: sa.Connection,
    *,
    team: str,
    user_id: str,
    role: str = "member",
    created_by: str,
) -> dict[str, Any]:
    """Grant a membership (``role`` ∈ {owner, member}; default ``member``).

    Raises :class:`TeamNotFoundError` for an unknown team and
    :class:`MembershipExistsError` when the membership is already present.
    """
    _assert_team_exists(conn, team)
    existing = conn.execute(
        text(
            f"""
            SELECT 1 FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id
            """
        ),
        {"team": team, "user_id": user_id},
    ).first()
    if existing is not None:
        raise MembershipExistsError(team, user_id)
    _set_actor(conn, created_by)
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.memberships (tenant, user_id, role, created_by)
            VALUES (:team, :user_id, :role, :created_by)
            """
        ),
        {"team": team, "user_id": user_id, "role": role, "created_by": created_by},
    )
    return {"tenant": team, "user_id": user_id, "role": role}


def change_role(
    conn: sa.Connection, *, team: str, user_id: str, role: str, actor: str
) -> dict[str, Any]:
    """Change a membership's role (``role`` ∈ {owner, member}).

    Demoting the team's last owner is rejected with :class:`LastOwnerError`
    (T12) — the owner count is read on the same connection/transaction as the
    UPDATE, mirroring ``remove_member``'s guard. Raises
    :class:`TeamNotFoundError` for an unknown team,
    :class:`MembershipNotFoundError` for a non-member, and ``ValueError`` for
    a role outside :data:`ROLES`.
    """
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}, got {role!r}")
    _assert_team_exists(conn, team)
    target = conn.execute(
        text(
            f"""
            SELECT role FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id
            """
        ),
        {"team": team, "user_id": user_id},
    ).first()
    if target is None:
        raise MembershipNotFoundError(team, user_id)
    if target.role == "owner" and role == "member":
        owner_count = conn.execute(
            text(
                f"""
                SELECT COUNT(*) FROM {SCHEMA}.memberships
                WHERE tenant = :team AND role = 'owner'
                """
            ),
            {"team": team},
        ).scalar_one()
        if int(owner_count) <= 1:
            raise LastOwnerError(team, user_id)
    _set_actor(conn, actor)
    conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.memberships SET role = :role
            WHERE tenant = :team AND user_id = :user_id
            """
        ),
        {"team": team, "user_id": user_id, "role": role},
    )
    return {"tenant": team, "user_id": user_id, "role": role}


def remove_member(conn: sa.Connection, *, team: str, user_id: str, actor: str) -> None:
    """Delete one membership, refusing to remove the team's last owner (T12).

    The target row's role and the owner count are read on the same connection
    as the DELETE, so the last-owner guard is evaluated against the same view
    of the table the deletion sees. ``actor`` is recorded in the 0006 audit
    trail. Raises :class:`TeamNotFoundError`,
    :class:`MembershipNotFoundError`, or :class:`LastOwnerError`.
    """
    _assert_team_exists(conn, team)
    target = conn.execute(
        text(
            f"""
            SELECT role FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id
            """
        ),
        {"team": team, "user_id": user_id},
    ).first()
    if target is None:
        raise MembershipNotFoundError(team, user_id)
    if target.role == "owner":
        owner_count = conn.execute(
            text(
                f"""
                SELECT COUNT(*) FROM {SCHEMA}.memberships
                WHERE tenant = :team AND role = 'owner'
                """
            ),
            {"team": team},
        ).scalar_one()
        if int(owner_count) <= 1:
            raise LastOwnerError(team, user_id)
    _set_actor(conn, actor)
    conn.execute(
        text(
            f"""
            DELETE FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id
            """
        ),
        {"team": team, "user_id": user_id},
    )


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
    exists (the 0007 partial unique index is the backstop). No membership or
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
    :class:`InviteNotFoundError`. On accept the membership is created with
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
            RETURNING tenant, role, invited_by
            """
        ),
        {"status": status, "id": invite_uuid, "responder": responder_sub},
    ).first()
    if row is None:
        raise InviteNotFoundError(str(invite_uuid))
    if accept:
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
    return {"invite_id": str(invite_uuid), "tenant": row.tenant, "status": status}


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
            RETURNING id
            """
        ),
        {"id": invite_uuid, "team": team},
    ).first()
    if row is None:
        raise InviteNotFoundError(str(invite_uuid))
    return {"invite_id": str(invite_uuid), "tenant": team, "status": "revoked"}


def assert_membership(conn: sa.Connection, *, team: str, user_id: str) -> None:
    """Assert ``memberships(team, user_id)`` exists; raise the resolver's
    closed ``NOT_FOUND`` envelope otherwise (design §4.3, T2).

    Deliberately carries no distinguishing detail: an unknown team and a
    known-team non-member produce byte-identical failures, so the mint path
    leaks no team existence.
    """
    row = conn.execute(
        text(
            f"""
            SELECT 1 FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id = :user_id
            LIMIT 1
            """
        ),
        {"team": team, "user_id": user_id},
    ).first()
    if row is None:
        raise MemoryError(
            "no memory scope for this identity",
            code=MemoryErrorCode.NOT_FOUND,
        )


def list_teams_for_user(conn: sa.Connection, user_id: str) -> list[dict[str, Any]]:
    """List the teams one user belongs to, with their role (M3 ``list_my_teams``).

    The query is exactly ``WHERE m.user_id = :user_id`` joined to ``teams``
    for the display name — it returns only the caller's own rows, so it can
    never serve as a team-existence oracle (design §6, T2).
    """
    rows = conn.execute(
        text(
            f"""
            SELECT m.tenant, t.display_name, m.role
            FROM {SCHEMA}.memberships m
            JOIN {SCHEMA}.teams t ON t.tenant = m.tenant
            WHERE m.user_id = :user_id
            ORDER BY t.created_at, m.tenant
            """
        ),
        {"user_id": user_id},
    ).all()
    return [
        {
            "team_id": row.tenant,
            "display_name": row.display_name,
            "role": row.role,
        }
        for row in rows
    ]
