"""Hermetic unit tests for the RagflowIndex corpus wrappers (option (b)).

These cover the thin ``/api/v1/datasets/{id}/documents`` layer added for the
corpus file-ingest path — ``upload_document`` / ``parse_document`` /
``list_documents`` — plus the retention seam (``list_corpus_documents`` /
``delete_corpus_document``) added 2026-09-29 for team corpus retention,
against a scripted fake httpx client. No live RAGFlow, no network, no DB.

Contract under test:

* upload returns a normalized document descriptor and never triggers parse
  (upload -> parse are separate explicit steps).
* parse triggers the parse task, then polls with a bounded loop (same
  discipline as ``upsert_memory``: ~0.5s interval, ~30s cap) and reports the
  observed terminal-or-timeout status — DONE and FAIL both surface, a timeout
  surfaces as RUNNING rather than pretending success.
* list returns the normalized document page with parse status.
* the retention enumeration is read-only (list-by-name lookup, never
  creates the dataset), paginates to the total, and carries the raw
  RAGFlow ``create_time`` age basis; the retention delete is by document
  id, True on success or already-gone.
* every method degrades to ``None``/``False`` on HTTP/RAGFlow errors, never
  raises.
* the no-op index degrades to ``None``/``False`` for all of them.
"""

from __future__ import annotations

import pytest

ragflow_index = pytest.importorskip(
    "extensions.memory.ragflow_index",
    reason="ragflow_index module not present",
)

DS = "ds-corpus-1"


