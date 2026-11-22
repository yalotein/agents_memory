"""P11-5: the optional dataset_id selector on six MCP tools, and search across visible datasets.

Real QA Postgres (rolled back): teams, memberships and ``scope_datasets`` rows are real. Only
RAGFlow is a recording stub. Calls go through ``AmFastMCP.call_tool``, so argument validation
(the unknown-argument rule and ``DATASET_TOOLS``) is exercised too.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from _repo_test_support import owner_seed
from _server_test_support import (
    USER,
    _new_team_tenant,
    _seed_membership,
    _seed_team,
    requires_db,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory import annotations as document_annotations
from agents_memory.memory import scope_datasets as sd
from agents_memory.memory.server import build_server
from agents_memory.memory.server_auth import acting_as
from agents_memory.memory.verbs import tool_result

pytestmark = requires_db


class RecIndex:
    """RAGFlow stand-in: default dataset per workspace, paged documents, scripted existence."""

    is_noop = False

    def __init__(self, defaults: dict[str, str]) -> None:
        self.defaults, self.calls, self.searches = defaults, [], []
        self.exists: dict[tuple[str, str], bool | None] = {}
        self.docs: dict[str, list[dict]] = {}

    def find_dataset(self, ws):
        self.calls.append(("find_dataset", ws))
        return self.defaults.get(ws)

    def ensure_dataset(self, ws):
        self.calls.append(("ensure_dataset", ws))
        return self.defaults.get(ws)

    def search_corpus(self, tenant, question, top_k=5, *, dataset_ids=None, document_ids=None):
        self.calls.append(("search_corpus", tenant))
        self.searches.append({"dataset_ids": dataset_ids, "document_ids": document_ids})
        return {"degraded": False, "results": [], "warnings": []}

    def list_documents(self, ds, *, page=1, page_size=30):
        self.calls.append(("list_documents", ds, page, page_size))
        docs = self.docs.get(ds, [])
        return {"total": len(docs), "documents": docs[(page - 1) * page_size : page * page_size]}

    def document_exists(self, ds, document_id):
        self.calls.append(("document_exists", ds, document_id))
        return self.exists.get((ds, document_id), False)

    def upload_document(self, ds, filename, content):
        self.calls.append(("upload_document", ds))
        return {"document_id": "d-new", "name": filename}

    def parse_document(self, ds, document_id, **_kw):
        self.calls.append(("parse_document", ds, document_id))
        return {"document_id": document_id, "run": "DONE"}


class Tools:
    def __init__(self, repo, index) -> None:
        self.index, self.server = index, build_server(repo=repo, index=index)

    def call(self, name: str, **arguments) -> dict:
        with acting_as(Identity(tenant=USER, user=USER)):
            return tool_result(asyncio.run(self.server.call_tool(name, arguments)))


@owner_seed
def _team(conn, default: str, named: str | None = None):
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER, role="owner")
    sd.bind_dataset(conn, team, default)
    if named:
        sd.insert_workspace_dataset(
            conn,
            workspace_id=team,
            key=uuid.uuid4().hex[:12],
            dataset_id=named,
            name="Named",
            created_by=USER,
        )
    return type("Team", (), {"id": team, "default_ds": default})


@pytest.fixture
def team(conn):
    return _team(conn, "ds-def", "ds-n")


@pytest.fixture
def other_team(conn):
    return _team(conn, "ds-other")


@pytest.fixture
def fresh_team(conn):
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    return type("Team", (), {"id": team})


@pytest.fixture
def tools(repo, team, other_team):
    return Tools(repo, RecIndex({team.id: "ds-def", other_team.id: "ds-other"}))


def test_search_without_selector_covers_visible_set(tools, team):
    tools.call("search_documents", query="q", workspace_id=team.id)
    assert tools.index.searches[-1]["dataset_ids"] == ["ds-def", "ds-n"]


def test_search_with_selector_is_narrowed(tools, team):
    out = tools.call("search_documents", query="q", dataset_id="ds-n", workspace_id=team.id)
    assert "warnings" not in out and tools.index.searches[-1]["dataset_ids"] == ["ds-n"]


@pytest.mark.parametrize(
    "tool,args",
    [
        ("search_documents", {"query": "q"}),
        ("list_documents", {}),
        ("upload_document", {"filename": "a.txt", "content": "x"}),
        ("parse_document", {"document_id": "d1"}),
        ("create_annotation", {"document_id": "d1", "body": "b"}),
        ("list_annotations", {}),
    ],
)
def test_foreign_dataset_is_not_found_without_ragflow(tools, team, other_team, tool, args):
    out = tools.call(tool, dataset_id=other_team.default_ds, workspace_id=team.id, **args)
    assert out["error"]["code"] == "NOT_FOUND" and out["error"]["details"]["object"] == "dataset"
    assert tools.index.calls == []


def test_memory_dataset_id_is_not_visible(conn, tools, team):
    owner_seed(sd.bind_dataset)(conn, team.id, "ds-mem", "memory")
    out = tools.call("search_documents", query="q", dataset_id="ds-mem", workspace_id=team.id)
    assert out["error"]["code"] == "NOT_FOUND" and tools.index.calls == []


def test_search_never_creates(tools, fresh_team):
    out = tools.call("search_documents", query="q", workspace_id=fresh_team.id)
    assert out["results"] == [] and "error" not in out
    assert not [c for c in tools.index.calls if c[0] in ("ensure_dataset", "search_corpus")]


def test_list_documents_spans_datasets_with_paging(tools, team):
    tools.index.docs = {
        "ds-def": [{"document_id": f"def#{i}"} for i in (1, 2, 3)],
        "ds-n": [{"document_id": f"n#{i}"} for i in (1, 2)],
    }
    out = tools.call("list_documents", offset=2, limit=2, workspace_id=team.id)
    assert [(d["document_id"], d["dataset_id"]) for d in out["documents"]] == [
        ("def#3", "ds-def"),
        ("n#1", "ds-n"),
    ]
    assert out["dataset_id"] == "ds-def" and out["total"] == 5
    narrowed = tools.call("list_documents", dataset_id="ds-n", workspace_id=team.id)
    assert narrowed["dataset_id"] == "ds-n" and [
        d["document_id"] for d in narrowed["documents"]
    ] == ["n#1", "n#2"]


def test_create_annotation_locates_document_in_named_dataset(tools, team):
    tools.index.exists = {("ds-def", "d9"): False, ("ds-n", "d9"): True}
    assert (
        tools.call("create_annotation", document_id="d9", body="b", workspace_id=team.id)[
            "dataset_id"
        ]
        == "ds-n"
    )


def test_create_annotation_missing_everywhere_and_unknown(tools, team):
    out = tools.call("create_annotation", document_id="d0", body="b", workspace_id=team.id)
    assert out["error"]["code"] == "NOT_FOUND" and out["error"]["details"]["object"] == "document"
    tools.index.exists = {("ds-def", "d0"): None}
    assert (
        tools.call("create_annotation", document_id="d0", body="b", workspace_id=team.id)[
            "warnings"
        ][-1]["code"]
        == "RAGFLOW_UNAVAILABLE"
    )


def test_parse_document_locates_named_dataset(tools, team):
    tools.index.exists = {("ds-n", "d7"): True}
    assert (
        tools.call("parse_document", document_id="d7", workspace_id=team.id)["dataset_id"] == "ds-n"
    )


def test_upload_document_targets_selector_or_default(tools, team):
    assert (
        tools.call(
            "upload_document",
            filename="a.txt",
            content="x",
            dataset_id="ds-n",
            workspace_id=team.id,
        )["dataset_id"]
        == "ds-n"
    )
    assert (
        tools.call("upload_document", filename="a.txt", content="x", workspace_id=team.id)[
            "dataset_id"
        ]
        == "ds-def"
    )


def test_list_annotations_filters_by_dataset(conn, tools, team):
    ident = Identity(team.id, USER)
    for ds in ("ds-def", "ds-n"):
        owner_seed(document_annotations.create_annotation)(
            conn, ident, dataset_id=ds, document_id="d1", body=ds
        )
    out = tools.call("list_annotations", dataset_id="ds-n", workspace_id=team.id)
    assert [a["body"] for a in out["annotations"]] == ["ds-n"]
    assert len(tools.call("list_annotations", workspace_id=team.id)["annotations"]) == 2


def test_list_workspaces_has_datasets(tools, team):
    ws = next(
        w for w in tools.call("list_workspaces")["workspaces"] if w["workspace_id"] == team.id
    )
    assert ws["dataset_id"] == "ds-def" and [d["dataset_id"] for d in ws["datasets"]] == [
        "ds-def",
        "ds-n",
    ]
    assert [d["is_default"] for d in ws["datasets"]] == [True, False] and ws["datasets"][1][
        "name"
    ] == "Named"


def test_other_tools_reject_dataset_id(tools, team):
    out = tools.call("recall_memory", dataset_id="x", workspace_id=team.id)
    assert (
        out["error"]["code"] == "VALIDATION_ERROR"
        and out["error"]["details"]["fields"][0]["field"] == "dataset_id"
    )
