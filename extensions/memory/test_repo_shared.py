"""
Shared team scopes (M2): read relaxation + owner-override writes.

Isolation matrix: A, B members of team T (shared scopes); personal rows
never cross into team scope (or between teams); forget/redact stay
author-only unless the caller's in-transaction membership role is owner.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.memory._repo_test_support import (
    VERB_FORGET_OWNER_OVERRIDE,
    VERB_REDACT_OWNER_OVERRIDE,
    _event_log,
    _seed_team,
    _team_scope,
    as_owner,
    requires_db,
)
from extensions.memory.errors import InvestigationNotFound
from extensions.memory.repo import MemoryRepo, Scope


@requires_db
def test_shared_reads_unite_team_members_on_every_relaxed_path(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    mem_a = _team_scope(team, "u_a", "default", "thread-1")
    mem_b = _team_scope(team, "u_b", "default", "thread-1")

    repo.start_investigation(scope_a, title="Team FTO sweep")
    repo.record_finding(scope_a, summary="Team finding by A", status="decided")
    repo.record_ruled_out(scope_a, direction="swap material", reason="cost")
    repo.record_claim_provenance(
        scope_a, claim="Team finding by A holds up", source_ref="S",
        stance="support", quote="the quote",
    )
    repo.record_memory(mem_a, content="team memory by A", kind="note")

    # recall — covers _assert_exists (write-then-recall across members), the
    # findings read, the ruled-out read, and the p.-aliased provenance read.
    compression = repo.recall(scope_b, use_llm=False)
    assert any("Team finding by A" in s for s in compression.decided)
    assert "the quote" in compression.why

    ruled = repo.what_have_we_ruled_out(scope_b)
    assert [(r["direction"], r["reason"]) for r in ruled] == [("swap material", "cost")]

    prov = repo.provenance_for(scope_b, "Team finding by A holds up")
    assert len(prov) == 1
    assert prov[0]["quote"] == "the quote"
    assert prov[0]["redacted"] is False

    hits = repo.recall_memories(mem_b)
    assert [h["content"] for h in hits] == ["team memory by A"]

    summaries = repo.list_memories(mem_b)
    assert [
        (s["namespace"], s["thread_id"], s["memory_count"]) for s in summaries
    ] == [("default", "thread-1", 1)]

    investigations = repo.list_investigations(scope_b)
    row = next(i for i in investigations if i["id"] == inv)
    assert (row["title"], row["finding_count"], row["ruled_out_count"],
            row["provenance_count"]) == ("Team FTO sweep", 1, 1, 1)


@requires_db
def test_shared_reads_exclude_personal_rows_both_directions(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})

    # A's personal investigation + personal memory.
    pers_inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(tenant="u_a", user_id="u_a", namespace="investigation",
              thread_id=pers_inv),
        title="personal investigation",
    )
    repo.record_memory(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="pt"),
        content="personal note", kind="note",
    )

    # A's team investigation + team memory.
    team_inv = str(uuid.uuid4())
    repo.start_investigation(_team_scope(team, "u_a", "investigation", team_inv),
                             title="team investigation")
    repo.record_memory(_team_scope(team, "u_a", "default", "tt"),
                       content="team note", kind="note")

    # B's team scope must NOT see A's personal rows.
    with pytest.raises(InvestigationNotFound):
        repo.what_have_we_ruled_out(
            _team_scope(team, "u_b", "investigation", pers_inv)
        )
    assert repo.recall_memories(_team_scope(team, "u_b", "default", "pt")) == []

    # A's personal scope must NOT see A's own team rows.
    with pytest.raises(InvestigationNotFound):
        repo.what_have_we_ruled_out(
            Scope(tenant="u_a", user_id="u_a", namespace="investigation",
                  thread_id=team_inv)
        )
    assert repo.recall_memories(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="tt")
    ) == []
    personal_listing = repo.list_memories(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="x")
    )
    assert [(s["namespace"], s["thread_id"]) for s in personal_listing] == [
        ("default", "pt")
    ]


@requires_db
def test_shared_reads_isolated_between_two_teams(
    repo: MemoryRepo, conn: sa.Connection
):
    team_1 = _seed_team(conn, {"u_a": "owner"})
    team_2 = _seed_team(conn, {"u_a": "member"})

    inv_1 = str(uuid.uuid4())
    repo.start_investigation(_team_scope(team_1, "u_a", "investigation", inv_1),
                             title="team 1 investigation")
    repo.record_memory(_team_scope(team_1, "u_a", "default", "t1-thread"),
                       content="team 1 note", kind="note")

    # Same user, other team: nothing of team 1 leaks.
    with pytest.raises(InvestigationNotFound):
        repo.recall(_team_scope(team_2, "u_a", "investigation", inv_1),
                    use_llm=False)
    assert repo.recall_memories(
        _team_scope(team_2, "u_a", "default", "t1-thread")
    ) == []
    assert repo.list_memories(
        _team_scope(team_2, "u_a", "default", "anything")
    ) == []


@requires_db
def test_shared_forget_by_non_author_member_collapses_not_found(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})
    scope_a = _team_scope(team, "u_a", "default", "thread-1")
    scope_b = _team_scope(team, "u_b", "default", "thread-1")
    result = repo.record_memory(scope_a, content="A's team note", kind="note")

    # B is a plain member: author-only gate -> NOT_FOUND, row untouched.
    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, result["memory_id"])
    assert [h["content"] for h in repo.recall_memories(scope_a)] == ["A's team note"]
    assert _event_log(conn, team, VERB_FORGET_OWNER_OVERRIDE) == []


@requires_db
def test_shared_forget_owner_override(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    scope_a = _team_scope(team, "u_a", "default", "thread-1")
    scope_b = _team_scope(team, "u_b", "default", "thread-1")
    recorded = repo.record_memory(scope_a, content="A's team note", kind="note")

    out = repo.forget_memory(scope_b, recorded["memory_id"])

    assert set(out.keys()) == {
        "memory_id", "status", "event_id", "owner_override", "deleted", "already_deleted"
    }
    assert out["memory_id"] == recorded["memory_id"]
    assert out["status"] == "forgotten"
    assert out["event_id"] == recorded["event_id"]
    assert out["owner_override"] is True

    # Distinct audit verb; the regular forget verb must NOT appear.
    override_rows = _event_log(conn, team, VERB_FORGET_OWNER_OVERRIDE)
    assert len(override_rows) == 1
    assert override_rows[0].user_id == "u_b"
    payload = override_rows[0].payload
    assert payload["actor_sub"] == "u_b"  # taken from the scope, not caller input
    assert payload["memory_id"] == recorded["memory_id"]
    assert _event_log(conn, team, "memory_forgotten") == []

    # The forget landed for every member's reads.
    assert repo.recall_memories(scope_a) == []


@requires_db
def test_shared_forget_owner_override_fails_after_role_demoted(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    scope_a = _team_scope(team, "u_a", "default", "thread-1")
    scope_b = _team_scope(team, "u_b", "default", "thread-1")

    first = repo.record_memory(scope_a, content="first note", kind="note")
    out = repo.forget_memory(scope_b, first["memory_id"])
    assert out["owner_override"] is True

    # Demote B to member on the SAME connection/transaction; the role fetch
    # inside the next forget must see it immediately (design §4.6: role is
    # re-read in-transaction, never trusted from resolve-time data).
    with as_owner(conn):
        conn.execute(
            sa.text(
                """
                UPDATE agents_memory.memberships SET role = 'member'
                WHERE tenant = :tenant AND user_id = 'u_b'
                """
            ),
            {"tenant": team},
        )
    second = repo.record_memory(scope_a, content="second note", kind="note")
    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, second["memory_id"])
    assert [h["content"] for h in repo.recall_memories(scope_a)] == ["second note"]


@requires_db
def test_shared_redact_by_non_author_member_collapses_not_found(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    repo.start_investigation(scope_a)
    rec = repo.record_claim_provenance(
        scope_a, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(scope_b, provenance_id=rec["provenance_id"])

    # Untouched: B still reads the quote through the relaxed provenance path.
    rows = repo.provenance_for(scope_b, "c1")
    assert rows[0]["quote"] == "raw quote"
    assert rows[0]["redacted"] is False


@requires_db
def test_shared_redact_owner_override(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    repo.start_investigation(scope_a)
    rec = repo.record_claim_provenance(
        scope_a, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    out = repo.redact_claim_content(scope_b, provenance_id=rec["provenance_id"])

    assert out["redacted"] is True
    assert out["owner_override"] is True
    # The event id whose projection wrote the claim into the semantic index —
    # the seam RagflowIndex.delete_memory(tenant, event_id) needs.
    assert out["event_id"] == rec["event_id"]

    override_rows = _event_log(conn, team, VERB_REDACT_OWNER_OVERRIDE)
    assert len(override_rows) == 1
    assert override_rows[0].user_id == "u_b"
    assert override_rows[0].payload["actor_sub"] == "u_b"
    assert override_rows[0].payload["provenance_id"] == rec["provenance_id"]
    assert _event_log(conn, team, "claim_content_redacted") == []

    # Redaction is reader-agnostic: A sees the redacted flag, quote gone.
    rows = repo.provenance_for(scope_a, "c1")
    assert rows[0]["redacted"] is True
    assert rows[0]["quote"] is None


@requires_db
def test_shared_redact_owner_override_fails_after_role_demoted(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    repo.start_investigation(scope_a)
    rec = repo.record_claim_provenance(
        scope_a, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    out = repo.redact_claim_content(scope_b, provenance_id=rec["provenance_id"])
    assert out["owner_override"] is True

    with as_owner(conn):
        conn.execute(
            sa.text(
                """
                UPDATE agents_memory.memberships SET role = 'member'
                WHERE tenant = :tenant AND user_id = 'u_b'
                """
            ),
            {"tenant": team},
        )
    rec_2 = repo.record_claim_provenance(
        scope_a, claim="c2", source_ref="S", stance="support", quote="raw quote 2"
    )
    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(scope_b, provenance_id=rec_2["provenance_id"])
    rows = repo.provenance_for(scope_a, "c2")
    assert rows[0]["redacted"] is False
    assert rows[0]["quote"] == "raw quote 2"
