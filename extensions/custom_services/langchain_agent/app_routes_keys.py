"""API-key routes moved from :mod:`app`: ``/provision-key`` and ``/keys*``.

Also home of the team-key mint helpers shared with the team routes.
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from extensions.memory import db, keymint

logger = logging.getLogger("langchain_agent.app")


class ProvisionKeyRequest(BaseModel):
    """Optional metadata when provisioning a new ``sk_am_`` API key."""

    label: str | None = Field(
        default=None,
        max_length=256,
        description="Human-readable label for the key (e.g. 'claude-code').",
    )
    host: str | None = Field(
        default=None,
        max_length=256,
        description="Host name/identifier where the key will be used.",
    )
    team: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Optional team scope id ('team_<32 hex>'). When set, the minted key "
            "operates on the TEAM memory namespace; the caller must be a team "
            "member. An unknown team and a non-membership are deliberately "
            "indistinguishable (404, T2)."
        ),
    )


# --------------------------------------------------------------------------- #
# Team-key minting helpers (design §4.3, threat T2)                           #
# --------------------------------------------------------------------------- #

# ONE failure envelope for every team-scope mint refusal: an unknown team, a
# non-membership, and the SQL trigger's backstop violation are deliberately
# indistinguishable — team existence is never observable to outsiders.
_TEAM_NOT_FOUND_DETAIL = "team not found"

# Both messages raised by migration 0005's api_keys_shared_scope_check trigger
# (kept verbatim so the route can recognize the backstop violation).
_SHARED_SCOPE_TRIGGER_MESSAGES = (
    "shared-scope key requires membership",
    "shared-scope key tenant must be a team id",
)


class _TeamScopeUnavailable(Exception):
    """Control flow: the team membership assert failed. Never rendered to the
    caller — the route maps it (and the SQL trigger backstop) to one uniform
    404-shaped envelope."""


def _is_shared_scope_trigger_error(exc: BaseException) -> bool:
    """True when a DB error is migration 0005's trigger rejecting a
    shared-scope key write. Recognized by the trigger's generic message text
    (both arms), never by error type alone — anything else stays a 500."""
    text = f"{exc} {getattr(exc, 'orig', '')}"
    return any(marker in text for marker in _SHARED_SCOPE_TRIGGER_MESSAGES)


def _assert_team_membership(conn: sa.Connection, team: str, user_id: str) -> None:
    """Assert ``memberships(team, user_id)`` exists for a team-key mint.

    Raises :class:`_TeamScopeUnavailable` for BOTH an unknown team and a
    non-membership — a single indistinguishable refusal (T2). The 0005 SQL
    trigger remains the authoritative backstop on the INSERT itself.
    """
    row = conn.execute(
        sa.text(
            f"SELECT 1 FROM {db.SCHEMA}.memberships WHERE tenant = :tenant AND user_id = :user_id"
        ),
        {"tenant": team, "user_id": user_id},
    ).first()
    if row is None:
        raise _TeamScopeUnavailable(team)


def create_router(*, engine, principal) -> APIRouter:
    """Build the key router over the injected engine factory and auth dependency."""
    _db_engine = engine
    require_principal = principal
    router = APIRouter()

    @router.post("/provision-key")
    def provision_key(body: ProvisionKeyRequest, auth=Depends(require_principal)) -> dict:
        """Mint a fresh ``sk_am_`` API key scoped to the authenticated identity.

        Gated by either auth plane (JWT session or — Postgres-native mode — an
        existing ``sk_am_`` key of the same identity, which may mint siblings
        scoped to its own namespace). The plaintext key is returned exactly
        once. ``sub`` is always the caller's ``user_id`` — never a team
        namespace.

        With ``team`` set, the minted key carries ``tenant = team`` and
        ``tenant_origin = 'team'``: it resolves to
        ``Identity(tenant=team, user=sub)`` and every verb under it operates
        on the team namespace (design §4.3). Minting asserts the caller's
        membership first; an unknown team, a non-membership, and the SQL
        trigger's backstop violation all return the SAME 404-shaped envelope
        (never a 500-with-detail, never distinguishable — T2). Team keys never
        mint here (403 gate in :func:`require_principal`); the one route that
        admits a team key is ``/agent`` (:func:`require_agent_principal`, M3).
        """
        principal, _claims = auth
        sub = principal.user_id
        team = body.team
        try:
            with _db_engine().connect() as conn:
                if team:
                    _assert_team_membership(conn, team, sub)
                    plaintext, key_id = keymint.mint_key(
                        conn,
                        sub=sub,
                        tenant=team,
                        user=sub,
                        label=body.label,
                        host=body.host,
                        tenant_origin="team",
                    )
                    tenant_id = team
                else:
                    plaintext, key_id = keymint.mint_key(
                        conn,
                        sub=sub,
                        tenant=sub,
                        user=sub,
                        label=body.label,
                        host=body.host,
                    )
                    tenant_id = sub
                conn.commit()
        except _TeamScopeUnavailable:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL)
        except keymint.KeyLimitExceeded as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RuntimeError as exc:
            # DSN misconfiguration surfaced as a clean 500 envelope.
            logger.error("provision-key: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except sa.exc.DBAPIError as exc:
            if _is_shared_scope_trigger_error(exc):
                # Backstop mapped to the identical 404 shape — never a
                # 500-with-detail that would distinguish or leak (T2).
                raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
            logger.exception("provision-key: failed to mint key")
            raise HTTPException(status_code=500, detail="failed to provision key") from exc
        except Exception as exc:
            logger.exception("provision-key: failed to mint key")
            raise HTTPException(status_code=500, detail="failed to provision key") from exc

        return {
            "api_key": plaintext,
            "key_id": key_id,
            "tenant_id": tenant_id,
            "user_id": sub,
        }

    @router.get("/keys")
    def list_keys(
        auth=Depends(require_principal),
        include_revoked: bool = Query(
            False, description="If true, include revoked keys in the listing."
        ),
    ) -> dict:
        """List API keys provisioned for the authenticated identity.

        Accepts either auth plane (sk_am_ or JWT). Returns metadata only;
        plaintext keys are never stored or returned after
        the initial ``/provision-key`` call.
        """
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                keys = keymint.list_keys(conn, sub, include_revoked=include_revoked)
        except RuntimeError as exc:
            logger.error("list-keys: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("list-keys: failed to list keys")
            raise HTTPException(status_code=500, detail="failed to list keys") from exc

        return {"keys": keys}

    @router.delete("/keys/{key_id}")
    def revoke_key(
        key_id: str = Path(..., description="The provisioned key id to revoke."),
        auth=Depends(require_principal),
    ) -> dict:
        """Revoke a provisioned key owned by the authenticated identity."""
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                revoked = keymint.revoke_key(conn, key_id, sub)
                conn.commit()
        except RuntimeError as exc:
            logger.error("revoke-key: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("revoke-key: failed to revoke key")
            raise HTTPException(status_code=500, detail="failed to revoke key") from exc

        if not revoked:
            raise HTTPException(status_code=404, detail="key not found")
        return {"revoked": True}

    return router