class _Response:
    """Minimal stand-in for httpx.Response."""

    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeHttpClient:
    """Scripts responses per exact (method, path); records every call.

    ``script()`` queues responses for one endpoint; each matching call pops
    the next response. Unscripted calls and exhausted scripts fail the test
    loudly instead of silently returning wrong data.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self._scripts: dict[tuple[str, str], list[_Response]] = {}

    def script(self, method: str, path: str, responses: list[_Response]) -> _FakeHttpClient:
        self._scripts[(method, path)] = list(responses)
        return self

    def _dispatch(self, method: str, path: str, **kwargs: object) -> _Response:
        self.calls.append((method, path, kwargs))
        queue = self._scripts.get((method, path))
        if not queue:
            raise AssertionError(f"unscripted/exhausted call: {method} {path}")
        return queue.pop(0)

    def post(self, path: str, **kwargs: object) -> _Response:
        return self._dispatch("POST", path, **kwargs)

    def get(self, path: str, **kwargs: object) -> _Response:
        return self._dispatch("GET", path, **kwargs)

    def request(self, method: str, path: str, **kwargs: object) -> _Response:
        return self._dispatch(method.upper(), path, **kwargs)


def _make_index(fake: _FakeHttpClient) -> ragflow_index.RagflowIndex:
    idx = ragflow_index.RagflowIndex(api_key="sk-test", base_url="http://ragflow.test")
    assert idx.is_noop is False
    idx._client = fake
    return idx


_UPLOADED = {
    "code": 0,
    "data": [
        {
            "id": "doc-1",
            "name": "notes.txt",
            "run": "UNSTART",
            "chunk_count": 0,
            "token_count": 0,
            "dataset_id": DS,
            "chunk_method": "naive",
        }
    ],
}


# ---------------------------------------------------------------------------
# upload_document
# ---------------------------------------------------------------------------


def test_upload_document_posts_multipart_and_normalizes() -> None:
    fake = _FakeHttpClient().script("POST", f"/datasets/{DS}/documents", [_Response(_UPLOADED)])
    idx = _make_index(fake)

    result = idx.upload_document(DS, "notes.txt", b"hello corpus")

    assert result == {
        "document_id": "doc-1",
        "name": "notes.txt",
        "run": "UNSTART",
        "chunk_count": 0,
        "dataset_id": DS,
    }
    method, path, kwargs = fake.calls[0]
    assert method == "POST" and path == f"/datasets/{DS}/documents"
    files = kwargs["files"]
    assert files["file"][0] == "notes.txt"
    assert files["file"][1].read() == b"hello corpus"


def test_upload_document_returns_none_on_ragflow_error() -> None:
    fake = _FakeHttpClient().script(
        "POST",
        f"/datasets/{DS}/documents",
        [_Response({"code": 100, "message": "dataset not found"})],
    )
    idx = _make_index(fake)

    assert idx.upload_document(DS, "notes.txt", b"x") is None


def test_upload_document_returns_none_on_http_error() -> None:
    class _Boom:
        def post(self, *args: object, **kwargs: object) -> object:
            raise ConnectionError("refused")

    idx = _make_index(_Boom())  # type: ignore[arg-type]
    assert idx.upload_document(DS, "notes.txt", b"x") is None


# ---------------------------------------------------------------------------
# parse_document
# ---------------------------------------------------------------------------


def _status_payload(run: str, chunk_count: int = 0, progress_msg: str = "") -> dict:
    return {
        "code": 0,
        "data": {
            "total": 1,
            "docs": [
                {
                    "id": "doc-1",
                    "name": "notes.txt",
                    "run": run,
                    "chunk_count": chunk_count,
                    "progress_msg": progress_msg,
                }
            ],
        },
    }


def test_parse_document_triggers_then_polls_to_done() -> None:
    fake = (
        _FakeHttpClient()
        .script(
            "POST",
            f"/datasets/{DS}/documents/parse",
            [_Response({"code": 0, "data": {"success_count": 1}})],
        )
        .script(
            "GET",
            f"/datasets/{DS}/documents",
            [_Response(_status_payload("RUNNING")), _Response(_status_payload("DONE", chunk_count=3))],
        )
    )
    idx = _make_index(fake)

    result = idx.parse_document(DS, "doc-1", timeout_s=5.0, interval_s=0.0)

    assert result == {
        "document_id": "doc-1",
        "run": "DONE",
        "chunk_count": 3,
        "progress_msg": None,
    }
    # The parse task was explicitly triggered for exactly this document.
    parse_call = [c for c in fake.calls if c[0] == "POST" and c[1].endswith("/parse")]
    assert len(parse_call) == 1
    assert parse_call[0][2]["json"] == {"document_ids": ["doc-1"]}
    # The status poll targeted the single document.
    polls = [c for c in fake.calls if c[0] == "GET"]
    assert all(c[2].get("params") == {"id": "doc-1"} for c in polls)
    assert len(polls) == 2


def test_parse_document_surfaces_failed_status() -> None:
    fake = (
        _FakeHttpClient()
        .script(
            "POST",
            f"/datasets/{DS}/documents/parse",
            [_Response({"code": 0, "data": {"success_count": 1}})],
        )
        .script(
            "GET",
            f"/datasets/{DS}/documents",
            [_Response(_status_payload("FAIL", progress_msg="Fail to bind embedding model"))],
        )
    )
    idx = _make_index(fake)

    result = idx.parse_document(DS, "doc-1", timeout_s=5.0, interval_s=0.0)

    assert result is not None
    assert result["run"] == "FAIL"
    assert "embedding model" in result["progress_msg"]


def test_parse_document_times_out_still_running_with_bounded_poll() -> None:
    fake = (
        _FakeHttpClient()
        .script(
            "POST",
            f"/datasets/{DS}/documents/parse",
            [_Response({"code": 0, "data": {"success_count": 1}})],
        )
    )
    # Always-RUNNING status: re-script the GET queue before each pop so the
    # poll never runs dry, then count calls to prove the bound.
    statuses = [_Response(_status_payload("RUNNING")) for _ in range(1000)]
    fake.script("GET", f"/datasets/{DS}/documents", statuses)
    idx = _make_index(fake)

    result = idx.parse_document(DS, "doc-1", timeout_s=0.05, interval_s=0.01)

    assert result is not None
    assert result["run"] == "RUNNING"
    polls = [c for c in fake.calls if c[0] == "GET"]
    assert 0 < len(polls) < 100  # bounded: it gave up well before the script ran out


def test_parse_document_returns_none_when_trigger_fails() -> None:
    fake = _FakeHttpClient().script(
        "POST",
        f"/datasets/{DS}/documents/parse",
        [_Response({"code": 100, "message": "you don't own the dataset"})],
    )
    idx = _make_index(fake)

    assert idx.parse_document(DS, "doc-1", timeout_s=5.0, interval_s=0.0) is None


# ---------------------------------------------------------------------------
# list_documents
# ---------------------------------------------------------------------------


def test_list_documents_normalizes_page() -> None:
    payload = {
        "code": 0,
        "data": {
            "total": 2,
            "docs": [
                {"id": "doc-1", "name": "a.txt", "run": "DONE", "chunk_count": 3},
                {"id": "doc-2", "name": "b.txt", "run": "FAIL", "chunk_count": 0},
            ],
        },
    }
    fake = _FakeHttpClient().script("GET", f"/datasets/{DS}/documents", [_Response(payload)])
    idx = _make_index(fake)

    result = idx.list_documents(DS)

    assert result == {
        "total": 2,
        "documents": [
            {
                "document_id": "doc-1",
                "name": "a.txt",
                "run": "DONE",
                "chunk_count": 3,
                "progress_msg": None,
            },
            {
                "document_id": "doc-2",
                "name": "b.txt",
                "run": "FAIL",
                "chunk_count": 0,
                "progress_msg": None,
            },
        ],
    }
    _, _, kwargs = fake.calls[0]
    assert kwargs.get("params") == {"page": 1, "page_size": 30}


def test_list_documents_honours_page_size() -> None:
    payload = {"code": 0, "data": {"total": 0, "docs": []}}
    fake = _FakeHttpClient().script("GET", f"/datasets/{DS}/documents", [_Response(payload)])
    idx = _make_index(fake)

    result = idx.list_documents(DS, page=2, page_size=10)

    assert result == {"total": 0, "documents": []}
    _, _, kwargs = fake.calls[0]
    assert kwargs.get("params") == {"page": 2, "page_size": 10}


def test_list_documents_returns_none_on_error() -> None:
    fake = _FakeHttpClient().script(
        "GET",
        f"/datasets/{DS}/documents",
        [_Response({"code": 100, "message": "nope"})],
    )
    idx = _make_index(fake)
    assert idx.list_documents(DS) is None


# ---------------------------------------------------------------------------
# no-op degradation
# ---------------------------------------------------------------------------


def test_noop_corpus_methods_degrade_to_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    idx = ragflow_index.RagflowIndex.from_env()
    assert idx.is_noop is True

    assert idx.upload_document(DS, "notes.txt", b"x") is None
    assert idx.parse_document(DS, "doc-1") is None
    assert idx.list_documents(DS) is None
    assert idx.list_corpus_documents("team_abc") is None
    assert idx.delete_corpus_document(DS, "doc-1") is False


# ---------------------------------------------------------------------------
# list_corpus_documents / delete_corpus_document (retention seam, 2026-09-29)
# ---------------------------------------------------------------------------

_TENANT = "team_retention"


def test_list_corpus_documents_looks_up_dataset_and_paginates() -> None:
    found = {"code": 0, "data": [{"id": DS, "name": f"agent-memory::{_TENANT}"}]}
    # RAGFlow v0.27.2 serializes create_time in epoch MILLISECONDS; the
    # client normalizes to epoch seconds (the retention age basis).
    page1 = {
        "code": 0,
        "data": {
            "total": 3,
            "docs": [
                {"id": "doc-1", "name": "a.txt", "run": "DONE", "chunk_count": 2,
                 "create_time": 1_700_000_000_000},
                {"id": "doc-2", "name": "b.txt", "run": "DONE", "chunk_count": 1,
                 "create_time": 1_700_100_000_000},
            ],
        },
    }
    page2 = {
        "code": 0,
        "data": {
            "total": 3,
            "docs": [
                {"id": "doc-3", "name": "c.txt", "run": "FAIL", "chunk_count": 0,
                 "create_time": 1_700_200_000_000},
            ],
        },
    }
    fake = (
        _FakeHttpClient()
        .script("GET", "/datasets", [_Response(found)])
        .script("GET", f"/datasets/{DS}/documents", [_Response(page1), _Response(page2)])
    )
    idx = _make_index(fake)

    result = idx.list_corpus_documents(_TENANT)

    assert result == {
        "dataset_id": DS,
        "documents": [
            {"document_id": "doc-1", "name": "a.txt", "run": "DONE", "chunk_count": 2,
             "create_time": 1_700_000_000.0},
            {"document_id": "doc-2", "name": "b.txt", "run": "DONE", "chunk_count": 1,
             "create_time": 1_700_100_000.0},
            {"document_id": "doc-3", "name": "c.txt", "run": "FAIL", "chunk_count": 0,
             "create_time": 1_700_200_000.0},
        ],
    }
    # Lookup by exact dataset name, then page 1 + page 2 at the requested size.
    assert fake.calls[0][2].get("params") == {"name": f"agent-memory::{_TENANT}"}
    assert fake.calls[1][2].get("params") == {"page": 1, "page_size": 100}
    assert fake.calls[2][2].get("params") == {"page": 2, "page_size": 100}


def test_list_corpus_documents_leaves_seconds_values_untouched() -> None:
    """The ms→s normalization is heuristic: an already-seconds value (or a
    non-numeric one) passes through unchanged — ages are never re-based."""
    found = {"code": 0, "data": [{"id": DS, "name": f"agent-memory::{_TENANT}"}]}
    page = {
        "code": 0,
        "data": {
            "total": 1,
            "docs": [
                {"id": "doc-1", "name": "a.txt", "run": "DONE", "chunk_count": 1,
                 "create_time": 1_700_000_000.0},
            ],
        },
    }
    fake = (
        _FakeHttpClient()
        .script("GET", "/datasets", [_Response(found)])
        .script("GET", f"/datasets/{DS}/documents", [_Response(page)])
    )
    idx = _make_index(fake)

    result = idx.list_corpus_documents(_TENANT)

    assert result["documents"][0]["create_time"] == 1_700_000_000.0


def test_list_corpus_documents_returns_none_when_dataset_absent() -> None:
    fake = _FakeHttpClient().script("GET", "/datasets", [_Response({"code": 0, "data": []})])
    idx = _make_index(fake)

    assert idx.list_corpus_documents(_TENANT) is None
    # Read-only: no create POST, no documents GET for a missing dataset.
    assert [c[:2] for c in fake.calls] == [("GET", "/datasets")]


def test_list_corpus_documents_caches_dataset_lookup() -> None:
    found = {"code": 0, "data": [{"id": DS, "name": f"agent-memory::{_TENANT}"}]}
    empty = {"code": 0, "data": {"total": 0, "docs": []}}
    fake = (
        _FakeHttpClient()
        .script("GET", "/datasets", [_Response(found)])
        .script("GET", f"/datasets/{DS}/documents", [_Response(empty), _Response(empty)])
    )
    idx = _make_index(fake)

    idx.list_corpus_documents(_TENANT)
    idx.list_corpus_documents(_TENANT)

    assert [c[:2] for c in fake.calls] == [
        ("GET", "/datasets"),
        ("GET", f"/datasets/{DS}/documents"),
        ("GET", f"/datasets/{DS}/documents"),
    ]


def test_list_corpus_documents_returns_none_on_error() -> None:
    found = {"code": 0, "data": [{"id": DS, "name": f"agent-memory::{_TENANT}"}]}
    fake = (
        _FakeHttpClient()
        .script("GET", "/datasets", [_Response(found)])
        .script("GET", f"/datasets/{DS}/documents", [_Response({"code": 100, "message": "nope"})])
    )
    idx = _make_index(fake)
    assert idx.list_corpus_documents(_TENANT) is None


def test_delete_corpus_document_deletes_by_id() -> None:
    fake = _FakeHttpClient().script(
        "DELETE", f"/datasets/{DS}/documents", [_Response({"code": 0})]
    )
    idx = _make_index(fake)

    assert idx.delete_corpus_document(DS, "doc-9") is True

    method, path, kwargs = fake.calls[0]
    assert method == "DELETE" and path == f"/datasets/{DS}/documents"
    assert kwargs.get("json") == {"ids": ["doc-9"]}


def test_delete_corpus_document_treats_already_gone_as_success() -> None:
    fake = _FakeHttpClient().script(
        "DELETE",
        f"/datasets/{DS}/documents",
        [_Response({"code": 100, "message": "you don't own the document"})],
    )
    idx = _make_index(fake)
    assert idx.delete_corpus_document(DS, "doc-gone") is True


def test_delete_corpus_document_returns_false_on_error() -> None:
    fake = _FakeHttpClient().script(
        "DELETE",
        f"/datasets/{DS}/documents",
        [_Response({"code": 102, "message": "boom"})],
    )
    idx = _make_index(fake)
    assert idx.delete_corpus_document(DS, "doc-x") is False
