"""SQLAlchemy (2.x) repository over the agents_memory store (am_app / runtime).

This is the durable memory core for the wedge. It is **event-sourced**: every
mutation appends one row to the append-only ``investigation_events`` log (the
source of truth) and, in the *same transaction*, writes the corresponding
projection row(s) (``findings`` / ``ruled_out`` / ``sources`` /
``claim_provenance``). The event ``payload`` carries STRUCTURE / POINTERS only —
never raw quote text / PII. Raw quote text lives solely in the redactable
``claim_content`` table, referenced by ``claim_provenance.content_id``.

Hard invariants enforced here:

* **Tenant isolation (CRITICAL).** Every method is scoped by a
  :class:`Scope` = ``(tenant, user_id, investigation_id)``; the scope columns
  are in the ``WHERE`` of *every* read and the ``VALUES`` of *every* write. A
  cross-tenant read collapses to :class:`InvestigationNotFound` — user B can
  never see user A's data. The one relaxation (design §4.4): under a *shared*
  (team) scope the read paths drop ``user_id`` — every member reads the union
  of the team's rows; writes and authorization gates stay author-scoped.
* **Idempotency.** Writes carry an ``idempotency_key``; a replay is a no-op
  (``ON CONFLICT DO NOTHING``) and returns the already-stored row, never a
  duplicate and never an error.
* **DSN unreachable → structured error.** Any failure to reach Postgres raises
  :class:`MemoryStoreUnavailable` — never a silent empty result.
* **recall returns COMPRESSION**, not a timeline dump:
  ``{what_matters_now, decided, still_open, why}``.

The runtime role (``am_app``) has DML only and ``search_path=agents_memory``;
all SQL is schema-qualified to ``agents_memory`` regardless.
"""

from __future__ import annotations

import atexit
import logging
import os
import threading
import uuid as _uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.engine import Engine

if TYPE_CHECKING:
    from extensions.memory.ragflow_index import RagflowIndex
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SATimeoutError

from ._dsn import APP_DSN_ENV, resolve_dsn
from .errors import (
    InvestigationNotFound,
    MemoryStoreUnavailable,
    ValidationError,
)
from .recall import FINDING_STATUSES

logger = logging.getLogger(__name__)

SCHEMA = "agents_memory"

# Best-effort background projection into the RAGFlow semantic index.  A small
# fixed pool keeps the number of concurrent OpenRouter embedding calls bounded.
_INDEX_WORKERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ragflow-index-")


def _read_index_queue_cap() -> int:
    """Cap on pending (queued + running) index projections (REL-04).

    The pool's internal work queue is unbounded, so under a slow or down
    RAGFlow the projections would pile up in memory without limit.  A
    malformed env value falls back to the default rather than crashing import.
    """
    try:
        return max(1, int(os.getenv("AGENTS_MEMORY_INDEX_QUEUE_CAP", "1000")))
    except ValueError:
        return 1000


_INDEX_QUEUE_CAP = _read_index_queue_cap()
_INDEX_SUBMIT_LOCK = threading.Lock()
_index_pending = 0
_index_dropped = 0
_index_succeeded = 0
_index_failed = 0


def _index_projection_stats() -> dict[str, int]:
    """Backpressure counters for the background index-projection queue."""
    with _INDEX_SUBMIT_LOCK:
        return {
            "pending": _index_pending,
            "dropped": _index_dropped,
            "succeeded": _index_succeeded,
            "failed": _index_failed,
            "cap": _INDEX_QUEUE_CAP,
        }


def _index_submit_or_drop() -> bool:
    """True when a projection may proceed; False when the cap forced a drop."""
    global _index_pending, _index_dropped  # module-level backpressure counters
    with _INDEX_SUBMIT_LOCK:
        if _index_pending >= _INDEX_QUEUE_CAP:
            _index_dropped += 1
            return False
        _index_pending += 1
        return True


def _index_release() -> None:
    global _index_pending  # module-level backpressure counter
    with _INDEX_SUBMIT_LOCK:
        _index_pending -= 1


def _index_record_result(success: bool) -> None:
    global _index_succeeded, _index_failed
    with _INDEX_SUBMIT_LOCK:
        if success:
            _index_succeeded += 1
        else:
            _index_failed += 1


def _shutdown_index_workers() -> None:
    try:
        _INDEX_WORKERS.shutdown(wait=False)
    except Exception:
        logger.debug("index worker pool shutdown failed", exc_info=True)


atexit.register(_shutdown_index_workers)

# Verbs written to the event log. Kept small + explicit (positioning: memory
# verbs first). event_version pins the payload schema for future upcasting.
VERB_START = "investigation_started"
VERB_FINDING = "finding_recorded"
VERB_RULED_OUT = "ruled_out_recorded"
VERB_PROVENANCE = "claim_provenance_recorded"
VERB_REDACT = "claim_content_redacted"
VERB_REDACT_OWNER_OVERRIDE = "claim_content_redacted_owner_override"

_EVENT_VERSION = 1


