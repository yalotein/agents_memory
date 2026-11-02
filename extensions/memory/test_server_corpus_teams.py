"""Team-corpus MCP coverage (M3, design §4.7).

Under a **team key** the four corpus tools (``corpus_upload`` /
``corpus_parse`` / ``corpus_documents`` / ``search_corpus``) resolve the
team's own corpus dataset server-side — ``ensure_dataset(identity.tenant)``
where the tenant is the team id — exactly the personal-key convention; the
corpus tools never build a ``Scope``, and the membership exchange in
``KeyResolver.resolve`` is the only gate they need (T4). A caller-supplied
``dataset_id`` belonging to ANY other tenant — a foreign personal tenant or
another team — collapses to the ownership-404 ``NOT_FOUND`` envelope and is
never probed against RAGFlow, so team corpora have no cross-tenant window.

These tests inject a recording stub index (tenant -> dataset map) and drive
the tools through real (rolled-back) ``api_keys`` / ``teams`` /
``memberships`` rows, exactly like ``test_server_corpus_binding.py`` — no
live RAGFlow, no live DB mutation.
"""

from __future__ import annotations

import uuid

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

# One team tenant (strict 0005 shape) + a foreign personal tenant and a
# second team, each with its own bound dataset id.
TEAM = f"team_{uuid.uuid4().hex}"
TEAM_DS = "ds-team"
OTHER_TEAM = f"team_{uuid.uuid4().hex}"
OTHER_TEAM_DS = "ds-other-team"
PERSONAL_TENANT = "u_corpus_team_personal"
PERSONAL_DS = "ds-foreign-personal"

DEFAULT_DOC = {
    "document_id": "doc-1",
    "name": "team-notes.txt",
    "run": "UNSTART",
    "chunk_count": 0,
    "dataset_id": TEAM_DS,
}


class StubTeamIndex:
    """Recording stand-in for the RagflowIndex seam with tenant-bound datasets.

    Same duck-typed idiom as ``test_server_corpus_binding.py``: resolves
    tenant -> dataset from a fixed map (a missing tenant degrades to ``None``
    like a RAGFlow-side failure) and records every seam call.
    """

    is_noop = False

    def __init__(self) -> None:
        self._tenant_datasets = {
            TEAM: TEAM_DS,
            OTHER_TEAM: OTHER_TEAM_DS,
            PERSONAL_TENANT: PERSONAL_DS,
        }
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
                    "name": "team-notes.txt",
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


class _FakeResp:
    """Minimal stand-in for an httpx.Response on the retrieval path."""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


# --------------------------------------------------------------------------
# Fixtures (same rolled-back recipe as the other server test modules).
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
def team_key(conn: sa.Connection) -> str:
    """An active team key: TEAM tenant, one member (the trigger-safe shape)."""
    member = f"u_{uuid.uuid4().hex[:12]}"
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:t, :n, :c)
            """
        ),
        {"t": TEAM, "n": "Corpus Team", "c": member},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:t, :u, 'owner', :c)
            """
        ),
        {"t": TEAM, "u": member, "c": member},
    )
    plaintext, key_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": key_hash, "t": TEAM, "u": member},
    )
    return plaintext


@pytest.fixture
def team_tools(repo: MemoryRepo):
    """The corpus tools wired to a tenant-bound recording stub index."""
    stub = StubTeamIndex()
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
                "document_keyword": "team-notes.txt",
                "content": "the team flange extends radially",
                "similarity": 0.91,
            }
        ]
    }
}

# Every foreign dataset id a team key must never reach: another team's
# dataset, a foreign personal tenant's dataset, and an unknown id.
FOREIGN_DATASETS = [OTHER_TEAM_DS, PERSONAL_DS, "ds-unknown"]


# --------------------------------------------------------------------------
# (a) A team key operates on the team's own corpus dataset.
# --------------------------------------------------------------------------


@requires_db
def test_team_key_upload_resolves_team_dataset(team_tools, team_key):
    tools, stub = team_tools
    res = tools["corpus_upload"](filename="n.txt", content="hello", api_key=team_key)
    assert not _is_error(res), res
    assert res["dataset_id"] == TEAM_DS
    assert stub.ensure_calls == [TEAM]
    assert stub.upload_calls[0]["dataset_id"] == TEAM_DS


@requires_db
@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["corpus_parse"](document_id="doc-1", api_key=k),
        lambda t, k: t["corpus_documents"](api_key=k),
    ],
    ids=["corpus_parse", "corpus_documents"],
)
def test_team_key_corpus_tools_resolve_team_dataset(team_tools, team_key, call):
    tools, stub = team_tools
    res = call(tools, team_key)
    assert not _is_error(res), res
    assert res["dataset_id"] == TEAM_DS
    assert stub.ensure_calls == [TEAM]


@requires_db
def test_team_key_search_corpus_retrieves_team_dataset(team_tools, team_key, monkeypatch):
    tools, stub = team_tools
    record = _recording_httpx(monkeypatch, _RETRIEVAL_PAYLOAD)
    res = tools["search_corpus"](query="flange", api_key=team_key)
    assert not _is_error(res), res
    assert res["source"] == "ragflow_corpus"
    assert len(res["results"]) == 1
    assert record["json"]["dataset_ids"] == [TEAM_DS]
    assert stub.ensure_calls == [TEAM]


