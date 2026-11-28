"""Team retention policy: validation, read and owner-gated write (split from retention.py)."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from . import teams
from .db import SCHEMA
from .errors import MemoryError, MemoryErrorCode, ValidationError


class RetentionError(MemoryError):
    """Base class for retention-policy errors (the closed envelope)."""


class TeamRetentionNotFound(RetentionError):
    """Closed ``WORKSPACE_NOT_AVAILABLE``: the team does not exist OR the actor
    is not an owner.

    The two are deliberately indistinguishable (design T2) — a non-member
    learns nothing about the team's existence. The message matches the
    resolver/mint-time closed envelope byte-for-byte.
    """

    code = MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


def _validate_team(team: str) -> str:
    if not team or not teams.TEAM_ID_RE.match(team):
        raise ValidationError(
            "team must look like 'team_' + 32 lowercase hex chars",
            details={"field": "team"},
        )
    return team


def _validate_days(days: Any, field: str = "days") -> int:
    try:
        days_int = int(days)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"{field} must be a positive integer",
            details={"field": field},
        ) from exc
    if days_int <= 0:
        raise ValidationError(
            f"{field} must be a positive integer",
            details={"field": field},
        )
    return days_int


def get_team_retention(conn: sa.Connection, *, team: str, actor: str) -> dict[str, Any]:
    """Read the policy only after verifying current membership on the same connection."""
    from .teams import assert_membership

    assert_membership(conn, team=team, user_id=actor)
    days, document_days, _ = _fetch_policy(conn, team)
    return {"team": team, "retention_days": days, "document_retention_days": document_days}


def set_team_retention(
    conn: sa.Connection,
    *,
    team: str,
    days: Any,
    actor: str,
    document_days: Any = None,
) -> dict[str, Any]:
    """Insert or update the team's retention policy (owner-gated).

    ``actor`` must hold an OWNER membership for the team — the role is read
    on the SAME connection/transaction as the upsert (design §4.6: resolve-
    time data is never trusted), so a demote mid-request cannot slip in.
    A missing team, a non-owner membership, and no membership at all all
    raise the same closed :class:`TeamRetentionNotFound` (T2).

    ``document_days`` opts team corpus documents into purging; ``None``
    keeps documents. Returns ``{team, retention_days,
    document_retention_days, set_by}``.
    """
    _validate_team(team)
    days_int = _validate_days(days)
    document_days_int = (
        None if document_days is None else _validate_days(document_days, "document_days")
    )

    owner = conn.execute(
        text(
            f"""
            SELECT t.tenant
            FROM {SCHEMA}.teams t
            JOIN {SCHEMA}.memberships m
              ON m.tenant = t.tenant
             AND m.user_id = :actor
             AND m.role = 'owner'
            WHERE t.tenant = :team
            """
        ),
        {"team": team, "actor": actor},
    ).first()
    if owner is None:
        # Closed envelope: identical for "no such team" and "not an owner".
        raise TeamRetentionNotFound()

    # The 0008 CHECK (retention_days > 0) is the database backstop; the
    # trigger bumps updated_at on the UPDATE arm. set_by is stamped from the
    # gated actor — never from caller-supplied row data.
    row = conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.team_policies
                (tenant, retention_days, document_retention_days, set_by)
            VALUES (:team, :days, :document_days, :actor)
            ON CONFLICT (tenant) DO UPDATE
            SET retention_days = EXCLUDED.retention_days,
                document_retention_days = EXCLUDED.document_retention_days,
                set_by = EXCLUDED.set_by
            RETURNING tenant, retention_days, document_retention_days, set_by
            """
        ),
        {"team": team, "days": days_int, "document_days": document_days_int, "actor": actor},
    ).one()
    return {
        "team": str(row.tenant),
        "retention_days": int(row.retention_days),
        "document_retention_days": row.document_retention_days,
        "set_by": row.set_by,
    }


def _fetch_policy(conn: sa.Connection, team: str) -> tuple[int | None, int | None, bool]:
    """``(retention_days, document_retention_days, archived)``; no policy gives ``None`` days."""
    row = conn.execute(
        text(
            f"""
            SELECT p.retention_days, p.document_retention_days, t.archived_at IS NOT NULL
            FROM {SCHEMA}.team_policies p
            LEFT JOIN {SCHEMA}.teams t ON t.tenant = p.tenant
            WHERE p.tenant = :team
            """
        ),
        {"team": team},
    ).first()
    if row is None:
        return None, None, False
    return int(row[0]), (int(row[1]) if row[1] is not None else None), bool(row[2])
