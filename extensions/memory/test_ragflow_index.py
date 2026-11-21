"""Unit tests for the RAGFlow index client hit shape (no live RAGFlow needed).

Covers the search-hit metadata contract of
:class:`extensions.memory.ragflow_index.RagflowIndex`: the retrieval request
asks RAGFlow to enrich chunks with the uploading document's ``meta_fields``
(``include_metadata``), and each hit carries that metadata back so a semantic
search hit can trace to its scope — ``event_id`` plus ``namespace`` /
``thread_id`` (for ``namespace == "investigation"`` the thread id IS the
investigation id).  The httpx transport is exercised through a recording fake
client.
"""

from __future__ import annotations

import threading
import uuid
from typing import Any

from extensions.memory._ragflow_test_fake import FakeHttpClient, FakeResponse
from extensions.memory.ragflow_index import RagflowIndex

TENANT = "t_index_unit"


class _FakeResp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _RecordingClient:
    """Minimal httpx.Client stand-in: records the last POST, serves chunks."""

    def __init__(self, chunks: list[dict[str, Any]]) -> None:
        self.post_calls: list[dict[str, Any]] = []
        self._chunks = chunks

    def post(self, url: str, **kwargs: Any) -> _FakeResp:
        self.post_calls.append({"url": url, **kwargs})
        return _FakeResp({"code": 0, "data": {"chunks": self._chunks}})


def _make_index(client: _RecordingClient) -> RagflowIndex:
    index = RagflowIndex.__new__(RagflowIndex)
    index._client = client
    index._datasets = {(TENANT, "memory", "service"): "ds-1"}
    index._datasets_lock = threading.Lock()
    index._dataset_prefix = "agent-memory"
    return index


_INVESTIGATION_ID = str(uuid.uuid4())


def test_search_requests_metadata_enrichment_and_returns_it():
    """The retrieval call must ask for document metadata, and hits must carry
    the uploaded scope metadata (namespace / thread_id / event_id) back."""
    meta = {
        "wedge_tenant": TENANT,
        "event_id": "evt-42",
        "namespace": "investigation",
        "thread_id": _INVESTIGATION_ID,
        "kind": "finding",
        "status": "decided",
    }
    client = _RecordingClient(
        [
            {
                "content": "claim 1 anticipated",
                "similarity": 0.93,
                "document_id": "doc-9",
                "dataset_id": "ds-1",
                "document_metadata": meta,
            }
        ]
    )
    index = _make_index(client)

    hits = index.search(TENANT, "anticipated claim", top_k=3)

    assert client.post_calls, "retrieval must be a POST against /retrieval"
    payload = client.post_calls[0]["json"]
    assert payload["include_metadata"] is True
    assert len(hits) == 1
    hit = hits[0]
    assert hit["metadata"] == meta
    # The trace-back keys are exactly what the wedge uploads at upsert time.
    assert hit["metadata"]["event_id"] == "evt-42"
    assert hit["metadata"]["namespace"] == "investigation"
    assert hit["metadata"]["thread_id"] == _INVESTIGATION_ID
    # An investigation-namespace hit resolves to its investigation id.
    assert uuid.UUID(hit["metadata"]["thread_id"])


def test_search_hit_metadata_defaults_to_empty_dict():
    """Chunks without document metadata (e.g. legacy docs) still get a dict."""
    client = _RecordingClient(
        [
            {
                "content": "no metadata here",
                "similarity": 0.5,
                "document_id": "doc-1",
                "dataset_id": "ds-1",
            }
        ]
    )
    index = _make_index(client)

    hits = index.search(TENANT, "metadata")

    assert hits[0]["metadata"] == {}


def test_search_still_injects_wedge_tenant_filter():
    """The mandatory wedge_tenant metadata filter is unchanged by the
    metadata-enrichment addition."""
    client = _RecordingClient([])
    index = _make_index(client)

    index.search(TENANT, "anything", metadata_condition={"kind": "finding"})

    payload = client.post_calls[0]["json"]
    conditions = {c["name"]: c["value"] for c in payload["metadata_condition"]["conditions"]}
    assert conditions["wedge_tenant"] == TENANT
    assert conditions["kind"] == "finding"
    assert all(c["comparison_operator"] == "=" for c in payload["metadata_condition"]["conditions"])


_NO_CHUNK = {"code": 102, "message": "No chunk found! Check the chunk status please!"}


def _make_corpus_index(document_payload: dict[str, Any]) -> tuple[RagflowIndex, FakeHttpClient]:
    client = (
        FakeHttpClient()
        .script("POST", "/retrieval", [FakeResponse(_NO_CHUNK)])
        .script("GET", "/datasets/ds-1/documents", [FakeResponse(document_payload)])
    )
    index = RagflowIndex("test-bearer", "http://ragflow.test")
    index._datasets[(TENANT, "documents", "service")] = "ds-1"
    index._client = client
    return index, client


def test_empty_dataset_is_a_successful_empty_corpus():
    index, client = _make_corpus_index({"code": 0, "data": {"total": 0, "docs": []}})

    result = index.search_corpus(TENANT, "question")

    assert result == {"degraded": False, "results": [], "warnings": []}
    get_calls = [c for c in client.calls if c[0] == "GET"]
    assert len(get_calls) == 1
    assert get_calls[0][1] == "/datasets/ds-1/documents"
    assert get_calls[0][2]["params"] == {"page": 1, "page_size": 1}


def test_no_chunks_with_documents_remains_degraded():
    index, _ = _make_corpus_index({"code": 0, "data": {"total": 1, "docs": [{"id": "doc-1"}]}})

    result = index.search_corpus(TENANT, "question")

    assert result["degraded"] is True
    assert result["reason"] == "ragflow_corpus_retrieval_failed"


def test_no_chunks_with_document_list_failure_remains_degraded():
    index, _ = _make_corpus_index({"code": 100, "message": "not authorized"})

    result = index.search_corpus(TENANT, "question")

    assert result["degraded"] is True
    assert result["reason"] == "ragflow_corpus_retrieval_failed"


def test_delete_memory_http_error_is_not_already_gone():
    """MCQ-02: a 503 on the lookup is a failed delete (retention keeps the row and retries)."""
    gone = FakeResponse({"code": 102, "message": "You don't own the document e1.txt."})
    client = (
        FakeHttpClient()
        .script("GET", "/datasets/ds-1/documents", [FakeResponse({}, 503)])
        .script("GET", "/datasets/ds-2/documents", [gone, gone])
    )
    index = RagflowIndex("test-bearer", "http://ragflow.test")
    index._datasets[(TENANT, "memory", "service")] = "ds-1"
    index._datasets[(TENANT, "documents", "service")] = "ds-2"
    index._client = client

    assert index.delete_memory(TENANT, "e1") is False
    index._datasets[(TENANT, "memory", "service")] = "ds-2"
    assert index.delete_memory(TENANT, "e1") is True  # "not found" is the one already-gone answer