def _valid_confidence(value: Any) -> bool:
    """True for a real number in [0, 1].

    Bools are rejected (a bool here is a caller bug, not a confidence), and
    NaN/inf fail the range comparisons naturally, so only finite in-range
    ints/floats pass.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return 0.0 <= float(value) <= 1.0


def _parse_time_window(
    since: str | None,
    until: str | None,
) -> tuple[datetime | None, datetime | None]:
    """Parse the half-open ``[since, until)`` window shared by recall/list surfaces.

    ISO-8601 date or datetime. Date-only strings mean midnight UTC; naive
    datetimes are read as UTC. ``since`` is INCLUSIVE, ``until`` EXCLUSIVE — a
    row created exactly at ``until`` belongs to the next window. Raises
    :class:`ValidationError` (field-tagged) on malformed values or an empty /
    reversed window.
    """

    def _parse(value: str | None, field: str) -> datetime | None:
        if value is None:
            return None
        if not str(value).strip():
            raise ValidationError(
                f"{field} must be an ISO-8601 date or datetime",
                details={"field": field},
            )
        try:
            dt = datetime.fromisoformat(str(value))
        except ValueError as exc:
            raise ValidationError(
                f"{field} must be an ISO-8601 date or datetime",
                details={"field": field},
            ) from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)

    since_dt = _parse(since, "since")
    until_dt = _parse(until, "until")
    if since_dt is not None and until_dt is not None and since_dt >= until_dt:
        raise ValidationError(
            "since must be earlier than until",
            details={"field": "since"},
        )
    return since_dt, until_dt


def _read_filter(scope: Scope, alias: str = "") -> tuple[str, dict[str, str]]:
    """Read-scope predicate (design §4.4): the ONE place read isolation lives.

    Emits ``{alias}tenant = :tenant`` plus ``{alias}user_id = :user_id`` —
    the second condition ONLY for a personal scope (``not scope.shared``).
    Under a shared (team) scope the reads return the union of all members'
    rows in the tenant, which is sound because the resolver exchange plus
    the 0005 trigger guarantee every row under a team tenant was written by
    a member. ``alias`` covers the three parameter conventions in use
    (``""``, ``"p."``, ``"m."``).

    Returns ``(sql_fragment, params)`` — merge the params into the query's
    parameter dict; unused keys are harmless.
    """
    fragment = f"{alias}tenant = :tenant"
    params: dict[str, str] = {"tenant": scope.tenant}
    if not scope.shared:
        fragment += f" AND {alias}user_id = :user_id"
        params["user_id"] = scope.user_id
    return fragment, params


@dataclass(frozen=True)
class Scope:
    """The namespacing tuple every memory operation is scoped by.

    Generalized from the original ``(tenant, user_id, investigation_id)``
    triple to ``(tenant, user_id, namespace, thread_id)``.  Investigations are
    simply ``namespace == "investigation"`` with a UUID ``thread_id``; general
    agent memory uses arbitrary namespaces and thread identifiers.

    ``shared`` marks a team scope (``tenant != user`` — the team tenant with
    the member's sub as author).  It is derived by the one shared builder
    :func:`extensions.memory.scopes.scope_for`, never passed by callers.

    A method that takes a ``Scope`` cannot silently forget one of the
    dimensions — that is the structural guard against the cross-tenant leak.
    """

    tenant: str
    user_id: str
    namespace: str = "investigation"
    thread_id: str = ""
    shared: bool = False

    def __post_init__(self) -> None:
        for name in ("tenant", "user_id", "namespace", "thread_id"):
            value = getattr(self, name)
            if not value or not str(value).strip():
                raise ValidationError(
                    f"Scope.{name} must be a non-empty string",
                    details={"field": name},
                )
        # Only the investigation namespace requires a UUID thread id.  Other
        # namespaces (default, preferences, projects, etc.) may use arbitrary
        # stable identifiers.
        if self.namespace == "investigation":
            try:
                _uuid.UUID(str(self.thread_id))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(
                    "thread_id must be a valid UUID when namespace is 'investigation'",
                    details={"field": "thread_id"},
                ) from exc

    @property
    def investigation_id(self) -> str:
        """Backward-compatibility alias: the investigation UUID, when applicable."""
        if self.namespace != "investigation":
            raise ValidationError(
                "Scope.investigation_id is only defined for namespace='investigation'",
                details={"namespace": self.namespace},
            )
        return self.thread_id

    def event_group_id(self) -> str:
        """Stable UUID used for the event-log ``investigation_id`` column.

        For investigations this is the literal investigation UUID.  For other
        namespaces it is a deterministic UUIDv5 so the same (tenant, user,
        namespace, thread_id) always maps to the same event-log group without
        requiring a DB lookup.

        For a shared (team) scope the uuid5 input drops ``user_id`` — every
        member writing one logical team thread lands in ONE event-log group
        (design §4.5); otherwise two members would appear as two permanent
        groups.  Personal scopes keep the legacy formula byte-identical.
        """
        if self.namespace == "investigation":
            return self.thread_id
        # Namespace DNS is arbitrary here; we only need stability per tuple.
        if self.shared:
            group_key = f"{self.tenant}:{self.namespace}:{self.thread_id}"
        else:
            group_key = f"{self.tenant}:{self.user_id}:{self.namespace}:{self.thread_id}"
        return str(_uuid.uuid5(_uuid.NAMESPACE_DNS, group_key))

    def as_params(self) -> dict[str, str]:
        """Parameters for SQL queries.

        Includes ``investigation_id`` (the event-group UUID) for backward
        compatibility with existing investigation-verb queries, plus the new
        ``namespace`` and ``thread_id`` dimensions for general memory.
        """
        return {
            "tenant": self.tenant,
            "user_id": self.user_id,
            "investigation_id": self.event_group_id(),
            "namespace": self.namespace,
            "thread_id": self.thread_id,
        }


@dataclass
class Recall:
    """The COMPRESSION returned by :meth:`MemoryRepo.recall` — not a timeline.

    * ``what_matters_now`` — the live, still-open threads the agent should act on.
    * ``decided``         — conclusions already reached (findings marked decided).
    * ``still_open``      — open questions / unresolved findings.
    * ``why``             — a short rationale tying it together, carrying the real
                            citations (source + quote + stance) behind the
                            contended conclusions so the agent knows *why* this is
                            the state, without replaying every event.
    * ``budget``          — optional honesty block, present only when a
                            ``budget_chars`` pack was applied:
                            ``{limit, used, dropped: {axis: n}, fetch: {table:
                            {limit, returned}}}`` — see :func:`recall.pack_envelope`.
    """

    investigation_id: str
    what_matters_now: list[str] = field(default_factory=list)
    decided: list[str] = field(default_factory=list)
    still_open: list[str] = field(default_factory=list)
    why: str = ""
    budget: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        d = {
            "investigation_id": self.investigation_id,
            "what_matters_now": self.what_matters_now,
            "decided": self.decided,
            "still_open": self.still_open,
            "why": self.why,
        }
        if self.budget is not None:
            d["budget"] = self.budget
        return d


class MemoryRepo:
    """Repository over the agents_memory schema.

    Construct with an explicit SQLAlchemy URL, or use :meth:`from_env` to read
    ``AGENTS_MEMORY_DSN`` (am_app). The engine pins ``search_path`` and a short
    connect timeout so an unreachable DSN fails fast and structured.
    """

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
        engine = sa.create_engine(
            url,
            future=True,
            pool_pre_ping=True,
            connect_args={
                "options": f"-csearch_path={SCHEMA}",
                "connect_timeout": connect_timeout,
            },
        )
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

    def _project_to_index(
        self,
        fn_name: str,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Fire a best-effort RAGFlow index projection off the critical path.

        The authoritative Postgres write has already committed; this is purely
        derived-state maintenance.  Failures are logged and swallowed so a down
        or slow RAGFlow can never fail a memory write.  The shared pool's work
        queue is capped (REL-04): when the pending count hits the cap the
        submission is dropped and counted instead of piling up in memory, and
        a warning is logged — under a sustained outage that is one warning per
        dropped write, which is the honest operator signal.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return

        if not _index_submit_or_drop():
            logger.warning(
                "RAGFlow index projection %s dropped: pending at cap %d (%d dropped total)",
                fn_name,
                _INDEX_QUEUE_CAP,
                _index_projection_stats()["dropped"],
            )
            return

        def _run() -> None:
            try:
                succeeded = getattr(self._index, fn_name)(*args, **kwargs) is True
                _index_record_result(succeeded)
                if not succeeded:
                    logger.warning("RAGFlow index projection %s returned no success", fn_name)
            except Exception as exc:
                _index_record_result(False)
                logger.warning(
                    "RAGFlow index projection %s failed (best-effort): %s",
                    fn_name,
                    exc,
                    exc_info=False,
                )
            finally:
                _index_release()

        try:
            _INDEX_WORKERS.submit(_run)
        except Exception:
            _index_release()  # pool shut down under us (interpreter exit)
            raise

    def index_projection_stats(self) -> dict[str, int | str | bool]:
        """Return honest process-local projection state for the operator UI.

        ``idle`` means no queue work is active; it does not verify all remote
        RAGFlow documents. ``degraded`` is sticky for this process after a
        failed or dropped projection. ``disabled`` means this repo has no
        configured RAGFlow index.
        """
        stats: dict[str, int | str | bool] = _index_projection_stats()
        stats["enabled"] = self._index is not None and not getattr(self._index, "is_noop", False)
        if not stats["enabled"]:
            stats["status"] = "disabled"
        elif stats["failed"] or stats["dropped"]:
            stats["status"] = "degraded"
        elif stats["pending"]:
            stats["status"] = "busy"
        elif not stats["succeeded"]:
            stats["status"] = "unknown"
        else:
            # Idle means no work is queued; it does not assert that an external
            # index is globally healthy or that every document is searchable.
            stats["status"] = "idle"
        return stats

    # -- low-level txn / error mapping --------------------------------------

    @contextmanager
    def _begin(self) -> Iterator[sa.Connection]:
        """Open a write scope, translating store-unreachable into a structured error.

        A DSN that is down, times out, or drops mid-statement raises
        :class:`MemoryStoreUnavailable` rather than yielding an empty result.
        When bound to a test connection, runs inside a SAVEPOINT so the outer
        transaction can roll the whole test back.
        """
        if self._bind is not None:
            with self._bind.begin_nested():
                yield self._bind
            return
        try:
            with self._engine.begin() as conn:  # type: ignore[union-attr]
                yield conn
        except (OperationalError, SATimeoutError) as exc:
            raise MemoryStoreUnavailable(
                "memory store is unreachable",
                details={"cause": type(exc).__name__},
            ) from exc

    @contextmanager
    def _connect(self) -> Iterator[sa.Connection]:
        if self._bind is not None:
            yield self._bind
            return
        try:
            with self._engine.connect() as conn:  # type: ignore[union-attr]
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
    ) -> tuple[str, bool]:
        """Insert one event row; idempotent on idempotency_key.

        Returns ``(event_id, created)``. On replay (same key) ``created`` is
        False and the *existing* event id is returned — no duplicate, no error.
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
        existing = conn.execute(
            text(
                f"""
                SELECT id FROM {SCHEMA}.investigation_events
                WHERE tenant = :tenant AND user_id = :user_id
                  AND investigation_id = :investigation_id
                  AND idempotency_key = :idempotency_key
                """
            ),
            {**scope.as_params(), "idempotency_key": idempotency_key},
        ).first()
        if existing is None:  # pragma: no cover - conflict implies a row exists
            raise MemoryStoreUnavailable("idempotent insert lost its conflicting row")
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

    def start_investigation(
        self,
        scope: Scope,
        *,
        title: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Begin (or no-op re-begin) an investigation. Returns the scope echo.

        Idempotent: calling twice with the same key does not append a second
        ``investigation_started`` event.
        """
        payload = {"title": title} if title else {}
        with self._begin() as conn:
            event_id, _created = self._append_event(
                conn, scope, VERB_START, payload, idempotency_key
            )
        return {
            "investigation_id": scope.investigation_id,
            "tenant": scope.tenant,
            "user_id": scope.user_id,
            "event_id": event_id,
            "title": title,
        }

    def record_finding(
        self,
        scope: Scope,
        *,
        summary: str,
        detail: dict[str, Any] | None = None,
        status: str = "open",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Append a finding event and project it into ``findings`` (same txn)."""
        if not summary or not summary.strip():
            raise ValidationError("finding summary must be non-empty")
        # Validate BEFORE anything is written: a typo'd status (e.g. 'decieded')
        # must raise here and never reach the event log / findings projection,
        # where recall would silently mis-file (or drop) the conclusion.
        if status not in FINDING_STATUSES:
            raise ValidationError(
                f"status must be one of {sorted(FINDING_STATUSES)}",
                details={"field": "status"},
            )
        detail = detail or {}
        # Event payload is STRUCTURE only (summary is a short label, not PII body).
        payload = {"summary": summary, "status": status, "has_detail": bool(detail)}
        with self._begin() as conn:
            event_id, created = self._append_event(
                conn, scope, VERB_FINDING, payload, idempotency_key
            )
            if created:
                conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.findings
                            (investigation_id, tenant, user_id, event_id,
                             summary, detail, status)
                        VALUES
                            (:investigation_id, :tenant, :user_id, :event_id,
                             :summary, CAST(:detail_json AS jsonb), :status)
                        ON CONFLICT (event_id) DO NOTHING
                        """
                    ),
                    {
                        **scope.as_params(),
                        "event_id": event_id,
                        "summary": summary,
                        "detail_json": _json(detail),
                        "status": status,
                    },
                )
        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                summary,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": "finding",
                    "status": status,
                },
            )
        return {"event_id": event_id, "summary": summary, "status": status}

    def record_ruled_out(
        self,
        scope: Scope,
        *,
        direction: str,
        reason: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Append a ruled-out event and project it into ``ruled_out`` (same txn)."""
        if not direction or not direction.strip():
            raise ValidationError("ruled_out direction must be non-empty")
        payload = {"direction": direction, "has_reason": bool(reason)}
        with self._begin() as conn:
            event_id, created = self._append_event(
                conn, scope, VERB_RULED_OUT, payload, idempotency_key
            )
            if created:
                conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.ruled_out
                            (investigation_id, tenant, user_id, event_id,
                             direction, reason)
                        VALUES
                            (:investigation_id, :tenant, :user_id, :event_id,
                             :direction, :reason)
                        ON CONFLICT (event_id) DO NOTHING
                        """
                    ),
                    {
                        **scope.as_params(),
                        "event_id": event_id,
                        "direction": direction,
                        "reason": reason,
                    },
                )
        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                direction,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": "ruled_out",
                    "reason": reason,
                },
            )
        return {"event_id": event_id, "direction": direction, "reason": reason}

    def record_claim_provenance(
        self,
        scope: Scope,
        *,
        claim: str,
        source_ref: str | None = None,
        source_version: str | None = None,
        source_title: str | None = None,
        source_metadata: dict[str, Any] | None = None,
        locator: dict[str, Any] | None = None,
        patent_claim_no: str | None = None,
        stance: str = "uncertain",
        confidence: float | None = None,
        jurisdiction: str | None = None,
        quote: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Record claim->source provenance.

        The raw ``quote`` (PII) is written ONLY to ``claim_content`` and
        referenced by ``content_id``; it never enters the event payload. If a
        ``source_ref`` is given, a ``sources`` projection row is upserted (by
        scope + ref + version) so the provenance can FK to it — repeated
        citations of the same document share ONE row, and the newest citation's
        ``source_title``/``source_metadata`` refresh it (last write wins). All
        in one transaction.
        """
        if not claim or not claim.strip():
            raise ValidationError("claim must be non-empty")
        if stance not in ("support", "contradict", "uncertain"):
            raise ValidationError(
                "stance must be support|contradict|uncertain",
                details={"stance": stance},
            )
        # Validate BEFORE anything is written (same contract as `status` on
        # record_finding): an out-of-range confidence must raise here and never
        # reach the event log / projections, where it would silently corrupt
        # every salience ranking that reads it.
        if confidence is not None and not _valid_confidence(confidence):
            raise ValidationError(
                "confidence must be a number in [0, 1]",
                details={"field": "confidence"},
            )
        if source_metadata is not None and not isinstance(source_metadata, dict):
            raise ValidationError(
                "source_metadata must be a mapping",
                details={"field": "source_metadata"},
            )
        locator = locator or {}
        # Payload carries pointers/structure, never the quote text (or the
        # source metadata values — keys only).
        payload = {
            "claim": claim,
            "stance": stance,
            "source_ref": source_ref,
            "has_quote": bool(quote),
            "has_title": bool(source_title),
            "source_metadata_keys": sorted((source_metadata or {}).keys()),
            "locator_keys": sorted(locator.keys()),
        }
        with self._begin() as conn:
            event_id, created = self._append_event(
                conn, scope, VERB_PROVENANCE, payload, idempotency_key
            )
            result: dict[str, Any] = {
                "event_id": event_id,
                "claim": claim,
                "stance": stance,
            }
            if not created:
                # Replay: return the existing provenance row id if present.
                existing = conn.execute(
                    text(
                        f"""
                        SELECT id, content_id FROM {SCHEMA}.claim_provenance
                        WHERE event_id = :event_id
                          AND tenant = :tenant AND user_id = :user_id
                          AND investigation_id = :investigation_id
                        """
                    ),
                    {**scope.as_params(), "event_id": event_id},
                ).first()
                if existing is not None:
                    result["provenance_id"] = str(existing[0])
                    result["content_id"] = str(existing[1]) if existing[1] is not None else None
            else:
                # raw quote -> claim_content (the only PII home)
                content_id: str | None = None
                if quote is not None:
                    content_id = conn.execute(
                        text(
                            f"""
                            INSERT INTO {SCHEMA}.claim_content (content)
                            VALUES (:content)
                            RETURNING id
                            """
                        ),
                        {"content": quote},
                    ).scalar_one()
                    content_id = str(content_id)

                # optional sources projection row (FK target for provenance).
                # Upsert by (scope, source_ref, source_version): citation events
                # are per-event rows, but a source is a logical document — N
                # citations of the same ref+version must share ONE row (unique
                # index sources_ref_version_uidx, migration 0004). The newest
                # citation's title/metadata refresh the row (last write wins);
                # the row keeps the FIRST event_id that introduced it.
                source_id: str | None = None
                if source_ref:
                    source_id = conn.execute(
                        text(
                            f"""
                            INSERT INTO {SCHEMA}.sources
                                (investigation_id, tenant, user_id, event_id,
                                 source_ref, source_version, title, metadata)
                            VALUES
                                (:investigation_id, :tenant, :user_id, :event_id,
                                 :source_ref, :source_version, :title,
                                 CAST(:metadata_json AS jsonb))
                            ON CONFLICT
                                (tenant, user_id, investigation_id,
                                 source_ref, source_version)
                                DO UPDATE SET
                                    title = EXCLUDED.title,
                                    metadata = EXCLUDED.metadata
                            RETURNING id
                            """
                        ),
                        {
                            **scope.as_params(),
                            "event_id": event_id,
                            "source_ref": source_ref,
                            "source_version": source_version,
                            "title": source_title,
                            "metadata_json": _json(source_metadata or {}),
                        },
                    ).scalar_one()
                    source_id = str(source_id)

                provenance_id = conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.claim_provenance
                            (investigation_id, tenant, user_id, event_id, claim,
                             source_id, source_version, locator, patent_claim_no,
                             stance, confidence, jurisdiction, content_id)
                        VALUES
                            (:investigation_id, :tenant, :user_id, :event_id, :claim,
                             :source_id, :source_version, CAST(:locator_json AS jsonb),
                             :patent_claim_no, :stance, :confidence, :jurisdiction,
                             :content_id)
                        ON CONFLICT (event_id) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        **scope.as_params(),
                        "event_id": event_id,
                        "claim": claim,
                        "source_id": source_id,
                        "source_version": source_version,
                        "locator_json": _json(locator),
                        "patent_claim_no": patent_claim_no,
                        "stance": stance,
                        "confidence": confidence,
                        "jurisdiction": jurisdiction,
                        "content_id": content_id,
                    },
                ).scalar_one()

                result["provenance_id"] = str(provenance_id)
                result["content_id"] = content_id
                result["source_id"] = source_id

        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                claim,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": "claim_provenance",
                    "stance": stance,
                },
            )
        return result

    # -- public API: reads --------------------------------------------------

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

    def list_investigations(
        self,
        scope: Scope,
        *,
        since: str | None = None,
        until: str | None = None,
        namespace: str | None = None,
    ) -> list[dict[str, Any]]:
        """List investigations visible in ``scope``.

        Listing happens before the caller has selected an ``investigation_id``,
        so only the ``Scope``'s owner dimensions matter here. The same
        isolation rule still applies, via :func:`_read_filter`: a personal
        scope sees strictly its own rows; a shared (team) scope sees the union
        of all members' rows in the tenant (the repo does NOT re-check
        membership — the resolver owns authorization). The optional half-open
        window ``[since, until)`` restricts the activity each CTE sees — an
        investigation surfaces only if something happened inside the window.

        The optional ``namespace`` filter restricts the listing to event
        groups that belong to that namespace (window-independent — it decides
        what a group IS, not when it moved).  Event rows do not carry a
        namespace column: ``memory_recorded`` payloads declare theirs, so
        those groups match on ``payload->>'namespace'``.  The investigation
        namespace is identified structurally — its groups are exactly those
        opened by an ``investigation_started`` event (``start_investigation``
        only accepts an investigation scope), which is also what de-noises
        the listing: general-memory event groups (uuid5 group ids, title-less)
        never carry that verb.  One known edge: a finding recorded without
        ever calling ``start_investigation`` lands in a start-less group and
        is not matched by ``namespace="investigation"`` (the same edge the
        CLI's display-side heuristic has).
        """
        since_dt, until_dt = _parse_time_window(since, until)
        filter_sql, filter_params = _read_filter(scope)
        window_conditions = ""
        params: dict[str, Any] = dict(filter_params)
        if since_dt is not None:
            window_conditions += " AND created_at >= :since"
            params["since"] = since_dt
        if until_dt is not None:
            window_conditions += " AND created_at < :until"
            params["until"] = until_dt

        namespace_conditions = ""
        if namespace is not None:
            if not namespace.strip():
                raise ValidationError(
                    "namespace must be a non-empty string",
                    details={"field": "namespace"},
                )
            if namespace == "investigation":
                namespace_conditions = (
                    f"AND EXISTS (SELECT 1 FROM {SCHEMA}.investigation_events se"
                    " WHERE se.investigation_id = i.investigation_id"
                    f" AND {filter_sql}"
                    " AND se.verb = :start_verb)"
                )
            else:
                namespace_conditions = (
                    f"AND EXISTS (SELECT 1 FROM {SCHEMA}.investigation_events se"
                    " WHERE se.investigation_id = i.investigation_id"
                    f" AND {filter_sql}"
                    " AND se.payload ->> 'namespace' = :namespace)"
                )
                params["namespace"] = namespace

        with self._connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    WITH scoped_events AS (
                        SELECT id, investigation_id, verb, payload, created_at
                        FROM {SCHEMA}.investigation_events
                        WHERE {filter_sql}
                          {window_conditions}
                    ),
                    investigations AS (
                        SELECT investigation_id, max(created_at) AS last_activity
                        FROM scoped_events
                        GROUP BY investigation_id
                    ),
                    titles AS (
                        SELECT DISTINCT ON (investigation_id)
                               investigation_id,
                               NULLIF(payload ->> 'title', '') AS title
                        FROM scoped_events
                        WHERE verb = :start_verb
                          AND NULLIF(payload ->> 'title', '') IS NOT NULL
                        ORDER BY investigation_id, created_at DESC, id DESC
                    ),
                    finding_counts AS (
                        SELECT investigation_id, count(*) AS finding_count
                        FROM {SCHEMA}.findings
                        WHERE {filter_sql}
                          {window_conditions}
                        GROUP BY investigation_id
                    ),
                    ruled_out_counts AS (
                        SELECT investigation_id, count(*) AS ruled_out_count
                        FROM {SCHEMA}.ruled_out
                        WHERE {filter_sql}
                          {window_conditions}
                        GROUP BY investigation_id
                    ),
                    provenance_counts AS (
                        SELECT investigation_id, count(*) AS provenance_count
                        FROM {SCHEMA}.claim_provenance
                        WHERE {filter_sql}
                          {window_conditions}
                        GROUP BY investigation_id
                    )
                    SELECT i.investigation_id,
                           t.title,
                           COALESCE(f.finding_count, 0) AS finding_count,
                           COALESCE(r.ruled_out_count, 0) AS ruled_out_count,
                           COALESCE(p.provenance_count, 0) AS provenance_count,
                           i.last_activity
                    FROM investigations i
                    LEFT JOIN titles t USING (investigation_id)
                    LEFT JOIN finding_counts f USING (investigation_id)
                    LEFT JOIN ruled_out_counts r USING (investigation_id)
                    LEFT JOIN provenance_counts p USING (investigation_id)
                    WHERE 1 = 1
                      {namespace_conditions}
                    ORDER BY i.last_activity DESC
                    """
                ),
                {**params, "start_verb": VERB_START},
            ).all()

        return [
            {
                "id": str(r.investigation_id),
                "title": r.title,
                "finding_count": int(r.finding_count),
                "ruled_out_count": int(r.ruled_out_count),
                "provenance_count": int(r.provenance_count),
                "last_activity": r.last_activity.isoformat(),
            }
            for r in rows
        ]

    def recall(
        self,
        scope: Scope,
        *,
        use_llm: bool = True,
        since: str | None = None,
        until: str | None = None,
        budget_chars: int | None = None,
    ) -> Recall:
        """Return a COMPRESSION of the investigation — not a raw timeline.

        Hybrid pipeline (see :mod:`extensions.memory.recall`):
          1. read the scoped projection rows (selection NEVER re-scopes — the
             rows are exactly what :func:`_read_filter` admits: personal =
             ``(tenant, user, investigation_id)``, shared = the whole team's
             investigation), each SELECT bounded by a SQL LIMIT (generous headroom
             over the selection-layer count caps — see
             :func:`recall.recall_fetch_limits`) so a long investigation never
             loads unbounded history;
          2. :func:`select_salient` — deterministic SELECTION into four genuinely
             distinct axes (priorities / settled / gaps / real citations);
          3. :func:`narrate` — LLM prose if a key is configured, else a stable
             deterministic heuristic narrative built from the slice.

        The four-axis envelope (``what_matters_now / decided / still_open /
        why``) is preserved verbatim regardless of which narrative path runs.

        The optional half-open window ``[since, until)`` (ISO-8601; ``since``
        inclusive, ``until`` exclusive; naive values read as UTC) filters the
        FINDINGS / RULED-OUT / PROVENANCE rows feeding the compression — i.e.
        "what changed in this window" — while the investigation itself must
        still exist outside the window (existence is not window-filtered).

        The optional ``budget_chars`` (positive int; ``None`` = unbounded,
        the legacy shape) packs the envelope highest-salience-first under a
        deterministic char budget and attaches a ``budget`` honesty block to
        the result: ``{limit, used, dropped: {axis: n}, fetch: {table:
        {limit, returned}}}``. Count caps (top-N, citations-per-claim) still
        apply before packing; ``fetch.returned == fetch.limit`` signals the
        SQL layer may have left rows behind.
        """
        from .recall import (
            FindingRow,
            ProvenanceRow,
            RuledOutRow,
            heuristic_narrative,
            narrate,
            pack_envelope,
            recall_fetch_limits,
            select_salient,
            validate_budget_chars,
        )

        budget_chars = validate_budget_chars(budget_chars)
        limits = recall_fetch_limits()

        since_dt, until_dt = _parse_time_window(since, until)
        window_conditions = ""
        prov_conditions = ""
        filter_sql, filter_params = _read_filter(scope)
        prov_filter_sql, _ = _read_filter(scope, alias="p.")
        params: dict[str, Any] = {**scope.as_params(), **filter_params}
        params["findings_limit"] = limits["findings"]
        params["ruled_limit"] = limits["ruled_out"]
        params["prov_limit"] = limits["provenance"]
        if since_dt is not None:
            window_conditions += " AND created_at >= :since"
            prov_conditions += " AND p.created_at >= :since"
            params["since"] = since_dt
        if until_dt is not None:
            window_conditions += " AND created_at < :until"
            prov_conditions += " AND p.created_at < :until"
            params["until"] = until_dt

        with self._connect() as conn:
            self._assert_exists(conn, scope)

            findings = conn.execute(
                text(
                    f"""
                    SELECT summary, status, detail FROM {SCHEMA}.findings
                    WHERE {filter_sql}
                      AND investigation_id = :investigation_id
                      {window_conditions}
                    ORDER BY created_at, id
                    LIMIT :findings_limit
                    """
                ),
                params,
            ).all()

            ruled = conn.execute(
                text(
                    f"""
                    SELECT direction, reason FROM {SCHEMA}.ruled_out
                    WHERE {filter_sql}
                      AND investigation_id = :investigation_id
                      {window_conditions}
                    ORDER BY created_at, id
                    LIMIT :ruled_limit
                    """
                ),
                params,
            ).all()

            # Full provenance rows (NOT just counts) so `why` carries real
            # citations. Quote is suppressed when the content row is redacted
            # (forget = redact => the quote disappears, the link stays).
            prov = conn.execute(
                text(
                    f"""
                    SELECT p.claim, p.stance, p.confidence, p.locator,
                           s.source_ref, c.content AS quote, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.sources s ON s.id = p.source_id
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE {prov_filter_sql}
                      AND p.investigation_id = :investigation_id
                      {prov_conditions}
                    ORDER BY p.created_at, p.id
                    LIMIT :prov_limit
                    """
                ),
                params,
            ).all()

        finding_rows = [
            FindingRow(summary=r.summary, status=r.status, detail=dict(r.detail or {}), seq=i)
            for i, r in enumerate(findings)
        ]
        ruled_rows = [RuledOutRow(direction=d, reason=rsn) for (d, rsn) in ruled]
        prov_rows = [
            ProvenanceRow(
                claim=r.claim,
                stance=r.stance,
                source_ref=r.source_ref,
                quote=(None if bool(r.redacted) else r.quote),
                confidence=float(r.confidence) if r.confidence is not None else None,
                locator=dict(r.locator or {}),
                seq=i,
            )
            for i, r in enumerate(prov)
        ]

        slice_ = select_salient(
            investigation_id=scope.investigation_id,
            findings=finding_rows,
            ruled_out=ruled_rows,
            provenance=prov_rows,
        )
        envelope = narrate(slice_) if use_llm else heuristic_narrative(slice_)

        budget: dict[str, Any] | None = None
        if budget_chars is not None:
            envelope, budget = pack_envelope(envelope, limit=budget_chars)
            budget["fetch"] = {
                "findings": {"limit": limits["findings"], "returned": len(findings)},
                "ruled_out": {"limit": limits["ruled_out"], "returned": len(ruled)},
                "provenance": {"limit": limits["provenance"], "returned": len(prov)},
            }
            envelope["budget"] = budget

        return Recall(
            investigation_id=scope.investigation_id,
            what_matters_now=envelope["what_matters_now"],
            decided=envelope["decided"],
            still_open=envelope["still_open"],
            why=envelope["why"],
            budget=budget,
        )

    def what_have_we_ruled_out(self, scope: Scope) -> list[dict[str, Any]]:
        """Scoped list of ruled-out directions with reasons."""
        filter_sql, filter_params = _read_filter(scope)
        with self._connect() as conn:
            self._assert_exists(conn, scope)
            rows = conn.execute(
                text(
                    f"""
                    SELECT direction, reason, created_at FROM {SCHEMA}.ruled_out
                    WHERE {filter_sql}
                      AND investigation_id = :investigation_id
                    ORDER BY created_at
                    """
                ),
                {**filter_params, "investigation_id": scope.event_group_id()},
            ).all()
        return [{"direction": d, "reason": r, "created_at": ts.isoformat()} for (d, r, ts) in rows]

    def provenance_for(self, scope: Scope, claim: str) -> list[dict[str, Any]]:
        """Return provenance rows for ``claim`` (scoped), with non-redacted quote text.

        Joins ``claim_content`` for the quote, but only returns it when the
        content row is not redacted (forget = redact => quote disappears, the
        structural provenance row stays).
        """
        if not claim or not claim.strip():
            raise ValidationError("claim must be non-empty")
        filter_sql, filter_params = _read_filter(scope, alias="p.")
        with self._connect() as conn:
            self._assert_exists(conn, scope)
            rows = conn.execute(
                text(
                    f"""
                    SELECT p.id, p.claim, p.stance, p.source_version, p.locator,
                           p.patent_claim_no, p.confidence, p.jurisdiction,
                           p.created_at,
                           s.source_ref, c.content, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.sources s ON s.id = p.source_id
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE {filter_sql}
                      AND p.investigation_id = :investigation_id
                      AND p.claim = :claim
                    ORDER BY p.created_at
                    """
                ),
                {**filter_params, "investigation_id": scope.event_group_id(), "claim": claim},
            ).all()
        out: list[dict[str, Any]] = []
        for r in rows:
            redacted = bool(r.redacted)
            out.append(
                {
                    "provenance_id": str(r.id),
                    "claim": r.claim,
                    "stance": r.stance,
                    "source_ref": r.source_ref,
                    "source_version": r.source_version,
                    "locator": r.locator,
                    "patent_claim_no": r.patent_claim_no,
                    "confidence": float(r.confidence) if r.confidence is not None else None,
                    "jurisdiction": r.jurisdiction,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "quote": None if redacted else r.content,
                    "redacted": redacted,
                }
            )
        return out

    def redact_claim_content(
        self,
        scope: Scope,
        *,
        provenance_id: str,
    ) -> dict[str, Any]:
        """Redact the stored quote behind one provenance row (PII removal).

        Sets ``redacted = true, content = NULL`` on the ``claim_content`` row
        this provenance row points at — the same contract forget documents for
        general memory. The structural citation (claim -> source link, locator,
        stance) stays, so the audit trail retains that a citation existed
        without the raw text. Every read path (``provenance_for``, recall's
        ``why``) already suppresses the quote once the flag is set.

        Scoped like every investigation verb: by default the provenance row
        must belong to the caller's ``(tenant, user_id, investigation_id)`` —
        otherwise this collapses to :class:`InvestigationNotFound`, so a
        cross-user attempt learns nothing about the row's existence. Under a
        shared (team) scope a missed author lookup escalates exactly once:
        the caller's role is re-read from ``memberships`` ON THE SAME
        TRANSACTION (design §4.6 — resolve-time data is never trusted), and
        ``role = 'owner'`` proceeds against the tenant-scoped row, auditing
        under :data:`VERB_REDACT_OWNER_OVERRIDE` with ``actor_sub`` taken from
        the scope; any other role collapses to NOT_FOUND like any miss.
        Personal scopes never consult ``memberships``.

        Idempotent: re-redacting an already-redacted quote is a no-op success
        that appends no second event. A provenance row with no quote at all is
        NOT_FOUND (nothing to redact).

        Returns ``{provenance_id, content_id, redacted, event_id,
        owner_override}`` — ``event_id`` is the id of the event whose
        projection wrote the claim into the semantic index, i.e. what the
        index purge seam ``RagflowIndex.delete_memory(tenant, event_id)``
        needs (``None`` when the row carries no event id); purging the index
        itself is the caller's job.
        """
        if not provenance_id or not str(provenance_id).strip():
            raise ValidationError(
                "provenance_id must be non-empty",
                details={"field": "provenance_id"},
            )
        try:
            pid = _uuid.UUID(str(provenance_id))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError(
                "provenance_id must be a valid UUID",
                details={"field": "provenance_id"},
            ) from exc

        with self._begin() as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT p.id, p.claim, p.event_id, p.content_id, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE p.id = :provenance_id
                      AND p.tenant = :tenant AND p.user_id = :user_id
                      AND p.investigation_id = :investigation_id
                    """
                ),
                {**scope.as_params(), "provenance_id": str(pid)},
            ).first()
            owner_override = False
            if row is None and scope.shared and self._caller_role(conn, scope) == "owner":
                # Owner override (design §4.6): the role is fetched on this
                # same connection/transaction, never from resolve-time data;
                # only 'owner' proceeds with the tenant-scoped re-lookup.
                row = conn.execute(
                    text(
                        f"""
                            SELECT p.id, p.claim, p.event_id, p.content_id,
                                   c.redacted
                            FROM {SCHEMA}.claim_provenance p
                            LEFT JOIN {SCHEMA}.claim_content c
                                ON c.id = p.content_id
                            WHERE p.id = :provenance_id
                              AND p.tenant = :tenant
                              AND p.investigation_id = :investigation_id
                            """
                    ),
                    {
                        "provenance_id": str(pid),
                        "tenant": scope.tenant,
                        "investigation_id": scope.event_group_id(),
                    },
                ).first()
                owner_override = row is not None
            if row is None:
                raise InvestigationNotFound(
                    "provenance not found in scope",
                    details={"provenance_id": str(pid)},
                )
            content_id = row.content_id
            if content_id is None:
                raise InvestigationNotFound(
                    "provenance has no quote to redact",
                    details={"provenance_id": str(pid), "reason": "no_quote"},
                )
            event_id = str(row.event_id) if row.event_id is not None else None
            if bool(row.redacted):
                # Replay-safe: already redacted -> no-op success, no new event.
                return {
                    "provenance_id": str(pid),
                    "content_id": str(content_id),
                    "redacted": True,
                    "event_id": event_id,
                    "owner_override": owner_override,
                }

            # Structure-only payload: never the quote text itself.
            payload: dict[str, Any] = {
                "provenance_id": str(pid),
                "content_id": str(content_id),
                "claim": row.claim,
            }
            if owner_override:
                payload["actor_sub"] = scope.user_id
            self._append_event(
                conn,
                scope,
                VERB_REDACT_OWNER_OVERRIDE if owner_override else VERB_REDACT,
                payload,
                None,
            )

            conn.execute(
                text(
                    f"""
                    UPDATE {SCHEMA}.claim_content
                    SET redacted = true, content = NULL
                    WHERE id = :content_id
                    """
                ),
                {"content_id": str(content_id)},
            )

        return {
            "provenance_id": str(pid),
            "content_id": str(content_id),
            "redacted": True,
            "event_id": event_id,
            "owner_override": owner_override,
        }

    def search_index(
        self,
        tenant: str,
        question: str,
        *,
        top_k: int = 3,
        threshold: float = 0.0,
    ) -> dict[str, Any]:
        """Search the derived RAGFlow memory index for *tenant*.

        Returns a dict with ``results`` (list) and an honest ``degraded`` flag
        when no index is configured or RAGFlow is unreachable.  The tenant filter
        is structurally enforced by the index client.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}
        try:
            results = self._index.search(tenant, question, top_k=top_k, threshold=threshold)
            return {"degraded": False, "results": results}
        except Exception as exc:
            logger.warning("search_index failed for tenant %r: %s", tenant, exc)
            return {"degraded": True, "reason": "ragflow_search_failed", "results": []}

    def search_corpus(self, tenant: str, question: str, *, top_k: int = 5) -> dict[str, Any]:
        """Retrieve document passages from the tenant-bound RAGFlow dataset.

        Unlike :meth:`search_index`, this does not apply the memory projection
        metadata filter, because uploaded corpus documents do not carry it.
        Tenant isolation comes from resolving the dataset server-side.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}
        try:
            return self._index.search_corpus(tenant, question, top_k=top_k)
        except Exception as exc:
            logger.warning("search_corpus failed for tenant %r: %s", tenant, type(exc).__name__)
            return {"degraded": True, "reason": "ragflow_corpus_retrieval_failed", "results": []}

    def corpus_dataset_id(self, tenant: str) -> str | None:
        """Resolve the dataset id bound to ``tenant`` for restricted integrations.

        This deliberately exposes no caller-supplied dataset override. The
        index remains the only authority for tenant-to-dataset binding.
        """
        if not tenant:
            raise ValueError("tenant is required")
        if self._index is None or getattr(self._index, "is_noop", False):
            return None
        try:
            return self._index.ensure_dataset(tenant)
        except Exception as exc:
            logger.warning("corpus dataset resolution failed: %s", type(exc).__name__)
            return None

    # -----------------------------------------------------------------------
    # General memory verbs (agent-agnostic remember / recall / forget).
    # -----------------------------------------------------------------------

    VERB_MEMORY = "memory_recorded"
    VERB_FORGET = "memory_forgotten"
    VERB_FORGET_OWNER_OVERRIDE = "memory_forgotten_owner_override"
    _MEMORY_KINDS: ClassVar[set[str]] = {
        "preference",
        "fact",
        "episode",
        "decision",
        "note",
        "summary",
    }

    def record_memory(
        self,
        scope: Scope,
        content: str,
        *,
        kind: str = "note",
        tags: dict[str, Any] | None = None,
        status: str = "active",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Store a general memory row scoped to (tenant, user, namespace, thread_id)."""
        if not content or not content.strip():
            raise ValidationError("content must be non-empty")
        if kind not in self._MEMORY_KINDS:
            raise ValidationError(
                f"kind must be one of {sorted(self._MEMORY_KINDS)}",
                details={"field": "kind"},
            )
        if status not in {"active", "forgotten"}:
            raise ValidationError(
                "status must be 'active' or 'forgotten'",
                details={"field": "status"},
            )

        tags = tags or {}
        payload = {
            "namespace": scope.namespace,
            "thread_id": scope.thread_id,
            "kind": kind,
            "tags": tags,
            "status": status,
        }

        with self._begin() as conn:
            event_id, created = self._append_event(
                conn,
                scope,
                self.VERB_MEMORY,
                payload,
                idempotency_key,
            )

            # Store content in redactable claim_content table for forget support.
            # ONLY on first write: on idempotent replay the memories INSERT
            # below ON-CONFLICTs and the fresh content_id would be discarded —
            # an orphan duplicate row holding PII that no forget can reach.
            content_id: Any = None
            if created:
                content_row = conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.claim_content (content)
                        VALUES (:content)
                        RETURNING id
                        """
                    ),
                    {"content": content.strip()},
                ).first()
                content_id = content_row[0] if content_row is not None else None

            memory_row = conn.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.memories
                        (tenant, user_id, investigation_id, namespace, thread_id,
                         kind, content, tags, event_id, status, content_id)
                    VALUES
                        (:tenant, :user_id, :investigation_id, :namespace, :thread_id,
                         :kind, :content, CAST(:tags AS jsonb), :event_id, :status, :content_id)
                    ON CONFLICT (event_id) DO NOTHING
                    RETURNING id, created_at
                    """
                ),
                {
                    **scope.as_params(),
                    "kind": kind,
                    "content": content.strip(),
                    "tags": _json(tags),
                    "event_id": event_id,
                    "status": status,
                    "content_id": content_id,
                },
            ).first()

            if memory_row is None:
                # Idempotent replay: fetch the existing row.
                memory_row = conn.execute(
                    text(
                        f"""
                        SELECT id, created_at FROM {SCHEMA}.memories
                        WHERE event_id = :event_id
                          AND tenant = :tenant
                          AND user_id = :user_id
                          AND namespace = :namespace
                          AND thread_id = :thread_id
                        """
                    ),
                    {
                        "event_id": event_id,
                        "tenant": scope.tenant,
                        "user_id": scope.user_id,
                        "namespace": scope.namespace,
                        "thread_id": scope.thread_id,
                    },
                ).first()

        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                content.strip(),
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": kind,
                    "status": status,
                },
            )

        return {
            "memory_id": str(memory_row[0]),
            "event_id": str(event_id),
            "namespace": scope.namespace,
            "thread_id": scope.thread_id,
            "kind": kind,
            "status": status,
            "created_at": memory_row[1].isoformat() if memory_row[1] else None,
        }

    def recall_memories(
        self,
        scope: Scope,
        *,
        query: str | None = None,
        kind: str | None = None,
        limit: int = 10,
        since: str | None = None,
        until: str | None = None,
        cross_scope: bool = False,
    ) -> list[dict[str, Any]]:
        """Return active memories scoped to the namespace/thread, newest first.

        Optional half-open time window ``[since, until)`` (ISO-8601; ``since``
        inclusive, ``until`` exclusive; naive values read as UTC). Default
        scope is the exact ``(namespace, thread_id)`` pair; ``cross_scope=True``
        opts in to unioning EVERY namespace/thread this identity owns — the
        :func:`_read_filter` conditions are always enforced, so cross-scope
        recall can never cross the identity boundary: the caller's own rows
        for a personal scope, the whole team's rows for a shared one.
        """
        if limit < 1:
            raise ValidationError("limit must be >= 1", details={"field": "limit"})
        since_dt, until_dt = _parse_time_window(since, until)

        filter_sql, filter_params = _read_filter(scope, alias="m.")
        conditions = [
            filter_sql,
            "m.status = 'active'",
        ]
        params: dict[str, Any] = dict(filter_params)
        if not cross_scope:
            conditions.append("m.namespace = :namespace")
            conditions.append("m.thread_id = :thread_id")
            params["namespace"] = scope.namespace
            params["thread_id"] = scope.thread_id
        if kind:
            conditions.append("m.kind = :kind")
            params["kind"] = kind
        if query:
            conditions.append("(m.content ILIKE :query OR m.tags::text ILIKE :query)")
            params["query"] = f"%{query}%"
        if since_dt is not None:
            conditions.append("m.created_at >= :since")
            params["since"] = since_dt
        if until_dt is not None:
            conditions.append("m.created_at < :until")
            params["until"] = until_dt

        where_clause = " AND ".join(conditions)
        with self._connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT m.id, m.namespace, m.thread_id, m.kind, m.content,
                           m.tags, m.status, m.event_id, m.created_at
                    FROM {SCHEMA}.memories m
                    WHERE {where_clause}
                    ORDER BY m.created_at DESC, m.id DESC
                    LIMIT :limit
                    """
                ),
                {**params, "limit": limit},
            ).all()

        return [
            {
                "memory_id": str(r.id),
                "namespace": r.namespace,
                "thread_id": r.thread_id,
                "kind": r.kind,
                "content": r.content,
                "tags": r.tags,
                "status": r.status,
                "event_id": str(r.event_id),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]

    def forget_memory(self, scope: Scope, memory_id: str) -> dict[str, Any]:
        """Soft-delete a memory: mark forgotten and redact its content.

        Author-only by default: the row must belong to the caller's
        ``(tenant, user_id, namespace, thread_id)`` — a teammate's attempt
        collapses to :class:`InvestigationNotFound`, learning nothing (design
        §4.6). Under a shared (team) scope a missed author lookup escalates
        exactly once: the caller's role is re-read from ``memberships`` ON THE
        SAME TRANSACTION (resolve-time data is never trusted — a demote
        mid-request is caught), and ``role = 'owner'`` proceeds against the
        tenant-scoped row, auditing under :data:`VERB_FORGET_OWNER_OVERRIDE`
        with ``actor_sub`` taken from the scope, never from caller input. Any
        other role collapses to NOT_FOUND like any miss. Personal scopes never
        consult ``memberships``.

        Idempotent: forgetting an already-forgotten memory is a no-op success
        that appends no second event.

        Returns ``{memory_id, status, event_id, owner_override}`` — the
        ``event_id`` (the recorded-memory event id, already selected with the
        row) is what the index purge seam ``RagflowIndex.delete_memory(tenant,
        event_id)`` needs.
        """
        if not memory_id or not memory_id.strip():
            raise ValidationError("memory_id must be non-empty")
        try:
            mid = _uuid.UUID(str(memory_id))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError(
                "memory_id must be a valid UUID",
                details={"field": "memory_id"},
            ) from exc

        with self._begin() as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT m.id, m.event_id, m.content_id, m.status
                    FROM {SCHEMA}.memories m
                    WHERE m.id = :memory_id
                      AND m.tenant = :tenant
                      AND m.user_id = :user_id
                      AND m.namespace = :namespace
                      AND m.thread_id = :thread_id
                    """
                ),
                {
                    "memory_id": str(mid),
                    "tenant": scope.tenant,
                    "user_id": scope.user_id,
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                },
            ).first()
            owner_override = False
            if row is None and scope.shared and self._caller_role(conn, scope) == "owner":
                # Owner override (design §4.6): same-connection role fetch,
                # then a tenant-scoped re-lookup; only 'owner' proceeds.
                row = conn.execute(
                    text(
                        f"""
                            SELECT m.id, m.event_id, m.content_id, m.status
                            FROM {SCHEMA}.memories m
                            WHERE m.id = :memory_id
                              AND m.tenant = :tenant
                              AND m.namespace = :namespace
                              AND m.thread_id = :thread_id
                            """
                    ),
                    {
                        "memory_id": str(mid),
                        "tenant": scope.tenant,
                        "namespace": scope.namespace,
                        "thread_id": scope.thread_id,
                    },
                ).first()
                owner_override = row is not None
            if row is None:
                raise InvestigationNotFound(
                    "memory not found",
                    details={"memory_id": memory_id},
                )
            if row.status == "forgotten":
                return {
                    "memory_id": str(row.id),
                    "status": "forgotten",
                    "event_id": str(row.event_id),
                    "owner_override": owner_override,
                }

            payload: dict[str, Any] = {
                "namespace": scope.namespace,
                "thread_id": scope.thread_id,
                "memory_id": str(row.id),
            }
            if owner_override:
                payload["actor_sub"] = scope.user_id
            self._append_event(
                conn,
                scope,
                self.VERB_FORGET_OWNER_OVERRIDE if owner_override else self.VERB_FORGET,
                payload,
                None,
            )

            if owner_override:
                # The row belongs to another member, so the author-scoped
                # UPDATE below would miss it. ``id`` is the PRIMARY KEY and
                # the re-lookup above already gated it, so id + tenant is
                # exact.
                conn.execute(
                    text(
                        f"""
                        UPDATE {SCHEMA}.memories
                        SET status = 'forgotten', content = NULL, updated_at = now()
                        WHERE id = :memory_id
                          AND tenant = :tenant
                        """
                    ),
                    {"memory_id": str(row.id), "tenant": scope.tenant},
                )
            else:
                conn.execute(
                    text(
                        f"""
                        UPDATE {SCHEMA}.memories
                        SET status = 'forgotten', content = NULL, updated_at = now()
                        WHERE id = :memory_id
                          AND tenant = :tenant
                          AND user_id = :user_id
                          AND namespace = :namespace
                          AND thread_id = :thread_id
                        """
                    ),
                    {
                        "memory_id": str(row.id),
                        "tenant": scope.tenant,
                        "user_id": scope.user_id,
                        "namespace": scope.namespace,
                        "thread_id": scope.thread_id,
                    },
                )

            if row.content_id:
                conn.execute(
                    text(
                        f"""
                        UPDATE {SCHEMA}.claim_content
                        SET redacted = true
                        WHERE id = :content_id
                        """
                    ),
                    {"content_id": str(row.content_id)},
                )

            return {
                "memory_id": str(row.id),
                "status": "forgotten",
                "event_id": str(row.event_id),
                "owner_override": owner_override,
            }

    def list_memories(
        self,
        scope: Scope,
        *,
        since: str | None = None,
        until: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return a summary of (namespace, thread_id) pairs that have memories.

        Scoped by :func:`_read_filter`: a personal scope summarizes only its
        own rows; a shared (team) scope summarizes the union of all members'
        rows in the tenant. ``memory_count`` counts only active (non-forgotten)
        memories, but the summary itself includes namespaces whose memories
        have all been forgotten so the audit trail remains discoverable. The
        optional half-open window ``[since, until)`` restricts which memories
        count — summaries then reflect in-window activity only.
        """
        since_dt, until_dt = _parse_time_window(since, until)
        filter_sql, filter_params = _read_filter(scope)
        conditions = [filter_sql]
        params: dict[str, Any] = dict(filter_params)
        if since_dt is not None:
            conditions.append("created_at >= :since")
            params["since"] = since_dt
        if until_dt is not None:
            conditions.append("created_at < :until")
            params["until"] = until_dt
        where_clause = " AND ".join(conditions)
        with self._connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT namespace, thread_id,
                           count(*) FILTER (WHERE status = 'active') AS memory_count,
                           max(created_at) AS last_activity
                    FROM {SCHEMA}.memories
                    WHERE {where_clause}
                    GROUP BY namespace, thread_id
                    ORDER BY last_activity DESC
                    """
                ),
                params,
            ).all()
        return [
            {
                "namespace": r.namespace,
                "thread_id": r.thread_id,
                "memory_count": r.memory_count,
                "last_activity": r.last_activity.isoformat() if r.last_activity else None,
            }
            for r in rows
        ]


def _json(value: dict[str, Any]) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, default=str)
