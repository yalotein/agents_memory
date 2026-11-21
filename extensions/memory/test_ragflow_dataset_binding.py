"""RagflowIndex resolves each scope's dataset by the id stored in Postgres.

RAGFlow is the recording ``FakeHttpClient``; the binding store is the real QA
Postgres through the rolled-back ``repo`` fixture.
"""

from __future__ import annotations

import threading
import time

from extensions.memory._ragflow_test_fake import FakeHttpClient, FakeResponse
from extensions.memory._repo_test_support import requires_db
from extensions.memory.ragflow_index import RagflowIndex
from extensions.memory.repo import MemoryRepo

pytestmark = requires_db

T = "team_" + "a" * 32
C = "team_" + "c" * 32
MISS = FakeResponse({"code": 102, "message": f"User 'x' lacks permission for dataset 'agent-memory::{T}'"})


def _index(repo, fake):
    i = RagflowIndex("k", "http://rf")
    i._client = fake
    i.attach_bindings(repo)
    return i


def _created(ds):
    return FakeResponse({"code": 0, "data": {"id": ds}})


def _posts(fake):
    return [c for c in fake.calls if c[:2] == ("POST", "/datasets")]


def test_rename_after_binding_keeps_id(repo):
    repo.bind_dataset(T, "ds-1")
    fake = FakeHttpClient()
    assert _index(repo, fake).ensure_dataset(T) == "ds-1" and fake.calls == []


def test_repo_construction_attaches_bindings(conn):
    index = RagflowIndex("k", "http://rf")
    repo = MemoryRepo.bound(conn, index=index)
    repo.bind_dataset(T, "ds-1")
    index._client = FakeHttpClient()
    assert index.find_dataset(T) == "ds-1"


def test_legacy_name_backfilled_once(repo):
    fake = FakeHttpClient().script("GET", "/datasets", [FakeResponse({"code": 0, "data": [{"id": "ds-legacy"}]})])
    assert _index(repo, fake).find_dataset(T) == "ds-legacy" == repo.bound_dataset_id(T)
    assert fake.calls[0][2] == {"params": {"name": f"agent-memory::{T}"}}
    assert _index(repo, FakeHttpClient()).find_dataset(T) == "ds-legacy"  # no HTTP


def test_find_bind_false_writes_nothing(repo):
    fake = FakeHttpClient().script("GET", "/datasets", [FakeResponse({"code": 0, "data": [{"id": "ds-legacy"}]})])
    assert _index(repo, fake).find_dataset(T, bind=False) == "ds-legacy"
    assert repo.bound_dataset_id(T) is None


def test_new_scope_creates_and_binds(repo):
    fake = FakeHttpClient().script("GET", "/datasets", [MISS]).script("POST", "/datasets", [_created("ds-new")])
    assert _index(repo, fake).ensure_dataset(T) == "ds-new" == repo.bound_dataset_id(T)
    assert _posts(fake)[0][2]["json"] == {"name": f"agent-memory::{T}", "chunk_method": "one", "permission": "me"}


def test_find_never_creates(repo):
    fake = FakeHttpClient().script("GET", "/datasets", [MISS])
    assert _index(repo, fake).find_dataset(T) is None
    assert _posts(fake) == []


def test_squatted_legacy_name_not_reused(repo):
    repo.bind_dataset(C, "ds-x")
    fake = (
        FakeHttpClient()
        .script("GET", "/datasets", [FakeResponse({"code": 0, "data": [{"id": "ds-x"}]})])
        .script("POST", "/datasets", [_created("ds-fresh")])
    )
    assert _index(repo, fake).ensure_dataset(T) == "ds-fresh"
    assert repo.bound_dataset_id(C) == "ds-x"


def test_squatted_legacy_name_not_found(repo):
    repo.bind_dataset(C, "ds-x")
    fake = FakeHttpClient().script("GET", "/datasets", [FakeResponse({"code": 0, "data": [{"id": "ds-x"}]})])
    assert _index(repo, fake).find_dataset(T) is None
    assert repo.bound_dataset_id(T) is None


def test_lost_create_race_deletes_own_dataset(repo):
    fake = (
        FakeHttpClient()
        .script("GET", "/datasets", [MISS])
        .script("POST", "/datasets", [_created("ds-loser")])
        .on_call("POST", "/datasets", lambda: repo.bind_dataset(T, "ds-winner"))
        .script("DELETE", "/datasets", [FakeResponse({"code": 0})])
    )
    assert _index(repo, fake).ensure_dataset(T) == "ds-winner"
    assert ("DELETE", "/datasets", {"json": {"ids": ["ds-loser"]}}) in fake.calls


def test_lookup_error_never_creates(repo):
    fake = FakeHttpClient().script("GET", "/datasets", [FakeResponse({}, 500)])
    assert _index(repo, fake).ensure_dataset(T) is None
    assert repo.bound_dataset_id(T) is None and _posts(fake) == []


def test_ambiguous_legacy_name_fails_closed(repo):
    rows = {"code": 0, "data": [{"id": "ds-a"}, {"id": "ds-b"}]}
    fake = FakeHttpClient().script("GET", "/datasets", [FakeResponse(rows)])
    assert _index(repo, fake).ensure_dataset(T) is None
    assert repo.bound_dataset_id(T) is None and _posts(fake) == []


def test_unattached_index_fails_closed():
    fake = FakeHttpClient()
    index = RagflowIndex("k", "http://rf")
    index._client = fake
    assert index.ensure_dataset(T) is None and fake.calls == []


