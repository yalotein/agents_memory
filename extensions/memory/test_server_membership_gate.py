"""Removed-member gate: every tool fails closed with WORKSPACE_NOT_AVAILABLE after membership removal."""

from __future__ import annotations

import functools
import inspect
import uuid

import pytest

from extensions.memory._server_test_support import (
    TOOL_ORDER,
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
    if "workspace_id" in inspect.signature(fn).parameters
]


def test_workspace_aware_set_is_tool_order_minus_discovery():
    # index_projection_stats is process-global operator state: no workspace selector.
    assert set(TOOL_ORDER) - set(_WORKSPACE_AWARE) == {
        "list_my_teams",
        "list_accessible_workspaces",
        "index_projection_stats",
    }
    assert len(_WORKSPACE_AWARE) == 26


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
