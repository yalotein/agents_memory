"""Hybrid recall orchestration: fetch limits, envelope budget, public API.

The *intelligence* behind ``recall_investigation`` is split across two layers,
each independently testable:

1. **Selection (deterministic, pure).**
   :mod:`agents_memory.memory.recall_select` — :func:`select_salient` there turns
   the scoped projection rows into a four-axis :class:`SalientSlice`
   (what_matters_now / decided / still_open / why).

2. **Narrative (LLM, optional).** :mod:`agents_memory.memory.recall_llm` —
   :func:`narrate` renders the slice into per-axis prose with a graceful
   heuristic fallback.

This module owns the orchestration seam between the repo and those layers: the
SQL fetch headroom (:func:`recall_fetch_limits`), the envelope char budget
(:func:`pack_envelope`), and the re-exported public surface importers code
against (``from .recall import ...`` keeps working unchanged).
"""

from __future__ import annotations

from typing import Any

from .errors import ValidationError
from .recall_llm import (
    LLMConfig,
    heuristic_narrative,
    load_llm_config,
    narrate,
)
from .recall_select import (
    DEFAULT_TOP_N,
    FINDING_STATUSES,
    Citation,
    FindingRow,
    ProvenanceRow,
    RuledOutRow,
    SalientSlice,
    _citation_index,  # noqa: F401 -- consumed by the live narrative gate
    select_salient,
)

# Default char budget for the compressed recall envelope (recall_investigation
# tool default). A char-based proxy — no tokenizer dependency: see
# :func:`pack_envelope` for the cost model.
DEFAULT_ENVELOPE_CHAR_BUDGET = 6000

# SQL fetch headroom for the three recall SELECTs (repo.recall), as a multiple
# of the selection-layer count caps. The DB read is bounded at HEADROOM x
# the caps so the deterministic selection always sees every row it could
# surface — the ranking considers all open findings, the decided axis lists
# every settled finding, and each surfaced conclusion can draw up to
# _MAX_CITES_PER_CLAIM receipts (each provenance row attaches to exactly one
# finding) — while a pathological investigation never loads unbounded history
# into the process. When a fetch SELECT returns exactly its limit, more rows
# may exist; the envelope's budget.fetch block reports limit vs returned.
RECALL_FETCH_HEADROOM = 10


def recall_fetch_limits() -> dict[str, int]:
    """Row caps for the three recall SELECTs in :meth:`MemoryRepo.recall`.

    findings/ruled_out: HEADROOM x DEFAULT_TOP_N (70). provenance: HEADROOM x
    DEFAULT_TOP_N x _MAX_CITES_PER_CLAIM (280) — the most receipts the `why`
    axis can surface. Documented in
    docs/issues/2026-09-27-memory-wedge-gaps.md (gap 4).
    """
    from .recall_select import _MAX_CITES_PER_CLAIM

    return {
        "findings": RECALL_FETCH_HEADROOM * DEFAULT_TOP_N,
        "ruled_out": RECALL_FETCH_HEADROOM * DEFAULT_TOP_N,
        "provenance": RECALL_FETCH_HEADROOM * DEFAULT_TOP_N * _MAX_CITES_PER_CLAIM,
    }


