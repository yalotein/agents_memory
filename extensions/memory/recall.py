"""Hybrid recall: deterministic SELECTION + LLM NARRATIVE (graceful fallback).

This module is the *intelligence* behind ``recall_investigation``. The repo
(:mod:`extensions.memory.repo`) reads the scoped projection rows; this module
turns them into a four-axis compression an agent can act on:

    {what_matters_now, decided, still_open, why}

Two layers, cleanly separated so each is independently testable:

1. **Selection (deterministic, pure).** :func:`select_salient` takes the already
   *scoped* projection rows (it never touches the DB and never re-scopes — the
   ``(tenant, user, investigation_id)`` filter stays in ``repo.py``) and computes
   a :class:`SalientSlice` with **four genuinely distinct axes** — fixing the old
   de-alias bug where ``what_matters_now`` and ``still_open`` were the same list:

   * ``what_matters_now`` — the live PRIORITIES: open findings RANKED by salience
     (contended/uncertain provenance first, then high-risk, then by recency),
     top-N with a ``+K more`` rollup. This is about *risk / what to act on*.
   * ``decided``          — what is SETTLED: decided/closed findings, PLUS every
     ruled-out direction with its reason.
   * ``still_open``       — the GAPS: open findings that have **no supporting
     provenance yet** (or only uncertain support) — the "needs evidence" set.
     Reads differently from ``what_matters_now`` by construction.
   * ``why``              — real RATIONALE: the actual supporting + contradicting
     citations (source + quote + stance) for the contended conclusions, not a
     count tally.

2. **Narrative (LLM, optional).** :func:`narrate` renders the slice into per-axis
   prose via an OpenAI-compatible chat call (httpx — no new dependency). It
   takes an **injectable** client so tests can mock the model. If no usable key
   is configured, or the call errors/times out, it FALLS BACK to a deterministic
   heuristic narrative built straight from the slice. Recall must never fail
   because the LLM is absent — the selection layer is where the live quality
   win comes from; the LLM only polishes prose.

The four-axis envelope shape is a contract: agents code against it, so it is
preserved verbatim regardless of which narrative path runs.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .errors import ValidationError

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

# Default char budget for the compressed recall envelope (recall_investigation
# tool default). A char-based proxy — no tokenizer dependency: see
# :func:`pack_envelope` for the cost model.
DEFAULT_ENVELOPE_CHAR_BUDGET = 6000

# SQL fetch headroom for the three recall SELECTs (repo.recall), as a multiple
# of the selection-layer count caps above. The DB read is bounded at HEADROOM x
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


# ---------------------------------------------------------------------------
# Selection layer (pure / deterministic).
# ---------------------------------------------------------------------------


# Common English stopwords stripped before token overlap so generic glue words
# ("with", "that", "from", ...) never count as a content match between a finding
# and a provenance claim. Kept small + explicit (deterministic).
_STOPWORDS = frozenset(
    {
        "with",
        "that",
        "this",
        "from",
        "into",
        "over",
        "under",
        "have",
        "been",
        "were",
        "will",
        "they",
        "them",
        "their",
        "your",
        "ours",
        "about",
        "which",
        "these",
        "those",
        "than",
        "then",
        "when",
        "what",
        "only",
        "also",
        "some",
        "such",
        "very",
        "more",
        "most",
        "each",
        "both",
    }
)


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def _stem(token: str) -> str:
    """Crude deterministic stemmer so 'anticipates'/'anticipated' collapse.

    Strips a few common inflectional suffixes; no external dependency, fully
    deterministic. Good enough to relate a finding to its provenance claim
    without a model in the loop.
    """
    for suffix in ("ation", "ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def _tokens(text: str) -> set[str]:
    return {
        _stem(t)
        for t in _norm(text).split()
        if len(t) > 3 and t not in _STOPWORDS
    }


def _jaccard(a: set[str], b: set[str]) -> float:
    union = a | b
    return (len(a & b) / len(union)) if union else 0.0


# Relatedness tiers (higher == tighter match). Exact normalized equality beats a
# containment (superset) match, which beats a loose token-overlap match.
_TIER_EXACT = 2
_TIER_CONTAINMENT = 1
_TIER_OVERLAP = 0


def _relatedness(finding_summary: str, claim: str) -> tuple[int, float] | None:
    """Score how tightly a provenance claim relates to a finding, or ``None``.

    Returns a comparable ``(tier, jaccard)`` score (bigger == tighter) so a claim
    can be assigned to its SINGLE best-matching finding, or ``None`` when the two
    are unrelated. The tiers:

    * exact normalized equality (``fs == cl``);
    * containment (one summary is a substring of the other) — this is what makes
      *near-duplicate* findings ("X inhibits Y" vs "X inhibits Y strongly") both
      look related to the same claim;
    * loose overlap of >=2 content tokens.

    Pure / deterministic: no DB, no model. The score exists precisely so the
    assignment step can pick one winner instead of attaching a quote to every
    near-duplicate (the over-attach / over-contested-tag weakness).
    """
    fs, cl = _norm(finding_summary), _norm(claim)
    if not fs or not cl:
        return None
    ft, ct = _tokens(fs), _tokens(cl)
    if fs == cl:
        return (_TIER_EXACT, 1.0)
    if fs in cl or cl in fs:
        return (_TIER_CONTAINMENT, _jaccard(ft, ct))
    if len(ft & ct) >= 2:
        return (_TIER_OVERLAP, _jaccard(ft, ct))
    return None


def _relates(finding_summary: str, claim: str) -> bool:
    """Boolean view of :func:`_relatedness` (does a claim relate at all?)."""
    return _relatedness(finding_summary, claim) is not None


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

    Findings are iterated in a stable ``(seq, summary)`` order and a strict ``>``
    comparison is used, so on a perfect score tie the earliest finding wins. The
    returned dict keys every finding (by ``id``) — losers map to an empty list.
    Per-finding citation order follows ``provenance`` input order.
    """
    cites: dict[int, list[ProvenanceRow]] = {id(f): [] for f in findings}
    ordered = sorted(findings, key=lambda f: (f.seq, f.summary))
    for p in provenance:
        best: FindingRow | None = None
        best_score: tuple[int, float] | None = None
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
    finding_cites: dict[int, list[ProvenanceRow]] = _assign_citations(
        findings, provenance
    )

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
    if overflow:
        what_matters_now.append(f"(+{overflow} more open finding(s))")

    # --- decided: settled findings + ruled-out doors ----------------------
    decided: list[str] = [f.summary for f in decided_findings]
    for r in ruled_out:
        decided.append(
            f"Ruled out: {r.direction}" + (f" — {r.reason}" if r.reason else "")
        )

    # --- still_open: GAPS — open findings with NO supporting evidence ------
    # Must read DIFFERENTLY from what_matters_now: this is the "needs evidence"
    # set, not the ranked priority set.
    still_open: list[str] = []
    for f in open_findings:
        cites = finding_cites[id(f)]
        if not has_support(f):
            if not cites:
                still_open.append(f"{f.summary} (no provenance recorded yet)")
            else:
                still_open.append(f"{f.summary} (only uncertain/contradicting evidence)")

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
            cites, key=lambda p: ({"contradict": 0, "support": 1, "uncertain": 2}.get(p.stance, 3), p.seq)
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
    )


