"""MCP tools 10-15: general memory verbs and ``search_memory`` over the agent's own index."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from .server_auth import (
    ToolDeps,
    _guard,
    _index_purge_result,
    _ns_scope,
    _sanitize_tags,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the memory tools on ``mcp`` (order is load-bearing)."""

    # -- 10. remember -------------------------------------------------------
    @mcp.tool(
        name="remember",
        description=(
            "Store a durable memory — a preference, fact, episode, decision, or "
            "quick note. PROPOSE this whenever the analyst settles something "
            "('we always use pytest', 'service runs on :8009', 'ruled out material "
            "swap'). Pass only `text` for the fastest capture; `kind` defaults to "
            "'note' and `namespace` to 'default'. Use `namespace` to group related "
            "memories (e.g. 'project-x') and `thread_id` to keep sessions separate."
        ),
    )
    def remember(
        text: str,
        kind: str = "note",
        namespace: str = "default",
        thread_id: str = "default",
        tags: dict[str, Any] | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.record_memory(
                _ns_scope(ident, namespace, thread_id),
                content=text,
                kind=kind,
                # T13: reserved audit-signal keys never enter the payload.
                tags=_sanitize_tags(tags),
            ),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 11. recall ---------------------------------------------------------
    @mcp.tool(
        name="recall",
        description=(
            "Retrieve active memories scoped to this namespace/thread. Call at "
            "the start of a session to reload context, or mid-session to recall "
            "what is known about a topic. Returns the newest memories first. "
            "Optional half-open time window `since`/`until` (ISO-8601, `since` "
            "inclusive / `until` exclusive; date-only = midnight UTC) returns "
            "only memories created inside the window. Set `cross_scope=true` to "
            "opt in to recalling across ALL of this identity's namespaces and "
            "threads at once — this bridges the silos ('default' for MCP-captured "
            "memory, 'agent' for orchestrator-written episodes) but is strictly "
            "opt-in: the default remains the exact namespace/thread scope, and "
            "cross-scope NEVER crosses the (tenant, user) boundary. Under a "
            "team scope, `cross_scope=true` spans all members' memories "
            "across all team namespaces — the boundary that never gets "
            "crossed is the team tenant itself."
        ),
    )
    def recall(
        query: str | None = None,
        namespace: str = "default",
        thread_id: str = "default",
        kind: str | None = None,
        top_k: int = 10,
        since: str | None = None,
        until: str | None = None,
        cross_scope: bool = False,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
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
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 12. forget ---------------------------------------------------------
    @mcp.tool(
        name="forget",
        description=(
            "Soft-delete a memory by id: mark it forgotten and redact its content. "
            "The structural record stays (audit trail) but it will no longer be "
            "returned by `recall`. The embedded copy in the RAGFlow semantic "
            "index is purged in the same call. HONEST PURGE REPORT: the envelope "
            "carries `index_purged: true` when the index copy was removed; when "
            "the index is unconfigured or the purge fails it carries "
            "`index_purged: false` plus an `index_warning` reason — the Postgres "
            "forget itself still succeeded either way (Postgres is the source "
            "of truth)."
        ),
    )
    def forget(
        memory_id: str,
        namespace: str = "default",
        thread_id: str = "default",
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            scope = _ns_scope(ident, namespace, thread_id)
            result = dict(deps.repo.forget_memory(scope, memory_id=memory_id))
            # owner_override is escalation signal (design §4.6): surface it
            # only when the repo's in-transaction role check actually fired.
            if result.get("owner_override"):
                result["owner_override"] = True
            else:
                result.pop("owner_override", None)
            # The index document is keyed by the memory's ORIGINAL record
            # event (see RagflowIndex.upsert_memory); the repo's row lookup
            # returns it (no recall pre-scan), and under a team scope the
            # tenant is the team — so the purge targets the team dataset.
            result.update(_index_purge_result(deps.index, ident.tenant, result.get("event_id")))
            return result

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 13. recall_latest --------------------------------------------------
    @mcp.tool(
        name="recall_latest",
        description=(
            "Recall the most recently active memory namespace/thread. Use this "
            "when you don't know the thread_id — it surfaces the freshest context."
        ),
    )
    def recall_latest(
        api_key: str | None = None,
        key_alias: str | None = None,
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

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 14. list_my_memory -------------------------------------------------
    @mcp.tool(
        name="list_my_memory",
        description=(
            "List the memory namespaces and threads you have access to, with "
            "counts and last activity. Use this to discover where to `recall`. "
            "Optional half-open window `since`/`until` (ISO-8601, `since` "
            "inclusive / `until` exclusive) reflects in-window activity only."
        ),
    )
    def list_my_memory(
        since: str | None = None,
        until: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: {
                "summaries": deps.repo.list_memories(
                    _ns_scope(ident, "default", "default"),
                    since=since,
                    until=until,
                ),
            },
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 15. search_memory --------------------------------------------------
    @mcp.tool(
        name="search_memory",
        description=(
            "Semantic search across the AGENT'S OWN memory index (not the document "
            "corpus). Use this to find prior reasoning, preferences, facts, or "
            "decisions that relate to the current question. Every hit carries "
            "its scope metadata under `metadata` — `event_id`, `namespace`, "
            "`thread_id`, `kind` — so a hit traces back to its source: when "
            "`metadata.namespace` is 'investigation', `metadata.thread_id` IS "
            "the investigation_id to resume with `recall_investigation`. "
            "Returns an honest degraded flag if the RAGFlow index is not "
            "configured or unreachable."
        ),
    )
    def search_memory(
        query: str,
        top_k: int = 3,
        threshold: float = 0.0,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.search_index(
                ident.tenant,
                query,
                top_k=top_k,
                threshold=threshold,
            ),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )
