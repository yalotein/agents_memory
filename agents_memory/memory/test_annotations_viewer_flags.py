"""List rows carry ``mine`` and ``can_delete``; ``can_delete`` agrees with delete."""

import sqlalchemy as sa
from _repo_test_support import as_owner
from _server_test_support import (
    _is_error,
    _new_team_tenant,
    _remove_membership,
    _seed_membership,
    _seed_team,
    _seed_two_member_team,
    _StubIndex,
    _tool_fns,
    requires_db,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory import annotations, rls
from agents_memory.memory.errors import MemoryError
from agents_memory.memory.server import build_server

pytestmark = requires_db
OWNER, MEMBER = "u-owner-p9", "u-member-p9"


def _team(conn):
    t = _new_team_tenant()
    _seed_team(conn, t)
    _seed_membership(conn, t, OWNER, "owner")
    _seed_membership(conn, t, MEMBER)
    return Identity(t, OWNER), Identity(t, MEMBER)


def _as(conn, who):
    # Product calls run in the caller's RLS context, as the routes do (migration 0019).
    return rls.context(conn, tenant=who.tenant, user=who.user)


def _new(conn, who, vis):
    with _as(conn, who):
        return annotations.create_annotation(
            conn, who, dataset_id="ds", document_id="doc-1", body=vis, visibility=vis
        )["annotation_id"]


def _rows(conn, who):
    with _as(conn, who):
        rows = annotations.list_annotations(conn, who, document_id="doc-1")["annotations"]
    return {r["annotation_id"]: r for r in rows}


def test_rows_flag_mine_and_can_delete(conn):
    owner, member = _team(conn)
    m_team, m_priv, o_team = (
        _new(conn, member, "team"),
        _new(conn, member, "private"),
        _new(conn, owner, "team"),
    )
    o, m = _rows(conn, owner), _rows(conn, member)
    assert m_priv not in o
    assert (o[m_team]["mine"], o[m_team]["can_delete"]) == (False, True)
    assert (o[o_team]["mine"], o[o_team]["can_delete"]) == (True, True)
    assert (m[o_team]["mine"], m[o_team]["can_delete"]) == (False, False)
    assert (m[m_priv]["mine"], m[m_priv]["can_delete"]) == (True, True)


def test_can_delete_matches_delete_outcome(conn):
    owner, member = _team(conn)
    for who in (owner, member):
        for vis in ("team", "private"):
            _new(conn, who, vis)
    for caller in (owner, member):
        for aid, row in _rows(conn, caller).items():
            sp = conn.begin_nested()
            try:
                with _as(conn, caller):
                    ok = annotations.delete_annotation(conn, caller, annotation_id=aid)["deleted"]
            except MemoryError:
                ok = False
            sp.rollback()
            assert ok is row["can_delete"], (caller.user, row["visibility"], row["mine"])


def test_demoted_owner_loses_can_delete(conn):
    owner, member = _team(conn)
    aid = _new(conn, member, "team")
    with as_owner(conn):
        conn.execute(
            sa.text(
                "UPDATE agents_memory.memberships SET role='member' WHERE tenant=:t AND user_id=:u"
            ),
            {"t": owner.tenant, "u": OWNER},
        )
    assert _rows(conn, owner)[aid]["can_delete"] is False


def test_personal_rows_are_mine_and_deletable(conn):
    me = Identity("u-solo-p9", "u-solo-p9")
    with _as(conn, me):
        annotations.create_annotation(conn, me, dataset_id="ds", document_id="doc-1", body="x")
    (row,) = _rows(conn, me).values()
    assert (row["mine"], row["can_delete"]) == (True, True)


def test_tool_rows_carry_flags_and_removed_member_gets_nothing(conn, repo):
    team, a, _b, key_a, _key_b = _seed_two_member_team(conn)
    aid = _new(conn, Identity(team, a), "team")
    tools = _tool_fns(build_server(repo=repo, index=_StubIndex({})))
    (row,) = tools["list_annotations"](document_id="doc-1", api_key=key_a)["annotations"]
    assert (row["mine"], row["can_delete"]) == (True, True)
    _remove_membership(conn, team, a)
    assert _is_error(
        tools["list_annotations"](document_id="doc-1", api_key=key_a), "WORKSPACE_NOT_AVAILABLE"
    )
    assert _is_error(
        tools["delete_annotation"](annotation_id=aid, api_key=key_a), "WORKSPACE_NOT_AVAILABLE"
    )
