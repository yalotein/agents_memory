"""MCP schema hygiene: no credentials in arguments, real enums, instructions,
plain scoped descriptions, workspace echo and success warnings (P4-3)."""

from __future__ import annotations

import asyncio
import re
import uuid

import pytest
from _server_test_support import (
    TENANT,
    USER,
    _seed_membership,
    _seed_team,
    requires_db,
)
from mcp.server.fastmcp.exceptions import ToolError

from agents_memory.auth.apikey import Identity
from agents_memory.memory.server import DATASET_TOOLS, SCOPE_SENTENCE, build_server
from agents_memory.memory.server_auth import acting_as
from agents_memory.memory.verbs import TOOL_ORDER, tool_result

UNSCOPED = {"list_workspaces"}


def _schemas():
    return {t.name: t for t in asyncio.run(build_server(repo=object()).list_tools())}


def _enum(tool, field):
    prop = tool.inputSchema["properties"][field]
    branch = next((b for b in prop.get("anyOf", ()) if "enum" in b), prop)
    return branch["enum"]


@pytest.fixture(autouse=True)
def _no_operator_credentials(monkeypatch):
    for var in ("AGENTS_MEMORY_API_KEY", "AGENTS_MEMORY_KEY_ALIAS", "AGENTS_MEMORY_KEYRING"):
        monkeypatch.delenv(var, raising=False)


def test_dataset_id_only_on_dataset_tools():
    s = _schemas()
    assert {n for n, t in s.items() if "dataset_id" in t.inputSchema["properties"]} == DATASET_TOOLS
    assert [
        n
        for n, t in s.items()
        if {"api_key", "key_alias", "tenant"} & t.inputSchema["properties"].keys()
    ] == []
    assert len(s) == 26


def test_enums():
    s = _schemas()
    assert _enum(s["record_finding"], "status") == ["open", "decided", "closed", "resolved"]
    assert _enum(s["record_claim_provenance"], "stance") == ["support", "contradict", "uncertain"]
    assert _enum(s["remember"], "kind") == [
        "preference",
        "fact",
        "episode",
        "decision",
        "note",
        "summary",
    ]
    assert _enum(s["recall_memory"], "kind") == [
        "preference",
        "fact",
        "episode",
        "decision",
        "note",
        "summary",
    ]
    assert _enum(s["create_annotation"], "visibility") == ["private", "team"]


def test_instructions_present():
    text = build_server(repo=object()).instructions
    assert text.count("\n") == 4 and "list_investigations" in text


def test_descriptions_are_short_plain_and_scoped():
    for name, tool in _schemas().items():
        body = re.sub(
            r"^(Irreversible\. |Soft: content redacted, audit row kept\. )", "", tool.description
        )
        assert body.startswith("Use when") and len(tool.description.split()) <= 80, name
        assert not re.search(
            r"moat|\bT\d+\b|§|design|/teams|/memory|/agent|YOUR", tool.description
        ), name
        assert tool.description.endswith(SCOPE_SENTENCE) == (name not in UNSCOPED), name


def test_missing_credential_hint_names_env():
    out = tool_result(asyncio.run(build_server(repo=object()).call_tool("recall_memory", {})))
    assert out["error"]["code"] == "UNAUTHORIZED"
    assert "AGENTS_MEMORY_API_KEY" in out["error"]["details"]["hint"]


