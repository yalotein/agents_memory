"""Selection layer for hybrid recall: deterministic, pure.

``select_salient`` takes the already *scoped* projection rows (it never touches
the DB and never re-scopes — the ``(tenant, user, investigation_id)`` filter
stays in ``repo.py``) and computes a :class:`SalientSlice` with **four
genuinely distinct axes** — fixing the old de-alias bug where
``what_matters_now`` and ``still_open`` were the same list:

* ``what_matters_now`` — the live PRIORITIES: open findings RANKED by salience
  (contended/uncertain provenance first, then high-risk, then by recency),
  top-N with a ``+K more`` rollup. This is about *risk / what to act on*.
* ``decided``          — what is SETTLED: decided/closed findings, PLUS every
  ruled-out direction with its reason.
* ``still_open``       — the GAPS: open findings that have **no supporting
  provenance yet** (or only uncertain support) — the "needs evidence" set.
  Reads differently from ``what_matters_now`` by construction. Each line is the
  summary alone; why it is open is the ``gap`` code beside it in ``items``.
* ``why``              — real RATIONALE: the actual supporting + contradicting
  citations (source + quote + stance) for the contended conclusions, not a
  count tally.

The LLM narrative lives in :mod:`agents_memory.memory.recall_llm`; the envelope
budgeting and orchestration live in :mod:`agents_memory.memory.recall`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .recall_match import _relatedness

# Default top-N for the ranked what_matters_now axis (with +K more rollup).
DEFAULT_TOP_N = 7

# How many citations to surface per contended claim in `why`.
_MAX_CITES_PER_CLAIM = 4

_DECIDED_STATUSES = ("decided", "closed", "resolved")

# Valid statuses for a recorded finding: live threads are 'open'; the rest are
# the settled set recall recognizes. The repo write path validates against this
# tuple so a typo can never mis-file a conclusion where recall will not surface
# it as settled (or at all).
FINDING_STATUSES = ("open",) + _DECIDED_STATUSES


# ---------------------------------------------------------------------------
# Input row shapes (already scoped by the repo). Plain dataclasses so the
# selection layer is trivially unit-testable without a DB.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FindingRow:
    summary: str
    status: str
    detail: dict[str, Any] = field(default_factory=dict)
    # Monotonic ordinal (insertion order is fine); higher == more recent.
    seq: int = 0


@dataclass(frozen=True)
class RuledOutRow:
    direction: str
    reason: str | None = None


@dataclass(frozen=True)
class ProvenanceRow:
    claim: str
    stance: str  # support | contradict | uncertain
    source_ref: str | None = None
    quote: str | None = None
    confidence: float | None = None
    locator: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    # The claim's label as the publisher wrote it into the source's metadata, when it sends one
    # (agents_debate does). A finding that carries the same label is the claim itself, whatever
    # other finding repeats the claim's text.
    label: str | None = None


@dataclass(frozen=True)
class Citation:
    """A real provenance receipt that backs (or contests) a finding."""

    source_ref: str | None
    stance: str
    quote: str | None
    confidence: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_ref": self.source_ref,
            "stance": self.stance,
            "quote": self.quote,
            "confidence": self.confidence,
        }


@dataclass
class SalientSlice:
    """The deterministic selection output the narrator renders.

    Distinct axes by construction (the de-alias guarantee):
    ``what_matters_now`` are RANKED priorities; ``still_open`` are GAPS with no
    evidence; ``decided`` are settled facts + ruled-out doors; ``why`` carries
    real citations, not counts.

    A ``still_open`` line is its summary alone. Which gap it is (``no_provenance``
    or ``weak_evidence``) is the ``gap`` code beside the summary in ``items``:
    the note is never worded in English on the line (I-048 a, I18N-10).
    """

    investigation_id: str
    what_matters_now: list[str] = field(default_factory=list)
    decided: list[str] = field(default_factory=list)
    still_open: list[str] = field(default_factory=list)
    # Ordered list of (conclusion, [citations]) for the contended/top findings.
    why_items: list[tuple[str, list[Citation]]] = field(default_factory=list)
    # Bookkeeping for narration + tests.
    overflow: int = 0  # how many open findings were rolled up beyond top-N
    empty_axes: list[str] = field(default_factory=list)
    # The same axes as codes, no English (I18N-10): each client picks the text in its own language.
    items: dict[str, Any] = field(default_factory=dict)

    def to_debug_dict(self) -> dict[str, Any]:
        return {
            "investigation_id": self.investigation_id,
            "what_matters_now": self.what_matters_now,
            "decided": self.decided,
            "still_open": self.still_open,
            "why_items": [
                {"conclusion": c, "citations": [x.to_dict() for x in cites]}
                for (c, cites) in self.why_items
            ],
            "overflow": self.overflow,
            "empty_axes": self.empty_axes,
        }


def _assign_citations(
    findings: Sequence[FindingRow],
    provenance: Sequence[ProvenanceRow],
) -> dict[int, list[ProvenanceRow]]:
    """Attach each provenance row to its SINGLE best-matching finding.

    This is the fix for the citation over-attach weakness: the old code used a
    boolean relate-test, so one claim attached to *every* near-duplicate finding
    it overlapped — the same quote surfaced under several conclusions and each
    near-dup got flagged ``contested``. Here a claim goes to exactly one finding:
    the highest-scoring match, ties broken by lowest ``seq`` then summary text
    (so the result is deterministic and a genuinely distinct finding keeps its
    own citations untouched).

    The label both rows carry comes before any text is scored. agents_debate
    writes a claim's label into the ``detail`` of the finding that is the claim
    (``kind: claim``) and into the metadata of each source of that claim. A blind
    spot repeats the claim's text under a label of its own that leaves more
    tokens unmatched, so on text alone it could take the claim's sources: the
    claim then read as ``no_provenance`` and the blind spot as supported. A
    provenance row with a label goes to the finding of that label.

    Findings are iterated in a stable ``(seq, summary)`` order and a strict ``>``
    comparison is used, so on a perfect score tie the earliest finding wins. The
    returned dict keys every finding (by ``id``) — losers map to an empty list.
    Per-finding citation order follows ``provenance`` input order.
    """
    cites: dict[int, list[ProvenanceRow]] = {id(f): [] for f in findings}
    ordered = sorted(findings, key=lambda f: (f.seq, f.summary))
    claim_by_label: dict[str, FindingRow] = {}
    for f in ordered:
        detail = f.detail or {}
        if detail.get("kind") == "claim" and detail.get("label"):
            claim_by_label.setdefault(str(detail["label"]), f)
    for p in provenance:
        best: FindingRow | None = claim_by_label.get(p.label) if p.label else None
        best_score: tuple[int, float] | None = None
        if best is None:  # no labelled claim: the text match is the fallback
            for f in ordered:
                score = _relatedness(f.summary, p.claim)
                if score is None:
                    continue
                if best_score is None or score > best_score:
                    best_score = score
                    best = f
        if best is not None:
            cites[id(best)].append(p)
    return cites


def _is_decided(status: str) -> bool:
    return (status or "").lower() in _DECIDED_STATUSES


def _risk_rank(detail: dict[str, Any]) -> int:
    """Map a finding's detail.risk to a sortable weight (high risk first)."""
    risk = str((detail or {}).get("risk", "")).lower()
    return {"high": 3, "critical": 3, "medium": 2, "low": 1}.get(risk, 0)


