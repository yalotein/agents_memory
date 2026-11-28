"""MCP team scope: membership exchange, team isolation, owner override, team rows of list_workspaces
(moved from test_server.py).
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner
from _server_test_support import (
    USER,
    _is_error,
    _new_investigation_id,
    _new_team_tenant,
    _remove_membership,
    _seed_membership,
    _seed_team,
    _seed_team_key,
    _seed_two_member_team,
    requires_db,
)

from agents_memory.auth.apikey import generate_key
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.server import KeyResolver

# --------------------------------------------------------------------------
# Membership exchange (M1, design §4.3): a shared-scope (team) identity must
# hold a memberships grant at resolve time. Failure is the ownership-404
# envelope — the same closed shape as a cross-tenant read, NOT an auth error.
# --------------------------------------------------------------------------


@requires_db
def test_resolver_team_key_with_membership_resolves(repo, conn):
    """The exchange passes for a current member: identity is the team's."""
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)

    ident = KeyResolver(repo).resolve(team_key)

    assert ident.tenant == team
    assert ident.user == USER


@requires_db
def test_resolver_removed_member_collapses_to_not_found(repo, conn):
    """Membership deletion is removal: the NEXT resolve fails with the
    ownership-404 MemoryError (NOT_FOUND), never an AuthError."""
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)
    resolver = KeyResolver(repo)
    assert resolver.resolve(team_key).tenant == team

    _remove_membership(conn, team, USER)

    with pytest.raises(MemoryError) as exc_info:
        resolver.resolve(team_key)
    assert exc_info.value.code == MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


@requires_db
def test_tool_with_removed_member_team_key_returns_not_found_envelope(tools, conn):
    """Through the MCP choke point the exchange failure is the closed
    NOT_FOUND envelope — deliberately NOT UNAUTHORIZED (design §4.3)."""
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)

    res = tools["remember"](text="team note", namespace="default", thread_id="t1", api_key=team_key)
    assert not _is_error(res), res

    _remove_membership(conn, team, USER)

    res = tools["remember"](
        text="team note 2", namespace="default", thread_id="t1", api_key=team_key
    )
    assert _is_error(res, "WORKSPACE_NOT_AVAILABLE")


# --------------------------------------------------------------------------
# MCP-level team isolation matrix (M2, design §4.4-§4.6; acceptance checks
# 1-2): members read each other's team writes through every MCP surface;
# personal memory never crosses a team key; a removed member is a closed
# NOT_FOUND on EVERY tool that takes an api_key; the owner override is the
# one audited escalation; reserved caller tag keys never reach the payload.
# --------------------------------------------------------------------------


@requires_db
def test_team_members_recall_each_others_memory(tools, conn):
    """B recalls A's team writes through the MCP remember/recall verbs."""
    _team, _a, _b, key_a, key_b = _seed_two_member_team(conn)

    res = tools["remember"](
        text="A's team note",
        namespace="team-ns",
        thread_id="t1",
        api_key=key_a,
    )
    assert not _is_error(res), res
    tools["remember"](
        text="A's other-namespace note",
        namespace="team-other",
        thread_id="t2",
        api_key=key_a,
    )

    # Same namespace/thread: B sees A's memory under the team key.
    res = tools["recall_memory"](namespace="team-ns", thread_id="t1", api_key=key_b)
    assert not _is_error(res), res
    assert [m["content"] for m in res["memories"]] == ["A's team note"]

    # cross_scope=true spans ALL members' memories across all team namespaces.
    res = tools["recall_memory"](all_threads=True, api_key=key_b)
    assert not _is_error(res), res
    assert {m["content"] for m in res["memories"]} == {
        "A's team note",
        "A's other-namespace note",
    }


