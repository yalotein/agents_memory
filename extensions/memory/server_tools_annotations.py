"""MCP tools 20-22: document annotations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from extensions.auth.apikey import Identity

from . import annotations as document_annotations
from .errors import MemoryError, MemoryErrorCode
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
)
from .server_tools_documents import _corpus_gate, _view

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the annotations tools on ``mcp`` (order is load-bearing)."""

    # -- 20-22. document annotations ----------------------------------------
    @mcp.tool(
        name="create_annotation",
        description=(
            "Use when the analyst highlights or comments on a document: pass document_id, the "
            "verbatim quote and/or a body. locator: optional; a 1-based page, normalized page "
            "rectangles, or zero-based text offsets used as hints. Always pass the verbatim "
            "quote; the viewer anchors by quote first. visibility defaults to "
            "team in a team workspace, else private. Writes only after the document is "
            "confirmed. "
            + SCOPE_SENTENCE
        ),
    )
    def create_annotation(
        document_id: str,
        quote: str | None = None,
        body: str | None = None,
        locator: dict[str, Any] | None = None,
        visibility: Literal["private", "team"] | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            index = _view(deps.index, ident.tenant, write=True)
            ds = index.find_dataset(ident.tenant)  # read-only: never creates a dataset
            if ds is None:
                raise MemoryError(
                    "workspace has no documents",
                    code=MemoryErrorCode.NOT_FOUND,
                    details={"reason": "workspace has no documents"},
                )
            exists = index.document_exists(ds, document_id)
            if exists is None:
                return {
                    "degraded": True,
                    "reason": "ragflow_unavailable: document could not be verified",
                }
            if not exists:
                raise MemoryError(
                    "document not found",
                    code=MemoryErrorCode.NOT_FOUND,
                    details={"object": "document"},
                )
            with deps.repo._begin() as conn:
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
            + SCOPE_SENTENCE
        ),
    )
    def list_annotations(
        document_id: str | None = None,
        limit: int = 50,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._connect() as conn:
                return document_annotations.list_annotations(
                    conn,
                    ident,
                    document_id=document_id,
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
            "delete team-visible annotations; this is audited. "
            + SCOPE_SENTENCE
        ),
    )
    def delete_annotation(
        annotation_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return document_annotations.delete_annotation(
                    conn, ident, annotation_id=annotation_id
                )

        return deps.guard(
            _work,
            workspace_id=workspace_id,
        )
