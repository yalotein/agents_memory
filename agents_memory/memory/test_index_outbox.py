"""Index outbox (RC-43, MCQ-05): a failed copy stays owed and the drain copies it; rebuild
copies a whole workspace again and never a forgotten memory."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db

from agents_memory.memory import index_outbox
from agents_memory.memory.repo import MemoryRepo, Scope

USER = "u_outbox"


class _Index:
    is_noop = False

    def __init__(self, *, fail: bool) -> None:
        self.fail = fail
        self.upserts: list[tuple] = []
        self.deletes: list[tuple] = []

    def upsert_memory(self, tenant, event_id, text, meta_fields=None):
        if self.fail:
            raise RuntimeError("ragflow down")
        self.upserts.append((tenant, event_id, text, meta_fields))
        return True

    def delete_memory(self, tenant, event_id):
        self.deletes.append((tenant, event_id))
        return True


def _outbox(conn: sa.Connection) -> list:
    with as_owner(conn):
        return conn.execute(
            sa.text(
                "SELECT event_id::text, attempts, last_error FROM agents_memory.index_outbox"
                " WHERE tenant = :t"
            ),
            {"t": USER},
        ).all()


def _make_due(conn: sa.Connection) -> None:
    conn.execute(
        sa.text("UPDATE agents_memory.index_outbox SET next_attempt_at = now() WHERE tenant = :t"),
        {"t": USER},
    )


@requires_db
def test_failed_copies_stay_owed_and_the_drain_copies_them(conn):
    repo = MemoryRepo.bound(conn, index=_Index(fail=True))
    scope = Scope(tenant=USER, user_id=USER, thread_id=str(uuid.uuid4()))
    repo.start_investigation(scope)
    ids = [
        repo.record_finding(scope, summary=f"finding {i}")["event_id"] for i in range(3)
    ]  # a bound repo copies inline
    rows = _outbox(conn)
    assert sorted(r[0] for r in rows) == sorted(ids)
    assert {(r[1], r[2]) for r in rows} == {(1, "RuntimeError")}

    up = _Index(fail=False)
    with as_owner(conn):
        assert index_outbox.drain(conn, up, tenant=USER) == {
            "copied": 0,
            "failed": 0,
            "skipped": 0,
        }  # backing off
        _make_due(conn)
        assert index_outbox.drain(conn, up, tenant=USER) == {"copied": 3, "failed": 0, "skipped": 0}
        assert index_outbox.status(conn)["pending"] == 0
    assert sorted(u[1] for u in up.upserts) == sorted(ids)
    assert {(u[0], u[3]["kind"], u[3]["thread_id"]) for u in up.upserts} == {
        (USER, "finding", scope.thread_id)
    }


@requires_db
def test_a_confirmed_copy_settles_and_rebuild_skips_forgotten_memories(conn):
    index = _Index(fail=False)
    repo = MemoryRepo.bound(conn, index=index)
    scope = Scope(tenant=USER, user_id=USER, namespace="notes", thread_id="t1")
    kept = repo.record_memory(scope, content="keep me", kind="fact")
    gone = repo.record_memory(scope, content="forget me", kind="fact")
    assert len(index.upserts) == 2 and _outbox(conn) == []  # confirmed copies leave no row
    assert (
        index.upserts[0][3]["memory_id"] == kept["memory_id"]
    )  # MIFC-07: a search hit can be forgotten
    repo.forget_by_id(scope, gone["memory_id"])

    again = _Index(fail=False)
    with as_owner(conn):
        result = index_outbox.rebuild(conn, again, tenant=USER)
    assert result == {"queued": 1, "copied": 1, "failed": 0, "skipped": 0}
    assert again.upserts == [
        (
            USER,
            kept["event_id"],
            "keep me",
            {
                "namespace": "notes",
                "thread_id": "t1",
                "kind": "fact",
                "status": "active",
                "memory_id": kept["memory_id"],
            },
        )
    ]


@requires_db
def test_a_dropped_copy_whose_source_is_gone_is_cleared_without_a_copy(conn):
    with as_owner(conn):
        index_outbox.enqueue(conn, tenant=USER, user=USER, event_id=str(uuid.uuid4()))
        _make_due(conn)
        index = _Index(fail=False)
        assert index_outbox.drain(conn, index, tenant=USER) == {
            "copied": 0,
            "failed": 0,
            "skipped": 1,
        }
    assert index.upserts == [] and _outbox(conn) == []


@requires_db
def test_a_memory_forgotten_while_it_is_copied_is_taken_back_out(conn):
    scope = Scope(tenant=USER, user_id=USER, namespace="notes", thread_id="t1")
    made = MemoryRepo.bound(conn, index=_Index(fail=True)).record_memory(
        scope, content="forget me", kind="fact"
    )
    forgetter = MemoryRepo.bound(conn, index=_Index(fail=False))

    class _Racing(_Index):
        def upsert_memory(self, *args, **kwargs):
            forgetter.forget_by_id(
                scope, made["memory_id"]
            )  # the user forgets it while the copy runs
            return super().upsert_memory(*args, **kwargs)

    index = _Racing(fail=False)
    with as_owner(conn):
        _make_due(conn)
        assert index_outbox.drain(conn, index, tenant=USER) == {
            "copied": 0,
            "failed": 0,
            "skipped": 1,
        }
    assert index.deletes == [(USER, made["event_id"])] and _outbox(conn) == []


def test_drain_without_an_index_is_a_configuration_error(monkeypatch, capsys):
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    monkeypatch.setattr(index_outbox, "_engine", lambda: sa.create_engine("sqlite://"))
    assert index_outbox.main(["drain"]) == 2
    assert "RAGFLOW_API_KEY" in capsys.readouterr().err
    assert index_outbox.main(["rebuild"]) == 2  # --workspace is required
