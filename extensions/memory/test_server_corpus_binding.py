"""Tests for the corpus tenant<->dataset binding (gap 3 of the wedge audit).

``search_corpus`` and the ``corpus_*`` trio must resolve the target dataset
**server-side from the authenticated identity**, following the wedge write-through
convention (``RagflowIndex.ensure_dataset(tenant)``) — the same resolution path
``upsert_memory`` uses.  A caller-supplied ``dataset_id`` is honored only when it
matches the identity's resolved tenant dataset; any other id collapses to the
ownership-404 ``NOT_FOUND`` envelope (the same shape as a cross-tenant repo read)
and is never probed against RAGFlow.

These tests inject a recording stub index (tenant -> dataset map) and drive the
tools through real (rolled-back) ``api_keys`` rows, exactly like
``test_server_corpus.py``.

What is asserted here:
  * **same-tenant id accepted** — a ``dataset_id`` equal to the resolved tenant
    dataset passes through to the index seam unchanged.
  * **foreign/unknown id -> NOT_FOUND** — closed ``NOT_FOUND`` error envelope, and
    the index seam is never touched with the foreign id (nothing leaks).
  * **no id -> tenant resolution** — an omitted (or whitespace-only) ``dataset_id``
    resolves to the identity's own tenant dataset; nothing is guessed from env.
  * **binding applies to all four tools** — upload/parse/documents/search_corpus.
  * **degraded paths unchanged** — no-op index -> ``ragflow_not_configured``;
    unresolvable tenant dataset -> honest degraded envelope; retrieval failure ->
    ``ragflow_retrieval_failed``.  Binding failures are NOT_FOUND, not degraded.
  * **auth precedes RAGFlow** — a bad key is ``UNAUTHORIZED`` before the stub's
    ``ensure_dataset`` is ever called.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import build_server

# Skip DB-backed tests cleanly when the runtime DSN is absent.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

# Two self-consistent identities (tenant == user each — the 0005 api_keys
# trigger rejects any other non-team key). A and B stay DISTINCT identities,
# preserving the two-tenant corpus-binding isolation semantics.
TENANT_A = "user_bind_a"
USER_A = TENANT_A
TENANT_B = "user_bind_b"
USER_B = TENANT_B

DS_A = "ds-tenant-a"
DS_B = "ds-tenant-b"

DEFAULT_DOC = {
    "document_id": "doc-1",
    "name": "notes.txt",
    "run": "UNSTART",
    "chunk_count": 0,
    "dataset_id": DS_A,
}


class StubBoundIndex:
    """Recording stand-in for the RagflowIndex seam with tenant-bound datasets.

    ``ensure_dataset`` resolves (and records) the tenant -> dataset mapping the
    same way the real index does; a tenant missing from the map degrades to
    ``None`` exactly like ``RagflowIndex.ensure_dataset`` on RAGFlow failure.
    """

    is_noop = False

    def __init__(self, tenant_datasets: dict[str, str] | None = None) -> None:
        self._tenant_datasets = tenant_datasets or {TENANT_A: DS_A, TENANT_B: DS_B}
        self.ensure_calls: list[str] = []
        self.upload_calls: list[dict] = []
        self.parse_calls: list[dict] = []
        self.list_calls: list[dict] = []
        self.upload_result: dict | None = dict(DEFAULT_DOC)
        self.parse_result: dict | None = {
            "document_id": "doc-1",
            "run": "DONE",
            "chunk_count": 3,
            "progress_msg": None,
        }
        self.list_result: dict | None = {
            "total": 1,
            "documents": [
                {
                    "document_id": "doc-1",
                    "name": "notes.txt",
                    "run": "DONE",
                    "chunk_count": 3,
                    "progress_msg": None,
                }
            ],
        }

    def ensure_dataset(self, tenant: str) -> str | None:
        self.ensure_calls.append(tenant)
        return self._tenant_datasets.get(tenant)

    def upload_document(self, dataset_id: str, filename: str, content: bytes) -> dict | None:
        self.upload_calls.append(
            {"dataset_id": dataset_id, "filename": filename, "content": content}
        )
        return self.upload_result

    def parse_document(self, dataset_id: str, document_id: str, **kwargs: object) -> dict | None:
        self.parse_calls.append({"dataset_id": dataset_id, "document_id": document_id})
        return self.parse_result

    def list_documents(self, dataset_id: str, **kwargs: object) -> dict | None:
        self.list_calls.append({"dataset_id": dataset_id})
        return self.list_result


class NoopBoundIndex:
    """Stand-in for the unconfigured (no RAGFLOW_API_KEY) index — every seam
    method must stay untouched; the server-side gate must catch it first."""

    is_noop = True

    def ensure_dataset(self, tenant: str) -> None:
        raise AssertionError("no-op index must never be asked to resolve a dataset")

    def upload_document(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("no-op index must never be called")

    def parse_document(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("no-op index must never be called")

    def list_documents(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("no-op index must never be called")


class _FakeResp:
    """Minimal stand-in for an httpx.Response on the retrieval path."""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


# --------------------------------------------------------------------------
# Fixtures (same rolled-back recipe as test_server.py / test_server_corpus.py).
# --------------------------------------------------------------------------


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
def repo(conn: sa.Connection) -> MemoryRepo:
    return MemoryRepo.bound(conn)


def _insert_key(conn: sa.Connection, tenant: str, user: str) -> str:
    plaintext, key_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": key_hash, "t": tenant, "u": user},
    )
    return plaintext


@pytest.fixture
def api_key(conn: sa.Connection) -> str:
    """An active key for tenant A."""
    return _insert_key(conn, TENANT_A, USER_A)


@pytest.fixture
def api_key_b(conn: sa.Connection) -> str:
    """An active key for a DIFFERENT tenant B."""
    return _insert_key(conn, TENANT_B, USER_B)


@pytest.fixture
def bound_tools(repo: MemoryRepo):
    """The four corpus tools wired to a tenant-bound recording stub index."""
    stub = StubBoundIndex()
    mcp = build_server(repo=repo, index=stub)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    yield tools, stub


def _is_error(result: dict, code: str | None = None) -> bool:
    if "error" not in result:
        return False
    return code is None or result["error"]["code"] == code


def _recording_httpx(monkeypatch, payload: dict) -> dict:
    """Patch ``httpx.post`` (looked up at call time by search_corpus) to record
    its kwargs and return ``payload``; returns the record dict."""
    record: dict = {}

    def _fake_post(url: str, **kwargs: object) -> _FakeResp:
        record["url"] = url
        record.update(kwargs)
        return _FakeResp(payload)

    monkeypatch.setattr("httpx.post", _fake_post)
    return record


_RETRIEVAL_PAYLOAD = {
    "data": {
        "chunks": [
            {
                "document_keyword": "notes.txt",
                "content": "the flange extends radially",
                "similarity": 0.91,
            }
        ]
    }
}


# --------------------------------------------------------------------------
# corpus_upload binding
# --------------------------------------------------------------------------


@requires_db
def test_upload_same_tenant_dataset_accepted(bound_tools, api_key):
    tools, stub = bound_tools
    res = tools["corpus_upload"](
        filename="notes.txt", content="hello", dataset_id=DS_A, api_key=api_key
    )
    assert not _is_error(res), res
    assert res["dataset_id"] == DS_A
    assert stub.ensure_calls == [TENANT_A]
    assert stub.upload_calls[0]["dataset_id"] == DS_A


@requires_db
@pytest.mark.parametrize("foreign", [DS_B, "ds-unknown"])
def test_upload_foreign_dataset_is_not_found(bound_tools, api_key, foreign):
    """Any id that is not the identity's resolved tenant dataset -> ownership-404."""
    tools, stub = bound_tools
    res = tools["corpus_upload"](
        filename="notes.txt", content="hello", dataset_id=foreign, api_key=api_key
    )
    assert _is_error(res, "NOT_FOUND"), res
    # The foreign id is never probed against the index seam — nothing leaks.
    assert stub.upload_calls == []
    assert stub.ensure_calls == [TENANT_A]


