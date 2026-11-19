"""MCP tools 16-19: corpus file ingest and ``search_corpus`` (thin RAGFlow layer)."""

from __future__ import annotations

import base64
import binascii
import os
from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from .errors import MemoryError, MemoryErrorCode, ValidationError
from .server_auth import (
    ToolDeps,
    _guard,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

# Corpus tools resolve their dataset server-side from the authenticated
# identity (see ``_corpus_bound_dataset``); there is deliberately no
# env-configured corpus dataset — a fixed default would bypass per-tenant
# binding under the server's RAGFLOW_API_KEY.

# ---------------------------------------------------------------------------
# Corpus file-ingest helpers (option (b) — thin layer over the RagflowIndex
# seam; the degraded-envelope contract mirrors search_corpus exactly).
# ---------------------------------------------------------------------------


def _corpus_gate(index: Any) -> str | None:
    """Unconfigured-index check shared by the corpus tools.

    Returns the honest degraded reason, or ``None`` when the index is live.
    A caller must be able to trust that a non-degraded corpus result is real
    retrieval/ingest against RAGFlow — never fabricated placeholder data.
    """
    if index is None or getattr(index, "is_noop", False):
        return "ragflow_not_configured: set RAGFLOW_API_KEY to use the real corpus"
    return None


def _corpus_bound_dataset(index: Any, identity: Identity, explicit: str | None) -> str | None:
    """Resolve the corpus dataset server-side from the authenticated identity.

    Follows the wedge write-through convention (``RagflowIndex.ensure_dataset``):
    the tenant's dataset is resolved — created if first seen — per identity,
    exactly the path ``upsert_memory`` takes.  A caller-supplied ``dataset_id``
    is honored only when it matches that resolved id; any other id collapses
    to the ownership-404 ``NOT_FOUND`` envelope — the same shape as a
    cross-tenant repo read — and is never probed against RAGFlow, so it leaks
    nothing about other tenants' datasets.

    Returns the bound dataset id, or ``None`` when the live index could not
    resolve it (the caller degrades honestly — that is a failure, not a
    binding violation).
    """
    bound = index.ensure_dataset(identity.tenant)
    if bound is None:
        return None
    requested = explicit.strip() if explicit else ""
    if requested and requested != bound:
        raise MemoryError(
            "corpus dataset is not bound to this identity",
            code=MemoryErrorCode.NOT_FOUND,
            details={"dataset_id": requested},
        )
    return bound


def _corpus_dataset_unavailable() -> dict[str, Any]:
    return {
        "degraded": True,
        "reason": (
            "ragflow_dataset_unavailable: the tenant corpus dataset could not "
            "be resolved (see server logs)"
        ),
    }


def _decode_file_content(*, content: str | None, content_base64: str | None) -> bytes:
    """Resolve the corpus_upload file body; bad input -> closed VALIDATION_ERROR."""
    if content is not None and content_base64 is not None:
        raise ValidationError("pass either content or content_base64, not both")
    if content is None and content_base64 is None:
        raise ValidationError("file content is required: pass content or content_base64")
    if content is not None:
        if not content:
            raise ValidationError("content must not be empty")
        return content.encode("utf-8")
    assert content_base64 is not None
    if not content_base64.strip():
        raise ValidationError("content_base64 must not be empty")
    try:
        return base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError(f"content_base64 is not valid base64: {exc}") from exc


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the documents tools on ``mcp`` (order is load-bearing)."""

    # -- 16. corpus_upload (file ingest into the RAGFlow corpus) ------------
    @mcp.tool(
        name="corpus_upload",
        description=(
            "Upload a FILE into the document corpus — the first step of "
            "upload -> parse -> chunks, so source files become retrievable "
            "through `search_corpus`. Pass the bytes either as utf-8 `content` "
            "(text/markdown/code) or as `content_base64` (binary files like "
            "PDF/DOCX — RAGFlow picks the parser from the `filename` suffix). "
            "The document lands UNPARSED (run='UNSTART'); follow with "
            "`corpus_parse`. Target dataset: resolved server-side from your "
            "identity — pass `dataset_id` only to confirm it; an id not bound "
            "to your tenant is NOT_FOUND. When RAGFlow is unconfigured or the "
            "upload fails, returns an honest degraded envelope (degraded=true "
            "+ reason), never a fabricated success."
        ),
    )
    def corpus_upload(
        filename: str,
        content: str | None = None,
        content_base64: str | None = None,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not filename or not filename.strip():
                raise ValidationError("filename must not be empty")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"filename": filename, "degraded": True, "reason": degraded}
            ds_id = _corpus_bound_dataset(deps.index, ident, dataset_id)
            if ds_id is None:
                return {"filename": filename, **_corpus_dataset_unavailable()}
            blob = _decode_file_content(content=content, content_base64=content_base64)
            doc = deps.index.upload_document(ds_id, filename.strip(), blob)
            if doc is None:
                return {
                    "filename": filename,
                    "degraded": True,
                    "reason": "ragflow_upload_failed (see server logs)",
                }
            return {"filename": filename, "dataset_id": ds_id, "document": doc}

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 17. corpus_parse (trigger parse + bounded poll) ---------------------
    @mcp.tool(
        name="corpus_parse",
        description=(
            "Parse an uploaded corpus file so it becomes chunks: triggers the "
            "RAGFlow parse task for `document_id`, then polls with a bounded "
            "loop (~30s) and reports the OBSERVED run status. run='DONE' (with "
            "chunk_count) means the file is retrievable via `search_corpus`; "
            "run='FAIL' carries progress_msg with the parser error — fix the "
            "cause and call again (re-parse is supported, a FAILED document "
            "re-runs from scratch); run='RUNNING' means the bounded poll "
            "expired — check later with `corpus_documents`. Target dataset: "
            "resolved server-side from your identity — pass `dataset_id` only "
            "to confirm it; an id not bound to your tenant is NOT_FOUND. When "
            "RAGFlow is unconfigured or unreachable, returns an honest "
            "degraded envelope, never a fake DONE."
        ),
    )
    def corpus_parse(
        document_id: str,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not document_id or not document_id.strip():
                raise ValidationError("document_id must not be empty")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"document_id": document_id, "degraded": True, "reason": degraded}
            ds_id = _corpus_bound_dataset(deps.index, ident, dataset_id)
            if ds_id is None:
                return {"document_id": document_id, **_corpus_dataset_unavailable()}
            result = deps.index.parse_document(ds_id, document_id.strip())
            if result is None:
                return {
                    "document_id": document_id,
                    "degraded": True,
                    "reason": "ragflow_parse_failed (see server logs)",
                }
            return {"dataset_id": ds_id, **result}

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 18. corpus_documents (list + parse status) --------------------------
    @mcp.tool(
        name="corpus_documents",
        description=(
            "List the documents in the corpus dataset with their parse status "
            "(run: UNSTART/RUNNING/DONE/FAIL/CANCEL) and chunk counts — the "
            "operator's view of what has been ingested and what failed. Use it "
            "to find a document_id for `corpus_parse`, or to check a parse "
            "that was still RUNNING when `corpus_parse`'s bounded poll expired. "
            "Target dataset: resolved server-side from your identity — pass "
            "`dataset_id` only to confirm it; an id not bound to your tenant "
            "is NOT_FOUND. When RAGFlow is unconfigured or unreachable, "
            "returns an honest degraded envelope with an empty document list — "
            "never fabricated entries."
        ),
    )
    def corpus_documents(
        dataset_id: str | None = None,
        page: int = 1,
        page_size: int = 30,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if page < 1 or page_size < 1:
                raise ValidationError("page and page_size must be >= 1")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            ds_id = _corpus_bound_dataset(deps.index, ident, dataset_id)
            if ds_id is None:
                return dict(_corpus_dataset_unavailable())
            result = deps.index.list_documents(ds_id, page=page, page_size=page_size)
            if result is None:
                return {
                    "dataset_id": ds_id,
                    "degraded": True,
                    "reason": "ragflow_list_failed (see server logs)",
                }
            return {"dataset_id": ds_id, **result}

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 19. search_corpus (thin proxy to RAGFlow artifact retrieval) -------
    @mcp.tool(
        name="search_corpus",
        description=(
            "Search the document/artifact corpus for passages relevant to a query. "
            "This is a thin proxy to RAGFlow's own retrieval (port 9380). The "
            "dataset is resolved server-side from your identity and scoped to "
            "it — pass `dataset_id` only to confirm it; an id not bound to "
            "your tenant is NOT_FOUND and never probed against RAGFlow. "
            "Each hit carries `rank`, `source_ref` (the corpus document's "
            "filename), `document_id` + `dataset_id` (trace it back with "
            "`corpus_documents`), `snippet`, and `score`. Corpus documents "
            "are files, not scoped memory — they carry NO namespace/thread_id. "
            "Results are tagged with source='ragflow_corpus'. If RAGFlow is "
            "not configured or the retrieval call fails, it returns an HONEST "
            "degraded envelope — degraded=true, an empty results list, and a "
            "human-readable reason — never fabricated placeholder results."
        ),
    )
    def search_corpus(
        query: str,
        top_k: int = 3,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        ragflow_key = os.environ.get("RAGFLOW_API_KEY")
        ragflow_base = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380")

        def _work(ident: Identity) -> dict[str, Any]:
            # Unconfigured: the honest degraded envelope — the same contract as
            # search_memory — never fabricated MOCK-DOC results. A caller must
            # be able to trust that a non-empty results list is real retrieval.
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"query": query, "degraded": True, "reason": degraded, "results": []}
            # The dataset is bound server-side to the authenticated identity
            # (tenant convention, same path as the wedge write-through index);
            # a caller-supplied id that does not match collapses to NOT_FOUND.
            ds_id = _corpus_bound_dataset(deps.index, ident, dataset_id)
            if ds_id is None:
                return {"query": query, **_corpus_dataset_unavailable(), "results": []}

            try:
                import httpx

                resp = httpx.post(
                    f"{ragflow_base}/api/v1/retrieval",
                    headers={"Authorization": f"Bearer {ragflow_key}"},
                    json={
                        "dataset_ids": [ds_id],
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
                            # Trace-back refs: corpus documents are NOT scoped
                            # memory — they honestly carry no namespace /
                            # thread_id — but the chunk knows its corpus
                            # document and dataset, so a hit resolves through
                            # `corpus_documents`.
                            "document_id": c.get("document_id") or c.get("doc_id", ""),
                            "dataset_id": c.get("dataset_id") or c.get("kb_id") or ds_id,
                            "snippet": (c.get("content") or "")[:400],
                            "score": c.get("similarity", 0.0),
                        }
                        for i, c in enumerate(chunks[:top_k])
                    ],
                }
            except Exception as exc:
                return {
                    "query": query,
                    "source": "ragflow_corpus",
                    "degraded": True,
                    "reason": f"ragflow_retrieval_failed: {type(exc).__name__}: {exc}",
                    "results": [],
                }

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)
