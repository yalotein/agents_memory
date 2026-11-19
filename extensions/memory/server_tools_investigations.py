"""MCP tools 1-9: the investigation memory verbs, registered first (see ``server.TOOL_ORDER``)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from .recall import DEFAULT_ENVELOPE_CHAR_BUDGET
from .server_auth import (
    ToolDeps,
    _guard,
    _index_purge_result,
    _ns_scope,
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
            "Open (or resume) a long-running investigation — the unit of memory "
            "that spans many sessions. Call this the moment the analyst frames a "
            "new question (e.g. an FTO/invalidity study on a patent or product) "
            "so every later finding, ruled-out direction, and citation attaches "
            "to it. LEAVE investigation_id EMPTY to open a NEW investigation — the "
            "server mints a fresh UUID and returns it; reuse that exact id in all "
            "later calls. To RESUME, pass an existing UUID (a malformed id is "
            "rejected with VALIDATION_ERROR, not a crash). Idempotent: re-opening "
            "the same id is a safe no-op, so you can call it freely to re-attach."
        ),
    )
    def start_investigation(
        investigation_id: str | None = None,
        title: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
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
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.start_investigation(
                _scope(ident, inv),
                title=title,
                idempotency_key=idempotency_key,
            ),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 2. record_finding -------------------------------------------------
    @mcp.tool(
        name="record_finding",
        description=(
            "Capture a durable finding — a conclusion or working hypothesis the "
            "analyst has reached. PROPOSE this proactively: whenever the "
            "conversation reaches a conclusion ('so claim 1 is anticipated by "
            "ref A', 'the design-around looks viable'), offer to record it and let "
            "the analyst confirm — do not make them ask. Keep `summary` short and "
            "skimmable; put nuance in `detail`. Use status='open' for a live "
            "thread to revisit and status='decided' once it is settled. This is "
            "what a future session recalls, so recording is the point — capture "
            "it as a by-product, not extra homework."
        ),
    )
    def record_finding(
        investigation_id: str,
        summary: str,
        detail: dict[str, Any] | None = None,
        status: str = "open",
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.record_finding(
                _scope(ident, investigation_id),
                summary=summary,
                detail=detail,
                status=status,
                idempotency_key=idempotency_key,
            ),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 3. record_ruled_out ----------------------------------------------
    @mcp.tool(
        name="record_ruled_out",
        description=(
            "Record a direction the analyst has eliminated, with the reason. "
            "PROPOSE this proactively the instant a path is dismissed ('we can "
            "rule out a material swap — too costly', 'that prior-art line doesn't "
            "apply outside the US'). Ruled-out memory is as valuable as findings: "
            "it stops a future session from re-litigating dead ends. Always "
            "capture the `reason` so `recall` can explain *why* the door is "
            "closed. Low-friction by design — one confirmation, not a form."
        ),
    )
    def record_ruled_out(
        investigation_id: str,
        direction: str,
        reason: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.record_ruled_out(
                _scope(ident, investigation_id),
                direction=direction,
                reason=reason,
                idempotency_key=idempotency_key,
            ),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 4. record_claim_provenance ---------------------------------------
    @mcp.tool(
        name="record_claim_provenance",
        description=(
            "Link a claim to its source with a supporting/contradicting quote — "
            "the provenance moat. PROPOSE this whenever the analyst leans on a "
            "specific document ('per US1234567 col.4, the flange is disclosed'): "
            "offer to pin the claim to that source and exact `quote` so the "
            "citation survives into later sessions. Set `stance` to "
            "support|contradict|uncertain, pass `source` (e.g. a patent/document "
            "ref) and the verbatim `quote`; add `locator` (page/figure/table) "
            "when known. The quote is stored as redactable content (forgettable on "
            "request); the structural link persists. Capture as a by-product of "
            "citing — never make the analyst transcribe it twice."
        ),
    )
    def record_claim_provenance(
        investigation_id: str,
        claim: str,
        source: str | None = None,
        quote: str | None = None,
        stance: str = "uncertain",
        locator: dict[str, Any] | None = None,
        source_version: str | None = None,
        source_title: str | None = None,
        source_metadata: dict[str, Any] | None = None,
        patent_claim_no: str | None = None,
        confidence: float | None = None,
        jurisdiction: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.record_claim_provenance(
                _scope(ident, investigation_id),
                claim=claim,
                source_ref=source,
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
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 5. recall_investigation ------------------------------------------
    @mcp.tool(
        name="recall_investigation",
        description=(
            "Resume an investigation by recalling its COMPRESSED state — NOT a "
            "raw timeline. Call this FIRST at the start of any session on an "
            "existing investigation_id to reload context. Returns what matters "
            "now, what's already been decided, what's still open, and a `why` "
            "rationale carrying the real citations (source + quote + stance) "
            "behind the contended conclusions — a summary the "
            "agent can act on immediately, not a dump of every event. This "
            "summarization is the core of the product: it lets a session a week "
            "later pick up exactly where the last one left off. Optional "
            "half-open time window `since`/`until` (ISO-8601, `since` "
            "inclusive / `until` exclusive; date-only = midnight UTC): the "
            "compression then covers only findings, ruled-out directions, and "
            "citations CREATED inside the window — your weekly-delta view of "
            "what changed — while the investigation itself must still exist. "
            "Optional `budget_chars` (default 6000) bounds the compressed "
            "envelope's size deterministically: highest-salience items are "
            "packed first, whatever does not fit is dropped (never truncated "
            "mid-item), and the envelope reports the outcome honestly under "
            "a `budget` block: {limit, used, dropped per axis, and fetch "
            "{limit, returned} for the bounded SQL reads}."
        ),
    )
    def recall_investigation(
        investigation_id: str,
        since: str | None = None,
        until: str | None = None,
        budget_chars: int = DEFAULT_ENVELOPE_CHAR_BUDGET,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.recall(
                _scope(ident, investigation_id),
                since=since,
                until=until,
                budget_chars=budget_chars,
            ).to_dict(),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 6. what_have_we_ruled_out ----------------------------------------
    @mcp.tool(
        name="what_have_we_ruled_out",
        description=(
            "List the directions already eliminated in this investigation, each "
            "with its reason. Call this before proposing a new line of attack so "
            "the analyst doesn't re-explore a path a previous session already "
            "closed — and so you can say *why* it was closed."
        ),
    )
    def what_have_we_ruled_out(
        investigation_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: {
                "investigation_id": investigation_id,
                "ruled_out": deps.repo.what_have_we_ruled_out(_scope(ident, investigation_id)),
            },
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 7. provenance_for -------------------------------------------------
    @mcp.tool(
        name="provenance_for",
        description=(
            "Retrieve the recorded source provenance for a specific claim: every "
            "source, stance, locator, and (non-redacted) quote pinned to it. Use "
            "this to produce a citation-backed answer — to show the analyst "
            "exactly which document and passage supports or contradicts a claim, "
            "with the receipts a later session can trust."
        ),
    )
    def provenance_for(
        investigation_id: str,
        claim: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: {
                "investigation_id": investigation_id,
                "claim": claim,
                "provenance": deps.repo.provenance_for(_scope(ident, investigation_id), claim),
            },
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 8. redact_quote -----------------------------------------------------
    @mcp.tool(
        name="redact_quote",
        description=(
            "Redact the stored quote text behind one provenance citation — "
            "the privacy moat's forget-what-you-cited verb. Pass the `provenance_id` "
            "returned by `record_claim_provenance` or `provenance_for`. This "
            "sets the content redacted and drops the stored text in the memory "
            "store; the structural citation (claim -> source link, locator, "
            "stance) remains so the audit trail stays intact. The embedded "
            "copy in the RAGFlow semantic index is purged in the same call "
            "and the envelope carries the same honest purge report as `forget` "
            "(index_purged, or index_purged false + an index_warning reason — "
            "never a fabricated success). Idempotent: re-redacting is a no-op "
            "success. Scoped to the caller's identity: another user's "
            "provenance_id is NOT_FOUND. Under a team scope a team OWNER may "
            "redact a member's citation (the override is audited); a plain "
            "member's cross-member attempt is NOT_FOUND."
        ),
    )
    def redact_quote(
        investigation_id: str,
        provenance_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            result = dict(
                deps.repo.redact_claim_content(
                    _scope(ident, investigation_id),
                    provenance_id=provenance_id,
                )
            )
            # Same surfacing rule as forget: the owner override is escalation
            # signal and appears only when the repo's role check fired.
            if result.get("owner_override"):
                result["owner_override"] = True
            else:
                result.pop("owner_override", None)
            # T6: the quote's index copy is keyed by the provenance record
            # event — purge it exactly like forget reports its purge.
            result.update(_index_purge_result(deps.index, ident.tenant, result.get("event_id")))
            return result

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 9. list_investigations ---------------------------------------------
    @mcp.tool(
        name="list_investigations",
        description=(
            "List YOUR investigations — every long-running study this identity "
            "has opened, with title, finding/ruled-out/provenance counts, and "
            "last activity (newest first). Call this at the start of a session "
            "to discover which investigation_id to resume with "
            "`recall_investigation` — you cannot recall what you cannot list. "
            "Scoped to the caller's identity: another user's investigations "
            "never appear. By default only the `investigation` namespace is "
            "listed (de-noised: general-memory event groups stay hidden); "
            "pass `namespace` explicitly to list event groups of another "
            "namespace instead. Optional half-open window `since`/`until` "
            "(ISO-8601, `since` inclusive / `until` exclusive) lists only "
            "investigations with activity inside the window."
        ),
    )
    def list_investigations(
        since: str | None = None,
        until: str | None = None,
        namespace: str = "investigation",
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            deps.resolver,
            lambda ident: {
                "investigations": deps.repo.list_investigations(
                    # Listing happens before the caller picks an id, so the
                    # scope's namespace/thread are a neutral placeholder; the
                    # repo reads only (tenant, user, shared) — under a team
                    # key the shared scope relaxes to the whole team.
                    _ns_scope(ident, "default", "default"),
                    since=since,
                    until=until,
                    namespace=namespace,
                ),
            },
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )
