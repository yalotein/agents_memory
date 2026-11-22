"""Annotation MCP tools on real Postgres: dataset binding, workspace selection, visibility.

Only RAGFlow is stubbed (``_RecIndex``); repo, keys and memberships are real rows
inside the rolled-back connection. List and delete never touch the index.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import owner_seed
from _server_test_support import (
    _is_error,
    _new_team_tenant,
    _seed_membership,
    _seed_team,
    _seed_team_key,
    _tool_fns,
    requires_db,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory import annotations as document_annotations
from agents_memory.memory.ragflow_noop import _NoOpRagflowIndex
from agents_memory.memory.server import build_server


class _RecIndex:
    """RAGFlow stand-in: tenant -> dataset id, a fixed document_exists, recorded calls."""

    is_noop = False

    def __init__(self, datasets: dict[str, str] | None = None, exists: bool | None = True) -> None:
        self.datasets, self.exists, self.calls = datasets or {}, exists, []

    def find_dataset(self, tenant: str) -> str | None:
        self.calls.append(("find_dataset", tenant))
        return self.datasets.get(tenant)

    def ensure_dataset(self, tenant: str) -> str | None:
        self.calls.append(("ensure_dataset", tenant))
        return self.datasets.get(tenant)

    def document_exists(self, dataset_id: str, document_id: str) -> bool | None:
        self.calls.append(("document_exists", dataset_id, document_id))
        return self.exists


@pytest.fixture
def team(conn) -> str:
    tenant = _new_team_tenant()
    _seed_team(conn, tenant)
    return tenant


@pytest.fixture
def ann_tools(repo, team) -> dict:
    return _tool_fns(build_server(repo=repo, index=_RecIndex({team: "ds-team"})))


def _tools(repo, index) -> dict:
    return _tool_fns(build_server(repo=repo, index=index))


@owner_seed
def _insert(conn, team: str, user: str, *, dataset_id: str, document_id: str, body: str) -> dict:
    return document_annotations.create_annotation(
        conn, Identity(team, user), dataset_id=dataset_id, document_id=document_id, body=body
    )


@owner_seed
def _count(conn, team: str) -> int:
    return conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.document_annotations WHERE tenant = :t"),
        {"t": team},
    ).scalar_one()


def _member(conn, team: str) -> tuple[str, str, str]:
    """Seed a member; return (user, team_key, personal_key)."""
    user = f"u_{uuid.uuid4().hex[:12]}"
    _seed_membership(conn, team, user)
    return user, _seed_team_key(conn, team, user), _seed_team_key(conn, user, user)


@requires_db
def test_foreign_dataset_id_is_ignored(conn, team, ann_tools):
    _user, team_key, _ = _member(conn, team)
    res = ann_tools["create_annotation"](
        document_id="doc-1", body="b", dataset_id="ds-foreign", api_key=team_key
    )
    assert res["dataset_id"] == "ds-team", res
    assert _count(conn, team) == 1


@requires_db
def test_personal_key_selects_member_team_for_annotation(conn, team, ann_tools):
    _user, _, personal_key = _member(conn, team)
    res = ann_tools["create_annotation"](
        document_id="doc-1", body="b", api_key=personal_key, workspace_id=team
    )
    assert not _is_error(res), res
    assert res["visibility"] == "team"
    assert res["dataset_id"] == "ds-team"
    assert res["tenant"] == team


@requires_db
def test_personal_key_cannot_select_foreign_team(conn, team, ann_tools):
    other = _new_team_tenant()
    _seed_team(conn, other)
    _user, _, personal_key = _member(conn, team)
    sel = {"api_key": personal_key, "workspace_id": other}
    results = [
        ann_tools["create_annotation"](document_id="doc-1", body="b", **sel),
        ann_tools["list_annotations"](document_id="doc-1", **sel),
        ann_tools["delete_annotation"](annotation_id=str(uuid.uuid4()), **sel),
    ]
    assert all(_is_error(r, "WORKSPACE_NOT_AVAILABLE") for r in results), results


@requires_db
def test_mcp_list_hides_peer_private(conn, team, ann_tools):
    _a, key_a, _ = _member(conn, team)
    _p, key_p, _ = _member(conn, team)
    saved = ann_tools["create_annotation"](
        document_id="doc-1", body="mine", visibility="private", api_key=key_a
    )
    assert not _is_error(saved), saved
    assert ann_tools["list_annotations"](document_id="doc-1", api_key=key_p)["annotations"] == []
    mine = ann_tools["list_annotations"](document_id="doc-1", api_key=key_a)["annotations"]
    assert [a["annotation_id"] for a in mine] == [saved["annotation_id"]]


# -- CRIT-05: list/delete read Postgres only; create verifies the document ----


@requires_db
def test_list_works_when_ragflow_down(conn, repo, team):
    user, team_key, _ = _member(conn, team)
    _insert(conn, team, user, dataset_id="ds-old", document_id="doc-1", body="note")
    down = _RecIndex(exists=None)
    res = _tools(repo, down)["list_annotations"](document_id="doc-1", api_key=team_key)
    assert [a["body"] for a in res["annotations"]] == ["note"] and "degraded" not in res, res
    assert res["document_id"] == "doc-1" and down.calls == []


@requires_db
def test_list_survives_dataset_rebind(conn, repo, team):
    user, team_key, _ = _member(conn, team)
    _insert(conn, team, user, dataset_id="ds-old", document_id="doc-1", body="old")
    repo.bind_dataset(team, "ds-new", user=user)  # a team binding runs in a member's context
    tools = _tools(repo, _RecIndex())
    for kw in ({}, {"dataset_id": "ds-new"}):
        res = tools["list_annotations"](document_id="doc-1", api_key=team_key, **kw)
        assert [a["dataset_id"] for a in res["annotations"]] == ["ds-old"], res


@requires_db
def test_list_without_document_id(conn, repo, team):
    user, team_key, _ = _member(conn, team)
    _insert(conn, team, user, dataset_id="ds-team", document_id="doc-1", body="a")
    _insert(conn, team, user, dataset_id="ds-team", document_id="doc-2", body="b")
    res = _tools(repo, _RecIndex())["list_annotations"](api_key=team_key)
    assert res["document_id"] is None
    assert sorted(a["document_id"] for a in res["annotations"]) == ["doc-1", "doc-2"]


@requires_db
def test_list_foreign_dataset_id_is_ignored(conn, repo, team):
    user, team_key, _ = _member(conn, team)
    repo.bind_dataset(team, "ds-team", user=user)
    res = _tools(repo, _RecIndex())["list_annotations"](dataset_id="ds-foreign", api_key=team_key)
    assert res["annotations"] == [] and res["workspace_id"] == team, res


@requires_db
def test_create_unknown_document_not_found(conn, repo, team):
    _user, team_key, _ = _member(conn, team)
    idx = _RecIndex({team: "ds-team"}, exists=False)
    res = _tools(repo, idx)["create_annotation"](document_id="nope", body="x", api_key=team_key)
    assert _is_error(res, "NOT_FOUND"), res
    assert res["error"]["details"]["object"] == "document"
    assert ("document_exists", "ds-team", "nope") in idx.calls and _count(conn, team) == 0


@requires_db
def test_create_ragflow_unreachable_writes_nothing(conn, repo, team):
    _user, team_key, _ = _member(conn, team)
    idx = _RecIndex({team: "ds-team"}, exists=None)
    res = _tools(repo, idx)["create_annotation"](document_id="doc-1", body="x", api_key=team_key)
    assert res["warnings"][-1]["code"] == "RAGFLOW_UNAVAILABLE" and "reason" not in res, res
    assert _count(conn, team) == 0


@requires_db
def test_create_never_creates_dataset(conn, repo, team):
    _user, team_key, _ = _member(conn, team)
    idx = _RecIndex()
    res = _tools(repo, idx)["create_annotation"](document_id="doc-1", body="x", api_key=team_key)
    assert _is_error(res, "NOT_FOUND"), res
    assert res["error"]["details"]["reason"] == "workspace has no documents"
    assert [c for c in idx.calls if c[0] == "ensure_dataset"] == [] and _count(conn, team) == 0


@requires_db
def test_delete_needs_no_index(conn, repo, team):
    user, team_key, _ = _member(conn, team)
    saved = _insert(conn, team, user, dataset_id="ds-team", document_id="doc-1", body="x")
    res = _tools(repo, _NoOpRagflowIndex())["delete_annotation"](
        annotation_id=saved["annotation_id"], api_key=team_key
    )
    assert res == {
        "annotation_id": saved["annotation_id"],
        "deleted": True,
        "already_deleted": False,
        "owner_override": False,
        "workspace_id": team,
    }
