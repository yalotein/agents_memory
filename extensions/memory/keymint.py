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
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from extensions.auth.apikey import generate_key

from . import accounts

SCHEMA = "agents_memory"

# Hard cap on active keys (provisioned + team origins) per Supabase identity.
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
) -> tuple[str, str]:
    """Insert a new ``sk_am_`` key and return ``(plaintext, key_id)``.

    The plaintext is shown to the caller exactly once; only ``key_hash`` is
    stored.  ``sub`` records the Supabase identity that provisioned the key.
    ``agent_id`` is stored in the label column for audit (e.g. "claude-code"),
    never in the scope isolation fields.  ``tenant_origin`` distinguishes
    personal provisioned keys ('provisioned', the default) from team keys
    ('team'); the 0005 trigger enforces the matching membership for team keys.

    Raises ``KeyLimitExceeded`` if the caller already has
    :data:`MAX_ACTIVE_KEYS_PER_SUB` active keys across both origins, and
    ``accounts.AccountDisabled`` for a disabled account.
    """
    active_count = conn.execute(
        text(
            f"""
            SELECT COUNT(*) FROM {SCHEMA}.api_keys
            WHERE sub = :sub AND tenant_origin IN ('provisioned', 'team')
              AND status = 'active'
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
                (id, key_hash, tenant, user_id, sub, label, host, status, tenant_origin)
            VALUES
                (:id, :key_hash, :tenant, :user_id, :sub, :label, :host, 'active', :tenant_origin)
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
        },
    )
    return plaintext, key_id


def revoke_key(conn: sa.Connection, key_id: str, sub: str) -> bool:
    """Revoke a provisioned or team key, scoping the UPDATE to the owner's ``sub``.

    Returns ``True`` if a row was updated.  Legacy keys (tenant_origin='legacy')
    are ignored because they have no ``sub`` to scope against; revoke them by
    direct admin SQL instead.
    """
    result = conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.api_keys
            SET status = 'revoked', revoked_at = now(), revoked_reason = 'user'
            WHERE id = :key_id
              AND sub = :sub
              AND tenant_origin IN ('provisioned', 'team')
              AND status = 'active'
            """
        ),
        {"key_id": key_id, "sub": sub},
    )
    return result.rowcount > 0


def list_keys(
    conn: sa.Connection,
    sub: str,
    *,
    include_revoked: bool = False,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Return the caller's provisioned and team keys (no plaintext — metadata only).

    Capped at ``limit`` most-recent rows so a runaway provisioner cannot
    force unbounded memory/network cost. The default of 500 comfortably covers
    legitimate rotation patterns; callers who need more can page.
    """
    conditions = ["sub = :sub", "tenant_origin IN ('provisioned', 'team')"]
    if not include_revoked:
        conditions.append("status = 'active'")
    where_clause = " AND ".join(conditions)
    rows = conn.execute(
        text(
            f"""
            SELECT id, tenant, user_id, label, host, status, created_at, revoked_at, revoked_reason
            FROM {SCHEMA}.api_keys
            WHERE {where_clause}
            ORDER BY created_at DESC
            LIMIT :limit
            """
        ),
        {"sub": sub, "limit": limit},
    ).all()
    return [
        {
            "key_id": str(r.id),
            "tenant": r.tenant,
            "user_id": r.user_id,
            "label": r.label,
            "host": r.host,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
            "revoked_reason": r.revoked_reason,
        }
        for r in rows
    ]
