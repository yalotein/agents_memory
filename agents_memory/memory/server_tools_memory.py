"""MCP tools 10-14: general memory verbs and ``search_memory`` over the agent's own index."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from agents_memory.auth.apikey import Identity

from .errors import invalid_field
from .ragflow_index import acting
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
    _index_purge_result,
    _ns_scope,
    _paged,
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
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.record_memory(
                _ns_scope(ident, namespace, thread_id),
                content=text,
                kind=kind,
                # T13: reserved audit-signal keys never enter the payload.
                tags=_sanitize_tags(tags),
                idempotency_key=idempotency_key,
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
            "your namespaces and threads. limit is 1 to 200; total counts every match. "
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
                raise invalid_field("limit", "out_of_range")
            ns, thread = namespace, thread_id
            if thread is None and not all_threads:
                # Unpaged: the namespace's newest thread may sit past any page of all threads.
                listing = _ns_scope(ident, "default", "default")
                threads = deps.repo.list_memories(listing, limit=None)
                latest = next((t for t in threads if ns is None or t["namespace"] == ns), None)
                if latest is None and ns is None:
                    return {"namespace": None, "thread_id": None, "memories": [], "total": 0}
                ns, thread = (
                    (latest["namespace"], latest["thread_id"]) if latest else (ns, "default")
                )
            ns = ns or "default"
            thread = thread or "default"
            memories, total = deps.repo.recall_memories(
                _ns_scope(ident, ns, thread),
                query=contains,
                kind=kind,
                limit=limit,
                since=since,
                until=until,
                cross_scope=all_threads,
                with_total=True,
            )
            return {
                "namespace": None if all_threads else ns,
                "thread_id": None if all_threads else thread,
                "memories": memories,
                "total": total,
            }

        return deps.guard(_work, workspace_id)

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
            result.update(
                _index_purge_result(
                    acting(deps.index, ident.user), ident.tenant, result.get("event_id")
                )
            )
            return result

        return deps.guard(_work, workspace_id)

    # -- 13. list_memory_threads ---------------------------------------------
    @mcp.tool(
        name="list_memory_threads",
        description=(
            "Use when choosing where to recall: lists your memory namespaces and threads with "
            "counts and last activity. Optional since/until (ISO-8601, half-open) count only "
            "activity in that window. Newest first; limit is 1 to 200; pass next_cursor as "
            "cursor for the next page. " + SCOPE_SENTENCE
        ),
    )
    def list_memory_threads(
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            scope = _ns_scope(ident, "default", "default")
            return _paged(
                "summaries",
                limit,
                cursor,
                lambda n, offset: deps.repo.list_memories(
                    scope, since=since, until=until, limit=n, offset=offset
                ),
            )

        return deps.guard(_work, workspace_id=workspace_id)

    # -- 15. search_memory --------------------------------------------------
    @mcp.tool(
        name="search_memory",
        description=(
            "Use when looking for prior reasoning, preferences, facts or decisions related to the "
            "current question: semantic search over saved memories, not documents. Each hit "
            "carries metadata (event_id, namespace, thread_id, kind, and memory_id for a memory, "
            "which forget takes); for namespace investigation, thread_id is the investigation_id. "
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
                user=ident.user,
            ),
            workspace_id=workspace_id,
        )