@requires_db
def test_team_key_explicit_own_dataset_accepted(team_tools, team_key):
    """Passing the team's own resolved id explicitly is honored unchanged."""
    tools, stub = team_tools
    res = tools["corpus_upload"](
        filename="n.txt", content="hello", dataset_id=TEAM_DS, api_key=team_key
    )
    assert not _is_error(res), res
    assert res["dataset_id"] == TEAM_DS
    assert stub.upload_calls[0]["dataset_id"] == TEAM_DS


# --------------------------------------------------------------------------
# (b) A foreign dataset_id — another team or a foreign personal tenant —
#     collapses to the ownership-404 envelope and is never probed.
# --------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize("foreign", FOREIGN_DATASETS)
def test_team_key_upload_foreign_dataset_is_not_found(team_tools, team_key, foreign):
    tools, stub = team_tools
    res = tools["corpus_upload"](
        filename="n.txt", content="hello", dataset_id=foreign, api_key=team_key
    )
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.upload_calls == []
    assert stub.ensure_calls == [TEAM]


@requires_db
@pytest.mark.parametrize("foreign", FOREIGN_DATASETS)
@pytest.mark.parametrize(
    "tool,kwargs,key_calls",
    [
        ("corpus_parse", {"document_id": "doc-1"}, "parse_calls"),
        ("corpus_documents", {}, "list_calls"),
    ],
    ids=["corpus_parse", "corpus_documents"],
)
def test_team_key_corpus_tools_foreign_dataset_is_not_found(
    team_tools, team_key, foreign, tool, kwargs, key_calls
):
    tools, stub = team_tools
    res = tools[tool](dataset_id=foreign, api_key=team_key, **kwargs)
    assert _is_error(res, "NOT_FOUND"), res
    assert getattr(stub, key_calls) == []
    assert stub.ensure_calls == [TEAM]


@requires_db
@pytest.mark.parametrize("foreign", FOREIGN_DATASETS)
def test_team_key_search_corpus_foreign_dataset_never_probed(
    team_tools, team_key, foreign, monkeypatch
):
    """search_corpus: a foreign id must not reach RAGFlow — the retrieval
    endpoint is the one window where a probe would actually leak."""

    def _boom(url: str, **kwargs: object) -> None:
        raise AssertionError("foreign dataset_id must never be probed against RAGFlow")

    monkeypatch.setattr("httpx.post", _boom)
    tools, stub = team_tools
    res = tools["search_corpus"](query="flange", dataset_id=foreign, api_key=team_key)
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.ensure_calls == [TEAM]


@requires_db
def test_cross_team_dataset_isolation(team_tools, conn):
    """A key of team B cannot address team A's dataset by id, and resolves
    B's own dataset when no id is passed — team corpora are isolated from
    each other exactly like personal ones."""
    tools, stub = team_tools
    member_b = f"u_{uuid.uuid4().hex[:12]}"
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:t, :n, :c)
            """
        ),
        {"t": OTHER_TEAM, "n": "Other Team", "c": member_b},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:t, :u, 'owner', :c)
            """
        ),
        {"t": OTHER_TEAM, "u": member_b, "c": member_b},
    )
    plaintext, key_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": key_hash, "t": OTHER_TEAM, "u": member_b},
    )

    res = tools["corpus_upload"](
        filename="n.txt", content="x", dataset_id=TEAM_DS, api_key=plaintext
    )
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.upload_calls == []

    res = tools["corpus_upload"](filename="n.txt", content="x", api_key=plaintext)
    assert not _is_error(res), res
    assert res["dataset_id"] == OTHER_TEAM_DS
    assert stub.upload_calls[0]["dataset_id"] == OTHER_TEAM_DS


# --------------------------------------------------------------------------
# Removed member: the membership exchange fires BEFORE any corpus seam call.
# --------------------------------------------------------------------------


@requires_db
def test_removed_member_team_key_corpus_call_is_not_found(team_tools, conn, team_key):
    """Deleting the membership row kills the team key on the next corpus
    call too (T4): NOT_FOUND from resolution, the stub never touched."""
    tools, stub = team_tools
    member = conn.execute(
        sa.text("SELECT user_id FROM agents_memory.memberships WHERE tenant = :t"),
        {"t": TEAM},
    ).scalar_one()
    conn.execute(
        sa.text(
            "DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"
        ),
        {"t": TEAM, "u": member},
    )

    res = tools["corpus_upload"](filename="n.txt", content="x", api_key=team_key)
    assert _is_error(res, "NOT_FOUND"), res
    assert stub.ensure_calls == []
    assert stub.upload_calls == []


@requires_db
def test_team_key_corpus_bad_key_is_unauthorized_first(team_tools):
    tools, stub = team_tools
    bogus, _ = generate_key()
    res = tools["corpus_upload"](filename="n.txt", content="x", api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED"), res
    assert stub.ensure_calls == []
    assert stub.upload_calls == []
