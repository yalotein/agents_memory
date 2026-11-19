"""Tests for RAGFlow write-through behavior.

These tests do NOT require a live RAGFlow instance. They use a fake index to
verify that repo mutations project into the index best-effort after the
authoritative Postgres commit, and that a failing/no-op index never fails the
write.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo, Scope

# Skip DB-backed tests cleanly when the runtime DSN is absent.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

TENANT_A = "t_write_a"
TENANT_B = "t_write_b"
USER = "u_write"


class FakeRagflowIndex:
    """In-memory fake that records upsert calls per tenant."""

    is_noop = False

    def __init__(self) -> None:
        self.upserts: list[dict[str, Any]] = []
        self.search_results: list[dict[str, Any]] = []

    def ensure_dataset(self, tenant: str) -> str | None:
        return f"ds-{tenant}"

    def upsert_memory(
        self,
        tenant: str,
        event_id: str,
        text: str,
        meta_fields: dict[str, Any] | None = None,
    ) -> bool:
        self.upserts.append(
            {
                "tenant": tenant,
                "event_id": event_id,
                "text": text,
                "meta_fields": meta_fields or {},
            }
        )
        return True

    def search(
        self,
        tenant: str,
        question: str,
        top_k: int = 3,
        threshold: float = 0.0,
        metadata_condition: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        return [
            r
            for r in self.search_results
            if r.get("tenant") == tenant and question.lower() in r.get("text", "").lower()
        ][:top_k]

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        return True

    def rebuild_from_events(self, repo: MemoryRepo, tenant: str) -> None:
        raise NotImplementedError


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def conn(engine: sa.Engine):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


@pytest.fixture
def fake_index() -> FakeRagflowIndex:
    return FakeRagflowIndex()


@requires_db
def test_record_memory_projects_to_index(conn: sa.Connection, fake_index: FakeRagflowIndex):
    repo = MemoryRepo.bound(conn, index=fake_index)
    scope = Scope(tenant=TENANT_A, user_id=USER, namespace="default", thread_id="thread-1")

    result = repo.record_memory(scope, content="always use pytest", kind="preference")

    # Give the background thread a moment to run.
    import time
    time.sleep(0.2)

    assert len(fake_index.upserts) == 1
    upsert = fake_index.upserts[0]
    assert upsert["tenant"] == TENANT_A
    assert upsert["event_id"] == result["event_id"]
    assert upsert["text"] == "always use pytest"
    assert upsert["meta_fields"]["kind"] == "preference"


@requires_db
def test_record_finding_projects_to_index(conn: sa.Connection, fake_index: FakeRagflowIndex):
    repo = MemoryRepo.bound(conn, index=fake_index)
    inv = str(uuid.uuid4())
    scope = Scope(tenant=TENANT_A, user_id=USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope)

    result = repo.record_finding(scope, summary="claim 1 anticipated", status="decided")

    import time
    time.sleep(0.2)

    upserts = [u for u in fake_index.upserts if u["event_id"] == result["event_id"]]
    assert len(upserts) == 1
    assert upserts[0]["text"] == "claim 1 anticipated"
    assert upserts[0]["meta_fields"]["kind"] == "finding"


@requires_db
def test_record_ruled_out_projects_to_index(
    conn: sa.Connection, fake_index: FakeRagflowIndex
):
    repo = MemoryRepo.bound(conn, index=fake_index)
    inv = str(uuid.uuid4())
    scope = Scope(tenant=TENANT_A, user_id=USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope)

    result = repo.record_ruled_out(
        scope, direction="material swap", reason="too costly"
    )

    import time
    time.sleep(0.2)

    upserts = [u for u in fake_index.upserts if u["event_id"] == result["event_id"]]
    assert len(upserts) == 1
    assert upserts[0]["text"] == "material swap"
    assert upserts[0]["meta_fields"]["kind"] == "ruled_out"


@requires_db
def test_record_claim_provenance_projects_claim_to_index(
    conn: sa.Connection, fake_index: FakeRagflowIndex
):
    repo = MemoryRepo.bound(conn, index=fake_index)
    inv = str(uuid.uuid4())
    scope = Scope(tenant=TENANT_A, user_id=USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope)

    result = repo.record_claim_provenance(
        scope,
        claim="claim 1 is anticipated",
        source_ref="US1234567",
        quote="the flange extends radially",
        stance="support",
    )

    import time
    time.sleep(0.2)

    upserts = [u for u in fake_index.upserts if u["event_id"] == result["event_id"]]
    assert len(upserts) == 1
    # The quote is kept in Postgres; only the claim label is projected.
    assert upserts[0]["text"] == "claim 1 is anticipated"
    assert upserts[0]["meta_fields"]["kind"] == "claim_provenance"
    assert upserts[0]["meta_fields"]["stance"] == "support"


@requires_db
def test_index_failure_does_not_fail_authoritative_write(
    conn: sa.Connection,
):
    class BrokenIndex:
        is_noop = False

        def upsert_memory(self, *args: Any, **kwargs: Any) -> bool:
            raise RuntimeError("RAGFlow is down")

    repo = MemoryRepo.bound(conn, index=BrokenIndex())  # type: ignore[arg-type]
    scope = Scope(tenant=TENANT_A, user_id=USER, namespace="default", thread_id="thread-1")

    # Must not raise despite the broken index.
    result = repo.record_memory(scope, content="should persist", kind="note")
    assert result["memory_id"]

    # And the memory is still recallable from Postgres.
    assert len(repo.recall_memories(scope)) == 1


@requires_db
def test_no_op_index_does_not_fail_write(conn: sa.Connection):
    repo = MemoryRepo.bound(conn, index=None)
    scope = Scope(tenant=TENANT_A, user_id=USER, namespace="default", thread_id="thread-1")

    result = repo.record_memory(scope, content="no index", kind="note")
    assert result["memory_id"]


@requires_db
def test_search_index_scoped_to_tenant(conn: sa.Connection, fake_index: FakeRagflowIndex):
    repo = MemoryRepo.bound(conn, index=fake_index)
    fake_index.search_results = [
        {"tenant": TENANT_A, "text": "pytest"},
        {"tenant": TENANT_B, "text": "pytest"},
    ]

    res_a = repo.search_index(TENANT_A, "pytest")
    assert len(res_a["results"]) == 1
    assert res_a["results"][0]["tenant"] == TENANT_A

    res_b = repo.search_index(TENANT_B, "pytest")
    assert len(res_b["results"]) == 1
    assert res_b["results"][0]["tenant"] == TENANT_B


@requires_db
def test_search_index_degraded_when_no_index(conn: sa.Connection):
    repo = MemoryRepo.bound(conn, index=None)
    res = repo.search_index(TENANT_A, "pytest")
    assert res["degraded"] is True
    assert res["results"] == []
