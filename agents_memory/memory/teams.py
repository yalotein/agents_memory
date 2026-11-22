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

from . import accounts, rls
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


class OwnerRequiredError(Exception):
    """The caller is a member but the action needs the owner role (403 OWNER_REQUIRED)."""

    def __init__(self, team: str, user_id: str) -> None:
        super().__init__(f"owner role required: {user_id} (team {team})")
        self.team = team
        self.user_id = user_id


class UserNotFoundError(Exception):
    """No active or pending account for ``user_id`` (0014); disabled counts as missing."""

    def __init__(self, user_id: str) -> None:
        super().__init__(f"account not found: {user_id}")
        self.user_id = user_id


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
        text(f"SELECT 1 FROM {SCHEMA}.teams WHERE tenant = :team AND archived_at IS NULL"),
        {"team": team},
    ).first()
    if row is None:
        raise TeamNotFoundError(team)


def create_team(
    conn: sa.Connection, *, display_name: str | None, created_by: str, tenant: str | None = None
) -> dict[str, Any]:
    """Insert a team plus the creator's owner membership — one transaction.

    The team id is ``'team_' + uuid4().hex`` (the 0005 CHECK shape), which
    keeps team ids unguessable, non-colliding with account ids, and
    self-describing (design §4.1). ``tenant`` supplies a precomputed id of the
    same shape (the HTTP ``Idempotency-Key`` derivation).
    """
    if tenant is not None and not TEAM_ID_RE.match(tenant):
        raise ValueError("tenant must look like 'team_' + 32 lowercase hex chars")
    team = tenant or f"team_{uuid.uuid4().hex}"
    # The new team has no membership yet, so the checked context would refuse it.
    rls._unchecked_context(conn, tenant=team, user=created_by)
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
    """List every live (not archived) team with its membership count.

    Used only over the owner DSN (``teams list --local``): under RLS am_app sees no team here.
    """
    rows = conn.execute(
        text(
            f"""
            SELECT t.tenant, t.display_name, t.created_by, t.created_at,
                   COUNT(m.user_id) AS member_count
            FROM {SCHEMA}.teams t
            LEFT JOIN {SCHEMA}.memberships m ON m.tenant = t.tenant
            WHERE t.archived_at IS NULL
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

    Raises :class:`TeamNotFoundError` for an unknown team,
    :class:`UserNotFoundError` unless ``user_id`` has an active or pending
    account, and :class:`MembershipExistsError` when the membership is
    already present.
    """
    _assert_team_exists(conn, team)
    if not accounts.exists(conn, user_id):
        raise UserNotFoundError(user_id)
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


def remove_member(
    conn: sa.Connection, *, team: str, user_id: str, actor: str
) -> dict[str, Any]:
    """Delete one membership, refusing to remove the team's last owner (T12).

    The target row's role and the owner count are read on the same connection
    as the DELETE, so the last-owner guard is evaluated against the same view
    of the table the deletion sees. ``actor`` is recorded in the 0006 audit
    trail. The member's active team keys are revoked in the same transaction
    and counted in the returned ``keys_revoked``. Raises :class:`TeamNotFoundError`,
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
    # IX-DOMA-02: the removed member's team keys die in the same transaction.
    # Only status/revoked_at/revoked_reason change, so the 0005 tenant/user_id trigger stays quiet.
    revoked = conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.api_keys
            SET status = 'revoked', revoked_at = now(), revoked_reason = 'membership_removed'
            WHERE tenant = :team AND user_id = :user_id AND status = 'active'
            """
        ),
        {"team": team, "user_id": user_id},
    ).rowcount
    return {"removed": True, "keys_revoked": revoked}


def assert_membership(conn: sa.Connection, *, team: str, user_id: str) -> None:
    """Assert ``memberships(team, user_id)`` exists; raise the closed
    ``WORKSPACE_NOT_AVAILABLE`` envelope otherwise (design §4.3, T2).

    Deliberately carries no distinguishing detail: an unknown team and a
    known-team non-member produce byte-identical failures, so the mint path
    leaks no team existence.

    The one membership check. Callers: ``server_auth.KeyResolver._assert_membership``
    (every shared-scope resolve), the ``/provision-key`` team mint in
    ``app_routes_keys``, and the ``/teams/{tenant}/members`` listing in
    ``app_routes_teams``.
    """
    # Definer lookup: runs before a team context exists, so RLS would hide the row.
    member = conn.execute(
        text(f"SELECT {SCHEMA}.am_is_member(:team, :user_id)"),
        {"team": team, "user_id": user_id},
    ).scalar()
    if not member:
        raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)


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
            WHERE m.user_id = :user_id AND t.archived_at IS NULL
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


# Invite verbs live in team_invites; re-exported lazily (PEP 562) for routes,
# CLI and tests, so importing either module first never hits a circular import.
_INVITE_NAMES = frozenset(
    {"InviteExistsError", "InviteNotFoundError", "create_invite", "respond_invite", "revoke_invite"}
)


def __getattr__(name: str) -> Any:
    if name in _INVITE_NAMES:
        from . import team_invites

        return getattr(team_invites, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
