"""Invite routes under ``/am/v1``: create, list, revoke, accept and decline (P4-6)."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request, Response

from agents_memory.memory import db, rls, team_invites, teams
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

from .app_routes_keys import PERSONAL
from .app_routes_teams import (
    AccountRef,
    require_owner,
    resolve_account,
    send_invite_mail,
    team_connect,
)


def _decided_otherwise(conn: sa.Connection, invite_id: str, user_id: str, accept: bool) -> bool:
    """True when the caller's own invite already holds the opposite decision."""
    try:
        invite_uuid = uuid.UUID(invite_id)
    except ValueError:
        return False
    return (
        conn.execute(
            sa.text(
                f"SELECT 1 FROM {db.SCHEMA}.team_invites WHERE id = :id AND invitee_sub = :u AND status = :s"
            ),
            {"id": invite_uuid, "u": user_id, "s": "declined" if accept else "accepted"},
        ).first()
        is not None
    )


def create_router(*, engine, personal_identity) -> APIRouter:
    """Build the invite router over the injected engine factory and auth dependency."""
    router = APIRouter()

    @router.post("/teams/{team_id}/invites", status_code=201, openapi_extra=PERSONAL)
    def create_invite(
        team_id: str,
        body: AccountRef,
        request: Request,
        response: Response,
        auth=Depends(personal_identity),
    ) -> dict:
        """Invite an account by email or id (owner); mails the invitee when mail is configured.

        The mail rate limit is checked before the invite commits, so a 429 leaves no invite.
        """
        owner = auth[0].user_id
        with team_connect(engine(), team_id, owner) as conn:
            require_owner(conn, team_id, owner)
            user_id, email, _created = resolve_account(conn, body)
            invite = teams.create_invite(
                conn, team=team_id, invitee_sub=user_id, role=body.role, invited_by=owner
            )
            expires_at = conn.execute(
                sa.text(f"SELECT expires_at FROM {db.SCHEMA}.team_invites WHERE id = :id"),
                {"id": uuid.UUID(invite["invite_id"])},
            ).scalar_one()
            mail_sent = send_invite_mail(conn, request, email=email, team_id=team_id, owner=owner)
            conn.commit()
        response.headers["Location"] = f"/am/v1/invites/{invite['invite_id']}"
        return {
            "invite_id": invite["invite_id"],
            "team_id": team_id,
            "user_id": user_id,
            "role": body.role,
            "expires_at": expires_at.isoformat(),
            "mail_sent": mail_sent,
        }

    @router.get("/teams/{team_id}/invites", openapi_extra=PERSONAL)
    def list_team_invites(team_id: str, auth=Depends(personal_identity)) -> dict:
        """The team's open invites (owner); each carries the invitee's ``email``."""
        with team_connect(engine(), team_id, auth[0].user_id) as conn:
            require_owner(conn, team_id, auth[0].user_id)
            return {
                "invites": team_invites.list_team_invites(
                    conn, team_id=team_id, actor=auth[0].user_id
                )
            }

    @router.get("/invites", openapi_extra=PERSONAL)
    def list_my_invites(auth=Depends(personal_identity)) -> dict:
        """The caller's pending, unexpired invites; each carries the inviter's ``invited_by_email``."""
        with rls.connect(engine(), tenant=auth[0].tenant_id, user=auth[0].user_id) as conn:
            rows = team_invites.list_invites_for_user(conn, user_id=auth[0].user_id)
        keys = (
            "invite_id",
            "team_id",
            "team_name",
            "role",
            "invited_by",
            "invited_by_email",
            "expires_at",
        )
        return {"invites": [{k: row[k] for k in keys} for row in rows]}

    @router.delete("/teams/{team_id}/invites/{invite_id}", status_code=204, openapi_extra=PERSONAL)
    def revoke_invite(team_id: str, invite_id: str, auth=Depends(personal_identity)):
        """Revoke an open invite (owner)."""
        with team_connect(engine(), team_id, auth[0].user_id) as conn:
            require_owner(conn, team_id, auth[0].user_id)
            teams.revoke_invite(conn, invite_id=invite_id, actor_sub=auth[0].user_id, team=team_id)
            conn.commit()
        return Response(status_code=204)

    def _respond(invite_id: str, accept: bool, auth: tuple) -> dict:
        """Same decision again: 200 and the same body; the opposite decision: 409 ``CONFLICT``."""
        user_id = auth[0].user_id
        try:
            with rls.connect(engine(), tenant=user_id, user=user_id) as conn:
                result = teams.respond_invite(
                    conn, invite_id=invite_id, responder_sub=user_id, accept=accept
                )
                conn.commit()
        except team_invites.InviteNotFoundError:
            with rls.connect(engine(), tenant=user_id, user=user_id) as conn:
                if _decided_otherwise(conn, invite_id, user_id, accept):
                    raise MemoryError(code=MemoryErrorCode.CONFLICT) from None
            raise
        return {
            "invite_id": result["invite_id"],
            "team_id": result["tenant"],
            "status": result["status"],
        }

    @router.post("/invites/{invite_id}/accept", openapi_extra=PERSONAL)
    def accept_invite(invite_id: str, auth=Depends(personal_identity)) -> dict:
        """Accept an invite (the invitee only)."""
        return _respond(invite_id, True, auth)

    @router.post("/invites/{invite_id}/decline", openapi_extra=PERSONAL)
    def decline_invite(invite_id: str, auth=Depends(personal_identity)) -> dict:
        """Decline an invite (the invitee only)."""
        return _respond(invite_id, False, auth)

    return router
