"""Team administration under ``/am/v1``: teams, members, transfer and retention (P4-6).

Invites live in :mod:`.app_routes_invites`.
Every route takes a personal credential. Owner-only handlers call :func:`require_owner` on
the connection (and transaction) that performs the write; domain errors render through
:mod:`.error_handlers`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field

from agents_memory.memory import (
    accounts,
    auth_links,
    db,
    retention,
    rls,
    scope_datasets,
    team_lifecycle,
    teams,
)
from agents_memory.memory.errors import MemoryError, MemoryErrorCode, ValidationError, invalid_field

from .app import Page, page_params
from .app_routes_auth import _mail_ip
from .app_routes_keys import PERSONAL

USER_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._@-]*$"
# A team's name is written into the invite mail the platform sends, so it holds no control
# character: line breaks there let a team owner put their own paragraph into that mail.
TEAM_NAME_PATTERN = r"^[^\x00-\x1f\x7f]+$"
RUN_KEYS = ("dry_run", "cutoff", "memories", "documents", "annotations_purged", "failures")


class CreateTeamRequest(BaseModel):
    """A new team; the caller becomes its first owner."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=256,
        pattern=TEAM_NAME_PATTERN,
        description="Team name: no line breaks or other control characters.",
    )


class DeleteTeamRequest(BaseModel):
    """Typed confirmation for archiving a team."""

    confirm_name: str = Field(
        ..., max_length=256, description="The team name (or id), typed to confirm."
    )


class AccountRef(BaseModel):
    """Exactly one of ``email`` / ``user_id`` names the account."""

    email: str | None = Field(
        None, max_length=320, description="Account email; an unknown one becomes pending."
    )
    user_id: str | None = Field(
        None, min_length=1, max_length=256, pattern=USER_ID_PATTERN, description="Account id."
    )
    role: Literal["owner", "member"] = Field("member", description="Membership role.")


class RoleRequest(BaseModel):
    """A member's new role."""

    role: Literal["owner", "member"] = Field(..., description="The new role.")


class TransferRequest(BaseModel):
    """The member who becomes the owner."""

    user_id: str = Field(
        ..., min_length=1, max_length=256, description="The new owner's account id."
    )


class RetentionRequest(BaseModel):
    """A team's retention policy; ``document_retention_days`` null keeps documents."""

    retention_days: int = Field(..., ge=1, description="Memory retention window in days.")
    document_retention_days: int | None = Field(
        None, ge=1, description="Document window; null keeps documents."
    )


class RetentionRunRequest(BaseModel):
    """A retention run: a dry run by default; a real run repeats the team id."""

    dry_run: bool = Field(True, description="Only count what would be purged.")
    confirm_team_id: str | None = Field(
        None, max_length=64, description="The team id, required for a real run."
    )


def require_owner(conn: sa.Connection, team_id: str, user_id: str) -> None:
    """Non-member or archived team -> ``WORKSPACE_NOT_AVAILABLE``; member -> ``OWNER_REQUIRED``."""
    role = conn.execute(
        sa.text(
            f"SELECT m.role FROM {db.SCHEMA}.memberships m JOIN {db.SCHEMA}.teams t ON t.tenant = m.tenant"
            " WHERE m.tenant = :t AND m.user_id = :u AND t.archived_at IS NULL"
        ),
        {"t": team_id, "u": user_id},
    ).scalar()
    if role is None:
        raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)
    if role != "owner":
        raise teams.OwnerRequiredError(team_id, user_id)


@contextmanager
def team_connect(bind: sa.Engine, team_id: str, user_id: str) -> Iterator[sa.Connection]:
    """The team's checked RLS context, entered after the app membership check, so a non-member
    gets ``WORKSPACE_NOT_AVAILABLE`` (not the context gate's ``NOT_FOUND``). Commit explicitly."""
    with rls.connect(bind, tenant=None, user=user_id) as conn:
        teams.assert_membership(conn, team=team_id, user_id=user_id)
        rls.set_context(conn, tenant=team_id, user=user_id)
        yield conn