def test_alias_without_keyring_is_validation_error(monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_KEY_ALIAS", "alice")
    out = tool_result(asyncio.run(build_server(repo=object()).call_tool("recall_memory", {})))
    assert out["error"]["code"] == "VALIDATION_ERROR"


@pytest.fixture
def server(repo):
    return build_server(repo=repo)


@pytest.fixture
def personal_identity():
    return Identity(tenant=TENANT, user=USER)


@pytest.fixture
def team_id(conn):
    team = f"team_{uuid.uuid4().hex}"
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    return team


@pytest.fixture
def pinned_identity(team_id):
    return Identity(tenant=team_id, user=USER)


@requires_db
def test_workspace_echoed(server, personal_identity):
    with acting_as(personal_identity):
        out = tool_result(asyncio.run(server.call_tool("remember", {"text": "n"})))
    assert out["workspace_id"] == personal_identity.user and "warnings" not in out


@requires_db
def test_personal_alias_and_pinned_key(server, personal_identity, pinned_identity, team_id):
    with acting_as(personal_identity):
        out = tool_result(
            asyncio.run(server.call_tool("recall_memory", {"workspace_id": "personal"}))
        )
    assert out["workspace_id"] == personal_identity.user
    with acting_as(personal_identity):
        out = tool_result(asyncio.run(server.call_tool("recall_memory", {"workspace_id": team_id})))
    assert out["workspace_id"] == team_id
    with acting_as(pinned_identity):
        out = tool_result(
            asyncio.run(server.call_tool("recall_memory", {"workspace_id": "personal"}))
        )
    assert out["error"]["code"] == "PINNED_KEY_NOT_ALLOWED"


@requires_db
def test_personal_workspace_row_has_no_name(server, personal_identity):
    with acting_as(personal_identity):
        out = tool_result(asyncio.run(server.call_tool("list_workspaces", {})))
    personal = [w for w in out["workspaces"] if w["kind"] == "personal"]
    assert personal == [{**personal[0], "workspace_id": USER, "name": None}]


@pytest.fixture
def personal_server_without_index():
    server = build_server(repo=object())

    def call(name, arguments):
        with acting_as(Identity(tenant=TENANT, user=USER)):
            return tool_result(asyncio.run(server.call_tool(name, arguments)))

    return call


def test_degraded_is_success_with_warning(personal_server_without_index):
    out = personal_server_without_index("search_documents", {"query": "q"})
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNCONFIGURED"
    assert out["workspace_id"] == USER and "degraded" not in out and "reason" not in out


# 0.3.0 (P13-1): one unknown-argument rule replaces the ignored and renamed arguments; the
# retired tool names are unknown. Rejection happens before identity, so no store is needed.
def _call(name, args):
    return tool_result(asyncio.run(build_server(repo=object()).call_tool(name, args)))


@pytest.mark.parametrize("arg", ["api_key", "key_alias"])
def test_credential_argument_rejected(arg):
    err = _call("list_workspaces", {arg: "sk_am_x"})["error"]
    assert err["code"] == "VALIDATION_ERROR" and err["details"] == {
        "fields": [{"field": arg, "reason": "unknown_argument"}]
    }


@pytest.mark.parametrize("name", sorted(set(TOOL_ORDER) - DATASET_TOOLS))
def test_dataset_id_rejected_outside_the_six_tools(name):
    assert (
        _call(name, {"dataset_id": "ds_x"})["error"]["details"]["fields"][0]["field"]
        == "dataset_id"
    )


@pytest.mark.parametrize(
    "name,args,field",
    [
        ("forget", {"memory_id": "m1", "namespace": "default"}, "namespace"),
        ("forget", {"memory_id": "m1", "thread_id": "t1"}, "thread_id"),
        ("list_investigations", {"namespace": "investigation"}, "namespace"),
        (
            "record_claim_provenance",
            {"investigation_id": "i1", "claim": "c", "source": "s"},
            "source",
        ),
        ("search_memory", {"query": "q", "threshold": 0.1}, "threshold"),
    ],
)
def test_old_argument_names_rejected(name, args, field):
    err = _call(name, args)["error"]
    assert err["code"] == "VALIDATION_ERROR" and err["details"]["fields"][0]["field"] == field


@pytest.mark.parametrize(
    "old",
    [
        "what_have_we_ruled_out",
        "provenance_for",
        "recall",
        "recall_latest",
        "list_my_memory",
        "corpus_upload",
        "corpus_parse",
        "corpus_documents",
        "search_corpus",
        "list_accessible_workspaces",
        "list_my_teams",
        "index_projection_stats",
    ],
)
def test_retired_tool_names_unknown(old):
    server = build_server(repo=object())
    with pytest.raises(ToolError, match="Unknown tool"):
        asyncio.run(server.call_tool(old, {}))
    assert [t.name for t in asyncio.run(server.list_tools())] == list(TOOL_ORDER)