@requires_db
def test_team_members_share_investigation_and_provenance(tools, conn):
    """The full investigation flow is team-visible: A writes, B reads."""
    _team, _a, _b, key_a, key_b = _seed_two_member_team(conn)
    inv = _new_investigation_id()

    res = tools["start_investigation"](investigation_id=inv, title="Team FTO", api_key=key_a)
    assert not _is_error(res), res
    tools["record_finding"](
        investigation_id=inv, summary="claim 1 anticipated", status="decided", api_key=key_a
    )
    tools["record_ruled_out"](
        investigation_id=inv, direction="material swap", reason="too costly", api_key=key_a
    )
    tools["record_claim_provenance"](
        investigation_id=inv,
        claim="claim 1 anticipated",
        source_ref="US1111",
        quote="the team receipt",
        stance="support",
        api_key=key_a,
    )

    # B resumes the investigation A opened.
    res = tools["recall_investigation"](investigation_id=inv, api_key=key_b)
    assert not _is_error(res), res
    assert any("claim 1 anticipated" in s for s in res["decided"])
    assert "US1111" in res["why"] and "the team receipt" in res["why"]

    res = tools["list_ruled_out"](investigation_id=inv, api_key=key_b)
    assert not _is_error(res), res
    assert [r["direction"] for r in res["ruled_out"]] == ["material swap"]

    # Provenance recall crosses members with the quote intact.
    res = tools["get_provenance"](investigation_id=inv, claim="claim 1 anticipated", api_key=key_b)
    assert not _is_error(res), res
    assert res["provenance"][0]["quote"] == "the team receipt"

    # The team listing surfaces A's investigation to B.
    res = tools["list_investigations"](api_key=key_b)
    assert not _is_error(res), res
    row = next((r for r in res["investigations"] if r["id"] == inv), None)
    assert row is not None and row["title"] == "Team FTO"
    assert row["finding_count"] == 1 and row["ruled_out_count"] == 1


@requires_db
def test_team_key_never_leaks_personal_memory(tools, conn):
    """Personal memory is invisible under a team key and vice versa (T3)."""
    team = _new_team_tenant()
    member = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    team_key = _seed_team_key(conn, team, member)
    personal_key = _seed_team_key(conn, member, member)  # personal: tenant == user

    tools["remember"](
        text="personal secret", namespace="default", thread_id="t1", api_key=personal_key
    )

    # The team key cannot see the member's personal memory — not even with
    # cross_scope, which now spans team members, not the member's person.
    res = tools["recall_memory"](all_threads=True, api_key=team_key)
    assert not _is_error(res), res
    assert all("personal secret" not in m["content"] for m in res["memories"])

    tools["remember"](
        text="team shared note", namespace="default", thread_id="t1", api_key=team_key
    )

    # The personal key cannot see the team memory either direction.
    res = tools["recall_memory"](all_threads=True, api_key=personal_key)
    assert not _is_error(res), res
    assert all(m["content"] != "team shared note" for m in res["memories"])


@requires_db
def test_forget_owner_override_via_mcp_surfaces_and_audits(tools, conn):
    """Owner B forgets member A's team memory: success + owner_override, and
    the repo-emitted audit verb lands in the event log (design §4.6, T5)."""
    team = _new_team_tenant()
    author = f"u_{uuid.uuid4().hex[:12]}"
    owner = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, author)
    _seed_membership(conn, team, owner, role="owner")
    key_author = _seed_team_key(conn, team, author)
    key_owner = _seed_team_key(conn, team, owner)

    remembered = tools["remember"](
        text="A's outdated claim",
        namespace="default",
        thread_id="t1",
        api_key=key_author,
    )
    assert not _is_error(remembered), remembered

    res = tools["forget"](
        memory_id=remembered["memory_id"],
        api_key=key_owner,
    )
    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res.get("owner_override") is True

    with as_owner(conn):  # seeds bypass RLS
        verbs = [
            r.verb
            for r in conn.execute(
                sa.text("SELECT verb FROM agents_memory.investigation_events WHERE tenant = :t"),
                {"t": team},
            ).all()
        ]
    assert "memory_forgotten_owner_override" in verbs