def resolve_account(conn: sa.Connection, body: AccountRef) -> tuple[str, str | None, bool]:
    """``(user_id, email, created)``; an unknown email becomes a pending account."""
    if (body.email is None) == (body.user_id is None):
        raise invalid_field("email", "exactly_one_of", other="user_id")
    if body.user_id is not None:
        return (
            body.user_id,
            accounts.lookup(conn, [body.user_id]).get(body.user_id, {}).get("email"),
            False,
        )
    try:
        user_id, created = accounts.ensure_by_email(conn, body.email)
    except ValueError as exc:
        raise invalid_field("email", "invalid") from exc
    return user_id, accounts.normalize_email(body.email), created


def send_invite_mail(
    conn: sa.Connection, request: Request, *, email: str | None, team_id: str, owner: str
) -> bool:
    """Mail the invite (P3-11); commits ``conn`` first. RateLimited propagates and nothing commits."""
    if email is None:
        return False
    name = conn.execute(
        sa.text(f"SELECT display_name FROM {db.SCHEMA}.teams WHERE tenant = :t"), {"t": team_id}
    ).scalar()
    inviter = accounts.lookup(conn, [owner]).get(owner, {}).get("email") or owner
    return auth_links.send_invite(
        conn, email=email, team_name=name or team_id, inviter=inviter, ip=_mail_ip(request)
    )


