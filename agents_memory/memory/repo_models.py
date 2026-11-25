"""Value types, verbs and pure helpers shared by the MemoryRepo mixins."""

from __future__ import annotations

import uuid as _uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .errors import ValidationError

SCHEMA = "agents_memory"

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
    :func:`agents_memory.memory.scopes.scope_for`, never passed by callers.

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
    * ``items``           — only when asked (``with_items``), the same axes as codes with no English text (I18N-10):
                            ``{what_matters_now: [{summary, tags}], decided: [{summary,
                            kind, reason?}], still_open: [{summary, gap}], overflow}``
                            (``gap`` is ``no_provenance`` or ``weak_evidence``); the three
                            string lists stay for one release, and a ``still_open`` line is
                            its summary alone (I-048 a).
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
    items: dict[str, Any] | None = None
    budget: dict[str, Any] | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)  # e.g. NARRATIVE_FALLBACK

    def to_dict(self) -> dict[str, Any]:
        d = {
            "investigation_id": self.investigation_id,
            "what_matters_now": self.what_matters_now,
            "decided": self.decided,
            "still_open": self.still_open,
            "why": self.why,
        }
        if self.items is not None:
            d["items"] = self.items
        if self.budget is not None:
            d["budget"] = self.budget
        if self.warnings:
            d["warnings"] = self.warnings
        return d


def _json(value: dict[str, Any]) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, default=str)
