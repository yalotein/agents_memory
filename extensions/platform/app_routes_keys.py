"""API-key routes under ``/am/v1``: ``/keys``, ``/keys/{key_id}`` and ``/keys/{key_id}/rotate``.

Minting and rotating need an ``ams_`` session plus the account password on every call
(MSEC-07, ruling F1): a key cannot mint keys, and a stolen browser session alone cannot either.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, Field

from extensions.memory import accounts, keymint, rls, teams
from extensions.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from .app import Page, page_params
from .app_routes_auth import LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S
from .auth import throttle

PERSONAL: dict = {"x-am-credentials": ["personal"]}


class CreateKeyRequest(BaseModel):
    """Metadata for a new ``sk_am_`` key; ``workspace_id`` pins it to one team."""

    label: str | None = Field(default="am-cli", max_length=256, description="Human-readable label.")
    host: str | None = Field(default=None, max_length=256, description="Host the key will be used on.")
    workspace_id: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Pin the key to this team workspace ('team_<32 hex>'); the caller must be a member. "
            "An unknown team and a non-membership are the same 404 (T2)."
        ),
    )
    expires_days: int | None = Field(default=None, ge=1, le=3650, description="Days until the key stops working.")
    password: str | None = Field(default=None, max_length=accounts.PASSWORD_MAX, description="The account password.")


class RotateKeyRequest(BaseModel):
    """The account password, asked again on every rotation."""

    password: str | None = Field(default=None, max_length=accounts.PASSWORD_MAX, description="The account password.")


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


def _reauthenticate(conn: sa.Connection, auth: tuple, password: str | None, failures: throttle.KeyedWindow) -> None:
    """A session (never a key) plus the account password; else UNAUTHORIZED / VALIDATION / INVALID_CREDENTIALS.

    Wrong passwords count per account like sign-in's (10 per 15 minutes, then 429), so a stolen
    session is not a password-guessing oracle."""
    principal, claims = auth
    if not claims.get("am_session"):
        raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": "session_required"})
    if not password:
        raise invalid_field("password", "required")
    wait = failures.blocked(principal.user_id)
    if wait is not None:
        raise MemoryError(code=MemoryErrorCode.RATE_LIMITED, details={"retry_after": wait})
    try:
        accounts.check_password(conn, principal.user_id, password)
    except accounts.InvalidCredentials:
        failures.record_failure(principal.user_id)
        raise


def create_router(*, engine, personal_identity) -> APIRouter:
    """Build the key router over the injected engine factory and auth dependency."""
    _db_engine = engine
    router = APIRouter()
    reauth_failures = throttle.KeyedWindow(LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S)

    @router.get("/keys", openapi_extra=PERSONAL)
    def list_keys(
        auth=Depends(personal_identity),
        include_revoked: bool = Query(False, description="Include revoked keys."),
        page: Page = Depends(page_params),
    ) -> dict:
        """The caller's keys, newest first (metadata only; plaintext is shown once at creation)."""
        principal, _claims = auth
        with rls.connect(_db_engine(), tenant=principal.tenant_id, user=principal.user_id) as conn:
            rows = keymint.list_keys(conn, principal.user_id, include_revoked=include_revoked,
                                     limit=page.limit + 1, offset=page.offset)
        return page.wrap(rows, "keys")

    @router.post("/keys", status_code=201, openapi_extra=PERSONAL)
    def create_key(body: CreateKeyRequest, response: Response, auth=Depends(personal_identity)) -> dict:
        """Mint a personal key, or a key pinned to ``workspace_id``; the plaintext is returned once.

        Needs an ``ams_`` session and ``password``. Pinning asserts membership first;
        an unknown team, a non-membership and the SQL trigger's backstop are the same closed ``WORKSPACE_NOT_AVAILABLE`` (T2).
        """
        principal, _claims = auth
        user_id, team = principal.user_id, body.workspace_id
        expires_at = datetime.now(UTC) + timedelta(days=body.expires_days) if body.expires_days else None
        try:
            with rls.connect(_db_engine(), tenant=principal.tenant_id, user=user_id) as conn:
                _reauthenticate(conn, auth, body.password, reauth_failures)
                if team:
                    teams.assert_membership(conn, team=team, user_id=user_id)
                plaintext, key_id = keymint.mint_key(
                    conn, sub=user_id, tenant=team or user_id, user=user_id, label=body.label,
                    host=body.host, tenant_origin="team" if team else "provisioned", expires_at=expires_at,
                )
                conn.commit()
        except sa.exc.DBAPIError as exc:
            raise _closed_on_trigger(exc) from exc
        response.headers["Location"] = f"/am/v1/keys/{key_id}"
        return {"key_id": key_id, "api_key": plaintext, "label": body.label, "pinned_workspace_id": team,
                "expires_at": expires_at.isoformat() if expires_at else None}

    @router.delete("/keys/{key_id}", status_code=204, openapi_extra=PERSONAL)
    def revoke_key(key_id: str = Path(..., description="The key id."), auth=Depends(personal_identity)):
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
        response: Response, body: RotateKeyRequest | None = None,
        key_id: str = Path(..., description="The key id."), auth=Depends(personal_identity),
    ) -> dict:
        """Replace a key with a new one (same label, host, pin and expiry); the old one is revoked as ``rotated``.

        Needs an ``ams_`` session and ``password``, like minting.
        """
        principal, _claims = auth
        try:
            with rls.connect(_db_engine(), tenant=principal.tenant_id, user=principal.user_id) as conn:
                _reauthenticate(conn, auth, (body or RotateKeyRequest()).password, reauth_failures)
                row, plaintext = keymint.rotate_key(conn, key_id=key_id, sub=principal.user_id)
                conn.commit()
        except sa.exc.DBAPIError as exc:
            raise _closed_on_trigger(exc) from exc
        response.headers["Location"] = f"/am/v1/keys/{row['key_id']}"
        return {**row, "api_key": plaintext}

    return router