def validate_budget_chars(value: int | None) -> int | None:
    """Validate an optional envelope char budget (repo/tool boundary).

    ``None`` means "no budget" (the legacy unbounded envelope). A budget must
    be a positive int — bools, floats, and strings are rejected so MCP/CLI
    callers get the closed validation envelope, not a silent coercion.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationError(
            "budget_chars must be a positive integer",
            details={"field": "budget_chars"},
        )
    return value


# ---------------------------------------------------------------------------
# Envelope char budget: deterministic greedy packing.
# ---------------------------------------------------------------------------

# Fixed per-item serialization allowance on top of len(text): 2 JSON quotes +
# a comma-space list separator. It is a deliberate OVER-estimate so a kept item
# can never push the content total past the budget (used <= limit always holds).
_CONTENT_COST_ALLOWANCE = 4

# Axis packing order = salience: ranked priorities first, then the rationale
# (real citations), then the evidence gaps, then the settled list.
_BUDGET_AXES = ("what_matters_now", "why", "still_open", "decided")

# The heuristic renderer joins why-clauses with this exact separator; the
# budget packs why clause-by-clause by splitting on it. A verbatim quote that
# itself contains " | " can split mid-quote — the pack stays deterministic and
# the dropped counts stay honest, but a kept clause may show a partial quote.
_WHY_JOINER = " | "


def _content_cost(text: str) -> int:
    """Char-based budget proxy for one envelope item (no tokenizer dependency).

    The item's own length plus :data:`_CONTENT_COST_ALLOWANCE`; see the
    constant for why the guarantee ``used <= limit`` holds.
    """
    return len(text) + _CONTENT_COST_ALLOWANCE


def _pack_items(items: list[str], limit: int, used: int) -> tuple[list[str], int, int]:
    """Greedy skip-continue packing of one list axis.

    Items are considered in order (for what_matters_now that IS the salience
    ranking); an item that does not fit is dropped AND COUNTED, and packing
    continues so a later short item can still fit. Deterministic: same items
    and limit, same packed list, used total, and drop count.
    """
    kept: list[str] = []
    dropped = 0
    for item in items:
        cost = _content_cost(item)
        if used + cost <= limit:
            kept.append(item)
            used += cost
        else:
            dropped += 1
    return kept, used, dropped


def pack_envelope(envelope: dict[str, Any], *, limit: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pack a four-axis narrative envelope under a char budget.

    Deterministic greedy packing, highest-salience content first
    (what_matters_now -> why -> still_open -> decided). List axes pack
    item-by-item; the ``why`` string packs clause-by-clause on the renderer's
    ``" | "`` joiner. Whatever does not fit is dropped — never truncated
    mid-item — and reported under ``dropped`` per axis, so an agent can see
    exactly how much of the compression it is not seeing. The four axes are
    always present in the returned envelope (possibly empty).

    With ``items`` (I18N-10) in the envelope, the coded items pack FIRST: a
    client that asks for them reads the codes and words them itself, and each
    item repeats a line, so the lines are what waits for the budget that is left.

    Returns ``(packed_envelope, report)`` where report is
    ``{"limit", "used", "dropped"}`` with ``used <= limit`` guaranteed by
    construction. ``used`` counts content items under :func:`_content_cost`;
    it is a proxy, not a wire-size measurement — the JSON skeleton, axis keys,
    and the budget block itself are outside the budget.
    """
    limit = validate_budget_chars(limit)  # type: ignore[assignment]
    dropped = {axis: 0 for axis in _BUDGET_AXES}
    used = 0
    packed = dict(envelope)

    if "items" in envelope:
        dropped["items"] = 0
        items = dict(envelope["items"])
        for axis in ("what_matters_now", "still_open", "decided"):
            kept_items = []
            for item in items.get(axis) or []:
                cost = _content_cost(item["summary"] + (item.get("reason") or ""))
                if used + cost <= limit:
                    kept_items.append(item)
                    used += cost
                else:
                    dropped["items"] += 1
            items[axis] = kept_items
        packed["items"] = items

    kept, used, dropped["what_matters_now"] = _pack_items(
        [str(x) for x in (envelope.get("what_matters_now") or [])], limit, used
    )
    packed["what_matters_now"] = kept

    why = str(envelope.get("why") or "")
    kept_clauses: list[str] = []
    if why:
        for clause in why.split(_WHY_JOINER):
            cost = _content_cost(clause) + (len(_WHY_JOINER) if kept_clauses else 0)
            if used + cost <= limit:
                kept_clauses.append(clause)
                used += cost
            else:
                dropped["why"] += 1
    packed["why"] = _WHY_JOINER.join(kept_clauses)

    kept, used, dropped["still_open"] = _pack_items(
        [str(x) for x in (envelope.get("still_open") or [])], limit, used
    )
    packed["still_open"] = kept

    kept, used, dropped["decided"] = _pack_items(
        [str(x) for x in (envelope.get("decided") or [])], limit, used
    )
    packed["decided"] = kept

    report = {"limit": limit, "used": used, "dropped": dropped}
    return packed, report


__all__ = [
    "DEFAULT_ENVELOPE_CHAR_BUDGET",
    "DEFAULT_TOP_N",
    "FINDING_STATUSES",
    "RECALL_FETCH_HEADROOM",
    "Citation",
    "FindingRow",
    "LLMConfig",
    "ProvenanceRow",
    "RuledOutRow",
    "SalientSlice",
    "heuristic_narrative",
    "load_llm_config",
    "narrate",
    "pack_envelope",
    "recall_fetch_limits",
    "select_salient",
    "validate_budget_chars",
]