@requires_db
def test_upload_no_dataset_resolves_to_tenant_dataset(bound_tools, api_key):
    tools, stub = bound_tools
    res = tools["corpus_upload"](filename="notes.txt", content="hello", api_key=api_key)
    assert not _is_error(res), res
    assert stub.ensure_calls == [TENANT_A]
    assert res["dataset_id"] == DS_A
    assert stub.upload_calls[0]["dataset_id"] == DS_A


@requires_db
def test_upload_whitespace_dataset_counts_as_absent(bound_tools, api_key):
    tools, _stub = bound_tools
    res = tools["corpus_upload"](
        filename="notes.txt", content="hello", dataset_id="   ", api_key=api_key
    )
    assert not _is_error(res), res
    assert res["dataset_id"] == DS_A


@requires_db
def test_two_tenants_are_isolated(bound_tools, api_key, api_key_b):
    """Tenant B cannot address tenant A's dataset by id; without an id B gets
    B's own dataset."""
    tools, stub = bound_tools
    res = tools["corpus_upload"](
        filename="n.txt", content="x", dataset_id=DS_A, api_key=api_key_b
    )
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.upload_calls == []

    res = tools["corpus_upload"](filename="n.txt", content="x", api_key=api_key_b)
    assert not _is_error(res), res
    assert res["dataset_id"] == DS_B
    assert stub.upload_calls[0]["dataset_id"] == DS_B


# --------------------------------------------------------------------------
# Binding applies to all four corpus tools
# --------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["corpus_upload"](filename="a.txt", content="x", dataset_id=DS_B, api_key=k),
        lambda t, k: t["corpus_parse"](document_id="doc-1", dataset_id=DS_B, api_key=k),
        lambda t, k: t["corpus_documents"](dataset_id=DS_B, api_key=k),
    ],
    ids=["corpus_upload", "corpus_parse", "corpus_documents"],
)
def test_binding_applies_to_corpus_trio(bound_tools, api_key, call):
    tools, stub = bound_tools
    res = call(tools, api_key)
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.upload_calls == []
    assert stub.parse_calls == []
    assert stub.list_calls == []


@requires_db
def test_binding_applies_to_search_corpus(bound_tools, api_key, monkeypatch):
    """search_corpus binds too: a foreign id never reaches the retrieval call."""

    def _boom(url: str, **kwargs: object) -> None:
        raise AssertionError("foreign dataset_id must never be probed against RAGFlow")

    monkeypatch.setattr("httpx.post", _boom)
    tools, stub = bound_tools
    res = tools["search_corpus"](query="flange", dataset_id=DS_B, api_key=api_key)
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.ensure_calls == [TENANT_A]


@requires_db
def test_search_corpus_same_tenant_dataset_retrieves(bound_tools, api_key, monkeypatch):
    tools, stub = bound_tools
    record = _recording_httpx(monkeypatch, _RETRIEVAL_PAYLOAD)
    res = tools["search_corpus"](query="flange", dataset_id=DS_A, api_key=api_key)
    assert not _is_error(res), res
    assert res["source"] == "ragflow_corpus"
    assert len(res["results"]) == 1
    assert record["json"]["dataset_ids"] == [DS_A]
    assert stub.ensure_calls == [TENANT_A]


@requires_db
def test_search_corpus_no_dataset_resolves_to_tenant(bound_tools, api_key, monkeypatch):
    tools, _stub = bound_tools
    record = _recording_httpx(monkeypatch, _RETRIEVAL_PAYLOAD)
    res = tools["search_corpus"](query="flange", api_key=api_key)
    assert not _is_error(res), res
    assert record["json"]["dataset_ids"] == [DS_A]
    assert res["results"][0]["source_ref"] == "notes.txt"


@requires_db
def test_search_corpus_hits_carry_document_and_dataset_refs(bound_tools, api_key, monkeypatch):
    """A corpus hit traces back to its corpus document: it carries the
    ``document_id`` (resolvable via ``corpus_documents``) and ``dataset_id``
    straight from the retrieval chunk.  Corpus documents are NOT scoped
    memory — they honestly carry no ``namespace``/``thread_id``."""
    payload = {
        "data": {
            "chunks": [
                {
                    "document_keyword": "notes.txt",
                    "content": "the flange extends radially",
                    "similarity": 0.91,
                    "document_id": "doc-42",
                    "dataset_id": DS_A,
                },
                {
                    # raw (pre-key-mapping) chunk keys must work too
                    "docnm_kwd": "legacy.txt",
                    "content": "legacy chunk shape",
                    "similarity": 0.7,
                    "doc_id": "doc-43",
                    "kb_id": DS_A,
                },
            ]
        }
    }
    tools, _ = bound_tools
    _recording_httpx(monkeypatch, payload)
    res = tools["search_corpus"](query="flange", api_key=api_key)
    assert not _is_error(res), res
    assert [r["rank"] for r in res["results"]] == [1, 2]
    first, second = res["results"]
    assert first["document_id"] == "doc-42"
    assert first["dataset_id"] == DS_A
    assert first["source_ref"] == "notes.txt"
    assert second["document_id"] == "doc-43"
    assert second["dataset_id"] == DS_A
    assert second["source_ref"] == "legacy.txt"