def select_salient(
    *,
    investigation_id: str,
    findings: Sequence[FindingRow],
    ruled_out: Sequence[RuledOutRow],
    provenance: Sequence[ProvenanceRow],
    top_n: int = DEFAULT_TOP_N,
) -> SalientSlice:
    """Compress scoped projection rows into a four-axis :class:`SalientSlice`.

    Pure and deterministic: same rows in, same slice out. Does NO scoping (the
    caller already filtered by tenant/user/investigation) and NO IO.
    """
    findings = list(findings)
    ruled_out = list(ruled_out)
    provenance = list(provenance)

    open_findings = [f for f in findings if not _is_decided(f.status)]
    decided_findings = [f for f in findings if _is_decided(f.status)]

    # Index provenance per related finding so each axis can reason about evidence.
    # Each claim is attached to its SINGLE best-matching finding (not every
    # near-duplicate) — see :func:`_assign_citations`. Covers ALL findings (open
    # + decided): `why` must explain the top conclusions, and a decided
    # conclusion can be exactly the one with the receipts worth surfacing.
    finding_cites: dict[int, list[ProvenanceRow]] = _assign_citations(findings, provenance)

    def has_support(f: FindingRow) -> bool:
        return any(p.stance == "support" for p in finding_cites[id(f)])

    def is_contended(f: FindingRow) -> bool:
        cites = finding_cites[id(f)]
        stances = {p.stance for p in cites}
        # Contended = both support and contradict, OR any contradict, OR the
        # only evidence is uncertain (an unsettled claim that still needs work).
        if "contradict" in stances:
            return True
        return bool(cites and stances <= {"uncertain"})

    # --- what_matters_now: RANKED priorities ------------------------------
    # Sort key (descending priority): contended first, then risk weight, then
    # recency (higher seq newer). Stable so ties keep insertion order.
    def salience_key(f: FindingRow) -> tuple[int, int, int]:
        return (
            1 if is_contended(f) else 0,
            _risk_rank(f.detail),
            f.seq,
        )

    ranked = sorted(open_findings, key=salience_key, reverse=True)
    top = ranked[:top_n]
    overflow = max(0, len(ranked) - top_n)
    what_matters_now = [_decorate_priority(f, is_contended(f)) for f in top]
    items: dict[str, Any] = {
        "what_matters_now": [
            {"summary": f.summary, "tags": _priority_tags(f, is_contended(f))} for f in top
        ],
        "decided": [{"summary": f.summary, "kind": "finding"} for f in decided_findings]
        + [{"summary": r.direction, "kind": "ruled_out", "reason": r.reason} for r in ruled_out],
        "still_open": [],
        "overflow": overflow,
    }
    if overflow:
        what_matters_now.append(f"(+{overflow} more open finding(s))")

    # --- decided: settled findings + ruled-out doors ----------------------
    decided: list[str] = [f.summary for f in decided_findings]
    for r in ruled_out:
        decided.append(f"Ruled out: {r.direction}" + (f" — {r.reason}" if r.reason else ""))

    # --- still_open: GAPS — open findings with NO supporting evidence ------
    # Must read DIFFERENTLY from what_matters_now: this is the "needs evidence"
    # set, not the ranked priority set. A line is its summary alone: why it is
    # here is the code beside it in ``items`` (I-048 a), which each client words
    # in its own language.
    still_open: list[str] = []
    for f in open_findings:
        cites = finding_cites[id(f)]
        if not has_support(f):
            still_open.append(f.summary)
            items["still_open"].append(
                {"summary": f.summary, "gap": "weak_evidence" if cites else "no_provenance"}
            )

    # --- why: REAL citations for contended / top conclusions --------------
    # Covers the contended open findings, the rest of the ranked top set, AND
    # decided conclusions (a settled finding can still be the one whose
    # supporting/contradicting receipts matter most).
    why_items: list[tuple[str, list[Citation]]] = []
    seen: set[str] = set()
    why_candidates = (
        [f for f in ranked if is_contended(f)]
        + decided_findings
        + [f for f in top if not is_contended(f)]
    )
    for f in why_candidates:
        if f.summary in seen:
            continue
        cites = finding_cites[id(f)]
        if not cites:
            continue
        seen.add(f.summary)
        ordered = sorted(
            cites,
            key=lambda p: ({"contradict": 0, "support": 1, "uncertain": 2}.get(p.stance, 3), p.seq),
        )[:_MAX_CITES_PER_CLAIM]
        why_items.append(
            (
                f.summary,
                [
                    Citation(
                        source_ref=p.source_ref,
                        stance=p.stance,
                        quote=p.quote,
                        confidence=p.confidence,
                    )
                    for p in ordered
                ],
            )
        )

    empty_axes: list[str] = []
    if not what_matters_now:
        empty_axes.append("what_matters_now")
    if not decided:
        empty_axes.append("decided")
    if not still_open:
        empty_axes.append("still_open")
    if not why_items:
        empty_axes.append("why")

    return SalientSlice(
        investigation_id=investigation_id,
        what_matters_now=what_matters_now,
        decided=decided,
        still_open=still_open,
        why_items=why_items,
        overflow=overflow,
        empty_axes=empty_axes,
        items=items,
    )


