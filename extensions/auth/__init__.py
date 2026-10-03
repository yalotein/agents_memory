"""Shared authentication helpers for the agents_memory extensions.

Exposes two pieces, per the M4 identity-unification decision
(``docs/plans/2026-09-04-review-and-fix/identity-unification-decision.md``):

* ``apikey`` — the constant-time API-key auth helper used by both the A2A
  fleet (``sk_a2a_`` prefix, plaintext per-caller keys) and the memory MCP
  server (``sk_am_`` prefix, hashed-at-rest keys mapping to a tenant/user
  identity).
* ``principal`` — the canonical identity-resolution seam: any verified
  credential (GoTrue JWT claims or a verified ``sk_am_`` key identity)
  resolves to one :class:`Principal` and one scoping vocabulary.
"""

from .apikey import (
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    compare_secret,
    generate_key,
    hash_key,
    verify_key,
)
from .principal import (
    CANONICAL_SCOPE_TERM,
    SCOPE_ALIASES,
    Principal,
    principal_from_claims,
    principal_from_identity,
    resolve_thread_id,
)

__all__ = [
    "CANONICAL_SCOPE_TERM",
    "SCOPE_ALIASES",
    "AuthError",
    "Identity",
    "KeyRecord",
    "KeyStatus",
    "Principal",
    "compare_secret",
    "generate_key",
    "hash_key",
    "principal_from_claims",
    "principal_from_identity",
    "resolve_thread_id",
    "verify_key",
]
