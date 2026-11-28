"""
Repo verbs: write-path validation, DSN-down errors, memory verbs and return contracts.

Split from test_repo_claims.py: write-path validation, the structured DSN-down
errors, the general memory verbs (record/recall/forget) and the forget/redact
return contracts.
"""

from __future__ import annotations

import json

import pytest
import sqlalchemy as sa
from _repo_test_support import _scope, as_owner, requires_db

from agents_memory.memory.errors import (
    InvestigationNotFound,
    MemoryError,
    MemoryErrorCode,
    MemoryStoreUnavailable,
    ValidationError,
)
from agents_memory.memory.repo import MemoryRepo

# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


@requires_db
def test_bad_stance_rejected(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_claim_provenance(scope, claim="c", stance="maybe")


@requires_db
def test_empty_finding_rejected(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_finding(scope, summary="   ")


@requires_db
def test_bad_finding_status_rejected(repo: MemoryRepo):
    """A typo'd status (decieded) must raise ValidationError, not mis-file silently."""
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_finding(scope, summary="typo status", status="decieded")


@requires_db
@pytest.mark.parametrize("status", ["open", "decided", "closed", "resolved"])
def test_recognized_finding_statuses_accepted(repo: MemoryRepo, status: str):
    """Exactly the statuses recall recognizes (open + decided|closed|resolved) are valid."""
    scope = _scope()
    repo.start_investigation(scope)
    res = repo.record_finding(scope, summary=f"finding {status}", status=status)
    assert res["status"] == status


@requires_db
def test_typo_finding_status_never_reaches_db(repo: MemoryRepo, conn: sa.Connection):
    """The rejected write must leave no event and no findings row behind."""
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_finding(scope, summary="should not persist", status="decieded")

    with as_owner(conn):
        n_events = conn.execute(
            sa.text(
                """
                SELECT count(*) FROM agents_memory.investigation_events
                WHERE tenant = :t AND user_id = :u AND investigation_id = :i
                """
            ),
            {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
        ).scalar_one()
        assert n_events == 1  # only the investigation_started event

        n_findings = conn.execute(
            sa.text(
                """
                SELECT count(*) FROM agents_memory.findings
                WHERE tenant = :t AND user_id = :u AND investigation_id = :i
                """
            ),
            {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
        ).scalar_one()
        assert n_findings == 0


# --------------------------------------------------------------------------
# DSN-down -> structured error (never silent)
# --------------------------------------------------------------------------


def test_dsn_unreachable_raises_structured_error():
    """A repo pointed at a dead host raises MemoryStoreUnavailable, not silence."""
    # 127.0.0.1:1 is a closed port -> connection refused on connect.
    dead = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"
    repo = MemoryRepo.from_url(dead, connect_timeout=2)
    scope = _scope()
    try:
        with pytest.raises(MemoryStoreUnavailable) as exc_info:
            repo.start_investigation(scope)
        # Structured: carries the closed-envelope code, not an empty result.
        err = exc_info.value
        assert err.detail.code is MemoryErrorCode.STORE_UNAVAILABLE
        assert err.to_envelope()["error"]["code"] == "STORE_UNAVAILABLE"
    finally:
        repo.dispose()


def test_dsn_unreachable_on_read_path_too():
    dead = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"
    repo = MemoryRepo.from_url(dead, connect_timeout=2)
    try:
        with pytest.raises(MemoryStoreUnavailable):
            repo.recall(_scope())
    finally:
        repo.dispose()


@requires_db
def test_record_memory_creates_event_and_projection(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope, content="always use pytest", kind="preference")

    assert result["kind"] == "preference"
    assert result["namespace"] == "default"
    assert result["thread_id"] == "thread-1"
    assert "memory_id" in result
    assert "event_id" in result


@requires_db
def test_recall_memories_scoped_to_thread(repo: MemoryRepo):
    scope_a = _scope(namespace="default", thread_id="thread-a")
    scope_b = _scope(namespace="default", thread_id="thread-b")

    repo.record_memory(scope_a, content="pytest", kind="preference")
    repo.record_memory(scope_b, content="unittest", kind="preference")

    hits = repo.recall_memories(scope_a)
    assert len(hits) == 1
    assert hits[0]["content"] == "pytest"


@requires_db
def test_recall_memories_kind_filter(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    repo.record_memory(scope, content="pytest", kind="preference")
    repo.record_memory(scope, content="service runs on :8009", kind="fact")

    prefs = repo.recall_memories(scope, kind="preference")
    assert len(prefs) == 1
    assert prefs[0]["kind"] == "preference"


@requires_db
def test_forget_memory_redacts_content(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope(namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope, content="sensitive note", kind="note")
    memory_id = result["memory_id"]

    repo.forget_memory(scope, memory_id)

    hits = repo.recall_memories(scope)
    assert len(hits) == 0

    # The row still exists but is forgotten and content is gone.
    summaries = repo.list_memories(scope)
    assert any(s["namespace"] == "default" and s["thread_id"] == "thread-1" for s in summaries)

    # Read from the tables, not inferred from the two lists above (recall filters on
    # ``status = 'active'`` and list counts whatever the status): neither row holds the text.
    # As the owner: row-level security hides the rows from a read that sets no caller context.
    with as_owner(conn):
        memory = conn.execute(
            sa.text("SELECT status, content, tags FROM agents_memory.memories WHERE id = :id"),
            {"id": memory_id},
        ).one()
        content_row = conn.execute(
            sa.text(
                "SELECT c.content, c.redacted FROM agents_memory.memories m"
                " JOIN agents_memory.claim_content c ON c.id = m.content_id WHERE m.id = :id"
            ),
            {"id": memory_id},
        ).one()
    assert memory.status == "forgotten" and memory.content is None and memory.tags == {}
    assert content_row.redacted is True and content_row.content is None


@requires_db
def test_forget_clears_the_tags_and_the_event_never_held_them(
    repo: MemoryRepo, conn: sa.Connection
):
    """A note's tags are the caller's free text. The event log is structure only, so they are not
    written to the ``memory_recorded`` payload, and forget clears them from the row with the
    content: a forgotten note leaves no text of its own behind, in the tables or in the log."""
    scope = _scope(namespace="default", thread_id="thread-1")
    contact = "Alex Example, +1-555-0100"
    recorded = repo.record_memory(
        scope,
        content="call Alex tomorrow",
        kind="note",
        tags={"topic": "pricing", "contact": contact},
    )

    with as_owner(conn):  # a bare app read sets no caller context: row-level security hides it
        payload = conn.execute(
            sa.text("SELECT payload FROM agents_memory.investigation_events WHERE id = :e"),
            {"e": recorded["event_id"]},
        ).scalar_one()
    assert "tags" not in payload and "555-0100" not in json.dumps(payload)
    assert repo.recall_memories(scope)[0]["tags"] == {"topic": "pricing", "contact": contact}

    repo.forget_memory(scope, recorded["memory_id"])

    with as_owner(conn):
        tags = conn.execute(
            sa.text("SELECT tags FROM agents_memory.memories WHERE id = :id"),
            {"id": recorded["memory_id"]},
        ).scalar_one()
    assert tags == {}


@requires_db
def test_forget_memory_cross_tenant_not_found(repo: MemoryRepo):
    scope_a = _scope(user="u_tenant_a", namespace="default", thread_id="thread-1")
    scope_b = _scope(user="u_tenant_b", namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope_a, content="secret", kind="note")

    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, result["memory_id"])


@requires_db
def test_forget_memory_wrong_namespace_thread_not_found(repo: MemoryRepo):
    scope_a = _scope(namespace="default", thread_id="thread-1")
    scope_b = _scope(namespace="other", thread_id="thread-1")
    result = repo.record_memory(scope_a, content="secret", kind="note")

    # Knowing the memory_id is not enough; namespace/thread_id must match too.
    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, result["memory_id"])


@requires_db
def test_record_memory_idempotent(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    r1 = repo.record_memory(scope, content="pytest", kind="preference", idempotency_key="key-1")
    r2 = repo.record_memory(scope, content="pytest", kind="preference", idempotency_key="key-1")
    assert r1["memory_id"] == r2["memory_id"]
    assert r1["event_id"] == r2["event_id"]


@requires_db
def test_a_replay_under_the_key_of_a_purged_memory_is_conflict(
    repo: MemoryRepo, conn: sa.Connection
):
    """Retention deletes the memory and keeps its event, so the key has no stored row to compare
    a fingerprint with. Left alone, a replay then inserted the memory again: the same request or
    any other, active, under the used key."""
    scope = _scope(namespace="default", thread_id="thread-1")
    first = repo.record_memory(scope, content="day 0", kind="note", idempotency_key="k1")
    with as_owner(conn):  # what the retention job leaves behind: the event, and no memory row
        conn.execute(
            sa.text("DELETE FROM agents_memory.memories WHERE id = :id"),
            {"id": first["memory_id"]},
        )

    for content in ("day 0", "another request under the used key"):
        with pytest.raises(MemoryError) as refused:
            repo.record_memory(scope, content=content, kind="note", idempotency_key="k1")
        assert refused.value.code is MemoryErrorCode.CONFLICT
        assert refused.value.detail.details == {"object": "idempotency_key"}

    with as_owner(conn):  # a bare app read sees no row under row-level security, present or not
        left = conn.execute(
            sa.text("SELECT count(*) FROM agents_memory.memories WHERE event_id = :e"),
            {"e": first["event_id"]},
        ).scalar_one()
    assert left == 0  # the INSERT of the replay rolled back with the answer


@requires_db
def test_list_memories_returns_namespace_thread_summaries(repo: MemoryRepo):
    scope1 = _scope(namespace="default", thread_id="thread-1")
    scope2 = _scope(namespace="project-x", thread_id="thread-2")
    repo.record_memory(scope1, content="a", kind="note")
    repo.record_memory(scope2, content="b", kind="note")

    summaries = repo.list_memories(scope1)
    keys = {(s["namespace"], s["thread_id"]) for s in summaries}
    assert ("default", "thread-1") in keys
    assert ("project-x", "thread-2") in keys


@requires_db
def test_forget_memory_return_contract_author_path(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    recorded = repo.record_memory(scope, content="note", kind="note")

    out = repo.forget_memory(scope, recorded["memory_id"])

    assert set(out.keys()) == {
        "memory_id",
        "status",
        "event_id",
        "owner_override",
        "deleted",
        "already_deleted",
    }
    assert out["owner_override"] is False
    assert out["event_id"] == recorded["event_id"]

    # Idempotent replay of an already-forgotten row keeps the same shape.
    replay = repo.forget_memory(scope, recorded["memory_id"])
    assert replay["status"] == "forgotten"
    assert replay["owner_override"] is False
    assert replay["event_id"] == recorded["event_id"]


@requires_db
def test_redact_claim_content_return_contract_author_path(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    rec = repo.record_claim_provenance(
        scope, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    out = repo.redact_claim_content(scope, provenance_id=rec["provenance_id"])

    assert out["redacted"] is True
    assert out["owner_override"] is False
    assert out["event_id"] == rec["event_id"]

    # Idempotent replay keeps the same shape.
    replay = repo.redact_claim_content(scope, provenance_id=rec["provenance_id"])
    assert replay["redacted"] is True
    assert replay["owner_override"] is False
    assert replay["event_id"] == rec["event_id"]
