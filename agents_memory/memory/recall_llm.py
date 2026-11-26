"""Narrative layer for hybrid recall: LLM optional, heuristic fallback always.

:func:`narrate` renders a :class:`~agents_memory.memory.recall_select.SalientSlice`
into per-axis prose via an OpenAI-compatible chat call (httpx — no new
dependency). It takes an **injectable** client so tests can mock the model. If
no usable key is configured, or the call errors/times out, it FALLS BACK to a
deterministic heuristic narrative built straight from the slice. Recall must
never fail because the LLM is absent — the selection layer is where the live
quality win comes from; the LLM only polishes prose.

The four-axis envelope shape is a contract: agents code against it, so it is
preserved verbatim regardless of which narrative path runs.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .error_catalog import warning
from .recall_select import (
    _CITATION_MARKER_RE,
    SalientSlice,
    _citation_index,
)

# A chat callable takes (slice_payload) and returns the four-axis dict, or raises.
LLMClient = Callable[[dict[str, Any]], dict[str, str]]

NARRATIVE_MAX_TOKENS = 800
PROMPT_MAX_CHARS = 24_000  # serialized slice payload sent as the user message
_FIELD_MAX_CHARS = 2_000  # each string field is truncated to this first

_SYSTEM_PROMPT = (
    "You are a research-memory summarizer. You are given a pre-selected, "
    "ranked slice of an investigation's state with four axes. Rewrite each "
    "axis as a concise analyst brief. Do NOT invent facts beyond the slice. "
    "Keep what_matters_now (priorities), decided (settled facts + ruled-out "
    "doors), and still_open (evidence gaps) as DISTINCT lists, and write "
    "'why' as a short rationale grounded in the provided citations. "
    "Reference a citation ONLY as [n] using the numbers from the provided "
    "citations list — never invent a reference. Reply "
    'with strict JSON: {"what_matters_now":[...],"decided":[...],'
    '"still_open":[...],"why":"..."}.'
)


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
        base_url, api_key = (
            env.get("OPENAI_BASE_URL") or env.get("RAGFLOW_LLM_BASE_URL"),
            env.get("OPENAI_API_KEY"),
        )
    else:
        base_url, api_key = (
            env.get("RAGFLOW_LLM_BASE_URL") or env.get("OPENAI_BASE_URL"),
            env.get("RAGFLOW_LLM_API_KEY"),
        )
    model = env.get("AGENTS_MEMORY_RECALL_MODEL") or "anthropic/claude-3.5-haiku"
    return LLMConfig(base_url=base_url, api_key=api_key, model=model)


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
    why}`` — the contract shape — regardless of path. When a client existed but
    the heuristic ran (error, non-JSON answer, invalid citations) the envelope
    also carries ``warnings: [NARRATIVE_FALLBACK]``; no configured model is not
    a fallback.
    """
    cfg = config or load_llm_config()

    if client is None and cfg.usable:
        client = _build_httpx_client(cfg)

    if client is not None:
        try:
            out = client(_slice_payload(slice_))
            envelope = _coerce_envelope(slice_.investigation_id, out)
        except Exception:
            envelope = None
        if envelope is not None and _narrative_citations_valid(envelope["why"], slice_):
            return envelope
        return {**heuristic_narrative(slice_), "warnings": [warning("NARRATIVE_FALLBACK")]}

    return heuristic_narrative(slice_)


def _slice_payload(slice_: SalientSlice) -> dict[str, Any]:
    """The structured slice handed to the LLM (and asserted by the mock test).

    Beyond the slice itself, carries the closed ``citations`` index the
    narrative's ``[n]`` markers must reference (see
    :func:`_narrative_citations_valid``) and ``items``, the axes as codes: a
    ``still_open`` line is its summary alone, so the model learns each gap from
    the ``gap`` code beside it, never from English on the line (I-048 a).
    """
    payload = slice_.to_debug_dict()
    payload["citations"] = _citation_index(slice_)
    payload["items"] = slice_.items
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


def _render_why(why_items: list[tuple[str, list[Any]]]) -> str:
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
# Default httpx OpenAI-compatible client (dormant: no usable key here).
# ---------------------------------------------------------------------------


def _truncate_strings(value: Any) -> Any:
    if isinstance(value, str):
        return value[:_FIELD_MAX_CHARS]
    if isinstance(value, Mapping):
        return {k: _truncate_strings(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_truncate_strings(v) for v in value]
    return value


def _bounded_prompt(payload: Mapping[str, Any]) -> str:
    """Serialize ``payload`` within PROMPT_MAX_CHARS, dropping the tail of the longest list first."""
    data = _truncate_strings(payload)
    text = json.dumps(data, ensure_ascii=False)
    while len(text) > PROMPT_MAX_CHARS:
        lists = [v for v in data.values() if isinstance(v, list) and v]
        items = data.get("items")
        if isinstance(items, Mapping):  # the axes as codes sit one level down: their lists too
            lists += [v for v in items.values() if isinstance(v, list) and v]
        if not lists:
            return text[:PROMPT_MAX_CHARS]
        max(lists, key=len).pop()  # lists are salience-ordered: drop the least salient
        text = json.dumps(data, ensure_ascii=False)
    return text


def _narrate_body(cfg: LLMConfig, payload: Mapping[str, Any]) -> dict:
    """The /chat/completions JSON body: bounded prompt and capped output tokens."""
    return {
        "model": cfg.model,
        # No explicit temperature: the GPT-5 family rejects non-default
        # temperature (400). `response_format: json_object` keeps output
        # structured without it; other models use their default temp.
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": _bounded_prompt(payload)},
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": NARRATIVE_MAX_TOKENS,
    }


def _build_httpx_client(cfg: LLMConfig, *, timeout: float = 20.0) -> LLMClient:
    """Build a chat callable hitting an OpenAI-compatible /chat/completions.

    Uses httpx (already a core dep). Returns a callable that takes the slice
    payload and returns the four-axis dict parsed from the model's JSON. Any
    network/parse error propagates so :func:`narrate` can fall back.
    """
    import httpx

    base = cfg.base_url.rstrip("/")  # type: ignore[union-attr]
    url = base + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}

    def _call(payload: dict[str, Any]) -> dict[str, str]:
        body = _narrate_body(cfg, payload)
        resp = httpx.post(url, headers=headers, json=body, timeout=timeout)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return json.loads(content)

    return _call
