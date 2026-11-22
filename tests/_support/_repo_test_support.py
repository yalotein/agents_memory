"""
Shared helpers for the split test_repo_* modules.

Owns the DSN skip marker, the scope factory, the selection shorthand, the
direct-insert window helpers and the team fixtures, so every
``test_repo_*.py`` file tests one topic against the same
rolled-back-transaction recipe (the ``engine``/``conn``/``repo`` fixtures
live in ``conftest.py``). Nothing here is collected as a test.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TypeVar

import pytest
import sqlalchemy as sa

from agents_memory.memory import rls
from agents_memory.memory._dsn import APP_DSN_ENV, MIGRATE_DSN_ENV, resolve_dsn
from agents_memory.memory.recall import SalientSlice, select_salient
from agents_memory.memory.repo import Scope
from agents_memory.memory.rls import RLS_EXEMPT_TABLES

T = TypeVar("T")

# Skip the whole module cleanly unless the root pytest policy supplied an explicit
# loopback QA DSN; never infer a writable test target from secrets.env.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None
# The fixtures open an owner transaction and switch to am_app inside it (Phase 12).
try:
    _OWNER_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _OWNER_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None or _OWNER_URL is None,
    reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN and AGENTS_MEMORY_MIGRATE_DSN)",
)


@contextmanager
def as_owner(conn: sa.Connection) -> Iterator[sa.Connection]:
    """Run a block as the owner (bypassing RLS), then switch back to the caller's role.

    Works on an am_app test transaction (``conn``, ``rls_conn``) and is a no-op on an
    owner connection. A failed statement keeps its own error: the restore is skipped,
    and the rolled-back savepoint or transaction already reverts the role.
    """
    role, login = conn.execute(sa.text("SELECT current_user, session_user")).one()
    conn.execute(sa.text("RESET ROLE"))
    yield conn
    if role != login:
        conn.execute(sa.text(f'SET LOCAL ROLE "{role}"'))


def owner_seed(fn: Callable[..., T]) -> Callable[..., T]:
    """Decorator: a seed or check helper whose first argument is the connection runs as the owner."""

    @functools.wraps(fn)
    def run(conn: sa.Connection, *args, **kwargs) -> T:
        with as_owner(conn):
            return fn(conn, *args, **kwargs)

    return run


class in_context:
    """``in_context(module).fn(conn, ident, ...)`` runs ``fn`` in ``ident``'s checked RLS context,
    as the routes do (migration 0019); for product functions that take the caller's connection."""

    def __init__(self, module) -> None:
        self._module = module

    def __getattr__(self, name: str) -> Callable:
        fn = getattr(self._module, name)

        def run(conn: sa.Connection, ident, *args, **kwargs):
            with rls.context(conn, tenant=ident.tenant, user=ident.user):
                return fn(conn, ident, *args, **kwargs)

        return run


def set_rls_tables(conn: sa.Connection, *, enabled: bool) -> list[str]:
    """ENABLE or DISABLE row-level security on every non-exempt table (owner connection)."""
    names = (
        conn.execute(
            sa.text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'agents_memory' ORDER BY tablename"
            )
        )
        .scalars()
        .all()
    )
    names = [n for n in names if n not in RLS_EXEMPT_TABLES]
    mode = "ENABLE" if enabled else "DISABLE"
    for name in names:
        conn.execute(sa.text(f'ALTER TABLE agents_memory."{name}" {mode} ROW LEVEL SECURITY'))
    return names


def _scope(
    tenant: str | None = None,
    user: str = "u_a",
    namespace: str = "investigation",
    thread_id: str | None = None,
) -> Scope:
    # A personal tenant is its user (the only identity am_set_context accepts outside a team).
    return Scope(
        tenant=tenant or user,
        user_id=user,
        namespace=namespace,
        thread_id=thread_id or str(uuid.uuid4()),
    )


INV = "inv-1"


def _select(findings=(), ruled_out=(), provenance=(), top_n=7) -> SalientSlice:
    return select_salient(
        investigation_id=INV,
        findings=list(findings),
        ruled_out=list(ruled_out),
        provenance=list(provenance),
        top_n=top_n,
    )


# --------------------------------------------------------------------------
# Time-window filtering (since/until, half-open [since, until)) + cross-scope
# --------------------------------------------------------------------------

