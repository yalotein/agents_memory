"""MCP tools 20-22: document annotations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from extensions.auth.apikey import Identity

from . import annotations as document_annotations
from .errors import MemoryError, MemoryErrorCode
from .server_auth import (
    ToolDeps,
    _guard,
)
from .server_tools_documents import _corpus_gate

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the annotations tools on ``mcp`` (order is load-bearing)."""

    # -- 20-22. document annotations ----------------------------------------
    @mcp.tool(
        name="create_annotation",
        description=(
            "Save a document highlight/comment in the selected workspace. "
            "Provide document_id, a verbatim selected quote and/or body, and an "
            "optional JSON locator (1-based page; zero-based half-open character "
            "offsets into extracted text; normalized page rectangles). Visibility "
            "defaults to team in a team workspace and private in a personal "
            "workspace; team annotations are visible to members, private ones "
            "only to their author. dataset_id, when supplied, must match the "
            "workspace's server-bound corpus dataset. RAGFlow must confirm the "
            "document exists; when it cannot, nothing is written."
        ),
    )
    def create_annotation(
        document_id: str,
        quote: str | None = None,
        body: str | None = None,
        locator: dict[str, Any] | None = None,
        visibility: Literal["private", "team"] | None = None,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            degraded = _corpus_gate(deps.index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            ds = deps.index.find_dataset(ident.tenant)  # read-only: never creates a dataset
            if ds is None:
                raise MemoryError(
                    "workspace has no documents",
                    code=MemoryErrorCode.NOT_FOUND,
                    details={"reason": "workspace has no documents"},
                )
            requested = dataset_id.strip() if dataset_id else ""
            if requested and requested != ds:
                raise MemoryError(
                    "corpus dataset is not bound to this identity",
                    code=MemoryErrorCode.NOT_FOUND,
                    details={"dataset_id": requested},
                )
            exists = deps.index.document_exists(ds, document_id)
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

        return _guard(
            deps.resolver,
            _work,
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    @mcp.tool(
        name="list_annotations",
        description=(
            "List annotations in the selected workspace, for one document when "
            "document_id is given, otherwise all of them. Returns team-visible "
            "annotations plus your own private annotations; it never returns "
            "another member's private annotations. Reads Postgres only, so it "
            "works while RAGFlow is down. dataset_id, when supplied, must match "
            "the workspace's bound dataset."
        ),
    )
    def list_annotations(
        document_id: str | None = None,
        dataset_id: str | None = None,
        limit: int = 100,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            requested = dataset_id.strip() if dataset_id else ""
            if requested and requested != deps.repo.bound_dataset_id(ident.tenant):
                raise MemoryError(
                    "corpus dataset is not bound to this identity",
                    code=MemoryErrorCode.NOT_FOUND,
                    details={"dataset_id": requested},
                )
            with deps.repo._connect() as conn:
                return document_annotations.list_annotations(
                    conn,
                    ident,
                    document_id=document_id,
                    limit=limit,
                )

        return _guard(
            deps.resolver,
            _work,
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    @mcp.tool(
        name="delete_annotation",
        description=(
            "Delete an annotation you created in the selected workspace. Even a "
            "team owner cannot delete another member's annotation through this tool."
        ),
    )
    def delete_annotation(
        annotation_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return document_annotations.delete_annotation(
                    conn, ident, annotation_id=annotation_id
                )

        return _guard(
            deps.resolver,
            _work,
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )
