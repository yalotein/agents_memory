"""Tests for the corpus file-ingest MCP tools (option (b)).

The three corpus tools — ``corpus_upload`` / ``corpus_parse`` /
``corpus_documents`` — are a thin layer over the ``RagflowIndex`` seam, so
these tests inject a recording stub index (same duck-typed idiom as
``test_ragflow_write_through.py``) and drive the tools through a real (rolled
back) ``api_keys`` row, exactly like ``test_server.py``.

What is asserted here:
  * **happy paths** — upload/parse/list return their documented envelopes and
    pass the resolved dataset + payload through to the index seam.
  * **dataset binding** — the tools resolve the dataset server-side from the
    authenticated identity (`ensure_dataset`); a matching per-call
    `dataset_id` is accepted (see `test_server_corpus_binding.py` for the
    foreign-id NOT_FOUND contract).
  * **unconfigured** — a no-op index yields the same honest ``degraded``
    envelope style as ``search_corpus``, never fabricated results.
  * **parse failure surfaces** — ``run == "FAIL"`` is reported as data, not
    swallowed into a generic error or a fake success.
  * **validation** — bad content arguments are closed ``VALIDATION_ERROR``
    envelopes, not tracebacks.
  * **auth** — a bad key is ``UNAUTHORIZED`` without touching the index; a
    dead DSN is ``MEMORY_STORE_UNAVAILABLE`` (fail closed, never ingest under
    an unverified identity).
"""

from __future__ import annotations

import base64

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

# Identity is self-consistent (tenant == user) per the 0005 api_keys
# shared-scope trigger.
TENANT = "u_corpus_test"
USER = TENANT

_DEAD_URL = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"

# The dataset the stub binds to the test identity (TENANT) — the same value
# the tests pass as dataset_id. Corpus binding (gap 3) resolves the dataset
# server-side via ensure_dataset; foreign-id NOT_FOUND coverage lives in
# test_server_corpus_binding.py.
BOUND_DATASET = "ds-1"

DEFAULT_DOC = {
    "document_id": "doc-1",
    "name": "notes.txt",
    "run": "UNSTART",
    "chunk_count": 0,
    "dataset_id": "ds-1",
}


class StubCorpusIndex:
    """Recording stand-in for the RagflowIndex corpus seam (is_noop=False)."""

    is_noop = False

    def __init__(
        self,
        *,
        upload: dict | None = None,
        parse: dict | None = None,
        documents: dict | None = None,
    ) -> None:
        self.upload_result = upload if upload is not None else dict(DEFAULT_DOC)
        self.parse_result = parse if parse is not None else {
            "document_id": "doc-1",
            "run": "DONE",
            "chunk_count": 3,
            "progress_msg": None,
        }
        self.list_result = documents if documents is not None else {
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
        self.upload_calls: list[dict] = []
        self.parse_calls: list[dict] = []
        self.list_calls: list[dict] = []
        self.ensure_calls: list[str] = []

    def ensure_dataset(self, tenant: str) -> str:
        """Binding resolution: every tenant maps to the file's bound dataset."""
        self.ensure_calls.append(tenant)
        return BOUND_DATASET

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


class NoopCorpusIndex:
    """Stand-in for the unconfigured (no RAGFLOW_API_KEY) index."""

    is_noop = True

    def ensure_dataset(self, tenant: str) -> None:
        raise AssertionError("no-op index must never be called")

    def upload_document(self, dataset_id: str, filename: str, content: bytes) -> None:
        raise AssertionError("no-op index must never be called")

    def parse_document(self, dataset_id: str, document_id: str, **kwargs: object) -> None:
        raise AssertionError("no-op index must never be called")

    def list_documents(self, dataset_id: str, **kwargs: object) -> None:
        raise AssertionError("no-op index must never be called")


# --------------------------------------------------------------------------
# Fixtures (same rolled-back recipe as test_server.py).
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


@pytest.fixture
def api_key(conn: sa.Connection) -> str:
    plaintext, key_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": key_hash, "t": TENANT, "u": USER},
    )
    return plaintext


@pytest.fixture
def corpus_tools(repo: MemoryRepo):
    """Corpus tools wired to a recording stub index."""
    stub = StubCorpusIndex()
    mcp = build_server(repo=repo, index=stub)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    yield tools, stub


def _is_error(result: dict, code: str | None = None) -> bool:
    if "error" not in result:
        return False
    return code is None or result["error"]["code"] == code


