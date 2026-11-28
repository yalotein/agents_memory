"""Workspace selection: KeyResolver.resolve_workspace and list_accessible_workspaces."""

from __future__ import annotations

import uuid

import pytest
from _server_test_support import (
    _is_error,
    _new_team_tenant,
    _remove_membership,
    _seed_membership,
    _seed_team,
    _seed_team_key,
    _StubIndex,
    _tool_fns,
    requires_db,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.server import KeyResolver, build_server


def _user() -> str:
    return f"u_{uuid.uuid4().hex[:12]}"


def test_blank_or_current_workspace_returns_same_identity():
    me, resolver = Identity("u_ws", "u_ws"), KeyResolver(None)
    assert resolver.resolve_workspace(me, None) is me
    assert resolver.resolve_workspace(me, "  ") is me
    assert resolver.resolve_workspace(me, "u_ws") is me


@pytest.mark.parametrize("target", ["team_other", "u_ws"])
def test_team_key_cannot_leave_its_team(target):
    with pytest.raises(MemoryError) as exc:
        KeyResolver(None).resolve_workspace(Identity("team_a", "u_ws"), target)
    assert exc.value.code is MemoryErrorCode.PINNED_KEY_NOT_ALLOWED


@requires_db
def test_personal_key_selects_member_team(repo, conn):
    team, user = _new_team_tenant(), _user()
    _seed_team(conn, team)
    _seed_membership(conn, team, user)
    selected = KeyResolver(repo).resolve_workspace(Identity(user, user), f" {team} ")
    assert selected == Identity(team, user)


@requires_db
def test_personal_key_non_member_team_is_not_found(repo, conn):
    team, user = _new_team_tenant(), _user()
    _seed_team(conn, team)
    with pytest.raises(MemoryError) as exc:
        KeyResolver(repo).resolve_workspace(Identity(user, user), team)
    assert exc.value.code is MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


@requires_db
def test_personal_key_removed_member_team_is_not_found(repo, conn):
    team, user = _new_team_tenant(), _user()
    _seed_team(conn, team)
    _seed_membership(conn, team, user)
    _remove_membership(conn, team, user)
    with pytest.raises(MemoryError) as exc:
        KeyResolver(repo).resolve_workspace(Identity(user, user), team)
    assert exc.value.code is MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


@requires_db
def test_selected_team_write_is_visible_to_teammate(tools, conn):
    team, writer, reader = _new_team_tenant(), _user(), _user()
    _seed_team(conn, team)
    _seed_membership(conn, team, writer)
    _seed_membership(conn, team, reader)
    writer_personal = _seed_team_key(conn, writer, writer)
    reader_team = _seed_team_key(conn, team, reader)
    res = tools["remember"](
        text="selected team note",
        namespace="ws",
        thread_id="t1",
        api_key=writer_personal,
        workspace_id=team,
    )
    assert not _is_error(res), res
    res = tools["recall_memory"](namespace="ws", thread_id="t1", api_key=reader_team)
    assert [m["content"] for m in res["memories"]] == ["selected team note"]


def _ws_tools(repo, datasets: dict[str, str]) -> dict:
    return _tool_fns(build_server(repo=repo, index=_StubIndex(datasets)))


@requires_db
def test_list_accessible_workspaces_personal_key(repo, conn):
    team_a, user = _new_team_tenant(), _user()
    _seed_team(conn, team_a)
    _seed_membership(conn, team_a, user, role="owner")
    key = _seed_team_key(conn, user, user)
    res = _ws_tools(repo, {team_a: "ds-a"})["list_workspaces"](api_key=key)
    assert res == {
        "current_workspace_id": user,
        "workspaces": [
            {
                "workspace_id": user,
                "name": None,
                "kind": "personal",
                "role": "owner",
                "dataset_id": None,
                "ragflow_status": "preparing",
                "is_default": True,
                "datasets": [],
            },
            {
                "workspace_id": team_a,
                "name": "Team Test",
                "kind": "team",
                "role": "owner",
                "dataset_id": "ds-a",
                "ragflow_status": "ready",
                "is_default": False,
                "datasets": [],
            },
        ],
    }


@requires_db
def test_list_accessible_workspaces_team_key_sees_only_its_team(repo, conn):
    team_a, team_b, user = _new_team_tenant(), _new_team_tenant(), _user()
    for team in (team_a, team_b):
        _seed_team(conn, team)
        _seed_membership(conn, team, user)
    key = _seed_team_key(conn, team_a, user)
    res = _ws_tools(repo, {team_a: "ds-a", team_b: "ds-b"})["list_workspaces"](api_key=key)
    assert res["current_workspace_id"] == team_a
    assert [(w["workspace_id"], w["kind"], w["dataset_id"]) for w in res["workspaces"]] == [
        (team_a, "team", "ds-a")
    ]


@requires_db
def test_outsider_sees_only_personal(repo, conn):
    team, member, outsider = _new_team_tenant(), _user(), _user()
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    key = _seed_team_key(conn, outsider, outsider)
    res = _ws_tools(repo, {team: "ds-t"})["list_workspaces"](api_key=key)
    assert [w["workspace_id"] for w in res["workspaces"]] == [outsider]
