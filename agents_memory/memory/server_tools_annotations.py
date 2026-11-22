"""MCP tools 20-22: document annotations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from agents_memory.auth.apikey import Identity

from . import annotations as document_annotations
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
)
from .server_tools_documents import (
    DATASET_SENTENCE,
    _check_dataset,
    _corpus_gate,
    _locate_document,
    _search_dataset_ids,
    _view,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the annotations tools on ``mcp`` (order is load-bearing)."""

    # -- 20-22. document annotations ----------------------------------------
    @mcp.tool(
        name="create_annotation",
        description=(
            "Use when highlighting or commenting on a document: pass document_id, the verbatim "
            "quote and/or a body. locator (optional): page, page rectangles or text offsets as "
            "hints; the viewer anchors by quote. visibility: team in a team workspace, else "
            "private. Checks the document exists first. " + DATASET_SENTENCE + SCOPE_SENTENCE
        ),
    )
    def create_annotation(
        document_id: str,
        quote: str | None = None,
        body: str | None = None,
        locator: dict[str, Any] | None = None,
        visibility: Literal["private", "team"] | None = None,
        dataset_id: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            _check_dataset(deps, ident, dataset_id)
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            index = _view(deps.index, ident.tenant, write=True, user=ident.user)
            # Read-only: never creates a dataset; the document must be confirmed before the write.
            ds = _locate_document(
                index, _search_dataset_ids(deps, ident, dataset_id, index=index), document_id
            )
            if ds is None:
                return {
                    "degraded": True,
                    "reason": "ragflow_unavailable: document could not be verified",
                }
            with deps.repo._begin(tenant=ident.tenant, user=ident.user) as conn:
                saved = document_annotations.create_annotation(
                    conn,
                    ident,
                    dataset_id=ds,
                    document_id=document_id,
                    quote=quote,
                    body=body,
                    locator=locator,
                    visibility=visibility,
                )
            return saved

        return deps.guard(
            _work,
            workspace_id=workspace_id,
        )

    @mcp.tool(
        name="list_annotations",
        description=(
            "Use when reviewing comments on documents: lists team-visible annotations plus your "
            "private ones, for one document_id or all. Works while document search is down. "
            + DATASET_SENTENCE
            + SCOPE_SENTENCE
        ),
    )
    def list_annotations(
        document_id: str | None = None,
        dataset_id: str | None = None,
        limit: int = 50,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            _check_dataset(deps, ident, dataset_id)
            with deps.repo._connect(tenant=ident.tenant, user=ident.user) as conn:
                return document_annotations.list_annotations(
                    conn,
                    ident,
                    document_id=document_id,
                    dataset_id=dataset_id,
                    limit=limit,
                )

        return deps.guard(
            _work,
            workspace_id=workspace_id,
        )

    @mcp.tool(
        name="delete_annotation",
        description=(
            "Irreversible. Use when an annotation you created should be removed. Team owners may "
            "delete team-visible annotations; this is audited. " + SCOPE_SENTENCE
        ),
    )
    def delete_annotation(
        annotation_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin(tenant=ident.tenant, user=ident.user) as conn:
                return document_annotations.delete_annotation(
                    conn, ident, annotation_id=annotation_id
                )

        return deps.guard(
            _work,
            workspace_id=workspace_id,
        )
