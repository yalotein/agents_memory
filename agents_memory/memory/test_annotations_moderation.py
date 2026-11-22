"""One moderation rule for destructive actions (P3-5), on real Postgres.

Authors delete their own objects; team owners moderate team-visible items
(audited as ``<verb>_owner_override``); private items stay author-only; every
delete is idempotent for anyone who could see the object.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from _repo_test_support import _team_scope, as_owner, in_context, owner_seed
from _server_test_support import (
    _new_team_tenant,
    _seed_membership,
    _seed_team,
    requires_db,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory import annotations, prompt_templates
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.repo import MemoryRepo

_ann = in_context(annotations)  # product calls run in the caller's RLS context
_pro = in_context(prompt_templates)  # product calls run in the caller's RLS context


@pytest.fixture
def team(conn) -> str:
    tenant = _new_team_tenant()
    _seed_team(conn, tenant)
    _seed_membership(conn, tenant, "u_mod_o", role="owner")
    _seed_membership(conn, tenant, "u_mod_m")
    _seed_membership(conn, tenant, "u_mod_p")
    return tenant


def _owner(team):
    return Identity(team, "u_mod_o")


def _member(team):
    return Identity(team, "u_mod_m")


def _create(conn, ident, visibility):
    return _ann.create_annotation(
        conn, ident, dataset_id="ds", document_id="d", body="x", visibility=visibility
    )


@owner_seed
def _verbs(conn, tenant) -> list[str]:
    return list(
        conn.execute(
            sa.text(
                "SELECT verb FROM agents_memory.investigation_events "
                "WHERE tenant = :t ORDER BY created_at, id"
            ),
            {"t": tenant},
        ).scalars()
    )


def _not_found(fn, *args, **kwargs):
    with pytest.raises(MemoryError) as exc:
        fn(*args, **kwargs)
    assert exc.value.code is MemoryErrorCode.NOT_FOUND


@requires_db
def test_owner_deletes_member_team_annotation_audited(conn, team):
    a = _create(conn, _member(team), "team")
    r = _ann.delete_annotation(conn, _owner(team), annotation_id=a["annotation_id"])
    assert r == {
        "annotation_id": a["annotation_id"],
        "deleted": True,
        "already_deleted": False,
        "owner_override": True,
    }
    assert _verbs(conn, team) == ["annotation_deleted_owner_override"]


@requires_db
def test_owner_cannot_see_private_annotation(conn, team):
    a = _create(conn, _member(team), "private")
    _not_found(_ann.delete_annotation, conn, _owner(team), annotation_id=a["annotation_id"])
    assert _verbs(conn, team) == []


@requires_db
def test_delete_idempotent_already_deleted(conn, team):
    a = _create(conn, _member(team), "team")
    first = _ann.delete_annotation(conn, _member(team), annotation_id=a["annotation_id"])
    assert first["deleted"] is True and first["owner_override"] is False
    again = _ann.delete_annotation(conn, _member(team), annotation_id=a["annotation_id"])
    assert again == {
        "annotation_id": a["annotation_id"],
        "deleted": False,
        "already_deleted": True,
        "owner_override": False,
    }
    # A peer could see the team annotation, so the repeat is not NOT_FOUND.
    peer = Identity(team, "u_mod_p")
    assert _ann.delete_annotation(conn, peer, annotation_id=a["annotation_id"])["already_deleted"]
    assert _verbs(conn, team) == ["annotation_deleted"]


@requires_db
def test_deleted_private_annotation_stays_hidden_from_others(conn, team):
    a = _create(conn, _member(team), "private")
    _ann.delete_annotation(conn, _member(team), annotation_id=a["annotation_id"])
    _not_found(_ann.delete_annotation, conn, _owner(team), annotation_id=a["annotation_id"])
    again = _ann.delete_annotation(conn, _member(team), annotation_id=a["annotation_id"])
    assert again["already_deleted"] is True


@requires_db
def test_demoted_owner_is_refused(conn, team):
    a = _create(conn, _member(team), "team")
    with as_owner(conn):
        conn.execute(
            sa.text(
                "UPDATE agents_memory.memberships SET role = 'member' "
                "WHERE tenant = :t AND user_id = 'u_mod_o'"
            ),
            {"t": team},
        )
    _not_found(_ann.delete_annotation, conn, _owner(team), annotation_id=a["annotation_id"])
    listed = _ann.list_annotations(conn, _member(team), document_id="d")
    assert [x["annotation_id"] for x in listed["annotations"]] == [a["annotation_id"]]


@requires_db
def test_template_owner_override_audited(conn, team):
    t = _pro.create_template(conn, _member(team), "Mine", "Use evidence.")
    tid = t["template_id"]
    updated = _pro.update_template(conn, _owner(team), tid, name="Mine", prompt="Cite.")
    assert updated["prompt"] == "Cite."
    r = _pro.delete_template(conn, _owner(team), tid)
    assert r == {
        "template_id": tid,
        "deleted": True,
        "already_deleted": False,
        "owner_override": True,
    }
    # One test transaction: created_at ties, so compare as a sorted list.
    assert sorted(_verbs(conn, team)) == [
        "prompt_template_deleted_owner_override",
        "prompt_template_updated_owner_override",
    ]
    again = _pro.delete_template(conn, _member(team), tid)
    assert again == {
        "template_id": tid,
        "deleted": False,
        "already_deleted": True,
        "owner_override": False,
    }


@requires_db
def test_personal_template_already_deleted_only_for_its_owner(conn):
    me, other = Identity("u_mod_solo", "u_mod_solo"), Identity("u_mod_x", "u_mod_x")
    t = _pro.create_template(conn, me, "Solo", "Prompt.")
    assert _pro.delete_template(conn, me, t["template_id"])["deleted"] is True
    assert _pro.delete_template(conn, me, t["template_id"])["already_deleted"] is True
    _not_found(_pro.delete_template, conn, other, t["template_id"])


@requires_db
def test_forget_and_redact_report_already_deleted(repo: MemoryRepo, conn, team):
    scope = _team_scope(team, "u_mod_m", "default", "thread-1")
    mem = repo.record_memory(scope, content="note", kind="note")
    first = repo.forget_memory(scope, mem["memory_id"])
    assert (first["deleted"], first["already_deleted"]) == (True, False)
    again = repo.forget_memory(scope, mem["memory_id"])
    assert (again["deleted"], again["already_deleted"]) == (False, True)

    inv = _team_scope(team, "u_mod_m", "investigation", "00000000-0000-4000-8000-000000000005")
    repo.start_investigation(inv)
    rec = repo.record_claim_provenance(inv, claim="c", source_ref="S", stance="support", quote="q")
    first = repo.redact_claim_content(inv, provenance_id=rec["provenance_id"])
    assert (first["deleted"], first["already_deleted"]) == (True, False)
    again = repo.redact_claim_content(inv, provenance_id=rec["provenance_id"])
    assert (again["deleted"], again["already_deleted"]) == (False, True)
