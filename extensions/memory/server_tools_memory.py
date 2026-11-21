"""MCP tools 10-14: general memory verbs and ``search_memory`` over the agent's own index."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from extensions.auth.apikey import Identity

from .errors import ValidationError
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
    _index_purge_result,
    _ns_scope,
    _sanitize_tags,
    register_alias,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

Kind = Literal["preference", "fact", "episode", "decision", "note", "summary"]


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the memory tools on ``mcp`` (order is load-bearing)."""

    # -- 10. remember -------------------------------------------------------
    @mcp.tool(
        name="remember",
        description=(
            "Use when the analyst settles a preference, fact, decision or note worth keeping "
            "across sessions: propose storing it. Pass only text for a quick note; kind defaults "
            "to note. namespace groups related memories and thread_id keeps sessions apart. "
            + SCOPE_SENTENCE
        ),
    )
    def remember(
        text: str,
        kind: Kind = "note",
        namespace: str = "default",
        thread_id: str = "default",
        tags: dict[str, Any] | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.record_memory(
                _ns_scope(ident, namespace, thread_id),
                content=text,
                kind=kind,
                # T13: reserved audit-signal keys never enter the payload.
                tags=_sanitize_tags(tags),
            ),
            workspace_id=workspace_id,
        )

    # -- 11. recall_memory ----------------------------------------------------
    @mcp.tool(
        name="recall_memory",
        description=(
            "Use when reloading context at session start or recalling what is known about a "
            "topic: returns active memories in one namespace and thread, newest first. Omit "
            "thread_id for the most recently active thread (in namespace, when given). Optional "
            "contains, kind and since/until (ISO-8601, half-open). all_threads=true reads all "
            "your namespaces and threads at once. limit is 1 to 200. "
            + SCOPE_SENTENCE
        ),
    )
    def recall_memory(
        namespace: str | None = None,
        thread_id: str | None = None,
        contains: str | None = None,
        kind: Kind | None = None,
        since: str | None = None,
        until: str | None = None,
        all_threads: bool = False,
        limit: int = 20,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not 1 <= limit <= 200:
                raise ValidationError("limit must be 1..200", details={"field": "limit"})
            ns, thread = namespace, thread_id
            if thread is None and not all_threads:
                latest = next((t for t in deps.repo.list_memories(_ns_scope(ident, "default", "default"))
                               if ns is None or t["namespace"] == ns), None)
                if latest is None and ns is None:
                    return {"namespace": None, "thread_id": None, "memories": []}
                ns, thread = (latest["namespace"], latest["thread_id"]) if latest else (ns, "default")
            ns = ns or "default"
            thread = thread or "default"
            return {
                "namespace": None if all_threads else ns,
                "thread_id": None if all_threads else thread,
                "memories": deps.repo.recall_memories(
                    _ns_scope(ident, ns, thread),
                    query=contains,
                    kind=kind,
                    limit=limit,
                    since=since,
                    until=until,
                    cross_scope=all_threads,
                ),
            }

        return deps.guard(_work, workspace_id)

    def recall(
        query: str | None = None,
        namespace: str = "default",
        thread_id: str = "default",
        kind: Kind | None = None,
        top_k: int = 10,
        since: str | None = None,
        until: str | None = None,
        cross_scope: bool = False,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return recall_memory(namespace=namespace, thread_id=thread_id, contains=query, kind=kind,
                             since=since, until=until, all_threads=cross_scope, limit=top_k,
                             workspace_id=workspace_id)

    def recall_latest(workspace_id: str | None = None) -> dict[str, Any]:
        return recall_memory(workspace_id=workspace_id)

    register_alias(mcp, "recall", recall)
    register_alias(mcp, "recall_latest", recall_latest)

    # -- 12. forget ---------------------------------------------------------
    @mcp.tool(
        name="forget",
        description=(
            "Soft: content redacted, audit row kept. Use when a memory must no longer be "
            "recalled: pass its memory_id from any namespace or thread. The search index copy is "
            "purged in the same call; a warning reports a skipped or failed purge. "
            + SCOPE_SENTENCE
        ),
    )
    def forget(
        memory_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            result = dict(deps.repo.forget_by_id(_ns_scope(ident, "default", "default"), memory_id))
            # The index document is keyed by the memory's ORIGINAL record
            # event (see RagflowIndex.upsert_memory); the repo's row lookup
            # returns it (no recall pre-scan), and under a team scope the
            # tenant is the team — so the purge targets the team dataset.
            result.update(_index_purge_result(deps.index, ident.tenant, result.get("event_id")))
            return result

        return deps.guard(_work, workspace_id)

    # -- 13. list_memory_threads ---------------------------------------------
    @mcp.tool(
        name="list_memory_threads",
        description=(
            "Use when choosing where to recall: lists your memory namespaces and threads with "
            "counts and last activity. Optional since/until (ISO-8601, half-open) count only "
            "activity in that window. "
            + SCOPE_SENTENCE
        ),
    )
    def list_memory_threads(
        since: str | None = None,
        until: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: {
                "summaries": deps.repo.list_memories(
                    _ns_scope(ident, "default", "default"),
                    since=since,
                    until=until,
                ),
            },
            workspace_id=workspace_id,
        )

    register_alias(mcp, "list_my_memory", list_memory_threads)

    # -- 15. search_memory --------------------------------------------------
    @mcp.tool(
        name="search_memory",
        description=(
            "Use when looking for prior reasoning, preferences, facts or decisions related to the "
            "current question: semantic search over saved memories, not documents. Each hit "
            "carries metadata (event_id, namespace, thread_id, kind); for namespace "
            "investigation, thread_id is the investigation_id. "
            + SCOPE_SENTENCE
        ),
    )
    def search_memory(
        query: str,
        top_k: int = 5,
        min_score: float = 0.0,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.search_index(
                ident.tenant,
                query,
                top_k=top_k,
                threshold=min_score,
            ),
            workspace_id=workspace_id,
        )
