"""
Index-projection queue backpressure (REL-04).

The background projection pool is capped; overflow submissions are dropped,
counted, and warned. The pool is shared process-wide, so these tests drive
repo._project_to_index directly (sqlite engine, no Postgres needed).
"""

from __future__ import annotations

import logging
import threading
import time

import pytest
import sqlalchemy as sa

from agents_memory.memory import repo as repo_module
from agents_memory.memory import repo_index
from agents_memory.memory.repo import MemoryRepo


class _GateIndex:
    """Index whose upsert blocks until released, so submissions stay pending."""

    is_noop = False

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.calls: list[str] = []

    def upsert_memory(
        self,
        tenant: str,
        event_id: str,
        text: str,
        meta_fields: dict | None = None,
    ) -> bool:
        self.gate.wait(timeout=10)
        self.calls.append(text)
        return True


def _drain_index_queue(deadline: float = 5.0) -> None:
    """Poll until the shared projection pool has no pending submissions."""
    end = time.monotonic() + deadline
    while repo_module._index_projection_stats()["pending"] > 0:
        assert time.monotonic() < end, "index projection queue did not drain"
        time.sleep(0.01)


@pytest.fixture
def gated_repo(monkeypatch: pytest.MonkeyPatch):
    """Repo with a blocking index and a queue cap of 3; always drains on teardown."""
    index = _GateIndex()
    repo = MemoryRepo(engine=sa.create_engine("sqlite://"), index=index)  # type: ignore[arg-type]
    monkeypatch.setattr(repo_index, "_INDEX_QUEUE_CAP", 3)
    monkeypatch.setattr(repo_index, "_index_pending", 0)
    monkeypatch.setattr(repo_index, "_index_dropped", 0)
    monkeypatch.setattr(repo_index, "_index_succeeded", 0)
    monkeypatch.setattr(repo_index, "_index_failed", 0)
    yield repo, index
    index.gate.set()
    _drain_index_queue()


def test_index_projection_drops_beyond_cap(
    gated_repo: tuple[MemoryRepo, _GateIndex], caplog: pytest.LogCaptureFixture
):
    repo, index = gated_repo

    with caplog.at_level(logging.WARNING, logger="agents_memory.memory.repo"):
        for i in range(5):
            repo._project_to_index("upsert_memory", "t", f"e{i}", f"text-{i}", {})

    # Both workers are gated, so 3 submissions stay pending and 2 are dropped.
    stats = repo.index_projection_stats()
    assert stats["pending"] == 3
    assert stats["dropped"] == 2
    assert stats["cap"] == 3
    assert stats["enabled"] == 1
    assert stats["status"] == "degraded"
    assert stats["succeeded"] == 0
    assert stats["failed"] == 0
    assert index.calls == []
    assert any("dropped" in rec.message for rec in caplog.records)

    index.gate.set()
    _drain_index_queue()
    # Two workers run concurrently, so completion order is not submission order.
    assert sorted(index.calls) == ["text-0", "text-1", "text-2"]
    assert repo.index_projection_stats()["pending"] == 0
    # Draining runs the dropped projections' survivors; the drop count sticks.
    assert repo.index_projection_stats()["dropped"] == 2
    assert repo.index_projection_stats()["succeeded"] == 3


def test_index_projection_flows_below_cap(
    gated_repo: tuple[MemoryRepo, _GateIndex],
):
    repo, index = gated_repo
    assert repo.index_projection_stats()["status"] == "unknown"

    repo._project_to_index("upsert_memory", "t", "pending", "pending", {})
    assert repo.index_projection_stats()["status"] == "busy"

    index.gate.set()  # workers run immediately; nothing piles up

    for i in range(2):
        repo._project_to_index("upsert_memory", "t", f"e{i}", f"text-{i}", {})

    _drain_index_queue()
    assert sorted(index.calls) == ["pending", "text-0", "text-1"]
    stats = repo.index_projection_stats()
    assert stats["dropped"] == 0
    assert stats["pending"] == 0
    assert stats["succeeded"] == 3
    assert stats["failed"] == 0
    assert stats["status"] == "idle"


def test_index_projection_drop_counter_is_readable(
    gated_repo: tuple[MemoryRepo, _GateIndex],
):
    repo, index = gated_repo
    assert repo.index_projection_stats()["dropped"] == 0

    for i in range(4):
        repo._project_to_index("upsert_memory", "t", f"e{i}", f"text-{i}", {})

    index.gate.set()
    _drain_index_queue()
    stats = repo.index_projection_stats()
    assert stats["dropped"] == 1
    # The module-level surface matches the repo-object surface.
    assert repo_module._index_projection_stats()["dropped"] == 1


class _FailingIndex:
    is_noop = False

    def upsert_memory(self, *_args, **_kwargs) -> bool:
        return False


def test_false_projection_result_is_reported_as_degraded(monkeypatch):
    monkeypatch.setattr(repo_index, "_INDEX_QUEUE_CAP", 3)
    monkeypatch.setattr(repo_index, "_index_pending", 0)
    monkeypatch.setattr(repo_index, "_index_dropped", 0)
    monkeypatch.setattr(repo_index, "_index_succeeded", 0)
    monkeypatch.setattr(repo_index, "_index_failed", 0)
    repo = MemoryRepo(engine=sa.create_engine("sqlite://"), index=_FailingIndex())  # type: ignore[arg-type]
    repo._project_to_index("upsert_memory", "t", "e0", "text", {})
    _drain_index_queue()

    stats = repo.index_projection_stats()
    assert stats["enabled"] == 1
    assert stats["pending"] == 0
    assert stats["succeeded"] == 0
    assert stats["failed"] == 1
    assert stats["status"] == "degraded"


def test_unconfigured_index_is_disabled_not_reported_idle():
    repo = MemoryRepo(engine=sa.create_engine("sqlite://"), index=None)

    stats = repo.index_projection_stats()

    assert stats["enabled"] == 0
    assert stats["status"] == "disabled"
