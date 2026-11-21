"""
Claim writes: redaction and idempotent replay.

Covers claim-content redaction (author path) and idempotent finding/provenance/memory
replay. Validation, DSN-down errors and the memory verbs live in test_repo_verbs.py.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
import sqlalchemy as sa

from extensions.memory._repo_test_support import _scope, _seed_team, as_owner, requires_db
from extensions.memory.errors import (
    InvestigationNotFound,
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

    with as_owner(conn):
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
def test_redact_claim_content_cross_user_is_not_found(repo: MemoryRepo, conn: sa.Connection):
    """User B redacting user A's provenance collapses to NOT_FOUND — no leak,
    and A's quote stays readable."""
    inv = str(uuid.uuid4())
    team = _seed_team(conn, {"u_a": "member", "u_b": "member"})
    a = Scope(tenant=team, user_id="u_a", namespace="investigation", thread_id=inv)
    b = Scope(tenant=team, user_id="u_b", namespace="investigation", thread_id=inv)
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

    with as_owner(conn):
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

    with as_owner(conn):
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
def test_concurrent_idempotent_finding_replay_is_single_event(engine: sa.Engine, owner_engine: sa.Engine):
    """Concurrent retries across independent DB transactions create one fact."""
    scope = _scope(user=f"u_{uuid.uuid4().hex[:12]}")  # committed rows: a scope no other test reads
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
        with owner_engine.connect() as conn:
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
        with owner_engine.begin() as conn:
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
def test_concurrent_idempotent_memory_replay_has_no_orphan_content(engine: sa.Engine, owner_engine: sa.Engine):
    """Concurrent remember retries create one projection and one PII row."""
    scope = _scope(user=f"u_{uuid.uuid4().hex[:12]}", namespace="default")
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
        with owner_engine.connect() as conn:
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
        with owner_engine.begin() as conn:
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

    with as_owner(conn):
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
