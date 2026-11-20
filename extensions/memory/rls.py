"""Row-level security support for the agents_memory schema (Phase 12)."""

from __future__ import annotations

# Tables without a workspace policy: sign-in, session-token, link-token and mail-throttle checks
# run before any workspace context exists. Migration 0019 enables RLS on every other table.
RLS_EXEMPT_TABLES: frozenset[str] = frozenset(
    {"schema_migrations", "gateway_sessions", "accounts", "auth_tokens", "auth_mail_log"}
)
