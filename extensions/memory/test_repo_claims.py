"""
Claim writes: redaction, idempotent replay, validation, DSN-down, verbs.

Covers claim-content redaction (author path), idempotent finding/provenance
replay, write-path validation, the structured DSN-down errors, the general
memory verbs (record/recall/forget) and the forget/redact return contracts.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
import sqlalchemy as sa

from extensions.memory._repo_test_support import _scope, requires_db
from extensions.memory.errors import (
    InvestigationNotFound,
    MemoryErrorCode,
    MemoryStoreUnavailable,
    ValidationError,
)
from extensions.memory.repo import MemoryRepo, Scope


@requires_db
def test_redact_claim_content_hides_quote_in_provenance_for_and_why(repo: MemoryRepo):
    """Redaction must be honored by every read path: quote gone, link intact."""
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_finding(scope, summary="claim 1 is anticipated", status="decided")
    res = repo.record_claim_provenance(
        scope,
        claim="claim 1 is anticipated",
        source_ref="US1234567B2",
        stance="contradict",
        quote="the exact sensitive quote",
    )
    pid = res["provenance_id"]
    assert repo.provenance_for(scope, "claim 1 is anticipated")[0]["quote"] == (
        "the exact sensitive quote"
    )

    out = repo.redact_claim_content(scope, provenance_id=pid)
    assert out["redacted"] is True

    row = repo.provenance_for(scope, "claim 1 is anticipated")[0]
    assert row["quote"] is None
    assert row["redacted"] is True
    # The structural citation survives: claim -> source link, locator, stance.
    assert row["source_ref"] == "US1234567B2"
    assert row["stance"] == "contradict"
    # recall's `why` no longer carries the quote text either.
    assert "the exact sensitive quote" not in repo.recall(scope).why


@requires_db
def test_redact_claim_content_is_idempotent(repo: MemoryRepo, conn: sa.Connection):
    """Re-redact is a no-op success that appends no second event."""
    scope = _scope()
    repo.start_investigation(scope)
    pid = repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q"
    )["provenance_id"]

    assert repo.redact_claim_content(scope, provenance_id=pid)["redacted"] is True
    assert repo.redact_claim_content(scope, provenance_id=pid)["redacted"] is True

    n = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.investigation_events
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
              AND verb = 'claim_content_redacted'
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n == 1


@requires_db
def test_redact_claim_content_cross_user_is_not_found(repo: MemoryRepo):
    """User B redacting user A's provenance collapses to NOT_FOUND — no leak,
    and A's quote stays readable."""
    inv = str(uuid.uuid4())
    a = Scope(tenant="t_test", user_id="u_a", namespace="investigation", thread_id=inv)
    b = Scope(tenant="t_test", user_id="u_b", namespace="investigation", thread_id=inv)
    repo.start_investigation(a)
    pid = repo.record_claim_provenance(
        a, claim="A claim", source_ref="A_SRC", stance="support", quote="A secret quote"
    )["provenance_id"]

    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(b, provenance_id=pid)

    assert repo.provenance_for(a, "A claim")[0]["quote"] == "A secret quote"


@requires_db
def test_redact_claim_content_rejects_bad_uuid(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.redact_claim_content(scope, provenance_id="not-a-uuid")


@requires_db
def test_redact_claim_content_without_quote_is_not_found(repo: MemoryRepo):
    """A provenance row recorded with no quote has nothing to redact."""
    scope = _scope()
    repo.start_investigation(scope)
    pid = repo.record_claim_provenance(scope, claim="c", stance="uncertain")[
        "provenance_id"
    ]
    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(scope, provenance_id=pid)


@requires_db
def test_record_memory_replay_does_not_orphan_claim_content(
    repo: MemoryRepo, conn: sa.Connection
):
    """Replay must not insert an orphan duplicate claim_content row (PII).

    The memories projection is idempotent on (event_id), but the claim_content
    INSERT used to run on every call — a replay wrote a second content row that
    nothing referenced and no forget could reach.
    """
    scope = _scope(namespace="default")
    key = "idem-replay-content"
    repo.record_memory(scope, "sensitive preference", idempotency_key=key)
    repo.record_memory(scope, "sensitive preference", idempotency_key=key)

    n = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.claim_content WHERE content = 'sensitive preference'")
    ).scalar_one()
    assert n == 1


