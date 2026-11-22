"""MemoryRepo construction, transactions, the event append and read gate."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.engine import Engine

if TYPE_CHECKING:
    from agents_memory.memory.ragflow_index import RagflowIndex

    from .repo import MemoryRepo
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SATimeoutError

from . import db, idempotency, rls
from ._dsn import APP_DSN_ENV, resolve_dsn
from .errors import (
    InvestigationNotFound,
    MemoryStoreUnavailable,
)
from .repo_models import (
    _EVENT_VERSION,
    SCHEMA,
    Scope,
    _json,
    _read_filter,
)


class _Base:
    """Engine/bind plumbing shared by every MemoryRepo mixin."""

    def __init__(
        self,
        engine: Engine | None = None,
        *,
        bind: sa.Connection | None = None,
        index: RagflowIndex | None = None,
    ) -> None:
        """Construct over an ``engine`` (production) or a bound ``Connection``.

        ``bind`` is the test-isolation seam: pass a live ``Connection`` whose
        outer transaction the test will ``rollback()``, and every repo operation
        runs inside a SAVEPOINT on that connection — nothing is committed, the
        live schema stays clean.

        ``index`` is the optional derived RAGFlow semantic-index client; writes
        may project into it best-effort after the authoritative Postgres commit.
        """
        if engine is None and bind is None:
            raise ValueError("MemoryRepo requires either an engine or a bound connection")
        self._engine = engine
        self._bind = bind
        self._index = index
        attach = getattr(index, "attach_bindings", None)
        if attach:
            attach(self)

    # -- construction -------------------------------------------------------

    @classmethod
    def from_env(
        cls,
        *,
        connect_timeout: int = 5,
        index: RagflowIndex | None = None,
    ) -> MemoryRepo:
        url = resolve_dsn(APP_DSN_ENV)
        return cls.from_url(url, connect_timeout=connect_timeout, index=index)

    @classmethod
    def from_url(
        cls,
        url: str,
        *,
        connect_timeout: int = 5,
        index: RagflowIndex | None = None,
    ) -> MemoryRepo:
        engine = db.create_engine(url, connect_timeout=connect_timeout, pool_pre_ping=True)
        return cls(engine, index=index)

    @classmethod
    def bound(
        cls,
        connection: sa.Connection,
        *,
        index: RagflowIndex | None = None,
    ) -> MemoryRepo:
        """Build a repo that runs inside an existing (test) transaction."""
        return cls(bind=connection, index=index)

    def dispose(self) -> None:
        if self._engine is not None:
            self._engine.dispose()

    # -- low-level txn / error mapping --------------------------------------

    @contextmanager
    def _begin(self, *, tenant: str | None, user: str | None) -> Iterator[sa.Connection]:
        """Open a write scope with the checked RLS context, translating store-unreachable.

        A DSN that is down, times out, or drops mid-statement raises
        :class:`MemoryStoreUnavailable` rather than yielding an empty result.
        When bound to a test connection, runs inside a SAVEPOINT (with the context
        entered inside it) so the outer transaction can roll the whole test back.
        """
        if self._bind is not None:
            with rls.connect(self._bind, tenant=tenant, user=user) as conn:
                yield conn
            return
        try:
            with self._engine.begin() as conn:  # type: ignore[union-attr]
                rls.set_context(conn, tenant=tenant, user=user)
                yield conn
        except (OperationalError, SATimeoutError) as exc:
            raise MemoryStoreUnavailable(
                "memory store is unreachable",
                details={"cause": type(exc).__name__},
            ) from exc

    @contextmanager
    def _connect(self, *, tenant: str | None, user: str | None) -> Iterator[sa.Connection]:
        """Open a read scope with the checked RLS context (see :meth:`_begin`)."""
        bind = self._bind if self._bind is not None else self._engine
        try:
            with rls.connect(bind, tenant=tenant, user=user) as conn:  # type: ignore[arg-type]
                yield conn
        except (OperationalError, SATimeoutError) as exc:
            raise MemoryStoreUnavailable(
                "memory store is unreachable",
                details={"cause": type(exc).__name__},
            ) from exc

    # -- internal: append one event (idempotent) ---------------------------

    def _append_event(
        self,
        conn: sa.Connection,
        scope: Scope,
        verb: str,
        payload: dict[str, Any],
        idempotency_key: str | None,
        request: Mapping[str, Any] | None = None,
    ) -> tuple[str, bool]:
        """Insert one event row; idempotent on idempotency_key.

        Returns ``(event_id, created)``. On replay (same key) ``created`` is
        False and the *existing* event id is returned — no duplicate, no error.
        With ``request`` given, a replay under another verb or with different
        compared fields raises CONFLICT (``idempotency.ensure_same_request``).
        """
        # ON CONFLICT on the partial unique index (scope + idempotency_key).
        row = conn.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.investigation_events
                    (investigation_id, tenant, user_id, verb, event_version,
                     payload, idempotency_key)
                VALUES
                    (:investigation_id, :tenant, :user_id, :verb, :event_version,
                     CAST(:payload_json AS jsonb), :idempotency_key)
                ON CONFLICT (tenant, user_id, investigation_id, idempotency_key)
                    WHERE idempotency_key IS NOT NULL
                    DO NOTHING
                RETURNING id
                """
            ),
            {
                "investigation_id": scope.event_group_id(),
                "tenant": scope.tenant,
                "user_id": scope.user_id,
                "verb": verb,
                "event_version": _EVENT_VERSION,
                "payload_json": _json(payload),
                "idempotency_key": idempotency_key,
            },
        ).first()

        if row is not None:
            return str(row[0]), True

        # Conflict -> a prior event with this key exists in-scope; fetch its id
        # so the caller can project idempotently (replay = no-op).
        existing = idempotency.find_event(conn, scope, idempotency_key)  # type: ignore[arg-type]
        if existing is None:  # pragma: no cover - conflict implies a row exists
            raise MemoryStoreUnavailable("idempotent insert lost its conflicting row")
        if request is not None:
            idempotency.ensure_same_request(
                conn, event_id=existing[0], stored_verb=existing[1], verb=verb, request=request
            )
        return str(existing[0]), False

    def _caller_role(self, conn: sa.Connection, scope: Scope) -> str | None:
        """Fetch the caller's team role from ``memberships`` on the SAME
        connection that runs the mutation (design §4.6).

        Resolve-time data is never trusted for the owner override: re-reading
        the membership row inside the mutation transaction closes the
        demote-during-request race. Returns ``None`` when no membership row
        exists.
        """
        return conn.execute(
            text(
                f"""
                SELECT role FROM {SCHEMA}.memberships
                WHERE tenant = :tenant AND user_id = :user_id
                """
            ),
            {"tenant": scope.tenant, "user_id": scope.user_id},
        ).scalar()

    # -- public API: writes -------------------------------------------------

    def _assert_exists(self, conn: sa.Connection, scope: Scope) -> None:
        """Gate read: raise NOT_FOUND if the scope has no events.

        A cross-tenant read lands here and collapses to NOT_FOUND — an
        outsider never learns whether the investigation exists. Under a
        shared (team) scope the gate relaxes to the tenant: any member's
        events in the event group satisfy it (design §4.4).
        """
        filter_sql, filter_params = _read_filter(scope)
        found = conn.execute(
            text(
                f"""
                SELECT 1 FROM {SCHEMA}.investigation_events
                WHERE {filter_sql}
                  AND investigation_id = :investigation_id
                LIMIT 1
                """
            ),
            {**filter_params, "investigation_id": scope.event_group_id()},
        ).first()
        if found is None:
            raise InvestigationNotFound(
                "no investigation in scope",
                details={"investigation_id": scope.investigation_id},
            )
