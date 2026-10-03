"""Pytest fixtures for the memory skill tests.

Hermeticity: the live selftest's ``recall_investigation`` path narrates with a
real LLM when one is configured. If a developer runs these tests with live LLM
credentials in the environment (e.g. after ``source scripts/secrets.sh``), the
round-trip assertions would hit the network and depend on non-deterministic
model output. This autouse fixture clears the LLM env so recall always takes
the deterministic heuristic path here (same recipe as
``extensions/memory/conftest.py``).
"""

from __future__ import annotations

import pytest

_LLM_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "RAGFLOW_LLM_API_KEY",
    "RAGFLOW_LLM_BASE_URL",
    "AGENTS_MEMORY_RECALL_MODEL",
)


@pytest.fixture(autouse=True)
def _force_heuristic_recall(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _LLM_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
