"""Removed-member gate: every tool fails closed with WORKSPACE_NOT_AVAILABLE after membership removal."""

from __future__ import annotations

import asyncio
import functools
import inspect
import uuid

import pytest

from extensions.auth.apikey import Identity
from extensions.memory._server_test_support import (
    TOOL_ORDER,
    USER,
    _FakeRepo,
    _new_team_tenant,
    _remove_membership,
    _removed_member_call,
    _seed_membership,
    _seed_team,
    _seed_team_key,
    _tool_fns,
    requires_db,
)
from extensions.memory.server import build_server
from extensions.memory.server_auth import acting_as
from extensions.memory.verbs import tool_result

CANONICAL = [
    "start_investigation", "record_finding", "record_ruled_out", "record_claim_provenance",
    "recall_investigation", "list_ruled_out", "get_provenance", "redact_quote", "list_investigations",
    "remember", "recall_memory", "forget", "list_memory_threads", "search_memory",
    "upload_document", "parse_document", "list_documents", "search_documents",
    "create_annotation", "list_annotations", "delete_annotation", "list_workspaces",
    "list_prompt_templates", "create_prompt_template", "update_prompt_template", "delete_prompt_template",
]


def test_tools_list_is_canonical():
    assert [t.name for t in asyncio.run(build_server(repo=object()).list_tools())] == CANONICAL
    assert list(TOOL_ORDER) == CANONICAL


@pytest.fixture
def server(repo):
    return build_server(repo=repo)


@pytest.fixture
def personal_identity():
    return Identity(tenant=USER, user=USER)


@requires_db
@pytest.mark.parametrize("old,use", [("list_my_teams", "list_workspaces"), ("recall", "recall_memory"),
                                     ("index_projection_stats", "am admin index-stats")])
def test_aliases_hidden_and_warn(server, personal_identity, old, use):
    with acting_as(personal_identity):
        out = tool_result(asyncio.run(server.call_tool(old, {})))
    assert "error" not in out and out["warnings"][-1]["code"] == "DEPRECATED_NAME"
    assert out["warnings"][-1]["details"]["use"] == use


@requires_db
def test_renamed_argument_warns(server, personal_identity):
    with acting_as(personal_identity):
        out = tool_result(asyncio.run(server.call_tool("search_memory", {"query": "q", "threshold": 0.1})))
    assert {"code": "DEPRECATED_NAME", "argument": "threshold", "use": "min_score"} == {
        "code": out["warnings"][0]["code"], **out["warnings"][0]["details"]}


@requires_db
def test_forget_by_id_tool_ignores_old_thread_args(server, personal_identity):
    with acting_as(personal_identity):
        mid = tool_result(asyncio.run(server.call_tool("remember", {"text": "x", "namespace": "project-x"})))["memory_id"]
        out = tool_result(asyncio.run(server.call_tool("forget", {"memory_id": mid, "namespace": "default"})))
    assert out["deleted"] is True and out["warnings"][0]["code"] == "IGNORED_ARGUMENT"
    assert out["warnings"][0]["details"]["argument"] == "namespace"


def test_removed_member_gate_has_a_call_for_every_tool():
    """No-DB drift guard: every registered tool has a removed-member call."""
    stub = {name: (lambda **kw: kw) for name in TOOL_ORDER}
    for name in TOOL_ORDER:
        assert _removed_member_call(stub, name, "sk_am_x")["api_key"] == "sk_am_x"


@pytest.mark.parametrize("tool_name", list(TOOL_ORDER))
@requires_db
def test_removed_member_not_found_envelope_on_every_tool(tools, conn, tool_name):
    """Deleting the membership row kills the team key on the NEXT request for
    EVERY api_key tool (T4): the closed ``{'error': {'code': 'WORKSPACE_NOT_AVAILABLE'}}``
    shape — never UNAUTHORIZED, never a silent success."""
    team = _new_team_tenant()
    member = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    team_key = _seed_team_key(conn, team, member)

    _remove_membership(conn, team, member)

    res = _removed_member_call(tools, tool_name, team_key)
    assert isinstance(res, dict), f"{tool_name} raised instead of failing closed"
    assert "error" in res, f"{tool_name} returned a silent success: {res!r}"
    assert res["error"]["code"] == "WORKSPACE_NOT_AVAILABLE", res


# --------------------------------------------------------------------------
# Workspace selection gate: a personal key that names a team it was removed
# from gets the same closed WORKSPACE_NOT_AVAILABLE on every workspace-aware tool.
# --------------------------------------------------------------------------

_WORKSPACE_AWARE = [
    n
    for n, fn in _tool_fns(build_server(repo=_FakeRepo())).items()
    if n in TOOL_ORDER and "workspace_id" in inspect.signature(fn).parameters
]


def test_workspace_aware_set_is_tool_order_minus_discovery():
    assert set(TOOL_ORDER) - set(_WORKSPACE_AWARE) == {"list_workspaces"}
    assert len(_WORKSPACE_AWARE) == 25


@pytest.mark.parametrize("tool_name", _WORKSPACE_AWARE)
@requires_db
def test_removed_member_personal_key_cannot_select_team(tools, conn, tool_name):
    team, member = _new_team_tenant(), f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    personal_key = _seed_team_key(conn, member, member)
    _remove_membership(conn, team, member)
    selected = {n: functools.partial(fn, workspace_id=team) for n, fn in tools.items()}
    res = _removed_member_call(selected, tool_name, personal_key)
    assert res["error"] == {
        **res["error"],
        "code": "WORKSPACE_NOT_AVAILABLE",
        "message": "This workspace is not available to this credential.",
    }
