"""Narrative-path control for the real-user gate (``AM_GATE_NARRATIVE``).

``recall`` builds the ``why`` axis one of two ways (extensions/memory/recall.py):
the deterministic heuristic (``support via <src>: "quote"``) or, with a live LLM
key, a paraphrase that cites ``[n]`` markers into the closed citation index.
The gate pins which path it expects:

  * ``heuristic`` - the runner blanks the LLM keys; checks need the verbatim form.
  * ``llm``       - a usable LLM key must be present; a check passes only when
    the ``why`` has ``[n]`` markers that all resolve to receipts satisfying it.
  * ``either``    - (default) accept whichever path actually ran.

The index is built with the product's own pure functions (``select_salient`` +
``_citation_index``) from the rows a scenario recorded, so ``[n]`` resolves
exactly as the product numbers it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, MutableMapping, Sequence
from typing import Any

from extensions.memory.recall import (
    _WHY_JOINER,
    FindingRow,
    ProvenanceRow,
    _citation_index,
    _content_cost,
    load_llm_config,
    select_salient,
)

ENV = "AM_GATE_NARRATIVE"
MODES = ("heuristic", "llm", "either")
LLM_KEY_ENVS = ("OPENAI_API_KEY", "RAGFLOW_LLM_API_KEY")
_MARKER = re.compile(r"\[(\d+)\]")


def mode_from_env(env: MutableMapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    mode = (env.get(ENV) or "either").strip().lower()
    if mode not in MODES:
        raise ValueError(f"{ENV}={mode!r} is invalid; use one of {', '.join(MODES)}")
    return mode


def apply_mode(mode: str, env: MutableMapping[str, str]) -> tuple[str, str]:
    """Pin the narrative path in ``env``; return ``(path, one-line statement)``.

    ``env`` is what the service / CLI / MCP subprocesses inherit. Raises
    ``RuntimeError`` when ``llm`` is demanded but no usable key is present.
    """
    if mode == "heuristic":
        for name in LLM_KEY_ENVS:
            env[name] = ""
        return "heuristic", f"narrative path: heuristic ({ENV}=heuristic, LLM keys blanked)"
    usable = load_llm_config(dict(env)).usable
    if mode == "llm":
        if not usable:
            raise RuntimeError(
                f"{ENV}=llm needs a usable LLM key + base url (OPENAI_* or RAGFLOW_LLM_*; "
                "a placeholder OPENAI_API_KEY shadows RAGFLOW_LLM_API_KEY - blank it) "
                "and AGENTS_MEMORY_RECALL_MODEL set to a slug the provider routes"
            )
        return "llm", f"narrative path: llm ({ENV}=llm, [n]-cited why required)"
    path = "llm" if usable else "heuristic"
    why = "usable LLM key present" if usable else "no usable LLM key"
    return path, f"narrative path: {path} ({ENV}=either, {why}; verbatim or [n]-cited why accepted)"


def citation_index(
    findings: Sequence[FindingRow], provenance: Sequence[ProvenanceRow]
) -> list[dict[str, Any]]:
    """The ``[n]`` vocabulary the product would number for these recorded rows."""
    slice_ = select_salient(
        investigation_id="gate", findings=findings, ruled_out=[], provenance=provenance
    )
    return _citation_index(slice_)


def resolved_cites(why: str, index: Sequence[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Receipts the ``[n]`` markers in ``why`` point at; None if none or any is out of range."""
    nums = {int(m) for m in _MARKER.findall(why or "")}
    if not nums or any(n < 1 or n > len(index) for n in nums):
        return None
    return [index[n - 1] for n in sorted(nums)]


def both_stances(cites: Sequence[dict[str, Any]]) -> bool:
    return {"support", "contradict"} <= {c["stance"] for c in cites}


def has_quote(quote: str) -> Callable[[Sequence[dict[str, Any]]], bool]:
    return lambda cites: any(c["quote"] == quote for c in cites)


def pick(mode: str, strict: bool, loose: bool) -> bool:
    """Heuristic text is deterministic (``strict``); LLM prose is paraphrased
    (``loose``); ``either`` accepts whichever path actually ran."""
    return {"heuristic": strict, "llm": loose, "either": strict or loose}[mode]


def mentions(items: str | Sequence[str], *facts: str) -> bool:
    """Every fact (case-insensitive) appears in the axis text - paraphrase-tolerant."""
    text = items if isinstance(items, str) else " ".join(items)
    return all(f.lower() in text.lower() for f in facts)


def why_ok(
    mode: str,
    why: str,
    *,
    verbatim: bool,
    index: Sequence[dict[str, Any]],
    wants: Callable[[Sequence[dict[str, Any]]], bool],
) -> bool:
    """Does ``why`` satisfy the scenario under the pinned narrative ``mode``?

    The LLM path must carry ``[n]`` markers resolving (via ``index``) to receipts
    that satisfy ``wants``; the heuristic path must carry the verbatim form.
    """
    cites = resolved_cites(why, index)
    return pick(mode, verbatim, cites is not None and wants(cites))


def packed_cost(envelope: dict[str, Any]) -> int:
    """Budget cost of the items an envelope carries (the product's own proxy).

    ``recall``'s ``budget.used`` must equal this when every kept item is whole:
    ``why`` packs clause-by-clause on the `` | `` joiner, lists item-by-item.
    """
    cost = sum(
        _content_cost(str(x))
        for axis in ("what_matters_now", "still_open", "decided")
        for x in envelope.get(axis) or []
    )
    clauses = str(envelope.get("why") or "").split(_WHY_JOINER) if envelope.get("why") else []
    return cost + sum(_content_cost(c) for c in clauses) + len(_WHY_JOINER) * max(len(clauses) - 1, 0)
