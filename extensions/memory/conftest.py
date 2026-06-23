"""Pytest fixtures shared by the memory tests.

Hermeticity: the recall tests assert the deterministic heuristic narrative
(`repo.recall` defaults to ``use_llm=True``, but ``narrate`` only calls a real
LLM when one is configured). If a developer has live LLM creds in their
environment (e.g. after ``source secrets.env`` with a real OpenRouter key), the
recall tests would otherwise hit the network and assert against non-deterministic
model output. This autouse fixture clears the LLM env so ``load_llm_config()`` is
unusable and recall always takes the heuristic path here. The live LLM narrative
is exercised out-of-band, not in this suite.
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
