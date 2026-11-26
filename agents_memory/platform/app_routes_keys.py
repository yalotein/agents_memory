"""API-key routes under ``/am/v1``: ``/keys``, ``/keys/{key_id}`` and ``/keys/{key_id}/rotate``.

Minting and rotating need an ``ams_`` session plus the account password on every call
(MSEC-07, ruling F1): a key cannot mint keys, and a stolen browser session alone cannot either.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field

from agents_memory.memory import accounts, keymint, rls, teams
from agents_memory.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from .app import Page, page_params
from .app_routes_auth import LoginThrottle

PERSONAL: dict = {"x-am-credentials": ["personal"]}


class CreateKeyRequest(BaseModel):
    """Metadata for a new ``sk_am_`` key; ``workspace_id`` pins it to one team."""

    label: str | None = Field(default="am-cli", max_length=256, description="Human-readable label.")
    host: str | None = Field(
        default=None, max_length=256, description="Host the key will be used on."
    )
    workspace_id: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Pin the key to this team workspace ('team_<32 hex>'); the caller must be a member. "
            "An unknown team and a non-membership are the same 404 (T2)."
        ),
    )
    expires_days: int | None = Field(
        default=None, ge=1, le=3650, description="Days until the key stops working."
    )
    password: str | None = Field(
        default=None, max_length=accounts.PASSWORD_MAX, description="The account password."
    )


class RotateKeyRequest(BaseModel):
    """The account password, asked again on every rotation."""

    password: str | None = Field(
        default=None, max_length=accounts.PASSWORD_MAX, description="The account password."
    )


class KeyRow(BaseModel):
    """One key as ``GET /keys`` lists it: metadata only. The plaintext is never stored."""

    key_id: str
    label: str | None = None
    host: str | None = None
    status: str
    created_at: str | None = None
    revoked_at: str | None = None
    revoked_reason: str | None = None
    expires_at: str | None = None
    pinned_workspace_id: str | None = None
    key_prefix: str | None = Field(
        default=None,
        max_length=10,
        description=(
            "The key's first characters (its prefix and four of the secret, 10 at most). "
            "Null for a key minted before migration 0025."
        ),
    )
    key_last4: str | None = Field(
        default=None,
        max_length=4,
        description="The key's last four characters. Null for a key minted before migration 0025.",
    )
    last_used_at: str | None = Field(
        default=None,
        description=(
            "When the key was last verified (ISO-8601). Written at most once every five minutes "
            "for one key; null until the key is used."
        ),
    )


class KeyPage(BaseModel):
    """One page of the caller's keys, newest first."""

    keys: list[KeyRow]
    next_cursor: str | None = None


# The one message migration 0018's api_keys_shared_scope_check trigger raises (both arms).
_SHARED_SCOPE_TRIGGER_MESSAGE = "shared-scope key rejected"


def _is_shared_scope_trigger_error(exc: BaseException) -> bool:
    """True when a DB error is the 0018 trigger rejecting a shared-scope key write.
    Recognized by the trigger's message text, never by error type alone — anything else stays a 500."""
    return _SHARED_SCOPE_TRIGGER_MESSAGE in f"{exc} {getattr(exc, 'orig', '')}"


def _closed_on_trigger(exc: sa.exc.DBAPIError) -> MemoryError:
    if not _is_shared_scope_trigger_error(exc):
        raise exc
    # Backstop mapped to the identical closed envelope (T2).
    return MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)


def _reauthenticate(
    conn: sa.Connection,
    auth: tuple,
    password: str | None,
    failures: LoginThrottle,
    request: Request,
) -> None:
    """A session (never a key) plus the account password; else UNAUTHORIZED / VALIDATION / INVALID_CREDENTIALS.

    Wrong passwords land in sign-in's own counters (same email and client-IP keys and limits),
    so a stolen session is not a second password-guessing oracle; the miss that trips that
    throttle also revokes the presented session (NEW-023)."""
    principal, claims = auth
    if not claims.get("am_session"):
        raise MemoryError(code=MemoryErrorCode.SESSION_REQUIRED)
    if not password:
        raise invalid_field("password", "required")
    email = (
        accounts.lookup(conn, [principal.user_id]).get(principal.user_id, {}).get("email")
        or principal.user_id
    )
    # Refused before any password is tried: the session stays, since anyone who knows the
    # email can fill the same counters with sign-in misses.
    failures.check(email, request)
    try:
        accounts.check_password(conn, principal.user_id, password)
    except accounts.InvalidCredentials:
        failures.record(email, request)
        try:
            failures.check(email, request)
        except (
            MemoryError
        ):  # NEW-023: this session's own miss tripped the throttle, so it ends here
            accounts.revoke_session(
                conn, request.headers.get("authorization", "").partition(" ")[2].strip()
            )
            conn.commit()
            raise
        raise