def create_router(*, engine, index, personal_identity) -> APIRouter:
    """Build the team router over the injected engine/index factories and auth dependency."""
    router = APIRouter()

    @router.post("/teams", status_code=201, openapi_extra=PERSONAL)
    def create_team(
        body: CreateTeamRequest,
        response: Response,
        auth=Depends(personal_identity),
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=256),
    ) -> dict:
        """Create a team (caller is owner); a replayed ``Idempotency-Key`` returns 200 and the same body."""
        user_id = auth[0].user_id
        team_id = (
            f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{user_id}:{idempotency_key}').hex}"
            if idempotency_key
            else None
        )
        with rls.connect(engine(), tenant=user_id, user=user_id) as conn:
            prior = (
                team_id
                and conn.execute(
                    sa.text(
                        f"SELECT display_name, created_by FROM {db.SCHEMA}.teams WHERE tenant = :t"
                    ),
                    {"t": team_id},
                ).first()
            )
            if prior:
                if prior.created_by != user_id:
                    raise MemoryError(code=MemoryErrorCode.CONFLICT)
                name = prior.display_name
                response.status_code = 200
            else:
                made = teams.create_team(
                    conn, display_name=body.name, created_by=user_id, tenant=team_id
                )
                team_id, name = made["tenant"], made["display_name"]
            conn.commit()
        response.headers["Location"] = f"/am/v1/teams/{team_id}"
        return {"team_id": team_id, "name": name, "role": "owner", "created_by": user_id}

    @router.get("/teams", openapi_extra=PERSONAL)
    def list_teams(auth=Depends(personal_identity), page: Page = Depends(page_params)) -> dict:
        """The caller's live teams with their role."""
        with rls.connect(engine(), tenant=auth[0].tenant_id, user=auth[0].user_id) as conn:
            rows = teams.list_teams_for_user(conn, auth[0].user_id)
        # shortcut: pages the caller's full team list in Python; move to SQL if users join hundreds of teams.
        rows = rows[page.offset : page.offset + page.limit + 1]
        return page.wrap(
            [{"team_id": r["team_id"], "name": r["display_name"], "role": r["role"]} for r in rows],
            "teams",
        )

    @router.get("/teams/{team_id}", openapi_extra=PERSONAL)
    def get_team(team_id: str, auth=Depends(personal_identity)) -> dict:
        """One team the caller belongs to, with its dataset and retention policy."""
        with team_connect(engine(), team_id, auth[0].user_id) as conn:
            row = conn.execute(
                sa.text(
                    f"""SELECT t.display_name, t.created_at, m.role, p.retention_days, p.document_retention_days
                        FROM {db.SCHEMA}.teams t
                        JOIN {db.SCHEMA}.memberships m ON m.tenant = t.tenant AND m.user_id = :u
                        LEFT JOIN {db.SCHEMA}.team_policies p ON p.tenant = t.tenant
                        WHERE t.tenant = :t AND t.archived_at IS NULL"""
                ),
                {"t": team_id, "u": auth[0].user_id},
            ).first()
            if row is None:
                raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)
            dataset_id = scope_datasets.bound_dataset_id(conn, team_id, "documents")
        return {
            "team_id": team_id,
            "name": row.display_name,
            "role": row.role,
            "dataset_id": dataset_id,
            "retention_days": row.retention_days,
            "document_retention_days": row.document_retention_days,
            "created_at": row.created_at.isoformat(),
        }

    @router.delete("/teams/{team_id}", status_code=204, openapi_extra=PERSONAL)
    def delete_team(team_id: str, body: DeleteTeamRequest, auth=Depends(personal_identity)):
        """Archive the team now (owner); the next retention run purges its data."""
        try:
            with team_connect(engine(), team_id, auth[0].user_id) as conn:
                team_lifecycle.archive_team(
                    conn, team_id=team_id, confirm_name=body.confirm_name, by=auth[0].user_id
                )
                conn.commit()
        except ValidationError as exc:  # the only one archive_team raises: the name does not match
            raise invalid_field("confirm_name", "mismatch") from exc
        return Response(status_code=204)

    @router.get("/teams/{team_id}/members", openapi_extra=PERSONAL)
    def list_members(
        team_id: str, auth=Depends(personal_identity), page: Page = Depends(page_params)
    ) -> dict:
        """The roster with email and account status (one accounts query per page)."""
        with team_connect(engine(), team_id, auth[0].user_id) as conn:
            # shortcut: pages the full roster in Python; move to SQL for teams of thousands.
            rows = teams.list_members(conn, team_id)[page.offset : page.offset + page.limit + 1]
            known = accounts.lookup(conn, [r["user_id"] for r in rows])
        members = [
            {
                "user_id": r["user_id"],
                "email": known.get(r["user_id"], {}).get("email"),
                "status": known.get(r["user_id"], {}).get("status"),
                "role": r["role"],
                "added_at": r["created_at"],
            }
            for r in rows
        ]
        return page.wrap(members, "members")

    @router.post("/teams/{team_id}/members", status_code=201, openapi_extra=PERSONAL)
    def add_member(
        team_id: str,
        body: AccountRef,
        request: Request,
        response: Response,
        auth=Depends(personal_identity),
    ) -> dict:
        """Add an account by email or id (owner).

        An unknown email becomes a pending account, joins at once and gets an invite mail (201).
        An account that already exists is invited and joins only when it accepts (202, MSEC-08).
        """
        owner = auth[0].user_id
        with team_connect(engine(), team_id, owner) as conn:
            require_owner(conn, team_id, owner)
            user_id, email, created = resolve_account(conn, body)
            if created:
                teams.add_member(
                    conn, team=team_id, user_id=user_id, role=body.role, created_by=owner
                )
            else:
                if not accounts.exists(conn, user_id):
                    raise teams.UserNotFoundError(user_id)
                invite = teams.create_invite(
                    conn, team=team_id, invitee_sub=user_id, role=body.role, invited_by=owner
                )
            send_invite_mail(conn, request, email=email, team_id=team_id, owner=owner)
            conn.commit()
        if not created:
            response.status_code = 202
            response.headers["Location"] = f"/am/v1/invites/{invite['invite_id']}"
            return {"user_id": user_id, "role": body.role, "invite_id": invite["invite_id"]}
        response.headers["Location"] = f"/am/v1/teams/{team_id}/members/{user_id}"
        return {"user_id": user_id, "role": body.role, "account_status": "pending"}

    @router.delete("/teams/{team_id}/members/me", status_code=204, openapi_extra=PERSONAL)
    def leave_team(team_id: str, auth=Depends(personal_identity)):
        """Leave the team; the last owner gets 409 ``LAST_OWNER``. Declared before ``{user_id}``."""
        with team_connect(engine(), team_id, auth[0].user_id) as conn:
            team_lifecycle.leave_team(conn, team=team_id, user_id=auth[0].user_id)
            conn.commit()
        return Response(status_code=204)

    @router.patch("/teams/{team_id}/members/{user_id}", openapi_extra=PERSONAL)
    def change_member_role(
        team_id: str, user_id: str, body: RoleRequest, auth=Depends(personal_identity)
    ) -> dict:
        """Change a member's role (owner); demoting the last owner is 409 ``LAST_OWNER``."""
        caller = auth[0].user_id
        with team_connect(engine(), team_id, caller) as conn:
            require_owner(conn, team_id, caller)
            teams.change_role(conn, team=team_id, user_id=user_id, role=body.role, actor=caller)
            conn.commit()
        return {"user_id": user_id, "role": body.role}

    @router.delete("/teams/{team_id}/members/{user_id}", status_code=204, openapi_extra=PERSONAL)
    def remove_member(team_id: str, user_id: str, auth=Depends(personal_identity)):
        """Remove a member (owner); their pinned keys are revoked in the same transaction."""
        caller = auth[0].user_id
        with team_connect(engine(), team_id, caller) as conn:
            require_owner(conn, team_id, caller)
            teams.remove_member(conn, team=team_id, user_id=user_id, actor=caller)
            conn.commit()
        return Response(status_code=204)

    @router.post("/teams/{team_id}/transfer", openapi_extra=PERSONAL)
    def transfer_team(team_id: str, body: TransferRequest, auth=Depends(personal_identity)) -> dict:
        """Make another member the owner and demote the caller, in one transaction."""
        caller = auth[0].user_id
        with team_connect(engine(), team_id, caller) as conn:
            require_owner(conn, team_id, caller)
            result = team_lifecycle.transfer_ownership(
                conn, team=team_id, from_user=caller, to_user=body.user_id
            )
            conn.commit()
        return result

    @router.get("/teams/{team_id}/retention", openapi_extra=PERSONAL)
    def get_retention(team_id: str, auth=Depends(personal_identity)) -> dict:
        """The team's retention policy (any member)."""
        with team_connect(engine(), team_id, auth[0].user_id) as conn:
            policy = retention.get_team_retention(conn, team=team_id, actor=auth[0].user_id)
        return {
            "team_id": team_id,
            "retention_days": policy["retention_days"],
            "document_retention_days": policy["document_retention_days"],
        }

    @router.put("/teams/{team_id}/retention", openapi_extra=PERSONAL)
    def set_retention(
        team_id: str, body: RetentionRequest, auth=Depends(personal_identity)
    ) -> dict:
        """Set the retention policy (owner)."""
        caller = auth[0].user_id
        with team_connect(engine(), team_id, caller) as conn:
            require_owner(conn, team_id, caller)
            policy = retention.set_team_retention(
                conn,
                team=team_id,
                days=body.retention_days,
                actor=caller,
                document_days=body.document_retention_days,
            )
            conn.commit()
        return {
            "team_id": team_id,
            "retention_days": policy["retention_days"],
            "document_retention_days": policy["document_retention_days"],
        }

    @router.post("/teams/{team_id}/retention/runs", openapi_extra=PERSONAL)
    def run_retention(
        team_id: str, body: RetentionRunRequest | None = None, auth=Depends(personal_identity)
    ) -> dict:
        """Run retention (owner): a dry run by default; a real run needs ``confirm_team_id == team_id``."""
        body = body or RetentionRunRequest()
        caller = auth[0].user_id
        with team_connect(engine(), team_id, caller) as conn:
            require_owner(conn, team_id, caller)
        if not body.dry_run and body.confirm_team_id != team_id:
            raise MemoryError(code=MemoryErrorCode.CONFIRMATION_REQUIRED)
        summary = retention.enforce_team_retention(  # the shared index is bound to the shared repo
            engine(), index(), team=team_id, actor=caller, dry_run=body.dry_run
        )
        return {key: summary[key] for key in RUN_KEYS}

    return router