def _decorate_priority(f: FindingRow, contended: bool) -> str:
    """Label a priority finding with its salience driver (deterministic)."""
    tags: list[str] = []
    if contended:
        tags.append("contested")
    risk = str((f.detail or {}).get("risk", "")).lower()
    if risk in ("high", "critical"):
        tags.append(f"{risk} risk")
    return f"{f.summary}" + (f" [{', '.join(tags)}]" if tags else "")


# ---------------------------------------------------------------------------
# Narrative layer (LLM optional; deterministic fallback always available).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LLMConfig:
    base_url: str | None
    api_key: str | None
    model: str

    @property
    def usable(self) -> bool:
        """True only when a real (non-placeholder) key + base_url are present."""
        return bool(_clean(self.api_key)) and bool(_clean(self.base_url))


_PLACEHOLDER_MARKERS = ("your-", "changeme", "placeholder", "<your", "xxxx")


def _clean(value: str | None) -> str | None:
    """Return a usable secret/url or None (filters empty + obvious placeholders)."""
    if not value:
        return None
    v = value.strip().strip("'").strip('"')
    if not v:
        return None
    low = v.lower()
    if any(m in low for m in _PLACEHOLDER_MARKERS):
        return None
    return v


def load_llm_config(env: dict[str, str] | None = None) -> LLMConfig:
    """Read LLM config from env (OPENAI_* preferred, RAGFLOW_LLM_* fallback)."""
    env = env if env is not None else dict(os.environ)
    # The key and base URL travel as a pair: a placeholder OPENAI_API_KEY must not
    # shadow a real RAGFLOW_LLM_API_KEY (or drag its own base URL along).
    if _clean(env.get("OPENAI_API_KEY")):
        base_url, api_key = env.get("OPENAI_BASE_URL") or env.get("RAGFLOW_LLM_BASE_URL"), env.get("OPENAI_API_KEY")
    else:
        base_url, api_key = env.get("RAGFLOW_LLM_BASE_URL") or env.get("OPENAI_BASE_URL"), env.get("RAGFLOW_LLM_API_KEY")
    model = env.get("AGENTS_MEMORY_RECALL_MODEL") or "anthropic/claude-3.5-haiku"
    return LLMConfig(base_url=base_url, api_key=api_key, model=model)