def create_router(*, engine, personal_identity, failures: LoginThrottle) -> APIRouter:
    """Build the key router over the injected engine factory and auth dependency."""
    _db_engine = engine
    router = APIRouter()

    @router.get("/keys", openapi_extra=PERSONAL, response_model=KeyPage)
    def list_keys(
        auth=Depends(personal_identity),
        include_revoked: bool = Query(False, description="Include revoked keys."),
        page: Page = Depends(page_params),
    ) -> KeyPage:
        """The caller's keys, newest first (metadata only; plaintext is shown once at creation).

        Each key carries its shape (``key_prefix``, ``key_last4``) and ``last_used_at``. A key
        minted before migration 0025 never shows a shape; its ``last_used_at`` is filled the
        first time it is used.
        """
        principal, _claims = auth
        with rls.connect(_db_engine(), tenant=principal.tenant_id, user=principal.user_id) as conn:
            rows = keymint.list_keys(
                conn,
                principal.user_id,
                include_revoked=include_revoked,
                limit=page.limit + 1,
                offset=page.offset,
            )
        return page.wrap(rows, "keys")

    @router.post("/keys", status_code=201, openapi_extra=PERSONAL)
    def create_key(
        body: CreateKeyRequest,
        request: Request,
        response: Response,
        auth=Depends(personal_identity),
    ) -> dict:
        """Mint a personal key, or a key pinned to ``workspace_id``; the plaintext is returned once.

        Needs an ``ams_`` session and ``password``. Pinning asserts membership first;
        an unknown team, a non-membership and the SQL trigger's backstop are the same closed
        ``WORKSPACE_NOT_AVAILABLE`` (T2).
        """
        principal, _claims = auth
        user_id, team = principal.user_id, body.workspace_id
        expires_at = (
            datetime.now(UTC) + timedelta(days=body.expires_days) if body.expires_days else None
        )
        try:
            with rls.connect(_db_engine(), tenant=principal.tenant_id, user=user_id) as conn:
                _reauthenticate(conn, auth, body.password, failures, request)
                if team:
                    teams.assert_membership(conn, team=team, user_id=user_id)
                plaintext, key_id = keymint.mint_key(
                    conn,
                    sub=user_id,
                    tenant=team or user_id,
                    user=user_id,
                    label=body.label,
                    host=body.host,
                    tenant_origin="team" if team else "provisioned",
                    expires_at=expires_at,
                )
                conn.commit()
        except sa.exc.DBAPIError as exc:
            raise _closed_on_trigger(exc) from exc
        response.headers["Location"] = f"/am/v1/keys/{key_id}"
        return {
            "key_id": key_id,
            "api_key": plaintext,
            "label": body.label,
            "pinned_workspace_id": team,
            "expires_at": expires_at.isoformat() if expires_at else None,
        }

    @router.delete("/keys/{key_id}", status_code=204, openapi_extra=PERSONAL)
    def revoke_key(
        key_id: str = Path(..., description="The key id."), auth=Depends(personal_identity)
    ):
        """Revoke one of the caller's keys."""
        principal, _claims = auth
        with rls.connect(_db_engine(), tenant=principal.tenant_id, user=principal.user_id) as conn:
            revoked = keymint.revoke_key(conn, key_id, principal.user_id)
            conn.commit()
        if not revoked:
            raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "key"})
        return Response(status_code=204)

    @router.post("/keys/{key_id}/rotate", status_code=201, openapi_extra=PERSONAL)
    def rotate_key(
        request: Request,
        response: Response,
        body: RotateKeyRequest | None = None,
        key_id: str = Path(..., description="The key id."),
        auth=Depends(personal_identity),
    ) -> dict:
        """Replace a key with a new one (same label, host, pin and expiry); the old one is revoked as ``rotated``.

        Needs an ``ams_`` session and ``password``, like minting.
        """
        principal, _claims = auth
        try:
            with rls.connect(
                _db_engine(), tenant=principal.tenant_id, user=principal.user_id
            ) as conn:
                _reauthenticate(
                    conn, auth, (body or RotateKeyRequest()).password, failures, request
                )
                row, plaintext = keymint.rotate_key(conn, key_id=key_id, sub=principal.user_id)
                conn.commit()
        except sa.exc.DBAPIError as exc:
            raise _closed_on_trigger(exc) from exc
        response.headers["Location"] = f"/am/v1/keys/{row['key_id']}"
        return {**row, "api_key": plaintext}

    return router
