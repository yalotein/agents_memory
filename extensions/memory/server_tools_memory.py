"""MCP tools 10-15: general memory verbs and ``search_memory`` over the agent's own index."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from extensions.auth.apikey import Identity

from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
    _index_purge_result,
    _ns_scope,
    _sanitize_tags,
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

    # -- 11. recall ---------------------------------------------------------
    @mcp.tool(
        name="recall",
        description=(
            "Use when reloading context at session start or recalling what is known about a "
            "topic: returns active memories in one namespace and thread, newest first. Optional "
            "query, kind and since/until (ISO-8601, half-open). cross_scope=true reads all your "
            "namespaces and threads at once. "
            + SCOPE_SENTENCE
        ),
    )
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
        return deps.guard(
            lambda ident: {
                "namespace": namespace,
                "thread_id": thread_id,
                "memories": deps.repo.recall_memories(
                    _ns_scope(ident, namespace, thread_id),
                    query=query,
                    kind=kind,
                    limit=top_k,
                    since=since,
                    until=until,
                    cross_scope=cross_scope,
                ),
            },
            workspace_id=workspace_id,
        )

    # -- 12. forget ---------------------------------------------------------
    @mcp.tool(
        name="forget",
        description=(
            "Soft: content redacted, audit row kept. Use when a memory must no longer be "
            "recalled: pass its memory_id. The search index copy is purged in the same call; a "
            "warning reports a skipped or failed purge. "
            + SCOPE_SENTENCE
        ),
    )
    def forget(
        memory_id: str,
        namespace: str = "default",
        thread_id: str = "default",
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            scope = _ns_scope(ident, namespace, thread_id)
            result = dict(deps.repo.forget_memory(scope, memory_id=memory_id))
            # The index document is keyed by the memory's ORIGINAL record
            # event (see RagflowIndex.upsert_memory); the repo's row lookup
            # returns it (no recall pre-scan), and under a team scope the
            # tenant is the team — so the purge targets the team dataset.
            result.update(_index_purge_result(deps.index, ident.tenant, result.get("event_id")))
            return result

        return deps.guard(_work, workspace_id)

    # -- 13. recall_latest --------------------------------------------------
    @mcp.tool(
        name="recall_latest",
        description=(
            "Use when you do not know which thread to recall: returns the memories of the most "
            "recently active namespace and thread. "
            + SCOPE_SENTENCE
        ),
    )
    def recall_latest(
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            summaries = deps.repo.list_memories(_ns_scope(ident, "default", "default"))
            if not summaries:
                return {"namespace": None, "thread_id": None, "memories": []}
            latest = summaries[0]
            return {
                "namespace": latest["namespace"],
                "thread_id": latest["thread_id"],
                "memories": deps.repo.recall_memories(
                    _ns_scope(ident, latest["namespace"], latest["thread_id"]),
                    limit=10,
                ),
            }

        return deps.guard(_work, workspace_id)

    # -- 14. list_my_memory -------------------------------------------------
    @mcp.tool(
        name="list_my_memory",
        description=(
            "Use when choosing where to recall: lists your memory namespaces and threads with "
            "counts and last activity. Optional since/until (ISO-8601, half-open) count only "
            "activity in that window. "
            + SCOPE_SENTENCE
        ),
    )
    def list_my_memory(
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
        top_k: int = 3,
        threshold: float = 0.0,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.search_index(
                ident.tenant,
                query,
                top_k=top_k,
                threshold=threshold,
            ),
            workspace_id=workspace_id,
        )
