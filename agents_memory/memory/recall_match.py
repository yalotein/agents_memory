"""Text relatedness between a finding and a claim (pure, deterministic; split from recall_select.py)."""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Text relatedness (pure / deterministic; no DB, no model).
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


_CJK_RUN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")
# Glue pairs common to almost any Chinese sentence; like _STOPWORDS they never count as a content match.
_CJK_STOP_PAIRS = frozenset(
    {
        "我们",
        "你们",
        "他们",
        "这个",
        "那个",
        "这些",
        "那些",
        "可以",
        "一个",
        "进行",
        "没有",
        "已经",
        "因为",
        "所以",
        "如果",
        "但是",
        "还是",
        "就是",
        "不是",
        "认为",
        "发现",
        "显示",
    }
)


def _tokens(text: str) -> set[str]:
    """Latin words as stemmed tokens, plus overlapping character pairs per run of Chinese.

    Chinese has no spaces between words, so a whole sentence would otherwise be one token.
    """
    norm = _norm(text)
    words = {
        _stem(t) for t in _CJK_RUN.sub(" ", norm).split() if len(t) > 3 and t not in _STOPWORDS
    }
    for run in _CJK_RUN.findall(norm):
        words.update(
            p for p in (run[i : i + 2] for i in range(len(run) - 1)) if p not in _CJK_STOP_PAIRS
        )
    return words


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
    * loose overlap of >=2 content tokens, or >=3 when any is a Chinese character pair
      (a pair is weaker evidence than a word: one shared 3-character word is already two pairs).

    The score exists precisely so the assignment step can pick one winner
    instead of attaching a quote to every near-duplicate (the over-attach /
    over-contested-tag weakness).
    """
    fs, cl = _norm(finding_summary), _norm(claim)
    if not fs or not cl:
        return None
    ft, ct = _tokens(fs), _tokens(cl)
    if fs == cl:
        return (_TIER_EXACT, 1.0)
    if fs in cl or cl in fs:
        return (_TIER_CONTAINMENT, _jaccard(ft, ct))
    shared = ft & ct
    if len(shared) >= (3 if any(_CJK_RUN.match(t) for t in shared) else 2):
        return (_TIER_OVERLAP, _jaccard(ft, ct))
    return None