# Window boundary fixtures. Semantics: created_at >= since AND created_at <
# until (since inclusive, until exclusive). All times UTC.
_T0 = "2026-09-20T12:00:00+00:00"  # before the window
_T1 = "2026-09-21T00:00:00+00:00"  # == since (INCLUDED)
_T2 = "2026-09-22T00:00:00+00:00"  # == until (EXCLUDED)
_T3 = "2026-09-23T12:00:00+00:00"  # after the window


@owner_seed
def _insert_memory_at(
    conn: sa.Connection,
    scope: Scope,
    *,
    content: str,
    created_at: str,
    namespace: str | None = None,
    thread_id: str | None = None,
) -> None:
    """Direct-insert one memories row at an exact created_at.

    ``record_memory`` stamps transaction-time ``now()``, which every call in
    one test txn shares — exact boundary tests need controlled timestamps, so
    we insert the parent event row + projection row directly.
    """
    ns = namespace if namespace is not None else scope.namespace
    tid = thread_id if thread_id is not None else scope.thread_id
    event_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version,
                 payload, created_at)
            VALUES
                (:eid, :g, :t, :u, 'memory_recorded', 1, '{}'::jsonb, :ts)
            """
        ),
        {
            "eid": event_id,
            "g": scope.event_group_id(),
            "t": scope.tenant,
            "u": scope.user_id,
            "ts": created_at,
        },
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memories
                (tenant, user_id, investigation_id, namespace, thread_id,
                 kind, content, event_id, status, created_at)
            VALUES
                (:t, :u, :g, :ns, :tid, 'note', :c, :eid, 'active', :ts)
            """
        ),
        {
            "t": scope.tenant,
            "u": scope.user_id,
            "g": scope.event_group_id(),
            "ns": ns,
            "tid": tid,
            "c": content,
            "eid": event_id,
            "ts": created_at,
        },
    )


@owner_seed
def _insert_finding_at(
    conn: sa.Connection,
    scope: Scope,
    *,
    summary: str,
    status: str,
    created_at: str,
) -> None:
    """Direct-insert one findings row at an exact created_at (see _insert_memory_at)."""
    event_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version,
                 payload, created_at)
            VALUES
                (:eid, :g, :t, :u, 'finding_recorded', 1, '{}'::jsonb, :ts)
            """
        ),
        {
            "eid": event_id,
            "g": scope.event_group_id(),
            "t": scope.tenant,
            "u": scope.user_id,
            "ts": created_at,
        },
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.findings
                (investigation_id, tenant, user_id, event_id, summary, status,
                 created_at)
            VALUES
                (:g, :t, :u, :eid, :s, :st, :ts)
            """
        ),
        {
            "g": scope.event_group_id(),
            "t": scope.tenant,
            "u": scope.user_id,
            "eid": event_id,
            "s": summary,
            "st": status,
            "ts": created_at,
        },
    )


VERB_FORGET_OWNER_OVERRIDE = "memory_forgotten_owner_override"
VERB_REDACT_OWNER_OVERRIDE = "claim_content_redacted_owner_override"


@owner_seed
def _seed_team(conn: sa.Connection, members: dict[str, str]) -> str:
    """Insert one teams row plus one memberships row per member.

    ``members`` maps user_id -> role ('owner' | 'member'). Returns the team
    tenant id (fresh uuid4 per call, so tests never collide).
    """
    team = f"team_{uuid.uuid4().hex}"
    creator = next(iter(members))
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, :display_name, :created_by)
            """
        ),
        {"tenant": team, "display_name": "stream-f test team", "created_by": creator},
    )
    for user_id, role in members.items():
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.memberships
                    (tenant, user_id, role, created_by)
                VALUES (:tenant, :user_id, :role, :created_by)
                """
            ),
            {"tenant": team, "user_id": user_id, "role": role, "created_by": creator},
        )
    return team


def _team_scope(team: str, user: str, namespace: str, thread_id: str) -> Scope:
    return Scope(
        tenant=team,
        user_id=user,
        namespace=namespace,
        thread_id=thread_id,
        shared=True,
    )


@owner_seed
def _event_log(conn: sa.Connection, tenant: str, verb: str) -> list:
    return conn.execute(
        sa.text(
            """
            SELECT user_id, payload FROM agents_memory.investigation_events
            WHERE tenant = :tenant AND verb = :verb
            ORDER BY created_at, id
            """
        ),
        {"tenant": tenant, "verb": verb},
    ).all()
