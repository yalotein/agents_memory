"""Shared constant-time API-key authentication helper.

Extracted from the A2A fleet's per-caller key check
(``agents_memory/testing/demo_agent/main.py``) so that both the A2A fleet and the
memory MCP server share ONE audited comparator. Two callers, two postures, one
helper:

* **A2A fleet** — prefix ``sk_a2a_``; per-caller keys are compared as
  *plaintext* (the fleet config ships the expected key inline). It calls
  :func:`compare_secret` directly — the same constant-time primitive this module
  is built on — so its behavior is byte-for-byte identical to the pre-extraction
  inline ``hmac.compare_digest`` check.
* **Memory MCP server** — prefix ``sk_am_``; keys are **hashed at rest**
  (sha256). The ``api_keys`` table stores the hash, never the secret, and beside
  it a *shape* (``agents_memory.memory.keymint.key_shape``: the first characters
  and the last four, which cannot rebuild a key); the plaintext key
  (``sk_am_...``) is shown to the user exactly once at creation and never
  persisted. Verification hashes the presented key and compares hashes with
  :func:`compare_secret`, then maps the key to its ``(tenant, user)``
  :class:`Identity`. Supports key **status** (active/revoked) for revocation and
  ``rotated_at`` for rotation auditing.

Design notes / invariants:

* The comparison is constant-time (:func:`hmac.compare_digest`) to avoid leaking
  key material through timing. The *hash* is what is compared for the memory
  server, so even the comparison input is non-reversible.
* Lookup is **pluggable**: callers pass a ``lookup`` callable that maps a key
  *hash* to a :class:`KeyRecord` (or ``None``). This keeps the helper agnostic
  to the backing store (a dict in tests, the ``api_keys`` table in the repo).
* The helper imports no other auth plane: ``am`` authenticates via API keys.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

__all__ = [
    "AuthError",
    "Identity",
    "KeyRecord",
    "KeyStatus",
    "compare_secret",
    "generate_key",
    "hash_key",
    "verify_key",
]

# Default prefix for memory-server keys. The A2A fleet uses ``sk_a2a_``; pass the
# desired prefix explicitly so one helper serves both fleets.
DEFAULT_PREFIX = "sk_am_"

# Number of random bytes in the secret portion of a generated key. 32 bytes of
# os-grade entropy (token_urlsafe) → ~43 url-safe chars, comfortably > 128 bits.
_KEY_NBYTES = 32


class AuthError(Exception):
    """Raised when an API key is missing, malformed, unknown, or revoked.

    ``reason`` is a short stable code (e.g. ``"missing"``, ``"bad_prefix"``,
    ``"unknown"``, ``"revoked"``) so callers can map to an error envelope /
    status code without string-matching the human message. It deliberately does
    NOT echo the presented key.
    """

    def __init__(self, message: str, *, reason: str = "invalid") -> None:
        super().__init__(message)
        self.reason = reason


class KeyStatus(str, Enum):
    """Lifecycle status of a stored API key."""

    ACTIVE = "active"
    REVOKED = "revoked"


@dataclass(frozen=True)
class Identity:
    """The (tenant, user) an API key authenticates to.

    Every memory operation is namespaced by ``(tenant, user, investigation_id)``;
    this object carries the first two — the trust boundary established by the
    key. ``am`` is the authenticator, so this Identity is the sole source of
    truth for ``tenant``/``user`` on the request path.
    """

    tenant: str
    user: str


@dataclass(frozen=True)
class KeyRecord:
    """A stored API key as the lookup returns it.

    Only ``key_hash`` is persisted for the secret — never the plaintext. The
    lookup (a dict in tests, the ``api_keys`` table in the repo) maps a presented
    key's hash to this record.
    """

    key_hash: str
    identity: Identity
    status: KeyStatus = KeyStatus.ACTIVE
    rotated_at: datetime | None = None
    # Free-form, non-secret metadata (e.g. key id, label). Never holds the key.
    metadata: dict = field(default_factory=dict)


def compare_secret(presented: str, expected: str) -> bool:
    """Constant-time comparison of two secret strings.

    Thin, shared wrapper over :func:`hmac.compare_digest` — the single audited
    comparator for the whole codebase. Both the A2A fleet (plaintext keys) and
    the memory server (key hashes) route their comparison through here so timing
    behavior is identical and centrally reviewable. Returns ``False`` for a
    falsy/empty ``presented`` rather than raising.
    """
    if not presented:
        return False
    return hmac.compare_digest(str(presented), str(expected))


def hash_key(plaintext_key: str) -> str:
    """Return the at-rest hash (sha256 hex) of an API key.

    This is what gets stored in the ``api_keys`` table and what the lookup is
    keyed by. sha256 is appropriate here because the input is high-entropy
    random key material (not a low-entropy password), so a slow KDF buys nothing.
    """
    return hashlib.sha256(plaintext_key.encode("utf-8")).hexdigest()


def generate_key(prefix: str = DEFAULT_PREFIX) -> tuple[str, str]:
    """Mint a new API key.

    Returns ``(plaintext_key, key_hash)``. **Store ONLY the hash** at rest, and at
    most the key's shape (:func:`agents_memory.memory.keymint.key_shape`); show
    the plaintext to the user exactly once. The plaintext is
    ``<prefix><url-safe-random>``; the hash is :func:`hash_key` of the full
    plaintext (prefix included), so the prefix is bound into the stored hash.
    """
    secret = secrets.token_urlsafe(_KEY_NBYTES)
    plaintext_key = f"{prefix}{secret}"
    return plaintext_key, hash_key(plaintext_key)


def verify_key(
    presented_key: str,
    lookup: Callable[[str], KeyRecord | None],
    *,
    prefix: str = DEFAULT_PREFIX,
) -> Identity:
    """Verify a presented API key and return its :class:`Identity`.

    Steps (fail-closed at every gate):

    1. Reject a missing/empty key (``AuthError`` reason ``"missing"``).
    2. Reject a key without the expected ``prefix`` (reason ``"bad_prefix"``) —
       cheap structural guard before any store lookup.
    3. Hash the presented key and resolve it via ``lookup`` (keyed by hash). An
       unknown hash → ``AuthError`` reason ``"unknown"``.
    4. Reject a non-active (revoked) key (reason ``"revoked"``) — supports
       revocation without deleting the row (audit trail preserved).
    5. Re-compare the stored hash against the freshly computed hash with
       :func:`compare_secret` (constant-time) as a defense-in-depth check, then
       return the record's identity.

    ``lookup`` is pluggable: a dict-backed callable in tests, the ``api_keys``
    repo method in production. It MUST key by the *hash* (never the plaintext).
    Rotation is represented by minting a new key (new hash/record) and revoking
    the old one; ``KeyRecord.rotated_at`` records when a key was rotated for
    auditing.
    """
    if not presented_key:
        raise AuthError("No API key presented", reason="missing")

    if not presented_key.startswith(prefix):
        # Don't reveal which prefix was expected; just that it is malformed.
        raise AuthError("Malformed API key", reason="bad_prefix")

    presented_hash = hash_key(presented_key)
    record = lookup(presented_hash)
    if record is None:
        raise AuthError("Unknown API key", reason="unknown")

    if record.status != KeyStatus.ACTIVE:
        raise AuthError("API key is revoked", reason="revoked")

    # Defense in depth: the lookup already matched by hash, but re-verify in
    # constant time so a lookup that does fuzzy/range matching can never let a
    # mismatched record through.
    if not compare_secret(presented_hash, record.key_hash):
        raise AuthError("Unknown API key", reason="unknown")

    return record.identity