# A chat callable takes (slice_payload) and returns the four-axis dict, or raises.
LLMClient = Callable[[dict[str, Any]], dict[str, str]]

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


def _narrative_citations_valid(why: str, slice_: SalientSlice) -> bool:
    """True when every ``[n]`` citation marker in the narrative references the
    deterministic ``why`` citation index (in range).

    A why with no markers is vacuously valid — free prose is allowed, but an
    invented or out-of-range *marked citation* fails the check. This is what
    "citation fidelity" means for the (currently dormant) LLM path: the
    narrative can only point at receipts the deterministic selection actually
    produced.
    """
    count = len(_citation_index(slice_))
    for match in _CITATION_MARKER_RE.finditer(why or ""):
        n = int(match.group(1))
        if n < 1 or n > count:
            return False
    return True


def narrate(
    slice_: SalientSlice,
    *,
    client: LLMClient | None = None,
    config: LLMConfig | None = None,
) -> dict[str, Any]:
    """Render ``slice_`` to the four-axis envelope (prose), LLM if available.

    Resolution order:
      1. If ``client`` is injected (tests), call it — and on ANY exception fall
         back to the heuristic narrative (recall never fails on the model).
      2. Else if ``config`` (or env) yields a usable key, build a default httpx
         client and call it — same graceful fallback on error/timeout.
      3. Else render the deterministic heuristic narrative from the slice.

    A successfully parsed LLM envelope is additionally checked for citation
    fidelity (see :func:`_narrative_citations_valid`): if the narrative cites
    anything outside the deterministic ``why`` citation set, it is DISCARDED
    and the deterministic heuristic rendering is used instead.

    Always returns ``{investigation_id, what_matters_now, decided, still_open,
    why}`` — the contract shape — regardless of path.
    """
    cfg = config or load_llm_config()

    if client is None and cfg.usable:
        client = _build_httpx_client(cfg)

    if client is not None:
        try:
            out = client(_slice_payload(slice_))
            envelope = _coerce_envelope(slice_.investigation_id, out)
        except Exception:
            return heuristic_narrative(slice_)
        if not _narrative_citations_valid(envelope["why"], slice_):
            return heuristic_narrative(slice_)
        return envelope

    return heuristic_narrative(slice_)


def _slice_payload(slice_: SalientSlice) -> dict[str, Any]:
    """The structured slice handed to the LLM (and asserted by the mock test).

    Beyond the slice itself, carries the closed ``citations`` index the
    narrative's ``[n]`` markers must reference (see
    :func:`_narrative_citations_valid`).
    """
    payload = slice_.to_debug_dict()
    payload["citations"] = _citation_index(slice_)
    return payload


def _coerce_envelope(investigation_id: str, out: dict[str, str]) -> dict[str, Any]:
    """Force an LLM response into the closed four-axis envelope (lists of str)."""

    def _as_list(v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(x) for x in v]

    return {
        "investigation_id": investigation_id,
        "what_matters_now": _as_list(out.get("what_matters_now")),
        "decided": _as_list(out.get("decided")),
        "still_open": _as_list(out.get("still_open")),
        "why": str(out.get("why", "")),
    }


