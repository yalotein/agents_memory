"""MCP tools 1-9: the investigation memory verbs, registered first (see ``server.TOOL_ORDER``)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, Literal

from agents_memory.auth.apikey import Identity

from .ragflow_index import acting
from .recall import DEFAULT_ENVELOPE_CHAR_BUDGET
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
    _index_purge_result,
    _ns_scope,
    _paged,
    _scope,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the investigations tools on ``mcp`` (order is load-bearing)."""

    # -- 1. start_investigation -------------------------------------------
    @mcp.tool(
        name="start_investigation",
        description=(
            "Use when the analyst frames a new multi-session question, or to re-attach to one. "
            "Leave investigation_id empty to open a new investigation; the server returns a fresh "
            "id to reuse in later calls. Pass an existing id to resume; re-opening is a safe "
            "no-op. " + SCOPE_SENTENCE
        ),
    )
    def start_investigation(
        investigation_id: str | None = None,
        title: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        # Server-generated id when the client opens a NEW investigation: a fresh
        # UUID is minted here and echoed back. A *provided* id is validated by
        # Scope (bad UUID -> VALIDATION_ERROR), never reaching the DB as an
        # opaque INTERNAL_ERROR.
        inv = (
            investigation_id
            if (investigation_id and investigation_id.strip())
            else str(uuid.uuid4())
        )
        return deps.guard(
            lambda ident: deps.repo.start_investigation(
                _scope(ident, inv),
                title=title,
                idempotency_key=idempotency_key,
            ),
            workspace_id=workspace_id,
        )

    # -- 2. record_finding -------------------------------------------------
    @mcp.tool(
        name="record_finding",
        description=(
            "Use when the conversation reaches a conclusion or working hypothesis: propose "
            "recording it and let the analyst confirm. Keep summary short and put nuance in "
            "detail. status open marks a live thread; decided, closed or resolved marks it "
            "settled. " + SCOPE_SENTENCE
        ),
    )
    def record_finding(
        investigation_id: str,
        summary: str,
        detail: dict[str, Any] | None = None,
        status: Literal["open", "decided", "closed", "resolved"] = "open",
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.record_finding(
                _scope(ident, investigation_id),
                summary=summary,
                detail=detail,
                status=status,
                idempotency_key=idempotency_key,
            ),
            workspace_id=workspace_id,
        )

    # -- 3. record_ruled_out ----------------------------------------------
    @mcp.tool(
        name="record_ruled_out",
        description=(
            "Use when the analyst dismisses a direction: propose recording it with the reason, so "
            "a later session does not re-explore a dead end and can explain why it was closed. "
            + SCOPE_SENTENCE
        ),
    )
    def record_ruled_out(
        investigation_id: str,
        direction: str,
        reason: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.record_ruled_out(
                _scope(ident, investigation_id),
                direction=direction,
                reason=reason,
                idempotency_key=idempotency_key,
            ),
            workspace_id=workspace_id,
        )

    # -- 4. record_claim_provenance ---------------------------------------
    @mcp.tool(
        name="record_claim_provenance",
        description=(
            "Use when the analyst relies on a specific source: propose pinning the claim to that source with "
            "the verbatim quote and a stance (support, contradict or uncertain). Add locator "
            "(page, figure, table) when known. The quote can be redacted later; the link "
            "persists. " + SCOPE_SENTENCE
        ),
    )
    def record_claim_provenance(
        investigation_id: str,
        claim: str,
        source_ref: str | None = None,
        quote: str | None = None,
        stance: Literal["support", "contradict", "uncertain"] = "uncertain",
        locator: dict[str, Any] | None = None,
        source_version: str | None = None,
        source_title: str | None = None,
        source_metadata: dict[str, Any] | None = None,
        patent_claim_no: str | None = None,
        confidence: float | None = None,
        jurisdiction: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.record_claim_provenance(
                _scope(ident, investigation_id),
                claim=claim,
                source_ref=source_ref,
                source_version=source_version,
                source_title=source_title,
                source_metadata=source_metadata,
                locator=locator,
                patent_claim_no=patent_claim_no,
                stance=stance,
                confidence=confidence,
                jurisdiction=jurisdiction,
                quote=quote,
                idempotency_key=idempotency_key,
            ),
            workspace_id=workspace_id,
        )

    # -- 5. recall_investigation ------------------------------------------
    @mcp.tool(
        name="recall_investigation",
        description=(
            "Use when resuming an investigation, first thing in the session. Returns its "
            "compressed state: what matters now, what is decided, what is still open, and cited "
            "reasons. A still_open line is its summary alone; with_items=true adds items, the "
            "first three again as codes (tags, kind, and each still_open gap: no_provenance or "
            "weak_evidence) without English, packed first under budget_chars. "
            "Optional since/until (ISO-8601, half-open) cover only items created in that "
            "window; budget_chars bounds the size by dropping whole low-salience items. "
            + SCOPE_SENTENCE
        ),
    )
    def recall_investigation(
        investigation_id: str,
        since: str | None = None,
        until: str | None = None,
        budget_chars: int = DEFAULT_ENVELOPE_CHAR_BUDGET,
        with_items: bool = False,
        narrative: bool = True,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: deps.repo.recall(
                _scope(ident, investigation_id),
                use_llm=narrative,
                since=since,
                until=until,
                budget_chars=budget_chars,
                with_items=with_items,
            ).to_dict(),
            workspace_id=workspace_id,
        )

    # -- 6. list_ruled_out ------------------------------------------------
    @mcp.tool(
        name="list_ruled_out",
        description=(
            "Use when about to propose a new line of attack: lists the directions already "
            "eliminated in this investigation, each with its reason, oldest first. limit is 1 to "
            "200; pass next_cursor as cursor for the next page. " + SCOPE_SENTENCE
        ),
    )
    def list_ruled_out(
        investigation_id: str,
        limit: int = 50,
        cursor: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            scope = _scope(ident, investigation_id)
            page = _paged(
                "ruled_out",
                limit,
                cursor,
                lambda n, offset: deps.repo.what_have_we_ruled_out(scope, limit=n, offset=offset),
            )
            return {"investigation_id": investigation_id, **page}

        return deps.guard(_work, workspace_id=workspace_id)

    # -- 7. get_provenance -------------------------------------------------
    @mcp.tool(
        name="get_provenance",
        description=(
            "Use when answering with citations: returns every source, stance, locator and "
            "unredacted quote recorded for one claim. Pass claim_id (from "
            "record_claim_provenance) or claim; claim text ignores case and spacing, and a miss "
            "lists near matches in warnings. Pass neither for every claim of the investigation "
            "(at most 500 rows; truncated says when more exist). " + SCOPE_SENTENCE
        ),
    )
    def get_provenance(
        investigation_id: str,
        claim_id: str | None = None,
        claim: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return deps.guard(
            lambda ident: {
                "investigation_id": investigation_id,
                "claim": claim,
                **deps.repo.get_provenance(
                    _scope(ident, investigation_id), claim_id=claim_id, claim=claim
                ),
            },
            workspace_id=workspace_id,
        )

    # -- 8. redact_quote -----------------------------------------------------
    @mcp.tool(
        name="redact_quote",
        description=(
            "Soft: content redacted, audit row kept. Use when a cited quote must be forgotten: "
            "pass the provenance_id from record_claim_provenance or get_provenance. The "
            "claim-to-source link stays and the search index copy is purged. Idempotent. A team "
            "owner may redact a member's citation (audited). " + SCOPE_SENTENCE
        ),
    )
    def redact_quote(
        investigation_id: str,
        provenance_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            result = dict(
                deps.repo.redact_claim_content(
                    _scope(ident, investigation_id),
                    provenance_id=provenance_id,
                )
            )
            # T6: the quote's index copy is keyed by the provenance record
            # event — purge it exactly like forget reports its purge.
            result.update(
                _index_purge_result(
                    acting(deps.index, ident.user), ident.tenant, result.get("event_id")
                )
            )
            return result

        return deps.guard(_work, workspace_id)

    # -- 9. list_investigations ---------------------------------------------
    @mcp.tool(
        name="list_investigations",
        description=(
            "Use when starting a session, to find which investigation to resume with "
            "recall_investigation. Lists investigations newest first with counts and last "
            "activity. Optional since/until (ISO-8601, half-open) keep those active in that "
            "window. limit is 1 to 200; pass next_cursor as cursor for the next page. "
            + SCOPE_SENTENCE
        ),
    )
    def list_investigations(
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            # Listing happens before the caller picks an id, so the
            # scope's namespace/thread are a neutral placeholder; the
            # repo reads only (tenant, user, shared) — under a team
            # key the shared scope relaxes to the whole team.
            scope = _ns_scope(ident, "default", "default")
            return _paged(
                "investigations",
                limit,
                cursor,
                lambda n, offset: deps.repo.list_investigations(
                    scope,
                    since=since,
                    until=until,
                    namespace="investigation",
                    limit=n,
                    offset=offset,
                ),
            )

        return deps.guard(_work, workspace_id=workspace_id)
