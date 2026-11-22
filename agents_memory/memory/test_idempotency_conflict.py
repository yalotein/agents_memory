"""Idempotency-Key reuse with a different verb or request is CONFLICT (O5-F2)."""

import pytest
from _repo_test_support import _scope, requires_db

from agents_memory.memory.errors import MemoryError


@pytest.fixture
def inv_scope():
    return _scope()


@pytest.fixture
def personal_scope():
    return _scope(namespace="general")


def _conflict(fn):
    with pytest.raises(MemoryError) as e:
        fn()
    assert e.value.code.value == "CONFLICT" and e.value.detail.details == {
        "object": "idempotency_key"
    }


@requires_db
def test_same_key_same_request_replays(repo, inv_scope):
    a = repo.record_finding(inv_scope, summary="s", detail={"a": 1}, idempotency_key="k1")
    b = repo.record_finding(inv_scope, summary=" s ", detail={"a": 1}, idempotency_key="k1")
    assert a["event_id"] == b["event_id"]


@requires_db
def test_finding_same_summary_different_detail_conflicts(repo, inv_scope):
    repo.record_finding(inv_scope, summary="s", detail={"a": 1}, idempotency_key="k2")
    _conflict(
        lambda: repo.record_finding(inv_scope, summary="s", detail={"a": 2}, idempotency_key="k2")
    )


@requires_db
def test_key_reused_by_another_verb_conflicts(repo, inv_scope):
    repo.record_finding(inv_scope, summary="s", idempotency_key="k3")
    _conflict(lambda: repo.record_ruled_out(inv_scope, direction="d", idempotency_key="k3"))


@requires_db
def test_start_and_provenance_conflict_on_different_request(repo, inv_scope):
    repo.start_investigation(inv_scope, title="t", idempotency_key="k6")
    repo.start_investigation(inv_scope, title="t", idempotency_key="k6")
    _conflict(lambda: repo.start_investigation(inv_scope, title="u", idempotency_key="k6"))
    p = repo.record_claim_provenance(
        inv_scope, claim="c", source_ref="r", quote="q", idempotency_key="k7"
    )
    again = repo.record_claim_provenance(
        inv_scope, claim="c", source_ref="r", quote="q", idempotency_key="k7"
    )
    assert again["provenance_id"] == p["provenance_id"]
    _conflict(
        lambda: repo.record_claim_provenance(
            inv_scope, claim="c", source_ref="r", quote="z", idempotency_key="k7"
        )
    )


@requires_db
def test_remember_same_key_different_content_conflicts(repo, personal_scope):
    repo.record_memory(personal_scope, "alpha", idempotency_key="k4")
    _conflict(lambda: repo.record_memory(personal_scope, "beta", idempotency_key="k4"))
    assert repo.memory_for_key(personal_scope, "k4")["content"] == "alpha"


@requires_db
def test_forgotten_content_replays_existing_id(repo, personal_scope):
    m = repo.record_memory(personal_scope, "gamma", idempotency_key="k5")
    repo.forget_by_id(personal_scope, m["memory_id"])
    replay = repo.record_memory(personal_scope, "other", kind="fact", idempotency_key="k5")
    # The stored row's state, so the caller sees "other" was not saved (no oracle on the forgotten text).
    assert (replay["memory_id"], replay["status"], replay["kind"]) == (
        m["memory_id"],
        "forgotten",
        "note",
    )


def test_fingerprint_normalizes():
    from agents_memory.memory.idempotency import fingerprint

    assert fingerprint({"b": " x ", "a": "é"}) == fingerprint({"a": "é", "b": "x"})
    assert fingerprint({"a": 1}) != fingerprint({"a": 2})