def heuristic_narrative(slice_: SalientSlice) -> dict[str, Any]:
    """Deterministic narrative built straight from the selected slice.

    Stable output (same slice -> same text), no IO. This is what runs live here
    because no real LLM key is configured. The 'why' is built from REAL
    citations (source + stance + quote), not a count tally.
    """
    wmn = list(slice_.what_matters_now) or ["No open priorities right now."]
    decided = list(slice_.decided) or ["Nothing settled yet."]
    still_open = list(slice_.still_open) or [
        "No evidence gaps — every open finding has supporting provenance."
    ]

    why = _render_why(slice_.why_items)

    return {
        "investigation_id": slice_.investigation_id,
        "what_matters_now": wmn,
        "decided": decided,
        "still_open": still_open,
        "why": why,
    }


def _render_why(why_items: list[tuple[str, list[Citation]]]) -> str:
    """Turn (conclusion, citations) pairs into a real rationale string."""
    if not why_items:
        return "No citations recorded yet — conclusions are not yet evidence-backed."
    parts: list[str] = []
    for conclusion, cites in why_items:
        receipts: list[str] = []
        for c in cites:
            src = c.source_ref or "unattributed source"
            quote = f': "{c.quote}"' if c.quote else ""
            receipts.append(f"{c.stance} via {src}{quote}")
        parts.append(f"{conclusion} — " + "; ".join(receipts))
    return " | ".join(parts)


# ---------------------------------------------------------------------------
# Envelope char budget (gap 4): deterministic greedy packing.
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


def pack_envelope(
    envelope: dict[str, Any], *, limit: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pack a four-axis narrative envelope under a char budget.

    Deterministic greedy packing, highest-salience content first
    (what_matters_now -> why -> still_open -> decided). List axes pack
    item-by-item; the ``why`` string packs clause-by-clause on the renderer's
    ``" | "`` joiner. Whatever does not fit is dropped — never truncated
    mid-item — and reported under ``dropped`` per axis, so an agent can see
    exactly how much of the compression it is not seeing. The four axes are
    always present in the returned envelope (possibly empty).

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


# ---------------------------------------------------------------------------
# Default httpx OpenAI-compatible client (dormant: no usable key here).
# ---------------------------------------------------------------------------


def _build_httpx_client(cfg: LLMConfig, *, timeout: float = 20.0) -> LLMClient:
    """Build a chat callable hitting an OpenAI-compatible /chat/completions.

    Uses httpx (already a core dep). Returns a callable that takes the slice
    payload and returns the four-axis dict parsed from the model's JSON. Any
    network/parse error propagates so :func:`narrate` can fall back.
    """
    import json

    import httpx

    base = cfg.base_url.rstrip("/")  # type: ignore[union-attr]
    url = base + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}

    system = (
        "You are a research-memory summarizer. You are given a pre-selected, "
        "ranked slice of an investigation's state with four axes. Rewrite each "
        "axis as a concise analyst brief. Do NOT invent facts beyond the slice. "
        "Keep what_matters_now (priorities), decided (settled facts + ruled-out "
        "doors), and still_open (evidence gaps) as DISTINCT lists, and write "
        "'why' as a short rationale grounded in the provided citations. "
        "Reference a citation ONLY as [n] using the numbers from the provided "
        "citations list — never invent a reference. Reply "
        "with strict JSON: {\"what_matters_now\":[...],\"decided\":[...],"
        "\"still_open\":[...],\"why\":\"...\"}."
    )

    def _call(payload: dict[str, Any]) -> dict[str, str]:
        body = {
            "model": cfg.model,
            # No explicit temperature: the GPT-5 family rejects non-default
            # temperature (400). `response_format: json_object` keeps output
            # structured without it; other models use their default temp.
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        resp = httpx.post(url, headers=headers, json=body, timeout=timeout)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return json.loads(content)

    return _call


__all__ = [
    "DEFAULT_ENVELOPE_CHAR_BUDGET",
    "DEFAULT_TOP_N",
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
