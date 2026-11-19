"""Team-admin routes moved from :mod:`app`: ``/teams``, members, role, remove, retention."""

from __future__ import annotations

import logging
from typing import Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from extensions.memory import db, retention, teams
from extensions.memory.errors import MemoryError as MemoryDomainError
from extensions.memory.errors import MemoryErrorCode
from extensions.memory.repo import MemoryRepo

from .app_routes_keys import _TEAM_NOT_FOUND_DETAIL

logger = logging.getLogger("langchain_agent.app")


class CreateTeamRequest(BaseModel):
    """Optional metadata when creating a team (M2)."""

    display_name: str | None = Field(
        default=None,
        max_length=256,
        description="Human-readable team name; the team id is generated.",
    )


class ChangeRoleRequest(BaseModel):
    """A membership role change (M2): the new role for one team member."""

    role: str = Field(
        ...,
        description="The new role: 'owner' or 'member'.",
    )


class AddTeamMemberRequest(BaseModel):
    """A direct team membership grant for an authenticated team owner."""

    user_id: str = Field(
        ...,
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._@-]*$",
        description="GoTrue sub using the same safe identity characters as the CLI.",
    )
    role: Literal["owner", "member"] = "member"


class SetTeamRetentionRequest(BaseModel):
    """Retention policy written by an authenticated team owner."""

    days: int = Field(..., ge=1, description="Positive retention window in days.")
    document_days: int | None = Field(
        None, ge=1, description="Opt team documents into purging; omitted keeps documents."
    )


def _team_owner_or_404(conn: sa.Connection, *, team: str, sub: str) -> None:
    """Owner gate for the M2 team-admin routes: the caller must hold an owner
    membership for ``team``. An unknown team, a non-membership, and a
    non-owner caller are deliberately indistinguishable — the same 404
    envelope, so the routes never leak team existence (design §4.3, T2).
    """
    row = conn.execute(
        sa.text(
            f"SELECT role FROM {db.SCHEMA}.memberships "
            "WHERE tenant = :tenant AND user_id = :user_id"
        ),
        {"tenant": team, "user_id": sub},
    ).first()
    if row is None or row.role != "owner":
        raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL)


# One 409 detail for both last-owner refusals (remove / demote). It never
# names the team beyond the request path — a role conflict on a team the
# caller demonstrably belongs to is fine to distinguish (unlike existence).
_LAST_OWNER_DETAIL = "cannot remove or demote the team's last owner"


