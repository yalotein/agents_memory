"""Invite routes moved from :mod:`app`: create, accept, and decline team invites."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from extensions.memory import teams

from .app_routes_teams import _team_owner_or_404, role_error


class CreateInviteRequest(BaseModel):
    """One team invite (M2): who is invited, and with which membership role."""

    invitee_sub: str = Field(
        ...,
        min_length=1,
        max_length=256,
        description="The invited user's sub (GoTrue id).",
    )
    role: str = Field(
        ...,
        description="Membership role offered: 'owner' or 'member'.",
    )


def create_router(*, engine, personal_identity) -> APIRouter:
    """Build the invite router over the injected engine factory and auth dependency."""
    _db_engine = engine
    require_personal_identity = personal_identity
    router = APIRouter()

    def _respond_invite(invite_id: str, *, accept: bool, auth: tuple) -> dict:
        """Shared body of ``POST /invites/{invite_id}/accept`` and ``/decline``.

        The caller IS the responder: the membership (on accept) is created with
        the caller's sub, so no third party can respond to someone else's invite.
        Repeating the recorded decision returns 200 with ``already_responded``.
        Every failure — missing invite, wrong responder, reversed decision,
        membership collision — collapses to the ONE closed teams.
        :class:`~extensions.memory.teams.InviteNotFoundError`, rendered as
        ``NOT_FOUND`` ``{object: "invite"}`` (T2: an invite id is never an oracle).
        """
        principal, _claims = auth
        sub = principal.user_id
        with _db_engine().connect() as conn:
            result = teams.respond_invite(
                conn, invite_id=invite_id, responder_sub=sub, accept=accept
            )
            conn.commit()
        return {
            "invite_id": result["invite_id"],
            "team": result["tenant"],
            "status": result["status"],
            "already_responded": result["already_responded"],
        }

    @router.post("/teams/{tenant}/invites")
    def create_invite(
        tenant: str, body: CreateInviteRequest, auth=Depends(require_personal_identity)
    ) -> dict:
        """Open a team invite — owner-only (M2).

        An unknown team, a non-membership, and a non-owner caller are
        indistinguishable (``WORKSPACE_NOT_AVAILABLE`` via :func:`_team_owner_or_404`,
        T2). An already-member invitee is ``MEMBER_EXISTS``, a duplicate open
        invite ``INVITE_EXISTS``; a bad role value is ``VALIDATION_ERROR``.
        """
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=sub)
                invite = teams.create_invite(
                    conn,
                    team=tenant,
                    invitee_sub=body.invitee_sub,
                    role=body.role,
                    invited_by=sub,
                )
                conn.commit()
        except ValueError as exc:
            raise role_error() from exc
        return {
            "invite_id": invite["invite_id"],
            "team": invite["tenant"],
            "invitee_sub": invite["invitee_sub"],
            "role": invite["role"],
            "invited_by": invite["invited_by"],
        }

    @router.post("/invites/{invite_id}/accept")
    def accept_invite(invite_id: str, auth=Depends(require_personal_identity)) -> dict:
        """Accept one invite — the invitee only (M2)."""
        return _respond_invite(invite_id, accept=True, auth=auth)

    @router.post("/invites/{invite_id}/decline")
    def decline_invite(invite_id: str, auth=Depends(require_personal_identity)) -> dict:
        """Decline one invite — the invitee only (M2)."""
        return _respond_invite(invite_id, accept=False, auth=auth)

    return router
