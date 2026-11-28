"""The agent step's failure reasons, wall-clock deadline and token usage (split from agent_graph.py)."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping

REASONS = (
    "not_configured",
    "timeout",
    "rate_limited",
    "bad_response",
    "tool_limit",
    "citation_invalid",
)


class AgentUnavailable(RuntimeError):
    """The model path gave no usable answer; ``reason`` is one of ``REASONS``."""

    def __init__(self, message: str, *, reason: str = "bad_response") -> None:
        super().__init__(message)
        self.reason = reason if reason in REASONS else "bad_response"


def deadline_seconds(env: Mapping[str, str]) -> float:
    """``AGENTS_MEMORY_AGENT_DEADLINE_S``: default 60, clamped to 1..300."""
    try:
        value = float(env.get("AGENTS_MEMORY_AGENT_DEADLINE_S", "60"))
    except ValueError:
        return 60.0
    return min(300.0, max(1.0, value)) if not math.isnan(value) else 60.0


class Deadline:
    """One wall-clock budget for a whole graph step."""

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds

    def call_timeout(self, cap: float = 30.0) -> float:
        remaining = self._end - time.monotonic()
        if remaining <= 0:
            raise AgentUnavailable("Agent deadline exceeded", reason="timeout")
        return min(cap, remaining)


def new_usage() -> dict[str, int]:
    return {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}


def add_usage(usage: dict[str, int], response_json: Mapping | None) -> None:
    """Count one model call; add token counts when the provider reports them."""
    usage["model_calls"] += 1
    reported = response_json.get("usage") if isinstance(response_json, Mapping) else None
    if isinstance(reported, Mapping):
        for name in ("prompt_tokens", "completion_tokens"):
            if isinstance(reported.get(name), int):
                usage[name] += reported[name]
