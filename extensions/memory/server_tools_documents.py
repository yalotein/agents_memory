"""MCP tools 16-19: corpus file ingest and ``search_corpus`` (thin RAGFlow layer)."""

from __future__ import annotations

import base64
import binascii
from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from .errors import ValidationError
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

# Corpus tools resolve their dataset server-side from the authenticated
# identity (``index.ensure_dataset(tenant)``); there is deliberately no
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
            "Use when a file should become searchable: uploads it to the workspace documents, "
            "unparsed. Pass text as content, or binary files (PDF, DOCX) as content_base64; the "
            "filename suffix selects the parser. Follow with corpus_parse. "
            + SCOPE_SENTENCE
        ),
    )
    def corpus_upload(
        filename: str,
        content: str | None = None,
        content_base64: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not filename or not filename.strip():
                raise ValidationError("filename must not be empty")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"filename": filename, "degraded": True, "reason": degraded}
            ds_id = deps.index.ensure_dataset(ident.tenant)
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

        return deps.guard(_work, workspace_id)

    # -- 17. corpus_parse (trigger parse + bounded poll) ---------------------
    @mcp.tool(
        name="corpus_parse",
        description=(
            "Use when a document from corpus_upload should become searchable chunks. Waits up to about "
            "30 seconds and reports the run status: DONE (searchable), FAIL (see progress_msg, "
            "fix and call again) or RUNNING (check later with corpus_documents). "
            + SCOPE_SENTENCE
        ),
    )
    def corpus_parse(
        document_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not document_id or not document_id.strip():
                raise ValidationError("document_id must not be empty")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"document_id": document_id, "degraded": True, "reason": degraded}
            ds_id = deps.index.ensure_dataset(ident.tenant)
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

        return deps.guard(_work, workspace_id)

    # -- 18. corpus_documents (list + parse status) --------------------------
    @mcp.tool(
        name="corpus_documents",
        description=(
            "Use when you need a document_id or want to check parse progress: lists workspace "
            "documents with run status (UNSTART, RUNNING, DONE, FAIL, CANCEL) and chunk counts. "
            + SCOPE_SENTENCE
        ),
    )
    def corpus_documents(
        page: int = 1,
        page_size: int = 30,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if page < 1 or page_size < 1:
                raise ValidationError("page and page_size must be >= 1")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            ds_id = deps.index.ensure_dataset(ident.tenant)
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

        return deps.guard(_work, workspace_id)

    # -- 19. search_corpus (thin proxy to RAGFlow artifact retrieval) -------
    @mcp.tool(
        name="search_corpus",
        description=(
            "Use when the answer may be in the workspace documents: returns ranked passages with "
            "source_ref (file name), document_id, snippet and score. When document search is "
            "unavailable the results are empty with a warning, never invented. "
            + SCOPE_SENTENCE
        ),
    )
    def search_corpus(
        query: str,
        top_k: int = 3,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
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
            ds_id = deps.index.ensure_dataset(ident.tenant)
            if ds_id is None:
                return {"query": query, **_corpus_dataset_unavailable(), "results": []}
            found = deps.index.search_corpus(ident.tenant, query, top_k=top_k)
            if found.get("degraded"):
                return {
                    "query": query,
                    "source": "ragflow_corpus",
                    "degraded": True,
                    "reason": found.get("reason", "ragflow_corpus_retrieval_failed"),
                    "results": [],
                }
            # Corpus documents are NOT scoped memory — they honestly carry no
            # namespace / thread_id — but each hit resolves through
            # `corpus_documents` by its document_id and dataset_id.
            return {
                "query": query,
                "source": "ragflow_corpus",
                "results": [
                    {
                        "rank": i + 1,
                        "source_ref": h["source_ref"],
                        "document_id": h["document_id"],
                        "dataset_id": h["dataset_id"],
                        "snippet": h["content"][:400],
                        "score": h["score"],
                    }
                    for i, h in enumerate(found["results"])
                ],
            }

        return deps.guard(_work, workspace_id)
