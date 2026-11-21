"""Agent step behind ``POST /agent`` with memory and optional LangGraph modes.

This is the smallest agent that makes "the orchestrator owns memory" true in
code: one deterministic step that

1. **recalls** prior memories scoped ``(principal_id, thread_id)`` through the
   same :class:`~extensions.memory.repo.MemoryRepo` / :class:`~extensions.memory.repo.Scope`
   seam the memory MCP server uses (``repo.py`` / ``server.py``) — no parallel
   data path, no new schema;
2. **responds** deterministically by default. Optional ``llm`` mode uses the
   LangGraph recall/respond/persist path with validated memory/corpus citations
   and tenant-bound read-only retrieval through RAGFlow MCP; and
3. **records** the interaction back to memory (kind ``episode``), so the next
   step on the same thread recalls it.

Identity is entirely the caller's business: ``principal`` is the M4 canonical
:class:`~extensions.auth.principal.Principal` and ``thread_id`` must already be
resolved (``resolve_thread_id``) — this module never invents scope and never
verifies credentials. The step scope is built by the one shared builder
:func:`extensions.memory.scopes.scope_for`, so a shared-scope (team) principal
(``tenant_id != user_id``) yields a shared team scope: recall spans the whole
team, every written row keeps the authoring member's ``user_id``, and all
members' writes on one (team, namespace, thread) land in ONE event-log group
(M3; /agent admits team keys after the live membership check in
``auth.live_principal.require_live_principal``).
"""

from __future__ import annotations

import os
from typing import Any

from extensions.auth.apikey import Identity
from extensions.auth.principal import Principal
from extensions.memory.repo import MemoryRepo
from extensions.memory.scopes import scope_for

# General agent memory lives in its own namespace (arbitrary, stable
# thread_ids — the UUID rule only applies to namespace == "investigation").
AGENT_MEMORY_NAMESPACE = "agent"

# How much prior context one step surfaces. Bounded so the response stays a
# skimmable evidence list, not a timeline dump (the repo's recall philosophy:
# compression, not replay).
RECALL_LIMIT = 10


def _compose_response(message: str, evidence: list[str]) -> str:
    """Deterministic response body: echo + recalled-memory evidence."""
    if not evidence:
        return f"{message}\n\n(no prior memory on this thread)"
    lines = "\n".join(f"- {item}" for item in evidence)
    return f"{message}\n\nRecalled from memory:\n{lines}"


def run_agent_step(
    principal: Principal,
    thread_id: str,
    message: str,
    repo: MemoryRepo,
    *,
    prompt_template: str | None = None,
) -> dict[str, Any]:
    """Run one deterministic agent step: recall → respond → persist.

    ``principal`` scopes every store touch; ``thread_id`` is the canonical
    conversation scope (already alias-resolved by the caller). Returns a dict
    with the composed ``response``, the ``recalled`` evidence list, and the
    ``recorded_memory_id`` of the interaction write.

    Under a shared-scope (team) principal the scope is shared: recall spans
    the whole team, writes keep ``user_id`` = the authoring member, and one
    (team, namespace, thread) maps to ONE event-log group (M3).
    """
    mode = os.environ.get("AGENTS_MEMORY_AGENT_MODE", "memory")
    if mode == "llm":
        from .agent_graph import run_graph_step

        return run_graph_step(principal, thread_id, message, repo, system_prompt=prompt_template)
    if prompt_template is not None:
        from .agent_graph import AgentUnavailable

        raise AgentUnavailable("Prompt templates require model-backed agent mode")
    if mode != "memory":
        from .agent_graph import AgentUnavailable

        raise AgentUnavailable("Unknown agent mode; choose memory or llm")
    # scope_for is the ONE shared-aware builder: shared = tenant != user.
    scope = scope_for(
        Identity(tenant=principal.tenant_id, user=principal.user_id),
        AGENT_MEMORY_NAMESPACE,
        thread_id,
    )

    recalled = repo.recall_memories(scope, limit=RECALL_LIMIT)
    evidence = [m["content"] for m in recalled if m.get("content")]
    response = _compose_response(message, evidence)

    recorded = repo.record_memory(
        scope,
        content=f"user said: {message}",
        kind="episode",
        tags={"via": "orchestrator", "thread_id": thread_id},
    )

    return {
        "thread_id": thread_id,
        "namespace": AGENT_MEMORY_NAMESPACE,
        "response": response,
        "recalled": [
            {
                "memory_id": m["memory_id"],
                "kind": m["kind"],
                "content": m["content"],
            }
            for m in recalled
        ],
        "recorded_memory_id": recorded["memory_id"],
        "status": "ok",
    }


__all__ = ["AGENT_MEMORY_NAMESPACE", "RECALL_LIMIT", "run_agent_step"]
