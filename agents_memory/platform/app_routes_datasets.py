"""Named document datasets of a workspace under ``/am/v1`` (P11-4, ARCH-09).

``workspace_id`` accepts ``"personal"``. Any member (personal or pinned key) lists; writes
take a personal credential (a pinned key gets ``PINNED_KEY_NOT_ALLOWED``) and, for a team,
:func:`require_owner` before the domain call (the domain re-checks the role under its lock).
Domain errors render through :mod:`.error_handlers`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from agents_memory.auth import apikey as sk_auth
from agents_memory.memory import rls
from agents_memory.memory import workspace_datasets as wd
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

from .app_routes_teams import require_owner
from .auth.live_principal import resolve_workspace_for

PERSONAL: dict = {"x-am-credentials": ["personal"]}
BOTH: dict = {"x-am-credentials": ["personal", "pinned"]}


class DatasetNameRequest(BaseModel):
    """A dataset name; trimmed and checked by the domain (1..64 characters)."""

    name: str = Field(
        ..., max_length=256, description="Dataset name, shown in Postgres-backed views only."
    )


class DeleteDatasetRequest(BaseModel):
    """Typed confirmation for deleting a dataset."""

    confirm_name: str = Field(
        ..., max_length=256, description="The dataset name, typed to confirm."
    )


def create_router(*, engine, index, principal) -> APIRouter:
    """Build the dataset router over the injected engine/index factories and auth dependency."""
    router = APIRouter()

    def _selected(auth, workspace_id: str) -> sk_auth.Identity:
        principal_, _claims = auth
        return resolve_workspace_for(
            sk_auth.Identity(tenant=principal_.tenant_id, user=principal_.user_id), workspace_id
        )

    def _owner(auth, workspace_id: str) -> sk_auth.Identity:
        """Personal credential, the selected workspace, then the owner role for a team."""
        principal_, _claims = auth
        if principal_.tenant_id != principal_.user_id:
            raise MemoryError(code=MemoryErrorCode.PINNED_KEY_NOT_ALLOWED)
        identity = _selected(auth, workspace_id)
        if identity.tenant != identity.user:
            # The selector already checked membership, so the team context is admitted.
            with rls.connect(engine(), tenant=identity.tenant, user=identity.user) as conn:
                require_owner(conn, identity.tenant, identity.user)
        return identity

    @router.get("/workspaces/{workspace_id}/datasets", openapi_extra=BOTH)
    def list_workspace_datasets(workspace_id: str, auth=Depends(principal)) -> dict:
        """Every visible dataset of the workspace, default first (any member)."""
        identity = _selected(auth, workspace_id)
        return {"workspace_id": identity.tenant, "datasets": wd.list_datasets(engine(), identity)}

    @router.post("/workspaces/{workspace_id}/datasets", status_code=201, openapi_extra=PERSONAL)
    def create_workspace_dataset(
        workspace_id: str, body: DatasetNameRequest, response: Response, auth=Depends(principal)
    ) -> dict:
        """Create a named dataset (owner); at most 20 per workspace."""
        identity = _owner(auth, workspace_id)
        out = wd.create_dataset(engine(), index(), identity, name=body.name)
        response.headers["Location"] = (
            f"/am/v1/workspaces/{out['workspace_id']}/datasets/{out['dataset_id']}"
        )
        return out

    @router.patch("/workspaces/{workspace_id}/datasets/{dataset_id}", openapi_extra=PERSONAL)
    def rename_workspace_dataset(
        workspace_id: str, dataset_id: str, body: DatasetNameRequest, auth=Depends(principal)
    ) -> dict:
        """Rename a dataset in Postgres only (owner)."""
        return wd.rename_dataset(engine(), _owner(auth, workspace_id), dataset_id, name=body.name)

    @router.delete(
        "/workspaces/{workspace_id}/datasets/{dataset_id}", status_code=204, openapi_extra=PERSONAL
    )
    def delete_workspace_dataset(
        workspace_id: str, dataset_id: str, body: DeleteDatasetRequest, auth=Depends(principal)
    ):
        """Delete a named dataset and its annotations (owner); the default is 409."""
        wd.delete_dataset(
            engine(),
            index(),
            _owner(auth, workspace_id),
            dataset_id,
            confirm_name=body.confirm_name,
        )
        return Response(status_code=204)

    return router