def test_concurrent_ensure_dataset_creates_once(repo):
    """Projection workers racing first touch of one scope create one dataset."""

    class _SlowResp(FakeResponse):
        def json(self) -> dict:
            time.sleep(0.02)  # widen the race window
            return super().json()

    fake = (
        FakeHttpClient()
        .script("GET", "/datasets", [_SlowResp(MISS._payload)])
        .script("POST", "/datasets", [_created("ds-1")])
    )
    index = _index(repo, fake)
    barrier = threading.Barrier(8)
    results: list[str | None] = []

    def _worker() -> None:
        barrier.wait(timeout=5)
        results.append(index.ensure_dataset(T))

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert results == ["ds-1"] * 8
    assert len(_posts(fake)) == 1


def test_delete_dataset_reports_failure(repo):
    fake = FakeHttpClient().script("DELETE", "/datasets", [FakeResponse({"code": 102, "message": "nope"})])
    assert _index(repo, fake).delete_dataset("ds-1") is False


def test_delete_dataset_already_gone_is_success(repo):
    gone = FakeResponse({"code": 108, "message": "User 't' lacks permission for datasets: 'ds-1'"})
    fake = FakeHttpClient().script("DELETE", "/datasets", [gone])
    assert _index(repo, fake).delete_dataset("ds-1") is True


def test_corpus_listing_reports_complete(repo):
    repo.bind_dataset(T, "ds-1")
    docs = [{"id": f"doc-{n}", "name": f"{n}.txt", "run": "DONE", "chunk_count": 1} for n in range(3)]
    page = FakeResponse({"code": 0, "data": {"total": 3, "docs": docs}})
    fake = FakeHttpClient().script("GET", "/datasets/ds-1/documents", [page])
    result = _index(repo, fake).list_corpus_documents(T)
    assert result["dataset_id"] == "ds-1" and result["complete"] is True
    assert [d["meta_fields"] for d in result["documents"]] == [{}, {}, {}]


# -- P3-3: memory projections live in a hidden per-workspace dataset ----------


def _ok(data=None):
    return FakeResponse({"code": 0, "data": data if data is not None else {}})


def test_upsert_memory_targets_memory_dataset(repo):
    repo.bind_dataset(T, "ds-doc")
    fake = (
        FakeHttpClient()
        .script("POST", "/datasets", [_created("ds-mem")])
        .script("GET", "/datasets/ds-mem/documents", [_ok({"docs": []}), _ok({"docs": [{"run": "DONE"}]})])
        .script("POST", "/datasets/ds-mem/documents", [_ok([{"id": "doc-1"}])])
        .script("PUT", "/datasets/ds-mem/documents/doc-1", [_ok()])
        .script("POST", "/datasets/ds-mem/documents/parse", [_ok()])
    )
    idx = _index(repo, fake)
    assert idx.upsert_memory(T, "e1", "hello") is True
    assert all("ds-doc" not in path for _, path, _ in fake.calls)
    assert _posts(fake)[0][2]["json"]["name"] == f"agent-memory::{T}::memory"
    assert repo.bound_dataset_id(T, "memory") == "ds-mem"


def test_search_never_creates_memory_dataset(repo):
    fake = FakeHttpClient()
    assert _index(repo, fake).search(T, "q") == [] and fake.calls == []


def test_delete_memory_purges_legacy_copy(repo):
    repo.bind_dataset(T, "ds-doc")
    repo.bind_dataset(T, "ds-mem", purpose="memory")
    fake = (
        FakeHttpClient()
        .script("GET", "/datasets/ds-mem/documents", [_ok({"docs": []})])
        .script("GET", "/datasets/ds-doc/documents", [_ok({"docs": [{"id": "d9"}]})])
        .script("DELETE", "/datasets/ds-doc/documents", [_ok()])
    )
    assert _index(repo, fake).delete_memory(T, "e1") is True
    assert ("DELETE", "/datasets/ds-doc/documents", {"json": {"ids": ["d9"]}}) in fake.calls


def test_delete_memory_fails_when_legacy_lookup_fails(repo):
    """An unknown legacy location is never reported as purged."""
    repo.bind_dataset(T, "ds-mem", purpose="memory")
    fake = (
        FakeHttpClient()
        .script("GET", "/datasets/ds-mem/documents", [_ok({"docs": []})])
        .script("GET", "/datasets", [FakeResponse({}, 500)])
    )
    assert _index(repo, fake).delete_memory(T, "e1") is False


def test_delete_memory_with_no_dataset_is_a_noop_success(repo):
    fake = FakeHttpClient().script("GET", "/datasets", [MISS])
    assert _index(repo, fake).delete_memory(T, "e1") is True


def test_download_document_returns_bytes_or_none(repo):
    fake = (
        FakeHttpClient()
        .script("GET", "/datasets/ds-1/documents/d1", [FakeResponse({}, 200, b"text")])
        .script("GET", "/datasets/ds-1/documents/d2", [FakeResponse({}, 404)])
        .script("GET", "/datasets/ds-1/documents/d3", [FakeResponse({}, 200, b"{}", {"content-type": "application/json"})])
    )
    idx = _index(repo, fake)
    assert idx.download_document("ds-1", "d1") == b"text"
    assert idx.download_document("ds-1", "d2") is None
    assert idx.download_document("ds-1", "d3") is None  # RAGFlow's 200 error envelope
