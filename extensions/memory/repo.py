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
  never see user A's data.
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

import uuid as _uuid
import atexit
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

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

logger = logging.getLogger(__name__)

SCHEMA = "agents_memory"

# Best-effort background projection into the RAGFlow semantic index.  A small
# fixed pool keeps the number of concurrent OpenRouter embedding calls bounded.
_INDEX_WORKERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ragflow-index-")


def _shutdown_index_workers() -> None:
    try:
        _INDEX_WORKERS.shutdown(wait=False)
    except Exception:
        pass


atexit.register(_shutdown_index_workers)

# Verbs written to the event log. Kept small + explicit (positioning: memory
# verbs first). event_version pins the payload schema for future upcasting.
VERB_START = "investigation_started"
VERB_FINDING = "finding_recorded"
VERB_RULED_OUT = "ruled_out_recorded"
VERB_PROVENANCE = "claim_provenance_recorded"

_EVENT_VERSION = 1


@dataclass(frozen=True)
class Scope:
    """The namespacing tuple every memory operation is scoped by.

    Generalized from the original ``(tenant, user_id, investigation_id)``
    triple to ``(tenant, user_id, namespace, thread_id)``.  Investigations are
    simply ``namespace == "investigation"`` with a UUID ``thread_id``; general
    agent memory uses arbitrary namespaces and thread identifiers.

    A method that takes a ``Scope`` cannot silently forget one of the
    dimensions — that is the structural guard against the cross-tenant leak.
    """

    tenant: str
    user_id: str
    namespace: str = "investigation"
    thread_id: str = ""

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
        """
        if self.namespace == "investigation":
            return self.thread_id
        # Namespace DNS is arbitrary here; we only need stability per tuple.
        return str(
            _uuid.uuid5(
                _uuid.NAMESPACE_DNS,
                f"{self.tenant}:{self.user_id}:{self.namespace}:{self.thread_id}",
            )
        )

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
    """

    investigation_id: str
    what_matters_now: list[str] = field(default_factory=list)
    decided: list[str] = field(default_factory=list)
    still_open: list[str] = field(default_factory=list)
    why: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "investigation_id": self.investigation_id,
            "what_matters_now": self.what_matters_now,
            "decided": self.decided,
            "still_open": self.still_open,
            "why": self.why,
        }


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
        index: "RagflowIndex | None" = None,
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
        index: "RagflowIndex | None" = None,
    ) -> MemoryRepo:
        url = resolve_dsn(APP_DSN_ENV)
        return cls.from_url(url, connect_timeout=connect_timeout, index=index)

    @classmethod
    def from_url(
        cls,
        url: str,
        *,
        connect_timeout: int = 5,
        index: "RagflowIndex | None" = None,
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
        index: "RagflowIndex | None" = None,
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
        or slow RAGFlow can never fail a memory write.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return

        def _run() -> None:
            try:
                getattr(self._index, fn_name)(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "RAGFlow index projection %s failed (best-effort): %s",
                    fn_name,
                    exc,
                    exc_info=False,
                )

        _INDEX_WORKERS.submit(_run)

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
        ``source_ref`` is given, a ``sources`` projection row is upserted so the
        provenance can FK to it. All in one transaction.
        """
        if not claim or not claim.strip():
            raise ValidationError("claim must be non-empty")
        if stance not in ("support", "contradict", "uncertain"):
            raise ValidationError(
                "stance must be support|contradict|uncertain",
                details={"stance": stance},
            )
        locator = locator or {}
        # Payload carries pointers/structure, never the quote text.
        payload = {
            "claim": claim,
            "stance": stance,
            "source_ref": source_ref,
            "has_quote": bool(quote),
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
                    result["content_id"] = (
                        str(existing[1]) if existing[1] is not None else None
                    )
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

                # optional sources projection row (FK target for provenance)
                source_id: str | None = None
                if source_ref:
                    source_id = conn.execute(
                        text(
                            f"""
                            INSERT INTO {SCHEMA}.sources
                                (investigation_id, tenant, user_id, event_id,
                                 source_ref, source_version)
                            VALUES
                                (:investigation_id, :tenant, :user_id, :event_id,
                                 :source_ref, :source_version)
                            ON CONFLICT (event_id) DO NOTHING
                            RETURNING id
                            """
                        ),
                        {
                            **scope.as_params(),
                            "event_id": event_id,
                            "source_ref": source_ref,
                            "source_version": source_version,
                        },
                    ).scalar_one_or_none()
                    source_id = str(source_id) if source_id is not None else None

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
        """Ownership-404 guard: raise NOT_FOUND if the scope has no events.

        A cross-tenant read lands here and collapses to NOT_FOUND — user B never
        learns whether user A's investigation exists.
        """
        found = conn.execute(
            text(
                f"""
                SELECT 1 FROM {SCHEMA}.investigation_events
                WHERE tenant = :tenant AND user_id = :user_id
                  AND investigation_id = :investigation_id
                LIMIT 1
                """
            ),
            scope.as_params(),
        ).first()
        if found is None:
            raise InvestigationNotFound(
                "no investigation in scope",
                details={"investigation_id": scope.investigation_id},
            )

    def list_investigations(self, *, tenant: str, user_id: str) -> list[dict[str, Any]]:
        """List investigations owned by ``(tenant, user_id)``.

        ``Scope`` is intentionally not used here because listing happens before
        the caller has selected an ``investigation_id``. The same isolation rule
        still applies: every CTE is strictly filtered by both owner dimensions,
        so a different tenant or user gets no rows.
        """
        for name, value in (("tenant", tenant), ("user_id", user_id)):
            if not value or not str(value).strip():
                raise ValidationError(
                    f"{name} must be a non-empty string",
                    details={"field": name},
                )

        with self._connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    WITH scoped_events AS (
                        SELECT id, investigation_id, verb, payload, created_at
                        FROM {SCHEMA}.investigation_events
                        WHERE tenant = :tenant AND user_id = :user_id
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
                        WHERE tenant = :tenant AND user_id = :user_id
                        GROUP BY investigation_id
                    ),
                    ruled_out_counts AS (
                        SELECT investigation_id, count(*) AS ruled_out_count
                        FROM {SCHEMA}.ruled_out
                        WHERE tenant = :tenant AND user_id = :user_id
                        GROUP BY investigation_id
                    ),
                    provenance_counts AS (
                        SELECT investigation_id, count(*) AS provenance_count
                        FROM {SCHEMA}.claim_provenance
                        WHERE tenant = :tenant AND user_id = :user_id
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
                    ORDER BY i.last_activity DESC
                    """
                ),
                {"tenant": tenant, "user_id": user_id, "start_verb": VERB_START},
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

    def recall(self, scope: Scope, *, use_llm: bool = True) -> Recall:
        """Return a COMPRESSION of the investigation — not a raw timeline.

        Hybrid pipeline (see :mod:`extensions.memory.recall`):
          1. read the scoped projection rows (this method keeps the
             ``(tenant, user, investigation_id)`` scope — selection NEVER
             re-scopes);
          2. :func:`select_salient` — deterministic SELECTION into four genuinely
             distinct axes (priorities / settled / gaps / real citations);
          3. :func:`narrate` — LLM prose if a key is configured, else a stable
             deterministic heuristic narrative built from the slice.

        The four-axis envelope (``what_matters_now / decided / still_open /
        why``) is preserved verbatim regardless of which narrative path runs.
        """
        from .recall import (
            FindingRow,
            ProvenanceRow,
            RuledOutRow,
            heuristic_narrative,
            narrate,
            select_salient,
        )

        with self._connect() as conn:
            self._assert_exists(conn, scope)

            findings = conn.execute(
                text(
                    f"""
                    SELECT summary, status, detail FROM {SCHEMA}.findings
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                    ORDER BY created_at
                    """
                ),
                scope.as_params(),
            ).all()

            ruled = conn.execute(
                text(
                    f"""
                    SELECT direction, reason FROM {SCHEMA}.ruled_out
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                    ORDER BY created_at
                    """
                ),
                scope.as_params(),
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
                    WHERE p.tenant = :tenant AND p.user_id = :user_id
                      AND p.investigation_id = :investigation_id
                    ORDER BY p.created_at
                    """
                ),
                scope.as_params(),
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

        return Recall(
            investigation_id=scope.investigation_id,
            what_matters_now=envelope["what_matters_now"],
            decided=envelope["decided"],
            still_open=envelope["still_open"],
            why=envelope["why"],
        )

    def what_have_we_ruled_out(self, scope: Scope) -> list[dict[str, Any]]:
        """Scoped list of ruled-out directions with reasons."""
        with self._connect() as conn:
            self._assert_exists(conn, scope)
            rows = conn.execute(
                text(
                    f"""
                    SELECT direction, reason, created_at FROM {SCHEMA}.ruled_out
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                    ORDER BY created_at
                    """
                ),
                scope.as_params(),
            ).all()
        return [
            {"direction": d, "reason": r, "created_at": ts.isoformat()}
            for (d, r, ts) in rows
        ]

    def provenance_for(self, scope: Scope, claim: str) -> list[dict[str, Any]]:
        """Return provenance rows for ``claim`` (scoped), with non-redacted quote text.

        Joins ``claim_content`` for the quote, but only returns it when the
        content row is not redacted (forget = redact => quote disappears, the
        structural provenance row stays).
        """
        if not claim or not claim.strip():
            raise ValidationError("claim must be non-empty")
        with self._connect() as conn:
            self._assert_exists(conn, scope)
            rows = conn.execute(
                text(
                    f"""
                    SELECT p.id, p.claim, p.stance, p.source_version, p.locator,
                           p.patent_claim_no, p.confidence, p.jurisdiction,
                           s.source_ref, c.content, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.sources s ON s.id = p.source_id
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE p.tenant = :tenant AND p.user_id = :user_id
                      AND p.investigation_id = :investigation_id
                      AND p.claim = :claim
                    ORDER BY p.created_at
                    """
                ),
                {**scope.as_params(), "claim": claim},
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
                    "quote": None if redacted else r.content,
                    "redacted": redacted,
                }
            )
        return out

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
        except Exception as exc:  # noqa: BLE001
            logger.warning("search_index failed for tenant %r: %s", tenant, exc)
            return {"degraded": True, "reason": "ragflow_search_failed", "results": []}

    # -----------------------------------------------------------------------
    # General memory verbs (agent-agnostic remember / recall / forget).
    # -----------------------------------------------------------------------

    VERB_MEMORY = "memory_recorded"
    VERB_FORGET = "memory_forgotten"
    _MEMORY_KINDS = {"preference", "fact", "episode", "decision", "note", "summary"}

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
    ) -> list[dict[str, Any]]:
        """Return active memories scoped to the namespace/thread, newest first."""
        if limit < 1:
            raise ValidationError("limit must be >= 1", details={"field": "limit"})

        conditions = [
            "m.tenant = :tenant",
            "m.user_id = :user_id",
            "m.namespace = :namespace",
            "m.thread_id = :thread_id",
            "m.status = 'active'",
        ]
        params: dict[str, Any] = {
            "tenant": scope.tenant,
            "user_id": scope.user_id,
            "namespace": scope.namespace,
            "thread_id": scope.thread_id,
        }
        if kind:
            conditions.append("m.kind = :kind")
            params["kind"] = kind
        if query:
            conditions.append("(m.content ILIKE :query OR m.tags::text ILIKE :query)")
            params["query"] = f"%{query}%"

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
        """Soft-delete a memory: mark forgotten and redact its content."""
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
            if row is None:
                raise InvestigationNotFound(
                    "memory not found",
                    details={"memory_id": memory_id},
                )
            if row.status == "forgotten":
                return {"memory_id": str(row.id), "status": "forgotten"}

            self._append_event(
                conn,
                scope,
                self.VERB_FORGET,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "memory_id": str(row.id),
                },
                None,
            )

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

            return {"memory_id": str(row.id), "status": "forgotten"}

    def list_memories(
        self,
        *,
        tenant: str,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """Return a summary of (namespace, thread_id) pairs that have memories.

        ``memory_count`` counts only active (non-forgotten) memories, but the
        summary itself includes namespaces whose memories have all been forgotten
        so the audit trail remains discoverable.
        """
        with self._connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT namespace, thread_id,
                           count(*) FILTER (WHERE status = 'active') AS memory_count,
                           max(created_at) AS last_activity
                    FROM {SCHEMA}.memories
                    WHERE tenant = :tenant AND user_id = :user_id
                    GROUP BY namespace, thread_id
                    ORDER BY last_activity DESC
                    """
                ),
                {"tenant": tenant, "user_id": user_id},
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