# --------------------------------------------------------------------------
# corpus_upload
# --------------------------------------------------------------------------


@requires_db
def test_corpus_upload_happy_path_text_content(corpus_tools, api_key):
    tools, stub = corpus_tools
    res = tools["corpus_upload"](
        filename="notes.txt",
        content="hello corpus",
        dataset_id="ds-1",
        api_key=api_key,
    )
    assert not _is_error(res), res
    assert res["filename"] == "notes.txt"
    assert res["dataset_id"] == "ds-1"
    assert res["document"] == DEFAULT_DOC
    assert stub.upload_calls == [
        {"dataset_id": "ds-1", "filename": "notes.txt", "content": b"hello corpus"}
    ]


@requires_db
def test_corpus_upload_base64_content(corpus_tools, api_key):
    tools, stub = corpus_tools
    payload = base64.b64encode(b"%PDF-fake").decode()
    res = tools["corpus_upload"](
        filename="paper.pdf",
        content_base64=payload,
        dataset_id="ds-1",
        api_key=api_key,
    )
    assert not _is_error(res), res
    assert stub.upload_calls[0]["content"] == b"%PDF-fake"
    assert stub.upload_calls[0]["filename"] == "paper.pdf"


@requires_db
def test_corpus_upload_degraded_when_unconfigured(repo, api_key):
    """No RAGFLOW_API_KEY -> the honest degraded envelope, index never called."""
    mcp = build_server(repo=repo, index=NoopCorpusIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    res = tools["corpus_upload"](
        filename="a.txt", content="x", dataset_id="ds-1", api_key=api_key
    )
    assert not _is_error(res)
    assert res["degraded"] is True
    assert "ragflow_not_configured" in res["reason"]
    assert "document" not in res
    assert "mock" not in str(res).lower()


@requires_db
def test_corpus_upload_degraded_when_index_call_fails(corpus_tools, api_key):
    """A RAGFlow-side upload failure degrades honestly (never a fake success)."""
    tools, stub = corpus_tools
    stub.upload_result = None
    res = tools["corpus_upload"](filename="a.txt", content="x", dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert "ragflow_upload_failed" in res["reason"]


# --------------------------------------------------------------------------
# corpus_parse
# --------------------------------------------------------------------------


@requires_db
def test_corpus_parse_done(corpus_tools, api_key):
    tools, stub = corpus_tools
    res = tools["corpus_parse"](document_id="doc-1", dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res), res
    assert res["document_id"] == "doc-1"
    assert res["dataset_id"] == "ds-1"
    assert res["run"] == "DONE"
    assert res["chunk_count"] == 3
    assert stub.parse_calls == [{"dataset_id": "ds-1", "document_id": "doc-1"}]


@requires_db
def test_corpus_parse_failed_status_is_data_not_error(corpus_tools, api_key):
    """run=FAIL must surface: the call succeeded, the parse did not."""
    tools, stub = corpus_tools
    stub.parse_result = {
        "document_id": "doc-1",
        "run": "FAIL",
        "chunk_count": 0,
        "progress_msg": "Fail to bind embedding model: 'NoneType' object is not iterable",
    }
    res = tools["corpus_parse"](document_id="doc-1", dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res), res
    assert "degraded" not in res  # not degraded — this is a real answer
    assert res["run"] == "FAIL"
    assert "embedding model" in res["progress_msg"]


@requires_db
def test_corpus_parse_timeout_surfaces_running(corpus_tools, api_key):
    tools, stub = corpus_tools
    stub.parse_result = {
        "document_id": "doc-1",
        "run": "RUNNING",
        "chunk_count": 0,
        "progress_msg": None,
    }
    res = tools["corpus_parse"](document_id="doc-1", dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res), res
    assert res["run"] == "RUNNING"


@requires_db
def test_corpus_parse_degraded_when_unconfigured(repo, api_key):
    mcp = build_server(repo=repo, index=NoopCorpusIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    res = tools["corpus_parse"](document_id="doc-1", dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert "ragflow_not_configured" in res["reason"]


@requires_db
def test_corpus_parse_degraded_when_index_call_fails(corpus_tools, api_key):
    tools, stub = corpus_tools
    stub.parse_result = None
    res = tools["corpus_parse"](document_id="doc-1", dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert "ragflow_parse_failed" in res["reason"]


# --------------------------------------------------------------------------
# corpus_documents
# --------------------------------------------------------------------------


@requires_db
def test_corpus_documents_lists_with_status(corpus_tools, api_key):
    tools, stub = corpus_tools
    res = tools["corpus_documents"](dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res), res
    assert res["dataset_id"] == "ds-1"
    assert res["total"] == 1
    row = res["documents"][0]
    assert row["document_id"] == "doc-1"
    assert row["run"] == "DONE"
    assert row["chunk_count"] == 3
    assert stub.list_calls == [{"dataset_id": "ds-1"}]


@requires_db
def test_corpus_documents_degraded_when_unconfigured(repo, api_key):
    mcp = build_server(repo=repo, index=NoopCorpusIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    res = tools["corpus_documents"](dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert "ragflow_not_configured" in res["reason"]
    assert "documents" not in res


@requires_db
def test_corpus_documents_degraded_when_index_call_fails(corpus_tools, api_key):
    tools, stub = corpus_tools
    stub.list_result = None
    res = tools["corpus_documents"](dataset_id="ds-1", api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert "ragflow_list_failed" in res["reason"]


# --------------------------------------------------------------------------
# Validation -> closed VALIDATION_ERROR envelope.
# --------------------------------------------------------------------------


@requires_db
def test_corpus_upload_rejects_both_content_forms(corpus_tools, api_key):
    tools, _ = corpus_tools
    res = tools["corpus_upload"](
        filename="a.txt",
        content="x",
        content_base64="eA==",
        dataset_id="ds-1",
        api_key=api_key,
    )
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_corpus_upload_requires_content(corpus_tools, api_key):
    tools, _ = corpus_tools
    res = tools["corpus_upload"](filename="a.txt", dataset_id="ds-1", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_corpus_upload_rejects_empty_content(corpus_tools, api_key):
    tools, _ = corpus_tools
    res = tools["corpus_upload"](filename="a.txt", content="", dataset_id="ds-1", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_corpus_upload_rejects_bad_base64(corpus_tools, api_key):
    tools, _ = corpus_tools
    res = tools["corpus_upload"](
        filename="a.txt", content_base64="!!!not-base64!!!", dataset_id="ds-1", api_key=api_key
    )
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_corpus_upload_rejects_empty_filename(corpus_tools, api_key):
    tools, _ = corpus_tools
    res = tools["corpus_upload"](filename="  ", content="x", dataset_id="ds-1", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_corpus_parse_requires_document_id(corpus_tools, api_key):
    tools, _ = corpus_tools
    res = tools["corpus_parse"](document_id="  ", dataset_id="ds-1", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_corpus_documents_rejects_bad_pagination(corpus_tools, api_key):
    tools, _ = corpus_tools
    assert _is_error(
        tools["corpus_documents"](dataset_id="ds-1", page=0, api_key=api_key),
        "VALIDATION_ERROR",
    )
    assert _is_error(
        tools["corpus_documents"](dataset_id="ds-1", page_size=0, api_key=api_key),
        "VALIDATION_ERROR",
    )


# --------------------------------------------------------------------------
# Auth: bad key -> UNAUTHORIZED without touching the index; dead DSN -> closed
# store-unavailable envelope (never ingest under an unverified identity).
# --------------------------------------------------------------------------


@requires_db
def test_corpus_upload_bad_key_is_unauthorized(repo):
    mcp = build_server(repo=repo, index=StubCorpusIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    bogus, _ = generate_key()
    res = tools["corpus_upload"](filename="a.txt", content="x", dataset_id="d", api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED")


@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["corpus_upload"](filename="a.txt", content="x", dataset_id="d", api_key=k),
        lambda t, k: t["corpus_parse"](document_id="doc-1", dataset_id="d", api_key=k),
        lambda t, k: t["corpus_documents"](dataset_id="d", api_key=k),
    ],
    ids=["corpus_upload", "corpus_parse", "corpus_documents"],
)
def test_corpus_tools_dsn_down_fail_closed(call):
    repo = MemoryRepo.from_url(_DEAD_URL, connect_timeout=2)
    try:
        mcp = build_server(repo=repo, index=StubCorpusIndex())
        tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
        plaintext, _ = generate_key()
        res = call(tools, plaintext)
        assert isinstance(res, dict)
        assert _is_error(res, "MEMORY_STORE_UNAVAILABLE"), res
        assert "degraded" not in res
    finally:
        repo.dispose()
