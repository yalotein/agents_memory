"""MCP server (FastMCP) — the front door to the agents_memory wedge (T4).

This wires the two halves built in T1 and T2/T3 together:

* **Auth (T1).** Every tool resolves an :class:`~extensions.auth.apikey.Identity`
  from a presented ``sk_am_`` API key *before* touching the store. ``am`` is the
  authenticator: the key maps to ``(tenant, user)`` and that identity — never a
  client-supplied value — is what scopes the memory. Keys are hashed at rest in
  ``agents_memory.api_keys``; the lookup is keyed by hash. No Supabase user-JWT
  is ever in this path (``gotrue.py``/``jwt_verify.py`` are not imported).
  Per the M4 identity-unification decision, ``KeyResolver.resolve_principal``
  further maps the verified identity onto the canonical
  :class:`~extensions.auth.principal.Principal` (``principal_id = tenant``;
  provisioned keys carry ``tenant == user == sub``, the GoTrue ``sub`` namespace
  the app seam resolves to) — one principal namespace across both planes.
* **Store (T2/T3).** Each tool delegates to :class:`~extensions.memory.repo.MemoryRepo`,
  scoped by ``Scope(identity.tenant, identity.user, investigation_id)`` — so a
  missed scope dimension is structurally impossible and a cross-tenant call
  collapses to NOT_FOUND.

Tool ordering is deliberate and load-bearing: the **memory verbs come first** —
``start_investigation``, ``record_finding``, ``record_ruled_out``,
``record_claim_provenance``, ``recall_investigation``, ``what_have_we_ruled_out``,
``provenance_for`` — and exactly one ``search_corpus`` (a P1 **mock**) is
registered *last*. The headline of this product is memory, not retrieval; the
registration order is what an MCP client sees in ``tools/list``, so retrieval
must never sit above the memory verbs.

**Proactive-capture UX.** The tool descriptions are written so the agent
*proposes* findings / ruled-out directions / provenance to record as a
by-product of the analyst's reasoning (the analyst just confirms). Recording is
meant to be low-friction: if capture is manual extra work, the analyst skips it
under deadline pressure and the memory bet fails on empty data.

Every failure is returned as the **closed error envelope** (the
``MemoryErrorCode``/``MemoryErrorDetail`` shape from :mod:`extensions.memory.errors`),
including auth failures (``UNAUTHORIZED``) and the DSN-unreachable invariant
(``MEMORY_STORE_UNAVAILABLE``) — never a silent empty result, never a raw
traceback to the client.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from typing import Any, Optional

from sqlalchemy import text

from extensions.auth.apikey import (
    DEFAULT_PREFIX,
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    verify_key,
)
from extensions.auth.principal import Principal, principal_from_identity, resolve_thread_id

from ._dsn import APP_DSN_ENV, resolve_dsn
from .errors import (
    MemoryError,
    MemoryErrorCode,
    MemoryErrorDetail,
    MemoryStoreUnavailable,
)
from .ragflow_index import RagflowIndex
from .repo import MemoryRepo, Scope

SCHEMA = "agents_memory"

# Where a tool finds the presented API key. A tool takes it as an explicit
# ``api_key`` argument (so the MCP client passes it per-call); if omitted we fall
# back to an env var for local/dev single-key runs.
API_KEY_ENV = "AGENTS_MEMORY_API_KEY"


# ---------------------------------------------------------------------------
# Auth seam: resolve an sk_am_ key -> Identity, backed by api_keys (hashed).
# ---------------------------------------------------------------------------


class KeyResolver:
    """Resolves an ``sk_am_`` API key to an :class:`Identity` via ``api_keys``.

    The lookup is keyed by the key's **hash** (never the plaintext), per the T1
    contract. It reads the row through the same engine the repo uses (am_app has
    SELECT on ``agents_memory.api_keys``). The DB lookup is the only place this
    server touches an identity store — there is no JWT path.

    A store-unreachable error during the lookup surfaces as
    :class:`MemoryStoreUnavailable` (structured), not a silent auth failure, so
    "DB is down" never looks like "bad key".
    """

    def __init__(self, repo: MemoryRepo, *, prefix: str = DEFAULT_PREFIX) -> None:
        self._repo = repo
        self._prefix = prefix

    def _lookup(self, key_hash: str) -> Optional[KeyRecord]:
        """Map a key *hash* to a :class:`KeyRecord`, or ``None`` if unknown.

        Pluggable lookup for :func:`verify_key`. Reuses the repo's connection
        machinery so a dead DSN raises :class:`MemoryStoreUnavailable` rather
        than returning ``None`` (which would masquerade as an unknown key).
        """
        with self._repo._connect() as conn:  # noqa: SLF001 - intentional shared seam
            row = conn.execute(
                text(
                    f"""
                    SELECT key_hash, tenant, user_id, status
                    FROM {SCHEMA}.api_keys
                    WHERE key_hash = :key_hash
                    """
                ),
                {"key_hash": key_hash},
            ).first()
        if row is None:
            return None
        status = (
            KeyStatus.ACTIVE if row.status == "active" else KeyStatus.REVOKED
        )
        return KeyRecord(
            key_hash=row.key_hash,
            identity=Identity(tenant=row.tenant, user=row.user_id),
            status=status,
        )

    def resolve(self, presented_key: str | None) -> Identity:
        """Verify ``presented_key`` and return its :class:`Identity`.

        Raises :class:`AuthError` (mapped to ``UNAUTHORIZED`` by the envelope)
        on a missing/malformed/unknown/revoked key.
        """
        return verify_key(presented_key or "", self._lookup, prefix=self._prefix)

    def resolve_principal(self, presented_key: str | None) -> Principal:
        """Resolve ``presented_key`` to the M4 canonical :class:`Principal`.

        Thin composition of :meth:`resolve` (unchanged key verification) with
        :func:`extensions.auth.principal.principal_from_identity`. For keys
        provisioned via the app seam, ``principal_id == tenant == user ==
        sub`` — the same canonical namespace a GoTrue-JWT principal resolves
        to, so both identity planes address one memory namespace.
        """
        return principal_from_identity(self.resolve(presented_key))


# ---------------------------------------------------------------------------
# Error envelope helpers — every tool returns the closed shape on failure.
# ---------------------------------------------------------------------------


def _auth_envelope(exc: AuthError) -> dict[str, Any]:
    """Map an :class:`AuthError` onto the closed ``UNAUTHORIZED`` envelope.

    The envelope deliberately does not echo the presented key; only the stable
    ``reason`` (``missing``/``bad_prefix``/``unknown``/``revoked``) travels in
    ``details`` so a client can branch without string-matching.
    """
    detail = MemoryErrorDetail(
        code=MemoryErrorCode.UNAUTHORIZED,
        message=str(exc) or "authentication failed",
        details={"reason": exc.reason},
    )
    return {"error": detail.to_dict()}


def _internal_envelope(message: str) -> dict[str, Any]:
    detail = MemoryErrorDetail(
        code=MemoryErrorCode.INTERNAL_ERROR,
        message=message,
    )
    return {"error": detail.to_dict()}


def _guard(
    resolver: KeyResolver,
    presented_key: str | None,
    work: Callable[[Identity], dict[str, Any]],
) -> dict[str, Any]:
    """Run ``work`` under a resolved identity, converting any failure to an envelope.

    The single choke point shared by every tool:

    1. Resolve the API key -> :class:`Identity` (auth failure -> ``UNAUTHORIZED``).
    2. Invoke ``work(identity)`` (the per-tool repo call).
    3. Map structured :class:`MemoryError` (NOT_FOUND / VALIDATION_ERROR /
       MEMORY_STORE_UNAVAILABLE / ...) onto its own closed envelope.
    4. Catch anything unexpected as ``INTERNAL_ERROR`` — the client never sees a
       raw traceback, and a result is *always* either ``{...}`` or ``{"error": ...}``.
    """
    try:
        identity = resolver.resolve(presented_key)
    except AuthError as exc:
        return _auth_envelope(exc)
    except MemoryError as exc:  # e.g. store-unreachable during the key lookup
        return exc.to_envelope()

    try:
        return work(identity)
    except MemoryError as exc:
        return exc.to_envelope()
    except Exception as exc:  # noqa: BLE001 - fail closed to a structured envelope
        return _internal_envelope(f"unexpected memory error: {type(exc).__name__}: {exc}")


def _scope(identity: Identity, investigation_id: str) -> Scope:
    """Build the investigation scope from the *authenticated* identity.

    ``investigation_id`` is the edge alias for the canonical ``thread_id``
    (M4 identity-unification decision); :func:`resolve_thread_id` performs the
    alias resolution and ``Scope`` still owns UUID/format validation. An empty
    id is passed through untouched so the ``VALIDATION_ERROR`` contract for a
    bad scope is unchanged.
    """
    thread_id = (
        resolve_thread_id(investigation_id=investigation_id)
        if investigation_id and str(investigation_id).strip()
        else investigation_id
    )
    return Scope(
        tenant=identity.tenant,
        user_id=identity.user,
        namespace="investigation",
        thread_id=thread_id,
    )


def _ns_scope(identity: Identity, namespace: str, thread_id: str) -> Scope:
    """Build a general-memory scope from the authenticated identity."""
    return Scope(
        tenant=identity.tenant,
        user_id=identity.user,
        namespace=namespace,
        thread_id=thread_id,
    )


# ---------------------------------------------------------------------------
# Server construction + tool registration (ORDER MATTERS — memory verbs first).
# ---------------------------------------------------------------------------

# The canonical registration order. Tests assert the live tool list matches this
# and that no search/retrieve verb sits above the memory verbs.
TOOL_ORDER: tuple[str, ...] = (
    "start_investigation",
    "record_finding",
    "record_ruled_out",
    "record_claim_provenance",
    "recall_investigation",
    "what_have_we_ruled_out",
    "provenance_for",
    "remember",
    "recall",
    "forget",
    "recall_latest",
    "list_my_memory",
    "search_memory",
    "search_corpus",
)


def build_server(
    *,
    repo: MemoryRepo | None = None,
    name: str = "agents_memory",
):
    """Construct the FastMCP server with all tools registered in canonical order.

    ``repo`` is injectable for tests (pass a ``MemoryRepo.bound(conn)`` running in
    a rolled-back transaction); in production it defaults to
    :meth:`MemoryRepo.from_env` (am_app over ``AGENTS_MEMORY_DSN``).
    """
    from mcp.server.fastmcp import FastMCP

    if repo is None:
        index = RagflowIndex.from_env()
        repo = MemoryRepo.from_env(index=index)
    resolver = KeyResolver(repo)

    mcp = FastMCP(name)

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
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        # Server-generated id when the client opens a NEW investigation: a fresh
        # UUID is minted here and echoed back. A *provided* id is validated by
        # Scope (bad UUID -> VALIDATION_ERROR), never reaching the DB as an
        # opaque INTERNAL_ERROR.
        inv = investigation_id if (investigation_id and investigation_id.strip()) else str(uuid.uuid4())
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.start_investigation(
                _scope(ident, inv),
                title=title,
                idempotency_key=idempotency_key,
            ),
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
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.record_finding(
                _scope(ident, investigation_id),
                summary=summary,
                detail=detail,
                status=status,
                idempotency_key=idempotency_key,
            ),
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
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.record_ruled_out(
                _scope(ident, investigation_id),
                direction=direction,
                reason=reason,
                idempotency_key=idempotency_key,
            ),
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
        patent_claim_no: str | None = None,
        confidence: float | None = None,
        jurisdiction: str | None = None,
        api_key: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.record_claim_provenance(
                _scope(ident, investigation_id),
                claim=claim,
                source_ref=source,
                source_version=source_version,
                locator=locator,
                patent_claim_no=patent_claim_no,
                stance=stance,
                confidence=confidence,
                jurisdiction=jurisdiction,
                quote=quote,
                idempotency_key=idempotency_key,
            ),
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
            "later pick up exactly where the last one left off."
        ),
    )
    def recall_investigation(
        investigation_id: str,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.recall(_scope(ident, investigation_id)).to_dict(),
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
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: {
                "investigation_id": investigation_id,
                "ruled_out": repo.what_have_we_ruled_out(
                    _scope(ident, investigation_id)
                ),
            },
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
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: {
                "investigation_id": investigation_id,
                "claim": claim,
                "provenance": repo.provenance_for(
                    _scope(ident, investigation_id), claim
                ),
            },
        )

    # -- 8. remember --------------------------------------------------------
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
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.record_memory(
                _ns_scope(ident, namespace, thread_id),
                content=text,
                kind=kind,
                tags=tags,
            ),
        )

    # -- 9. recall ----------------------------------------------------------
    @mcp.tool(
        name="recall",
        description=(
            "Retrieve active memories scoped to this namespace/thread. Call at "
            "the start of a session to reload context, or mid-session to recall "
            "what is known about a topic. Returns the newest memories first."
        ),
    )
    def recall(
        query: str | None = None,
        namespace: str = "default",
        thread_id: str = "default",
        kind: str | None = None,
        top_k: int = 10,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: {
                "namespace": namespace,
                "thread_id": thread_id,
                "memories": repo.recall_memories(
                    _ns_scope(ident, namespace, thread_id),
                    query=query,
                    kind=kind,
                    limit=top_k,
                ),
            },
        )

    # -- 10. forget ---------------------------------------------------------
    @mcp.tool(
        name="forget",
        description=(
            "Soft-delete a memory by id: mark it forgotten and redact its content. "
            "The structural record stays (audit trail) but it will no longer be "
            "returned by `recall`."
        ),
    )
    def forget(
        memory_id: str,
        namespace: str = "default",
        thread_id: str = "default",
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.forget_memory(
                _ns_scope(ident, namespace, thread_id),
                memory_id=memory_id,
            ),
        )

    # -- 11. recall_latest --------------------------------------------------
    @mcp.tool(
        name="recall_latest",
        description=(
            "Recall the most recently active memory namespace/thread. Use this "
            "when you don't know the thread_id — it surfaces the freshest context."
        ),
    )
    def recall_latest(
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)

        def _work(ident: Identity) -> dict[str, Any]:
            summaries = repo.list_memories(
                tenant=ident.tenant,
                user_id=ident.user,
            )
            if not summaries:
                return {"namespace": None, "thread_id": None, "memories": []}
            latest = summaries[0]
            return {
                "namespace": latest["namespace"],
                "thread_id": latest["thread_id"],
                "memories": repo.recall_memories(
                    _ns_scope(ident, latest["namespace"], latest["thread_id"]),
                    limit=10,
                ),
            }

        return _guard(resolver, key, _work)

    # -- 12. list_my_memory -------------------------------------------------
    @mcp.tool(
        name="list_my_memory",
        description=(
            "List the memory namespaces and threads you have access to, with "
            "counts and last activity. Use this to discover where to `recall`."
        ),
    )
    def list_my_memory(
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: {
                "summaries": repo.list_memories(
                    tenant=ident.tenant,
                    user_id=ident.user,
                ),
            },
        )

    # -- 13. search_memory --------------------------------------------------
    @mcp.tool(
        name="search_memory",
        description=(
            "Semantic search across the AGENT'S OWN memory index (not the document "
            "corpus). Use this to find prior reasoning, preferences, facts, or "
            "decisions that relate to the current question. Returns an honest "
            "degraded flag if the RAGFlow index is not configured or unreachable."
        ),
    )
    def search_memory(
        query: str,
        top_k: int = 3,
        threshold: float = 0.0,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        return _guard(
            resolver,
            key,
            lambda ident: repo.search_index(
                ident.tenant,
                query,
                top_k=top_k,
                threshold=threshold,
            ),
        )

    # -- 14. search_corpus (thin proxy to RAGFlow artifact retrieval) -------
    @mcp.tool(
        name="search_corpus",
        description=(
            "Search the document/artifact corpus for passages relevant to a query. "
            "This is a thin proxy to RAGFlow's own retrieval (port 9380); pass a "
            "RAGFlow dataset_id to scope the search. If RAGFlow is not configured, "
            "it falls back to a small mock response so the tool contract stays "
            "stable. Results are tagged with source='ragflow_corpus'."
        ),
    )
    def search_corpus(
        query: str,
        top_k: int = 3,
        dataset_id: str | None = None,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        key = api_key or os.environ.get(API_KEY_ENV)
        ragflow_key = os.environ.get("RAGFLOW_API_KEY")
        ragflow_base = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380")

        def _work(ident: Identity) -> dict[str, Any]:
            if not ragflow_key or not dataset_id:
                # Degraded / unconfigured: return the stable mock contract.
                n = max(0, min(int(top_k), 5))
                return {
                    "query": query,
                    "source": "mock",
                    "results": [
                        {
                            "rank": i + 1,
                            "source_ref": f"MOCK-DOC-{i + 1}",
                            "snippet": (
                                f"[mock result {i + 1}] passage relevant to {query!r} "
                                "(real RAGFlow retrieval is deferred to P2)"
                            ),
                            "score": round(0.9 - i * 0.1, 3),
                        }
                        for i in range(n)
                    ],
                }

            try:
                import httpx
                resp = httpx.post(
                    f"{ragflow_base}/api/v1/retrieval",
                    headers={"Authorization": f"Bearer {ragflow_key}"},
                    json={
                        "dataset_ids": [dataset_id],
                        "question": query,
                        "page_size": top_k,
                        "similarity_threshold": 0.0,
                    },
                    timeout=60,
                )
                resp.raise_for_status()
                data = resp.json().get("data") or {}
                chunks = data.get("chunks") or []
                return {
                    "query": query,
                    "source": "ragflow_corpus",
                    "results": [
                        {
                            "rank": i + 1,
                            "source_ref": c.get("document_keyword") or c.get("docnm_kwd", ""),
                            "snippet": (c.get("content") or "")[:400],
                            "score": c.get("similarity", 0.0),
                        }
                        for i, c in enumerate(chunks[:top_k])
                    ],
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "query": query,
                    "source": "ragflow_corpus",
                    "degraded": True,
                    "reason": f"ragflow_retrieval_failed: {type(exc).__name__}: {exc}",
                    "results": [],
                }

        return _guard(resolver, key, _work)

    return mcp


def main() -> None:
    """Entrypoint: build the server from env and run it over stdio."""
    # resolve_dsn raises a clear RuntimeError if AGENTS_MEMORY_DSN is unset,
    # rather than failing obscurely later.
    resolve_dsn(APP_DSN_ENV)
    server = build_server()
    server.run()


__all__ = [
    "API_KEY_ENV",
    "TOOL_ORDER",
    "KeyResolver",
    "MemoryStoreUnavailable",
    "build_server",
    "main",
]