@requires_db
def test_forget_non_owner_teammate_is_not_found(tools, conn):
    """A plain member attempting to forget another member's memory gets the
    ownership-404 — the owner override is owner-only (design §4.6, T5)."""
    team = _new_team_tenant()
    author = f"u_{uuid.uuid4().hex[:12]}"
    teammate = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, author)
    _seed_membership(conn, team, teammate)
    key_author = _seed_team_key(conn, team, author)
    key_teammate = _seed_team_key(conn, team, teammate)

    remembered = tools["remember"](
        text="A's claim", namespace="default", thread_id="t1", api_key=key_author
    )
    assert not _is_error(remembered), remembered
    tools["remember"](
        text="A's second claim", namespace="default", thread_id="t2", api_key=key_author
    )
    # The rows name their author and the match count, so the Workbench hides Delete here (RC-48, MUI-04).
    seen = tools["recall_memory"](all_threads=True, limit=1, api_key=key_teammate)
    assert (seen["total"], len(seen["memories"]), seen["memories"][0]["author_user_id"]) == (
        2,
        1,
        author,
    )

    res = tools["forget"](
        memory_id=remembered["memory_id"],
        api_key=key_teammate,
    )
    assert _is_error(res, "NOT_FOUND")


# --------------------------------------------------------------------------
# list_workspaces team rows (M3, design §6): a personal key lists the caller's own
# memberships (team id, name, role); a team key resolves the
# underlying user's teams; outsiders and removed members learn nothing (T2).
# The removed-member team key case rides the TOOL_ORDER-parametrized
# envelope test above.
# --------------------------------------------------------------------------


def _teams(res: dict) -> list[dict]:
    return [w for w in res["workspaces"] if w["kind"] == "team"]


@requires_db
def test_list_workspaces_teams_empty_for_user_without_memberships(tools, api_key):
    res = tools["list_workspaces"](api_key=api_key)
    assert not _is_error(res), res
    assert _teams(res) == []


@requires_db
def test_list_workspaces_teams_returns_team_id_name_and_role(tools, conn, api_key):
    """Only the caller's own memberships appear, each with role and name;
    a team the caller is not in is invisible (T2 — no team-existence leak)."""
    team_a = _new_team_tenant()
    team_b = _new_team_tenant()
    hidden = _new_team_tenant()
    outsider = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team_a, display_name="Alpha")
    _seed_team(conn, team_b, display_name="Beta")
    _seed_team(conn, hidden, display_name="Hidden")
    _seed_membership(conn, team_a, USER, role="owner")
    _seed_membership(conn, team_b, USER, role="member")
    _seed_membership(conn, hidden, outsider, role="owner")

    res = tools["list_workspaces"](api_key=api_key)
    assert not _is_error(res), res
    by_team = {t["workspace_id"]: t for t in _teams(res)}
    assert set(by_team) == {team_a, team_b}
    assert by_team[team_a]["role"] == "owner"
    assert by_team[team_a]["name"] == "Alpha"
    assert by_team[team_b]["role"] == "member"
    assert by_team[team_b]["name"] == "Beta"

    # The outsider's personal key sees only their own team — USER's rows
    # never leak across identities.
    outsider_key = _seed_team_key(conn, outsider, outsider)  # personal key
    res = tools["list_workspaces"](api_key=outsider_key)
    assert not _is_error(res), res
    assert [t["workspace_id"] for t in _teams(res)] == [hidden]


@requires_db
def test_list_workspaces_teams_under_team_key_resolves_underlying_user(tools, conn):
    """A team key is pinned to its team, so only that team is listed."""
    team = _new_team_tenant()
    other_team = _new_team_tenant()
    _seed_team(conn, team, display_name="Mine")
    _seed_team(conn, other_team, display_name="Also mine")
    _seed_membership(conn, team, USER)
    _seed_membership(conn, other_team, USER)
    team_key = _seed_team_key(conn, team, USER)

    res = tools["list_workspaces"](api_key=team_key)
    assert not _is_error(res), res
    assert {t["workspace_id"] for t in _teams(res)} == {team}


@requires_db
def test_list_workspaces_teams_bad_key_is_unauthorized(tools):
    bogus, _ = generate_key()
    res = tools["list_workspaces"](api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED")
