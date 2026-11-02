"""Small browser-management routes over existing team and retention contracts."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from extensions.memory import retention, teams
from extensions.memory.errors import MemoryError


class RetentionRequest(BaseModel):
    days: int = Field(gt=0)


def create_router(engine_factory, principal_dependency) -> APIRouter:
    router = APIRouter()

    @router.get("/teams/{tenant}/members")
    def members(tenant: str, auth=Depends(principal_dependency)):
        principal, _ = auth
        try:
            with engine_factory().connect() as conn:
                teams.assert_membership(conn, team=tenant, user_id=principal.user_id)
                return {"team": tenant, "members": teams.list_members(conn, tenant)}
        except (MemoryError, teams.TeamNotFoundError) as exc:
            raise HTTPException(status_code=404, detail="team not found") from exc

    @router.get("/teams/{tenant}/retention")
    def policy(tenant: str, auth=Depends(principal_dependency)):
        principal, _ = auth
        try:
            with engine_factory().connect() as conn:
                return retention.get_team_retention(conn, team=tenant, actor=principal.user_id)
        except MemoryError as exc:
            raise HTTPException(status_code=404, detail="team not found") from exc

    @router.put("/teams/{tenant}/retention")
    def set_policy(tenant: str, body: RetentionRequest, auth=Depends(principal_dependency)):
        principal, _ = auth
        try:
            with engine_factory().begin() as conn:
                return retention.set_team_retention(conn, team=tenant, days=body.days, actor=principal.user_id)
        except (MemoryError, retention.TeamRetentionNotFound, ValueError) as exc:
            raise HTTPException(status_code=404, detail="team not found") from exc

    return router