# --------------------------------------------------------------------------
# Degraded paths unchanged (binding failures are NOT_FOUND, not degraded).
# --------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["corpus_upload"](filename="a.txt", content="x", dataset_id=DS_B, api_key=k),
        lambda t, k: t["corpus_parse"](document_id="doc-1", dataset_id=DS_B, api_key=k),
        lambda t, k: t["corpus_documents"](dataset_id=DS_B, api_key=k),
        lambda t, k: t["search_corpus"](query="flange", dataset_id=DS_B, api_key=k),
    ],
    ids=["corpus_upload", "corpus_parse", "corpus_documents", "search_corpus"],
)
def test_unconfigured_index_degrades_all_four(repo, api_key, call):
    """No-op index -> honest degraded envelope for all four tools, even with a
    foreign dataset_id (the gate precedes binding)."""
    mcp = build_server(repo=repo, index=NoopBoundIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    res = call(tools, api_key)
    assert not _is_error(res), res
    assert res["degraded"] is True
    assert "ragflow_not_configured" in res["reason"]


@requires_db
@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["corpus_upload"](filename="a.txt", content="x", api_key=k),
        lambda t, k: t["corpus_parse"](document_id="doc-1", api_key=k),
        lambda t, k: t["corpus_documents"](api_key=k),
        lambda t, k: t["search_corpus"](query="flange", api_key=k),
    ],
    ids=["corpus_upload", "corpus_parse", "corpus_documents", "search_corpus"],
)
def test_unresolvable_tenant_dataset_degrades_all_four(bound_tools, api_key, call):
    """Resolution failure (index alive but tenant dataset unresolvable) is an
    honest degraded envelope, not a fabricated result and not NOT_FOUND."""
    tools, stub = bound_tools
    stub._tenant_datasets = {}  # every resolution now degrades to None
    res = call(tools, api_key)
    assert not _is_error(res), res
    assert res["degraded"] is True
    assert "ragflow_dataset_unavailable" in res["reason"]
    assert stub.upload_calls == []
    assert stub.parse_calls == []
    assert stub.list_calls == []


@requires_db
def test_search_corpus_retrieval_failure_still_degrades(bound_tools, api_key, monkeypatch):
    """A RAGFlow-side retrieval failure keeps the existing degraded envelope."""

    def _raise(url: str, **kwargs: object) -> None:
        raise RuntimeError("connection refused")

    monkeypatch.setattr("httpx.post", _raise)
    tools, _ = bound_tools
    res = tools["search_corpus"](query="flange", api_key=api_key)
    assert not _is_error(res), res
    assert res["degraded"] is True
    assert "ragflow_retrieval_failed" in res["reason"]
    assert res["results"] == []


# --------------------------------------------------------------------------
# Auth failure precedes any RAGFlow call.
# --------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["corpus_upload"](filename="a.txt", content="x", dataset_id=DS_A, api_key=k),
        lambda t, k: t["corpus_parse"](document_id="doc-1", dataset_id=DS_A, api_key=k),
        lambda t, k: t["corpus_documents"](dataset_id=DS_A, api_key=k),
        lambda t, k: t["search_corpus"](query="flange", dataset_id=DS_A, api_key=k),
    ],
    ids=["corpus_upload", "corpus_parse", "corpus_documents", "search_corpus"],
)
def test_bad_key_is_unauthorized_before_any_index_call(bound_tools, call):
    tools, stub = bound_tools
    bogus, _ = generate_key()
    res = call(tools, bogus)
    assert _is_error(res, "UNAUTHORIZED"), res
    assert stub.ensure_calls == []
    assert stub.upload_calls == []
    assert stub.parse_calls == []
    assert stub.list_calls == []
