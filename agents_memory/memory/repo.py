"""SQLAlchemy (2.x) repository over the agents_memory store (am_app / runtime).

This is the durable memory core for the wedge. Every mutation appends one row
to the append-only ``investigation_events`` log (an audit trail; the tables
cannot be rebuilt from it) and, in the *same transaction*, writes the corresponding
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

from .repo_base import _Base
from .repo_documents import _Documents
from .repo_index import (  # noqa: F401  (re-export: tests and callers)
    _index_projection_stats,
    _IndexProjection,
    _shutdown_index_workers,
)
from .repo_investigations import _Investigations
from .repo_memories import _Memories
from .repo_memories_forget import _MemoryForget
from .repo_models import (  # noqa: F401  (re-export: callers import these from repo)
    _EVENT_VERSION,
    SCHEMA,
    VERB_FINDING,
    VERB_PROVENANCE,
    VERB_REDACT,
    VERB_REDACT_OWNER_OVERRIDE,
    VERB_RULED_OUT,
    VERB_START,
    Recall,
    Scope,
    _parse_time_window,
)
from .repo_provenance import _Provenance
from .repo_reads import _Reads
from .repo_redact import _Redact


class MemoryRepo(
    _Base,
    _IndexProjection,
    _Investigations,
    _Reads,
    _Provenance,
    _Redact,
    _Documents,
    _Memories,
    _MemoryForget,
):
    """Repository over the agents_memory schema.

    Construct with an explicit SQLAlchemy URL, or use :meth:`from_env` to read
    ``AGENTS_MEMORY_DSN`` (am_app). The engine pins ``search_path`` and a short
    connect timeout so an unreachable DSN fails fast and structured.
    """
