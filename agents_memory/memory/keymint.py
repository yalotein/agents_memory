"""Shared key-minting helper for the agents_memory wedge.

This module owns the ONLY code paths that INSERT rows into
``agents_memory.api_keys``.  It is used by:

* the memory service's HTTP ``/provision-key`` endpoint (one-tap login), and
* the admin ``am keys mint`` CLI.

Keeping the INSERT logic in one place guarantees that every key is created
with the same hashing, prefix, and schema contract.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from agents_memory.auth.apikey import generate_key

from . import accounts
from .errors import MemoryError, MemoryErrorCode

SCHEMA = "agents_memory"

# Hard cap on active keys (provisioned + team origins) per account.
# Guards against a misbehaving client (or a stolen session) runaway-minting keys
# and bloating the api_keys table. 10 is enough for legitimate rotation patterns
# across hosts/agents/teams; tune per-tenant via a config table later if needed.
MAX_ACTIVE_KEYS_PER_SUB = 10


class KeyLimitExceeded(Exception):
    """Raised when a user has hit the active-key cap and must revoke one first."""


def mint_key(
    conn: sa.Connection,
    *,
    sub: str,
    tenant: str,
    user: str,
    label: str | None = None,
    host: str | None = None,
    agent_id: str | None = None,
    tenant_origin: str = "provisioned",
    expires_at: datetime | None = None,
) -> tuple[str, str]:
    """Insert a new ``sk_am_`` key and return ``(plaintext, key_id)``.

    The plaintext is shown to the caller exactly once; only ``key_hash`` is
    stored.  ``sub`` records the account that provisioned the key.
    ``agent_id`` is stored in the label column for audit (e.g. "claude-code"),
    never in the scope isolation fields.  ``tenant_origin`` distinguishes
    personal provisioned keys ('provisioned', the default) from team keys
    ('team'); the 0005 trigger enforces the matching membership for team keys.
    ``expires_at`` (0020) ends the key at that time; ``None`` never expires.

    Raises ``KeyLimitExceeded`` if the caller already has
    :data:`MAX_ACTIVE_KEYS_PER_SUB` active keys across both origins, and
    ``accounts.AccountDisabled`` for a disabled account.
    """
    active_count = conn.execute(
        text(
            f"""
            SELECT COUNT(*) FROM {SCHEMA}.api_keys
            WHERE sub = :sub AND tenant_origin IN ('provisioned', 'team')
              AND status = 'active' AND (expires_at IS NULL OR expires_at > now())
            """
        ),
        {"sub": sub},
    ).scalar_one()
    if active_count >= MAX_ACTIVE_KEYS_PER_SUB:
        raise KeyLimitExceeded(
            f"user {sub} already has {active_count} active keys "
            f"(cap {MAX_ACTIVE_KEYS_PER_SUB}); revoke one before provisioning another"
        )

    # Every key holder has an account row (the invariant the 0014 backfill establishes).
    accounts.ensure_pending(conn, user)
    if not accounts.exists(conn, user):  # disabled: a still-valid legacy JWT must not re-mint
        raise accounts.AccountDisabled()
    plaintext, key_hash = generate_key("sk_am_")
    label_value = label or (agent_id if agent_id else None)
    key_id = str(uuid.uuid4())
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.api_keys
                (id, key_hash, tenant, user_id, sub, label, host, status, tenant_origin, expires_at)
            VALUES
                (:id, :key_hash, :tenant, :user_id, :sub, :label, :host, 'active', :tenant_origin, :expires_at)
            """
        ),
        {
            "id": key_id,
            "key_hash": key_hash,
            "tenant": tenant,
            "user_id": user,
            "sub": sub,
            "label": label_value,
            "host": host,
            "tenant_origin": tenant_origin,
            "expires_at": expires_at,
        },
    )
    return plaintext, key_id


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def revoke_key(conn: sa.Connection, key_id: str, sub: str, *, reason: str = "user") -> bool:
    """Revoke a provisioned or team key, scoping the UPDATE to the owner's ``sub``.

    Returns ``True`` if a row was updated.  Legacy keys (tenant_origin='legacy')
    are ignored because they have no ``sub`` to scope against; revoke them by
    direct admin SQL instead. ``reason`` is one of the 0014 ``revoked_reason`` values.
    """
    if not _is_uuid(key_id):  # api_keys.id is uuid; a malformed id is simply not the caller's key
        return False
    result = conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.api_keys
            SET status = 'revoked', revoked_at = now(), revoked_reason = :reason
            WHERE id = :key_id
              AND sub = :sub
              AND tenant_origin IN ('provisioned', 'team')
              AND status = 'active'
            """
        ),
        {"key_id": key_id, "sub": sub, "reason": reason},
    )
    return result.rowcount > 0


def rotate_key(conn: sa.Connection, *, key_id: str, sub: str) -> tuple[dict, str]:
    """Replace an active key with a new one of the same label, host, pin and expiry; one transaction.

    The old row is revoked with ``revoked_reason='rotated'`` first, so the swap never
    trips the active-key cap. Returns ``({key_id, label, pinned_workspace_id, replaces},
    plaintext)``; a key that is unknown, not the caller's or not active is
    ``NOT_FOUND``. A pinned key whose membership is gone fails in the 0005 trigger.
    """
    if not _is_uuid(key_id):
        raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "key"})
    old = conn.execute(
        text(
            f"""
            SELECT tenant, user_id, label, host, tenant_origin, expires_at FROM {SCHEMA}.api_keys
            WHERE id = :key_id AND sub = :sub AND tenant_origin IN ('provisioned', 'team')
              AND status = 'active' AND (expires_at IS NULL OR expires_at > now())
            FOR UPDATE
            """
        ),
        {"key_id": key_id, "sub": sub},
    ).first()
    if old is None or not revoke_key(conn, key_id, sub, reason="rotated"):
        raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "key"})
    plaintext, new_id = mint_key(
        conn,
        sub=sub,
        tenant=old.tenant,
        user=old.user_id,
        label=old.label,
        host=old.host,
        tenant_origin=old.tenant_origin,
        expires_at=old.expires_at,
    )
    pinned = old.tenant if old.tenant_origin == "team" else None
    return {
        "key_id": new_id,
        "label": old.label,
        "pinned_workspace_id": pinned,
        "replaces": key_id,
    }, plaintext


def list_keys(
    conn: sa.Connection,
    sub: str,
    *,
    include_revoked: bool = False,
    limit: int = 500,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Return the caller's provisioned and team keys (no plaintext — metadata only), newest first.

    One page of at most ``limit`` rows from ``offset``. ``pinned_workspace_id``
    is the team of a pinned (team-origin) key and ``None`` for a personal key. An active key
    past ``expires_at`` is listed with status ``expired`` (and only with ``include_revoked``).
    """
    conditions = ["sub = :sub", "tenant_origin IN ('provisioned', 'team')"]
    if not include_revoked:
        conditions.append("status = 'active' AND (expires_at IS NULL OR expires_at > now())")
    where_clause = " AND ".join(conditions)
    rows = conn.execute(
        text(
            f"""
            SELECT id, tenant, tenant_origin, label, host, created_at, revoked_at, revoked_reason, expires_at,
                   CASE WHEN status = 'active' AND expires_at <= now() THEN 'expired' ELSE status END AS status
            FROM {SCHEMA}.api_keys
            WHERE {where_clause}
            ORDER BY created_at DESC, id
            LIMIT :limit OFFSET :offset
            """
        ),
        {"sub": sub, "limit": limit, "offset": offset},
    ).all()
    return [
        {
            "key_id": str(r.id),
            "label": r.label,
            "host": r.host,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
            "revoked_reason": r.revoked_reason,
            "expires_at": r.expires_at.isoformat() if r.expires_at else None,
            "pinned_workspace_id": r.tenant if r.tenant_origin == "team" else None,
        }
        for r in rows
    ]