@requires_db
def test_idempotent_finding_replay_is_noop(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope()
    repo.start_investigation(scope)
    key = "idem-finding-1"
    r1 = repo.record_finding(scope, summary="dedup me", idempotency_key=key)
    r2 = repo.record_finding(scope, summary="dedup me", idempotency_key=key)
    # Same event id returned, not a duplicate.
    assert r1["event_id"] == r2["event_id"]

    n_events = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.investigation_events
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
              AND idempotency_key = :k
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id, "k": key},
    ).scalar_one()
    assert n_events == 1

    n_findings = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.findings
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n_findings == 1


@requires_db
def test_concurrent_idempotent_finding_replay_is_single_event(engine: sa.Engine):
    """Concurrent retries across independent DB transactions create one fact."""
    scope = _scope()
    key = f"concurrent-finding-{uuid.uuid4()}"
    workers = 8
    barrier = Barrier(workers)

    try:
        MemoryRepo(engine).start_investigation(scope, title="concurrent idempotency")

        def write_same_finding() -> str:
            barrier.wait(timeout=10)
            result = MemoryRepo(engine).record_finding(
                scope,
                summary="one finding despite concurrent retries",
                idempotency_key=key,
            )
            return result["event_id"]

        with ThreadPoolExecutor(max_workers=workers) as pool:
            event_ids = list(pool.map(lambda _index: write_same_finding(), range(workers)))

        assert len(set(event_ids)) == 1
        with engine.connect() as conn:
            event_count = conn.execute(
                sa.text(
                    """
                    SELECT count(*) FROM agents_memory.investigation_events
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                      AND idempotency_key = :key
                    """
                ),
                {
                    **scope.as_params(),
                    "investigation_id": scope.event_group_id(),
                    "key": key,
                },
            ).scalar_one()
            finding_count = conn.execute(
                sa.text(
                    """
                    SELECT count(*) FROM agents_memory.findings
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                    """
                ),
                {**scope.as_params(), "investigation_id": scope.event_group_id()},
            ).scalar_one()

        assert event_count == 1
        assert finding_count == 1
    finally:
        # This QA-only test commits through independent connections. Delete its
        # unique scope even on assertion failure; never touch another test row.
        with engine.begin() as conn:
            params = {**scope.as_params(), "investigation_id": scope.event_group_id()}
            conn.execute(
                sa.text(
                    """
                    DELETE FROM agents_memory.findings
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                    """
                ),
                params,
            )
            conn.execute(
                sa.text(
                    """
                    DELETE FROM agents_memory.investigation_events
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                    """
                ),
                params,
            )
            remaining = conn.execute(
                sa.text(
                    """
                    SELECT
                      (SELECT count(*) FROM agents_memory.findings
                       WHERE tenant = :tenant AND user_id = :user_id
                         AND investigation_id = :investigation_id)
                    + (SELECT count(*) FROM agents_memory.investigation_events
                       WHERE tenant = :tenant AND user_id = :user_id
                         AND investigation_id = :investigation_id)
                    """
                ),
                params,
            ).scalar_one()
            assert remaining == 0