def _priority_tags(f: FindingRow, contended: bool) -> list[str]:
    """Salience drivers as codes: ``contested``, ``risk_high``, ``risk_critical``."""
    risk = str((f.detail or {}).get("risk", "")).lower()
    return (["contested"] if contended else []) + (
        [f"risk_{risk}"] if risk in ("high", "critical") else []
    )


def _decorate_priority(f: FindingRow, contended: bool) -> str:
    """Label a priority finding with its salience driver (deterministic; the legacy English string)."""
    tags = [
        t.replace("risk_", "") + " risk" if t.startswith("risk_") else t
        for t in _priority_tags(f, contended)
    ]
    return f"{f.summary}" + (f" [{', '.join(tags)}]" if tags else "")


# ---------------------------------------------------------------------------
# Citation index (deterministic numbering over the slice's real citations).
# ---------------------------------------------------------------------------

_CITATION_MARKER_RE = re.compile(r"\[(\d+)\]")


def _citation_index(slice_: SalientSlice) -> list[dict[str, Any]]:
    """Flat, deterministically ordered index of the slice's real citations.

    This is the CLOSED vocabulary the LLM narrative may cite: a ``[n]`` marker
    in the narrative must index into this list. Ordered by why-item salience
    then per-item citation order, deduped on the (source_ref, stance, quote)
    triple, so the numbering is stable for a given slice.
    """
    index: list[dict[str, Any]] = []
    seen: set[tuple[str | None, str, str | None]] = set()
    for _conclusion, cites in slice_.why_items:
        for c in cites:
            key = (c.source_ref, c.stance, c.quote)
            if key in seen:
                continue
            seen.add(key)
            index.append({"n": len(index) + 1, **c.to_dict()})
    return index
