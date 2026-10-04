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


# ---------------------------------------------------------------------------
# Shared rolled-back-transaction fixtures for the test_repo_* modules.
# ---------------------------------------------------------------------------

import sqlalchemy as sa

from extensions.memory import _repo_test_support as _support
from extensions.memory.repo import MemoryRepo


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _support._APP_URL is not None
    eng = sa.create_engine(
        _support._APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def conn(engine: sa.Engine):
    """A connection wrapped in an outer transaction that is rolled back.

    Nothing this test writes is ever committed to the live schema.
    """
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


@pytest.fixture
def repo(conn: sa.Connection) -> MemoryRepo:
    return MemoryRepo.bound(conn)
