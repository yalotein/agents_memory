"""MCP tools 15-18: workspace document ingest and ``search_documents`` (thin RAGFlow layer)."""

from __future__ import annotations

import base64
import binascii
from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from .errors import MemoryError, MemoryErrorCode, ValidationError
from .ragflow_index import scoped
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
    register_alias,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

# search_documents input bounds (O5-F1): top_k is an exception to D-8's 200 maximum.
SEARCH_TOP_K_MAX = 20
SEARCH_QUERY_MAX = 2000

# Corpus tools resolve their dataset server-side from the authenticated
# identity (``scoped(index, tenant).ensure_dataset(tenant)``); there is deliberately no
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


_PREPARING = {"degraded": True, "reason": "workspace_preparing"}


def _view(index: Any, workspace_id: str, *, write: bool) -> Any:
    """The workspace's own index view; ``None`` for a read while the workspace is preparing
    (a write raises ``WORKSPACE_PREPARING``)."""
    try:
        return scoped(index, workspace_id, write=write)
    except MemoryError as exc:
        if write or exc.code != MemoryErrorCode.WORKSPACE_PREPARING:
            raise
        return None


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

    # -- 15. upload_document (file ingest into the RAGFlow corpus) ----------
    @mcp.tool(
        name="upload_document",
        description=(
            "Use when a file should become searchable: uploads it to the workspace documents, "
            "unparsed. Pass text as content, or binary files (PDF, DOCX) as content_base64; the "
            "filename suffix selects the parser. Follow with parse_document. "
            + SCOPE_SENTENCE
        ),
    )
    def upload_document(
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
            index = _view(deps.index, ident.tenant, write=True)
            ds_id = index.ensure_dataset(ident.tenant)
            if ds_id is None:
                return {"filename": filename, **_corpus_dataset_unavailable()}
            blob = _decode_file_content(content=content, content_base64=content_base64)
            doc = index.upload_document(ds_id, filename.strip(), blob)
            if doc is None:
                return {
                    "filename": filename,
                    "degraded": True,
                    "reason": "ragflow_upload_failed (see server logs)",
                }
            return {"filename": filename, "dataset_id": ds_id, "document": doc}

        return deps.guard(_work, workspace_id)

    register_alias(mcp, "corpus_upload", upload_document)

    # -- 16. parse_document (trigger parse + bounded poll) -------------------
    @mcp.tool(
        name="parse_document",
        description=(
            "Use when a document from upload_document should become searchable chunks. Waits up to "
            "about 30 seconds and reports the run status: DONE (searchable), FAIL (see progress_msg, "
            "fix and call again) or RUNNING (check later with list_documents). "
            + SCOPE_SENTENCE
        ),
    )
    def parse_document(
        document_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not document_id or not document_id.strip():
                raise ValidationError("document_id must not be empty")
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"document_id": document_id, "degraded": True, "reason": degraded}
            index = _view(deps.index, ident.tenant, write=True)
            ds_id = index.ensure_dataset(ident.tenant)
            if ds_id is None:
                return {"document_id": document_id, **_corpus_dataset_unavailable()}
            result = index.parse_document(ds_id, document_id.strip())
            if result is None:
                return {
                    "document_id": document_id,
                    "degraded": True,
                    "reason": "ragflow_parse_failed (see server logs)",
                }
            return {"dataset_id": ds_id, **result}

        return deps.guard(_work, workspace_id)

    register_alias(mcp, "corpus_parse", parse_document)

    # -- 17. list_documents (list + parse status) ----------------------------
    @mcp.tool(
        name="list_documents",
        description=(
            "Use when you need a document_id or want to check parse progress: lists workspace "
            "documents with run status (UNSTART, RUNNING, DONE, FAIL, CANCEL) and chunk counts. "
            + SCOPE_SENTENCE
        ),
    )
    def list_documents(
        offset: int = 0,
        limit: int = 30,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if offset < 0 or limit < 1:
                raise ValidationError("offset must be >= 0 and limit >= 1", details={"field": "offset"})
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            index = _view(deps.index, ident.tenant, write=False)
            if index is None:
                return dict(_PREPARING)
            ds_id = index.ensure_dataset(ident.tenant)
            if ds_id is None:
                return dict(_corpus_dataset_unavailable())
            # RAGFlow pages by number: an aligned offset is one page; otherwise read up to it and slice.
            aligned = offset % limit == 0
            result = index.list_documents(
                ds_id, page=offset // limit + 1 if aligned else 1, page_size=limit if aligned else offset + limit)
            if result is not None and not aligned:
                result = {**result, "documents": result["documents"][offset:]}
            if result is None:
                return {
                    "dataset_id": ds_id,
                    "degraded": True,
                    "reason": "ragflow_list_failed (see server logs)",
                }
            return {"dataset_id": ds_id, **result}

        return deps.guard(_work, workspace_id)

    def corpus_documents(page: int = 1, page_size: int = 30, workspace_id: str | None = None) -> dict[str, Any]:
        # page < 1 or page_size < 1 maps to a negative offset or zero limit, which list_documents rejects.
        return list_documents(offset=(page - 1) * page_size, limit=page_size, workspace_id=workspace_id)

    register_alias(mcp, "corpus_documents", corpus_documents)

    # -- 18. search_documents (thin proxy to RAGFlow artifact retrieval) -----
    @mcp.tool(
        name="search_documents",
        description=(
            "Use when the answer may be in the workspace documents: returns ranked passages with "
            "source_ref (file name), document_id, snippet and score; document_ids narrows the "
            "search to those documents. When document search is unavailable the results are "
            "empty with a warning, never invented. "
            + SCOPE_SENTENCE
        ),
    )
    def search_documents(
        query: str,
        top_k: int = 5,
        document_ids: list[str] | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            # Bounds first, before any index call; rejected values are never echoed.
            q = query.strip()
            bad = [f for f, ok in (("query", 1 <= len(q) <= SEARCH_QUERY_MAX),
                                   ("top_k", 1 <= top_k <= SEARCH_TOP_K_MAX)) if not ok]
            if bad:
                raise MemoryError(code=MemoryErrorCode.VALIDATION_ERROR,
                                  details={"fields": [{"field": f, "reason": "out_of_range"} for f in bad]})
            # Unconfigured: the honest degraded envelope — the same contract as
            # search_memory — never fabricated MOCK-DOC results. A caller must
            # be able to trust that a non-empty results list is real retrieval.
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"query": query, "degraded": True, "reason": degraded, "results": []}
            # The dataset is bound server-side to the authenticated identity
            # (tenant convention, same path as the wedge write-through index);
            # a caller-supplied id that does not match collapses to NOT_FOUND.
            index = _view(deps.index, ident.tenant, write=False)
            if index is None:
                return {"query": query, **_PREPARING, "results": []}
            ds_id = index.ensure_dataset(ident.tenant)
            if ds_id is None:
                return {"query": query, **_corpus_dataset_unavailable(), "results": []}
            narrow = {"document_ids": document_ids} if document_ids else {}
            found = index.search_corpus(ident.tenant, q, top_k=top_k, **narrow)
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
            # `list_documents` by its document_id and dataset_id.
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

    def search_corpus(query: str, top_k: int = 3, workspace_id: str | None = None) -> dict[str, Any]:
        return search_documents(query=query, top_k=top_k, workspace_id=workspace_id)

    register_alias(mcp, "search_corpus", search_corpus)
