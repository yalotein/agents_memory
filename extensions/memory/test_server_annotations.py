"""Annotation MCP tools on real Postgres: dataset binding, workspace selection, visibility.

Only RAGFlow is stubbed (``_StubIndex``); repo, keys and memberships are real rows
inside the rolled-back connection.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.memory._server_test_support import (
    _is_error,
    _new_team_tenant,
    _seed_membership,
    _seed_team,
    _seed_team_key,
    _StubIndex,
    _tool_fns,
    requires_db,
)
from extensions.memory.server import build_server


@pytest.fixture
def team(conn) -> str:
    tenant = _new_team_tenant()
    _seed_team(conn, tenant)
    return tenant


@pytest.fixture
def ann_tools(repo, team) -> dict:
    return _tool_fns(build_server(repo=repo, index=_StubIndex({team: "ds-team"})))


def _member(conn, team: str) -> tuple[str, str, str]:
    """Seed a member; return (user, team_key, personal_key)."""
    user = f"u_{uuid.uuid4().hex[:12]}"
    _seed_membership(conn, team, user)
    return user, _seed_team_key(conn, team, user), _seed_team_key(conn, user, user)


@requires_db
def test_foreign_dataset_id_is_not_found_and_writes_nothing(conn, team, ann_tools):
    _user, team_key, _ = _member(conn, team)
    res = ann_tools["create_annotation"](
        document_id="doc-1", body="b", dataset_id="ds-foreign", api_key=team_key
    )
    assert _is_error(res, "NOT_FOUND"), res
    assert res["error"]["details"]["dataset_id"] == "ds-foreign"
    n = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.document_annotations WHERE tenant = :t"),
        {"t": team},
    ).scalar_one()
    assert n == 0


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
    assert all(_is_error(r, "NOT_FOUND") for r in results), results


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
