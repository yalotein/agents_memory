"""Shared authentication helpers for the agents_memory extensions.

Currently exposes a constant-time API-key auth helper (``apikey``) used by both
the A2A fleet (``sk_a2a_`` prefix, plaintext per-caller keys) and the memory
MCP server (``sk_am_`` prefix, hashed-at-rest keys mapping to a tenant/user
identity).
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
