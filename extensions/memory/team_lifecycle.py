"""Self-service membership lifecycle: leave a team, transfer ownership (IX-DOMA-03).

Both verbs run on the caller's connection, so every statement of one verb commits
or rolls back together. A caller who is not a member of the team gets the closed
:class:`~extensions.memory.teams.TeamNotFoundError` (T2): "no such team" and
"not a member" stay indistinguishable.
"""

from __future__ import annotations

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
