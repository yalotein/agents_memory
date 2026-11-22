"""Row-level security support for the agents_memory schema (Phase 12).

A context (``am.tenant``/``am.user``) lives for one transaction: after ``commit()`` the
next statement runs with no context and every policy fails closed.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from .errors import MemoryError, MemoryErrorCode

# Tables without a workspace policy: sign-in, session-token, link-token and mail-throttle checks
# run before any workspace context exists. Migration 0019 enables RLS on every other table.
RLS_EXEMPT_TABLES: frozenset[str] = frozenset(
    {"schema_migrations", "gateway_sessions", "accounts", "auth_tokens", "auth_mail_log"}
)

# (RLS binds the current role on memories, the current role has BYPASSRLS): /ready and the preflight.
RLS_ROLES_SQL = (
    "SELECT row_security_active('agents_memory.memories'), "
    "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user)"
)


def set_context(conn: sa.Connection, *, tenant: str | None, user: str | None) -> None:
    """Set the checked transaction-local context; a refused context is the catalog NOT_FOUND."""
    try:
        conn.execute(
            sa.text("SELECT agents_memory.am_set_context(:t, :u)"), {"t": tenant, "u": user}
        )
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "42501":
            raise MemoryError(code=MemoryErrorCode.NOT_FOUND) from None
        raise


def _unchecked_context(conn: sa.Connection, *, tenant: str | None, user: str | None) -> None:
    """Set the context without the membership check (team creation, invite accept only)."""
    conn.execute(
        sa.text("SELECT set_config('am.tenant', :t, true), set_config('am.user', :u, true)"),
        {"t": tenant or "", "u": user or ""},
    )


@contextmanager
def context(
    conn: sa.Connection, *, tenant: str | None, user: str | None
) -> Iterator[sa.Connection]:
    """Enter a context for a block, restoring the previous one on normal exit only.

    A failed statement keeps its own error: the restore is skipped, and a rolled-back
    savepoint already reverts the context.
    """
    saved = conn.execute(sa.text("SELECT agents_memory.am_tenant(), agents_memory.am_user()")).one()
    set_context(conn, tenant=tenant, user=user)
    yield conn
    _unchecked_context(conn, tenant=saved[0], user=saved[1])


@contextmanager
def connect(
    bind: sa.Engine | sa.Connection, *, tenant: str | None, user: str | None
) -> Iterator[sa.Connection]:
    """Engine: a new connection with the context set. Connection: a savepoint with the context."""
    if isinstance(bind, sa.Connection):
        with bind.begin_nested(), context(bind, tenant=tenant, user=user):
            yield bind
        return
    with bind.connect() as conn:
        set_context(conn, tenant=tenant, user=user)
        yield conn
