"""A forget that lands while a memory's index copy waits on the worker pool (AMMEM-1).

The worker copies the text captured at write time, so it never saw that forget: the forgotten
note came back into the search index and its outbox row was settled as a success. After a
confirmed copy the worker now does what the drain does: it checks the source again and deletes
the copy when the source is gone. The check runs in the writing caller's checked context, as the
settle does: under row-level security the drain's own plain transaction would read no source and
delete every fresh copy, so the second memory here must keep its copy.

Real QA Postgres, as the writing process uses it (the ``am_app`` role under row-level security),
with a stand-in index whose upsert waits on a gate. Rows are committed under a throwaway user
and deleted at the end.
"""

from __future__ import annotations

import threading
import time
import uuid

import sqlalchemy as sa
from _repo_test_support import _APP_URL, requires_db

from agents_memory.memory.repo import MemoryRepo, Scope

pytestmark = requires_db

REGRETTED = "the note the user will regret"
KEPT = "the note the user keeps"


class _GatedIndex:
    """A stand-in index: an upsert waits for the gate, then holds the text under its event id."""

    is_noop = False

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.entered = threading.Semaphore(0)
        self.lock = threading.Lock()
        self.copies: dict[str, str] = {}
        self.deletes: list[str] = []

    def upsert_memory(self, tenant: str, event_id: str, text: str, meta_fields=None) -> bool:
        self.entered.release()
        self.gate.wait(timeout=30)
        with self.lock:
            self.copies[event_id] = text
        return True

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        with self.lock:
            self.deletes.append(event_id)
            self.copies.pop(event_id, None)
        return True


def _outbox_rows(owner_engine, event_ids: list[str]) -> set[str]:
    with owner_engine.connect() as conn:
        rows = (
            conn.execute(
                sa.text("SELECT event_id FROM agents_memory.index_outbox WHERE event_id = ANY(:e)"),
                {"e": event_ids},
            )
            .scalars()
            .all()
        )
    return {str(row) for row in rows}


def _wait_until(condition, *, timeout: float = 10.0, message: str) -> None:
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, message
        time.sleep(0.02)


def test_a_memory_forgotten_while_its_copy_waits_is_not_copied_back(owner_engine):
    index = _GatedIndex()
    engine = sa.create_engine(_APP_URL)
    user = f"u_race_{uuid.uuid4().hex[:8]}"  # a personal tenant is its user
    scope = Scope(tenant=user, user_id=user, namespace="default", thread_id=str(uuid.uuid4()))
    repo = MemoryRepo(engine=engine, index=index)
    events: list[str] = []
    try:
        regretted = repo.record_memory(scope, content=REGRETTED, kind="note")
        kept = repo.record_memory(scope, content=KEPT, kind="note")
        events = [regretted["event_id"], kept["event_id"]]
        for _ in events:  # both copies now wait on the gate, each on a worker
            assert index.entered.acquire(timeout=10)
        assert _outbox_rows(owner_engine, events) == set(events)

        forgotten = repo.forget_memory(scope, regretted["memory_id"])  # lands while they wait
        assert forgotten["status"] == "forgotten"

        index.gate.set()
        _wait_until(
            lambda: not _outbox_rows(owner_engine, events),
            message="the outbox rows were not settled",
        )

        assert index.copies == {kept["event_id"]: KEPT}  # the forgotten note is not copied back
        assert index.deletes == [regretted["event_id"]]  # and the kept one keeps its copy
    finally:
        index.gate.set()
        end = time.monotonic() + 10
        while events and _outbox_rows(owner_engine, events) and time.monotonic() < end:
            time.sleep(0.02)  # let the workers finish before their rows go
        with owner_engine.begin() as conn:
            for table in ("index_outbox", "memories", "claim_content", "investigation_events"):
                conn.execute(
                    sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"), {"t": user}
                )
        engine.dispose()
