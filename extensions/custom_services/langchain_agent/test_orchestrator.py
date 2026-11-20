"""Unit tests for the M6 minimal orchestrator step (``orchestrator.run_agent_step``).

The step is pure orchestration over the :class:`~extensions.memory.repo.MemoryRepo`
seam, so these tests drive it with a fake in-memory repo — no Postgres, no
DSN, no network. The real repo integration lives in
``tests/test_orchestrator_slice_e2e.py``.
"""

from __future__ import annotations

from typing import Any

from extensions.auth.principal import Principal
from extensions.custom_services.langchain_agent import orchestrator
from extensions.memory.repo import Scope

PRINCIPAL = Principal(
    principal_id="sub-1",
    tenant_id="sub-1",
    user_id="sub-1",
    auth_method="session",
)


class FakeRepo:
    """In-memory stand-in for MemoryRepo: recall + record only."""

    def __init__(self, seed: list[dict[str, Any]] | None = None) -> None:
        self._memories: list[dict[str, Any]] = list(seed or [])
        self.recorded: list[dict[str, Any]] = []
        self.recall_scopes: list[Scope] = []

    def recall_memories(
        self,
        scope: Scope,
        *,
        query: str | None = None,
        kind: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        self.recall_scopes.append(scope)
        return [
            {
                "memory_id": m["memory_id"],
                "kind": m["kind"],
                "content": m["content"],
            }
            for m in self._memories
            if m.get("content")
        ][:limit]

    def record_memory(
        self,
        scope: Scope,
        content: str,
        *,
        kind: str = "note",
        tags: dict[str, Any] | None = None,
        status: str = "active",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        self.recorded.append(
            {"scope": scope, "content": content, "kind": kind, "tags": tags or {}}
        )
        return {"memory_id": "mem-fake-1", "kind": kind, "status": status}


def _seeded() -> FakeRepo:
    return FakeRepo(
        seed=[
            {"memory_id": "m-1", "kind": "episode", "content": "user said: I prefer Vim"},
            {"memory_id": "m-2", "kind": "fact", "content": "service runs on :8009"},
        ]
    )


def test_step_recalls_scoped_memories_into_response() -> None:
    repo = _seeded()
    result = orchestrator.run_agent_step(PRINCIPAL, "thread-a", "what do I prefer?", repo)

    assert result["status"] == "ok"
    assert result["thread_id"] == "thread-a"
    assert "what do I prefer?" in result["response"]
    assert "I prefer Vim" in result["response"]
    assert "service runs on :8009" in result["response"]
    # Evidence is surfaced structurally too, not only inside the prose.
    assert [m["memory_id"] for m in result["recalled"]] == ["m-1", "m-2"]


def test_step_scopes_every_repo_touch_by_principal_and_thread() -> None:
    repo = FakeRepo()
    orchestrator.run_agent_step(PRINCIPAL, "thread-xyz", "hello", repo)

    scopes = repo.recall_scopes + [r["scope"] for r in repo.recorded]
    assert scopes, "the step must touch the store"
    for scope in scopes:
        assert scope.tenant == PRINCIPAL.tenant_id
        assert scope.user_id == PRINCIPAL.user_id
        assert scope.namespace == orchestrator.AGENT_MEMORY_NAMESPACE
        assert scope.thread_id == "thread-xyz"


def test_step_records_the_interaction_as_episode() -> None:
    repo = FakeRepo()
    result = orchestrator.run_agent_step(PRINCIPAL, "thread-a", "remember this", repo)

    assert len(repo.recorded) == 1
    write = repo.recorded[0]
    assert write["content"] == "user said: remember this"
    assert write["kind"] == "episode"
    assert write["tags"]["via"] == "orchestrator"
    assert write["tags"]["thread_id"] == "thread-a"
    assert result["recorded_memory_id"] == "mem-fake-1"


def test_step_without_prior_memory_is_honest() -> None:
    repo = FakeRepo()
    result = orchestrator.run_agent_step(PRINCIPAL, "fresh-thread", "hi", repo)

    assert result["recalled"] == []
    assert "(no prior memory on this thread)" in result["response"]
    # The interaction is still persisted so the NEXT step recalls it.
    assert len(repo.recorded) == 1


def test_step_respects_recall_limit() -> None:
    repo = FakeRepo(
        seed=[
            {"memory_id": f"m-{i}", "kind": "note", "content": f"memory {i}"}
            for i in range(15)
        ]
    )
    result = orchestrator.run_agent_step(PRINCIPAL, "thread-a", "hi", repo)

    assert len(result["recalled"]) == orchestrator.RECALL_LIMIT


def test_compose_response_formats_evidence() -> None:
    text = orchestrator._compose_response("hello", ["alpha", "beta"])
    assert text.startswith("hello")
    assert "- alpha" in text
    assert "- beta" in text
    assert orchestrator._compose_response("hello", []) == (
        "hello\n\n(no prior memory on this thread)"
    )


def test_step_admits_shared_scope_principal_with_team_scope() -> None:
    """M3: a shared-scope (team) principal drives a SHARED agent step — every
    recall/record scope carries the team tenant, the member sub as row author,
    and ``shared=True`` (the same rule
    :func:`extensions.memory.scopes.scope_for` encodes: shared = tenant != user)."""
    team_principal = Principal(
        principal_id="sub-1",
        tenant_id="team_" + "c" * 32,
        user_id="sub-1",
        auth_method="api_key",
    )
    repo = _seeded()
    result = orchestrator.run_agent_step(team_principal, "thread-team", "hello", repo)

    assert result["status"] == "ok"
    assert "hello" in result["response"]
    scopes = repo.recall_scopes + [r["scope"] for r in repo.recorded]
    assert scopes, "the step must touch the store"
    for scope in scopes:
        assert scope.tenant == team_principal.tenant_id
        assert scope.user_id == team_principal.user_id
        assert scope.shared is True
        assert scope.namespace == orchestrator.AGENT_MEMORY_NAMESPACE
        assert scope.thread_id == "thread-team"
