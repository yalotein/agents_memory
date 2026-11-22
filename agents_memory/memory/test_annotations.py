"""annotations.py on real Postgres: visibility, moderated delete, tenant scope (no dataset filter)."""

from __future__ import annotations

import pytest
from _repo_test_support import in_context
from _server_test_support import (
    _new_team_tenant,
    _seed_membership,
    _seed_team,
    requires_db,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory import annotations
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

DS, DOC = "ds-ann", "doc-1"


_ann = in_context(annotations)  # product calls run in the caller's RLS context


@pytest.fixture
def team(conn) -> str:
    """One fresh team: owner u_ann_o, author u_ann_a, peer u_ann_p."""
    tenant = _new_team_tenant()
    _seed_team(conn, tenant)
    _seed_membership(conn, tenant, "u_ann_o", role="owner")
    _seed_membership(conn, tenant, "u_ann_a")
    _seed_membership(conn, tenant, "u_ann_p")
    return tenant


def _create(conn, ident, **kw):
    return _ann.create_annotation(conn, ident, dataset_id=DS, document_id=DOC, body="b", **kw)


def _ids(conn, ident, document_id=DOC):
    listed = _ann.list_annotations(conn, ident, document_id=document_id)
    return [a["annotation_id"] for a in listed["annotations"]]


@requires_db
def test_team_annotation_defaults_to_team_and_peer_sees_it(conn, team):
    saved = _create(conn, Identity(team, "u_ann_a"))
    assert saved["visibility"] == "team"
    assert _ids(conn, Identity(team, "u_ann_p")) == [saved["annotation_id"]]


@requires_db
def test_private_team_annotation_visible_only_to_author(conn, team):
    saved = _create(conn, Identity(team, "u_ann_a"), visibility="private")
    assert _ids(conn, Identity(team, "u_ann_p")) == []
    assert _ids(conn, Identity(team, "u_ann_a")) == [saved["annotation_id"]]


@requires_db
def test_non_author_delete_is_not_found_and_row_survives(conn, team):
    saved = _create(conn, Identity(team, "u_ann_a"))
    with pytest.raises(MemoryError) as exc:
        _ann.delete_annotation(
            conn, Identity(team, "u_ann_p"), annotation_id=saved["annotation_id"]
        )
    assert exc.value.code is MemoryErrorCode.NOT_FOUND
    assert _ids(conn, Identity(team, "u_ann_a")) == [saved["annotation_id"]]


@requires_db
def test_owner_deletes_member_team_annotation(conn, team):
    # P3-5 owner moderation: owners may delete team-visible annotations (audited).
    saved = _create(conn, Identity(team, "u_ann_a"))
    res = _ann.delete_annotation(
        conn, Identity(team, "u_ann_o"), annotation_id=saved["annotation_id"]
    )
    assert res["deleted"] is True and res["owner_override"] is True
    assert _ids(conn, Identity(team, "u_ann_a")) == []


@requires_db
def test_author_delete_then_repeat_is_already_deleted(conn, team):
    author = Identity(team, "u_ann_a")
    saved = _create(conn, author)
    aid = saved["annotation_id"]
    assert _ann.delete_annotation(conn, author, annotation_id=aid) == {
        "annotation_id": aid,
        "deleted": True,
        "already_deleted": False,
        "owner_override": False,
    }
    assert _ann.delete_annotation(conn, author, annotation_id=aid)["already_deleted"] is True


@requires_db
def test_other_team_never_sees_annotation(conn, team):
    _create(conn, Identity(team, "u_ann_a"))
    other = _new_team_tenant()
    _seed_team(conn, other)
    _seed_membership(conn, other, "u_ann_p")
    assert _ids(conn, Identity(other, "u_ann_p")) == []


@requires_db
def test_list_ignores_dataset_id_and_filters_document(conn, team):
    author = Identity(team, "u_ann_a")
    old = _ann.create_annotation(conn, author, dataset_id="ds-old", document_id=DOC, body="b")
    new = _create(conn, author)
    other = _ann.create_annotation(conn, author, dataset_id=DS, document_id="doc-2", body="b")
    assert sorted(_ids(conn, author)) == sorted([old["annotation_id"], new["annotation_id"]])
    listed = _ann.list_annotations(conn, author)
    assert listed["document_id"] is None and "dataset_id" not in listed
    assert len(listed["annotations"]) == 3 and other["annotation_id"] in _ids(conn, author, None)


def test_personal_scope_rejects_team_visibility():
    with pytest.raises(MemoryError) as exc:
        annotations.create_annotation(
            None,
            Identity("u_solo", "u_solo"),
            dataset_id="ds",
            document_id="doc-1",
            body="b",
            visibility="team",
        )
    assert exc.value.code is MemoryErrorCode.VALIDATION_ERROR


def test_delete_rejects_non_uuid():
    with pytest.raises(MemoryError) as exc:
        annotations.delete_annotation(
            None, Identity("u_solo", "u_solo"), annotation_id="not-a-uuid"
        )
    assert exc.value.code is MemoryErrorCode.VALIDATION_ERROR


def test_empty_quote_and_body_rejected():
    with pytest.raises(MemoryError) as exc:
        annotations.create_annotation(
            None,
            Identity("u_solo", "u_solo"),
            dataset_id="ds",
            document_id="doc-1",
            quote="   ",
            body="  ",
        )
    assert exc.value.code is MemoryErrorCode.VALIDATION_ERROR