@requires_db
def test_concurrent_idempotent_memory_replay_has_no_orphan_content(engine: sa.Engine):
    """Concurrent remember retries create one projection and one PII row."""
    scope = _scope(namespace="default")
    key = f"concurrent-memory-{uuid.uuid4()}"
    content = f"concurrent-memory-content-{uuid.uuid4()}"
    workers = 8
    barrier = Barrier(workers)

    try:
        def write_same_memory() -> dict[str, str]:
            barrier.wait(timeout=10)
            return MemoryRepo(engine).record_memory(
                scope, content, idempotency_key=key
            )

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda _index: write_same_memory(), range(workers)))

        assert len({row["event_id"] for row in results}) == 1
        assert len({row["memory_id"] for row in results}) == 1
        with engine.connect() as conn:
            counts = conn.execute(
                sa.text(
                    """
                    SELECT
                      (SELECT count(*) FROM agents_memory.investigation_events
                       WHERE tenant = :tenant AND user_id = :user_id
                         AND investigation_id = :investigation_id
                         AND idempotency_key = :key),
                      (SELECT count(*) FROM agents_memory.memories
                       WHERE tenant = :tenant AND user_id = :user_id
                         AND investigation_id = :investigation_id
                         AND namespace = :namespace AND thread_id = :thread_id
                         AND content = :content),
                      (SELECT count(*) FROM agents_memory.claim_content
                       WHERE content = :content)
                    """
                ),
                {**scope.as_params(), "key": key, "content": content},
            ).one()
        assert tuple(counts) == (1, 1, 1)
    finally:
        # The real concurrent transactions commit; remove only this random scope.
        with engine.begin() as conn:
            params = {**scope.as_params(), "key": key, "content": content}
            conn.execute(
                sa.text(
                    """
                    DELETE FROM agents_memory.memories
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                      AND namespace = :namespace AND thread_id = :thread_id
                      AND content = :content
                    """
                ),
                params,
            )
            conn.execute(
                sa.text(
                    """
                    DELETE FROM agents_memory.investigation_events
                    WHERE tenant = :tenant AND user_id = :user_id
                      AND investigation_id = :investigation_id
                      AND idempotency_key = :key
                    """
                ),
                params,
            )
            conn.execute(
                sa.text("DELETE FROM agents_memory.claim_content WHERE content = :content"),
                {"content": content},
            )
            remaining = conn.execute(
                sa.text(
                    """
                    SELECT
                      (SELECT count(*) FROM agents_memory.investigation_events
                       WHERE tenant = :tenant AND user_id = :user_id
                         AND investigation_id = :investigation_id
                         AND idempotency_key = :key)
                    + (SELECT count(*) FROM agents_memory.memories
                       WHERE tenant = :tenant AND user_id = :user_id
                         AND investigation_id = :investigation_id
                         AND namespace = :namespace AND thread_id = :thread_id
                         AND content = :content)
                    + (SELECT count(*) FROM agents_memory.claim_content
                       WHERE content = :content)
                    """
                ),
                params,
            ).scalar_one()
            assert remaining == 0


@requires_db
def test_idempotent_provenance_replay_is_noop(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope()
    repo.start_investigation(scope)
    key = "idem-prov-1"
    r1 = repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q", idempotency_key=key
    )
    r2 = repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q", idempotency_key=key
    )
    assert r1["event_id"] == r2["event_id"]
    assert r1.get("provenance_id") == r2.get("provenance_id")

    n = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.claim_provenance
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n == 1
    # And exactly one PII content row, not two.
    n_content = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.claim_content WHERE content = 'q'")
    ).scalar_one()
    assert n_content == 1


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
        assert err.detail.code is MemoryErrorCode.MEMORY_STORE_UNAVAILABLE
        assert err.to_envelope()["error"]["code"] == "MEMORY_STORE_UNAVAILABLE"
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
def test_forget_memory_redacts_content(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope, content="sensitive note", kind="note")
    memory_id = result["memory_id"]

    repo.forget_memory(scope, memory_id)

    hits = repo.recall_memories(scope)
    assert len(hits) == 0

    # The row still exists but is forgotten and content is gone.
    summaries = repo.list_memories(scope)
    assert any(s["namespace"] == "default" and s["thread_id"] == "thread-1" for s in summaries)


@requires_db
def test_forget_memory_cross_tenant_not_found(repo: MemoryRepo):
    scope_a = _scope(tenant="tenant-a", namespace="default", thread_id="thread-1")
    scope_b = _scope(tenant="tenant-b", namespace="default", thread_id="thread-1")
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
    r1 = repo.record_memory(
        scope, content="pytest", kind="preference", idempotency_key="key-1"
    )
    r2 = repo.record_memory(
        scope, content="pytest", kind="preference", idempotency_key="key-1"
    )
    assert r1["memory_id"] == r2["memory_id"]
    assert r1["event_id"] == r2["event_id"]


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
        "memory_id", "status", "event_id", "owner_override", "deleted", "already_deleted"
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