def create_router(*, engine, index, personal_identity) -> APIRouter:
    """Build the team router over the injected engine/index factories and auth dependency."""
    _db_engine = engine
    require_personal_identity = personal_identity
    router = APIRouter()

    # ------------------------------------------------------------------ #
    # M2: self-serve team admin + invites (design §4.2/§4.3)             #
    # Every route binds require_personal_identity: personal keys/JWT     #
    # only; team keys get the 403 gate. Owner-only routes fail closed through        #
    # _team_owner_or_404; invite responses fail closed through the ONE    #
    # closed teams.InviteNotFoundError → the team-not-found envelope.     #
    # ------------------------------------------------------------------ #

    @router.post("/teams")
    def create_team(body: CreateTeamRequest, auth=Depends(require_personal_identity)) -> dict:
        """Create a team; the caller becomes its first owner (M2)."""
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                team = teams.create_team(conn, display_name=body.display_name, created_by=sub)
                conn.commit()
        except RuntimeError as exc:
            logger.error("create-team: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("create-team: failed to create team")
            raise HTTPException(status_code=500, detail="failed to create team") from exc

        return {
            "team": team["tenant"],
            "display_name": team["display_name"],
            "created_by": team["created_by"],
        }

    @router.get("/teams")
    def list_my_teams(auth=Depends(require_personal_identity)) -> dict:
        """List only teams where the authenticated user has a membership."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                rows = teams.list_teams_for_user(conn, principal.user_id)
        except RuntimeError as exc:
            logger.error("list-teams: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("list-teams: failed to list memberships")
            raise HTTPException(status_code=500, detail="failed to list teams") from exc
        return {"teams": rows}

    @router.get("/teams/{tenant}/members")
    def list_team_members(tenant: str, auth=Depends(require_personal_identity)) -> dict:
        """List members only to a current team member; outsiders get closed 404."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                teams.assert_membership(conn, team=tenant, user_id=principal.user_id)
                rows = teams.list_members(conn, tenant)
        except MemoryDomainError as exc:
            if exc.code is not MemoryErrorCode.NOT_FOUND:
                raise
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except teams.TeamNotFoundError as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except RuntimeError as exc:
            logger.error("list-team-members: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("list-team-members: failed to list members")
            raise HTTPException(status_code=500, detail="failed to list team members") from exc
        return {"members": rows}

    @router.post("/teams/{tenant}/members")
    def add_team_member(
        tenant: str,
        body: AddTeamMemberRequest,
        auth=Depends(require_personal_identity),
    ) -> dict:
        """Grant a membership only when the authenticated caller owns the team."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=principal.user_id)
                result = teams.add_member(
                    conn,
                    team=tenant,
                    user_id=body.user_id,
                    role=body.role,
                    created_by=principal.user_id,
                )
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipExistsError as exc:
            raise HTTPException(status_code=409, detail="member already exists") from exc
        except teams.TeamNotFoundError as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except teams.UserNotFoundError as exc:
            raise HTTPException(status_code=404, detail="account not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            logger.error("add-team-member: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("add-team-member: failed to add member")
            raise HTTPException(status_code=500, detail="failed to add team member") from exc
        return {"team": result["tenant"], "user_id": result["user_id"], "role": result["role"]}

    @router.post("/teams/{tenant}/members/{sub}/role")
    def change_member_role(
        tenant: str, sub: str, body: ChangeRoleRequest, auth=Depends(require_personal_identity)
    ) -> dict:
        """Change one member's role — owner-only (M2).

        The last-owner demote is a distinguishable 409 (a role conflict on a
        team the caller demonstrably belongs to — not an existence leak); a
        non-member target is a plain member-not-found 404.
        """
        principal, _claims = auth
        caller = principal.user_id
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=caller)
                result = teams.change_role(
                    conn, team=tenant, user_id=sub, role=body.role, actor=caller
                )
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipNotFoundError as exc:
            raise HTTPException(status_code=404, detail="member not found") from exc
        except teams.LastOwnerError as exc:
            raise HTTPException(status_code=409, detail=_LAST_OWNER_DETAIL) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            logger.error("change-role: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("change-role: failed to change role")
            raise HTTPException(status_code=500, detail="failed to change role") from exc

        return {
            "team": result["tenant"],
            "user_id": result["user_id"],
            "role": result["role"],
        }

    @router.delete("/teams/{tenant}/members/{sub}")
    def remove_member(tenant: str, sub: str, auth=Depends(require_personal_identity)) -> dict:
        """Remove one member — owner-only (M2); the last-owner guard is a 409."""
        principal, _claims = auth
        caller = principal.user_id
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=caller)
                teams.remove_member(conn, team=tenant, user_id=sub, actor=caller)
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipNotFoundError as exc:
            raise HTTPException(status_code=404, detail="member not found") from exc
        except teams.LastOwnerError as exc:
            raise HTTPException(status_code=409, detail=_LAST_OWNER_DETAIL) from exc
        except RuntimeError as exc:
            logger.error("remove-member: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("remove-member: failed to remove member")
            raise HTTPException(status_code=500, detail="failed to remove member") from exc

        return {"removed": True}

    @router.get("/teams/{tenant}/retention")
    def get_team_retention(tenant: str, auth=Depends(require_personal_identity)) -> dict:
        """Read the retention policy of a team the caller belongs to."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                return retention.get_team_retention(conn, team=tenant, actor=principal.user_id)
        except MemoryDomainError as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @router.post("/teams/{tenant}/retention")
    def set_team_retention(
        tenant: str,
        body: SetTeamRetentionRequest,
        auth=Depends(require_personal_identity),
    ) -> dict:
        """Set the retention policy for a team the caller owns.

        The actor always comes from the verified principal; client-supplied
        audit identities are never accepted on this remote control-plane API.
        """
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                policy = retention.set_team_retention(
                    conn,
                    team=tenant,
                    days=body.days,
                    actor=principal.user_id,
                    document_days=body.document_days,
                )
                conn.commit()
        except retention.TeamRetentionNotFound as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except MemoryDomainError as exc:
            raise HTTPException(status_code=400, detail=exc.detail.message) from exc
        except RuntimeError as exc:
            logger.error("set-team-retention: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("set-team-retention: failed to set policy")
            raise HTTPException(status_code=500, detail="failed to set retention policy") from exc
        return policy

    @router.post("/teams/{tenant}/retention/enforce")
    def enforce_team_retention(
        tenant: str,
        auth=Depends(require_personal_identity),
    ) -> dict:
        """Enforce retention for an owned team through the authenticated API."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=principal.user_id)
            idx = index()
            attach = getattr(idx, "attach_bindings", None)
            if attach:  # resolve the team's dataset by its stored id (0012)
                attach(MemoryRepo(engine=_db_engine()))
            summary = retention.enforce_team_retention(
                _db_engine(),
                idx,
                team=tenant,
                actor=principal.user_id,
                dry_run=False,
            )
        except HTTPException:
            raise
        except MemoryDomainError as exc:
            raise HTTPException(status_code=400, detail=exc.detail.message) from exc
        except RuntimeError as exc:
            logger.error("enforce-team-retention: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("enforce-team-retention: failed to enforce policy")
            raise HTTPException(status_code=500, detail="failed to enforce retention") from exc
        return summary

    return router
