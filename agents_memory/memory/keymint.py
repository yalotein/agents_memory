"""Shared key-minting helper for the agents_memory wedge.

This module owns the ONLY code paths that INSERT rows into
``agents_memory.api_keys``.  It is used by:

* the memory service's HTTP ``/provision-key`` endpoint (one-tap login), and
* the admin ``am keys mint`` CLI.

Keeping the INSERT logic in one place guarantees that every key is created
with the same hashing, prefix, and schema contract.

A key's shape (0025, I-055): beside the hash, a row keeps the first characters and the last
four of the plaintext (:func:`key_shape`), enough to recognise a key on a page and never
enough to rebuild one. A row also keeps when the key was last used (:func:`mark_used`).
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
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

# A key's shape (0025): the characters of the plaintext a row may hold. The scheme prefix and
# four of the secret at the head, four at the tail; migration 0025's CHECK holds the columns to
# the same lengths.
KEY_PREFIX_CHARS = 10
KEY_LAST_CHARS = 4

# How long one stamp of a key's last use stands, for one key. The stamp is a write on the
# request path, so a row is written at most this often, and a process tries at most this often.
KEY_USE_INTERVAL_S = 300

# A stamp that finds its row held by another transaction gives up after this: the stamp is
# advisory, so the request goes on and the row is tried again after the interval.
KEY_USE_LOCK_TIMEOUT_MS = 1000


class KeyLimitExceeded(Exception):
    """Raised when a user has hit the active-key cap and must revoke one first."""


class KeyUseThrottle:
    """Which keys this process tried to stamp inside the last interval.

    :func:`mark_used`'s own guard bounds a row's writes everywhere. This memory keeps the
    request path from sending a write at all for a key this process has just tried, so one
    key is tried at most once per interval per process. ``clock`` is the monotonic time in
    seconds.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._tried: dict[str, float] = {}
        self._lock = threading.Lock()

    def due(self, key_hash: str) -> bool:
        """True when this process may try to stamp ``key_hash`` now; saying so records the try."""
        now = self._clock()
        with self._lock:
            last = self._tried.get(key_hash)
            if last is not None and now - last < KEY_USE_INTERVAL_S:
                return False
            cutoff = now - KEY_USE_INTERVAL_S
            self._tried = {h: at for h, at in self._tried.items() if at > cutoff}
            self._tried[key_hash] = now
            return True


_use = KeyUseThrottle()


def use_is_due(key_hash: str) -> bool:
    """True when this process may try to stamp ``key_hash`` now (see :class:`KeyUseThrottle`)."""
    return _use.due(key_hash)


def key_shape(plaintext: str) -> tuple[str, str]:
    """``(key_prefix, key_last4)``: what may be stored of a key so a page can recognise it.

    The first :data:`KEY_PREFIX_CHARS` characters and the last :data:`KEY_LAST_CHARS`. The two
    never cover half of the key, so they cannot rebuild it: a key shorter than the usual one
    shows less of its head, then less of its tail.
    """
    half = len(plaintext) // 2
    head = min(KEY_PREFIX_CHARS, max(0, half - KEY_LAST_CHARS))
    tail = min(KEY_LAST_CHARS, max(0, half - head))
    return plaintext[:head], (plaintext[len(plaintext) - tail :] if tail else "")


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
    stored, with the key's shape (``key_prefix``, ``key_last4``: its first
    characters and its last four, never enough to rebuild it). ``sub`` records
    the account that provisioned the key.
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
    key_prefix, key_last4 = key_shape(plaintext)
    label_value = label or (agent_id if agent_id else None)
    key_id = str(uuid.uuid4())
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.api_keys
                (id, key_hash, key_prefix, key_last4, tenant, user_id, sub, label, host, status,
                 tenant_origin, expires_at)
            VALUES
                (:id, :key_hash, :key_prefix, :key_last4, :tenant, :user_id, :sub, :label, :host,
                 'active', :tenant_origin, :expires_at)
            """
        ),
        {
            "id": key_id,
            "key_hash": key_hash,
            "key_prefix": key_prefix,
            "key_last4": key_last4,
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
    trips the active-key cap. The new row carries the new key's shape; the old row
    keeps its own. Returns ``({key_id, label, pinned_workspace_id, replaces},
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
    """Return the caller's provisioned and team keys (no plaintext, metadata only), newest first.

    One page of at most ``limit`` rows from ``offset``. ``pinned_workspace_id``
    is the team of a pinned (team-origin) key and ``None`` for a personal key. An active key
    past ``expires_at`` is listed with status ``expired`` (and only with ``include_revoked``).
    ``key_prefix`` and ``key_last4`` are the key's shape and ``last_used_at`` when it was last
    verified; the three are ``None`` until a key minted before 0025 is used (its shape is not
    known, so only its last use is ever filled).
    """
    conditions = ["sub = :sub", "tenant_origin IN ('provisioned', 'team')"]
    if not include_revoked:
        conditions.append("status = 'active' AND (expires_at IS NULL OR expires_at > now())")
    where_clause = " AND ".join(conditions)
    rows = conn.execute(
        text(
            f"""
            SELECT id, tenant, tenant_origin, label, host, created_at, revoked_at, revoked_reason, expires_at,
                   key_prefix, key_last4, last_used_at,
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
            "key_prefix": r.key_prefix,
            "key_last4": r.key_last4,
            "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
        }
        for r in rows
    ]


def mark_used(conn: sa.Connection, key_hash: str) -> int:
    """Stamp when a verified key was last used: 1 when its row was written, 0 when it was not.

    Written at most once every :data:`KEY_USE_INTERVAL_S` for one key, by any number of
    processes: inside the interval the statement matches no row and writes nothing. The
    connection's context must be the key's own, where RLS shows the row to its holder
    (migration 0025 grants the runtime role this one column).

    When the transaction is the stamp's own (not a savepoint inside a caller's), it never
    waits longer than :data:`KEY_USE_LOCK_TIMEOUT_MS` for a row another transaction holds.
    """
    if not conn.in_nested_transaction():
        conn.execute(  # SET takes no parameter; this is SET LOCAL in transaction-local form
            text("SELECT set_config('lock_timeout', :ms, true)"),
            {"ms": f"{KEY_USE_LOCK_TIMEOUT_MS}ms"},
        )
    result = conn.execute(
        text(
            f"""
            UPDATE {SCHEMA}.api_keys SET last_used_at = now()
            WHERE key_hash = :key_hash
              AND (last_used_at IS NULL OR last_used_at <= now() - make_interval(secs => :min_age))
            """
        ),
        {"key_hash": key_hash, "min_age": KEY_USE_INTERVAL_S},
    )
    return result.rowcount
