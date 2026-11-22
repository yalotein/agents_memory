"""Self-service membership lifecycle: leave a team, transfer ownership
(IX-DOMA-03) and archive a team (P3-8, CRIT-06).

Both verbs run on the caller's connection, so every statement of one verb commits
or rolls back together. A caller who is not a member of the team gets the closed
:class:`~agents_memory.memory.teams.TeamNotFoundError` (T2): "no such team" and
"not a member" stay indistinguishable.
"""

from __future__ import annotations

import unicodedata
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from .errors import ValidationError
from .teams import (
    SCHEMA,
    MembershipNotFoundError,
    OwnerRequiredError,
    TeamNotFoundError,
    _assert_team_exists,
    _set_actor,
    remove_member,
)


def leave_team(conn: sa.Connection, *, team: str, user_id: str) -> dict[str, Any]:
    """Remove the caller's own membership and revoke their team keys.

    Reuses :func:`teams.remove_member`, so the last owner gets ``LastOwnerError``
    and the key revocation is recorded as ``membership_removed``.
    """
    try:
        out = remove_member(conn, team=team, user_id=user_id, actor=user_id)
    except MembershipNotFoundError:
        raise TeamNotFoundError(team) from None
    return {"team_id": team, "user_id": user_id, "keys_revoked": out["keys_revoked"]}


def transfer_ownership(
    conn: sa.Connection, *, team: str, from_user: str, to_user: str
) -> dict[str, Any]:
    """Hand the owner role from ``from_user`` to ``to_user`` atomically.

    Both membership rows are locked ``FOR UPDATE`` before the role checks, so a
    concurrent demote or removal cannot interleave. Raises
    :class:`TeamNotFoundError` (unknown team or ``from_user`` not a member),
    :class:`OwnerRequiredError` (``from_user`` is only a member),
    :class:`ValidationError` (``to_user == from_user``) and
    :class:`MembershipNotFoundError` (``to_user`` not a member).
    """
    _assert_team_exists(conn, team)
    rows = conn.execute(
        text(
            f"""
            SELECT user_id, role FROM {SCHEMA}.memberships
            WHERE tenant = :team AND user_id IN (:from_user, :to_user)
            ORDER BY user_id
            FOR UPDATE
            """
        ),
        {"team": team, "from_user": from_user, "to_user": to_user},
    ).all()
    roles = {r.user_id: r.role for r in rows}
    if from_user not in roles:
        raise TeamNotFoundError(team)
    if roles[from_user] != "owner":
        raise OwnerRequiredError(team, from_user)
    if to_user == from_user:
        raise ValidationError("cannot transfer ownership to yourself")
    if to_user not in roles:
        raise MembershipNotFoundError(team, to_user)
    _set_actor(conn, from_user)
    for user, role in ((to_user, "owner"), (from_user, "member")):
        conn.execute(
            text(
                f"""
                UPDATE {SCHEMA}.memberships SET role = :role
                WHERE tenant = :team AND user_id = :user_id
                """
            ),
            {"team": team, "user_id": user, "role": role},
        )
    return {"team_id": team, "owner": to_user, "previous_owner": from_user}


# ASCII whitespace plus the ideographic space (U+3000) a CJK keyboard types.
_CONFIRM_STRIP = " \t\n\r\f\v\u3000"


def normalize_confirm_name(value: str) -> str:
    """NFC-normalize and strip surrounding whitespace; nothing else is forgiven."""
    return unicodedata.normalize("NFC", value or "").strip(_CONFIRM_STRIP)


def archive_team(
    conn: sa.Connection, *, team_id: str, confirm_name: str, by: str
) -> dict[str, Any]:
    """Archive a team now; the next retention run purges its data.

    Owner-only, confirmed by typing the team name (or id). In one transaction:
    stamp ``archived_at``, revoke every active team key (``team_deleted``) and
    pending invite, delete every membership (the 0006 trigger audits each), and
    set a 1-day memory and document retention policy. Raises
    :class:`TeamNotFoundError` (unknown or archived team, or not a member),
    :class:`OwnerRequiredError` and ``ValidationError`` (name mismatch).
    """
    team = conn.execute(
        text(
            f"SELECT display_name FROM {SCHEMA}.teams"
            " WHERE tenant = :t AND archived_at IS NULL FOR UPDATE"
        ),
        {"t": team_id},
    ).first()
    if team is None:
        raise TeamNotFoundError(team_id)
    role = conn.execute(
        text(f"SELECT role FROM {SCHEMA}.memberships WHERE tenant = :t AND user_id = :u FOR SHARE"),
        {"t": team_id, "u": by},
    ).scalar_one_or_none()
    if role is None:
        raise TeamNotFoundError(team_id)
    if role != "owner":
        raise OwnerRequiredError(team_id, by)
    typed = normalize_confirm_name(confirm_name)
    if typed not in (normalize_confirm_name(team.display_name or ""), team_id):
        raise ValidationError(
            "confirm_name must match the team name", details={"field": "confirm_name"}
        )
    params = {"t": team_id, "by": by}
    archived_at = conn.execute(
        text(
            f"UPDATE {SCHEMA}.teams SET archived_at = now(), archived_by = :by"
            " WHERE tenant = :t RETURNING archived_at"
        ),
        params,
    ).scalar_one()
    revoked_keys = conn.execute(
        text(
            f"UPDATE {SCHEMA}.api_keys SET status = 'revoked', revoked_at = now(),"
            " revoked_reason = 'team_deleted' WHERE tenant = :t AND status = 'active'"
        ),
        params,
    ).rowcount
    revoked_invites = conn.execute(
        text(
            f"UPDATE {SCHEMA}.team_invites SET status = 'revoked', responded_at = now()"
            " WHERE tenant = :t AND status = 'pending'"
        ),
        params,
    ).rowcount
    _set_actor(conn, by)
    removed = conn.execute(
        text(f"DELETE FROM {SCHEMA}.memberships WHERE tenant = :t"), params
    ).rowcount
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.team_policies
                (tenant, retention_days, document_retention_days, set_by)
            VALUES (:t, 1, 1, :by)
            ON CONFLICT (tenant) DO UPDATE
            SET retention_days = 1, document_retention_days = 1, set_by = EXCLUDED.set_by
            """
        ),
        params,
    )
    return {
        "team_id": team_id,
        "archived": True,
        "archived_at": archived_at.isoformat(),
        "revoked_keys": revoked_keys,
        "revoked_invites": revoked_invites,
        "removed_members": removed,
        "retention_days": 1,
        "document_retention_days": 1,
    }
