"""Supabase user-token verification + a FastAPI ``require_user`` dependency.

Verification is **remote**: the app holds only ``SUPABASE_URL`` and
``SUPABASE_ANON_KEY`` (the publishable/anon key) — it does **not** hold the
``JWT_SECRET`` needed to verify HS256 signatures locally. So :func:`verify_token`
asks GoTrue to validate the token via ``GET {SUPABASE_URL}/auth/v1/user`` and
returns the resolved user as claims (notably ``sub`` — the tenant identity).

Why remote: the integration goal is that the orchestrator runs on URL + anon key
*only* (no service-role key, no JWT secret). GoTrue itself enforces the
signature, ``exp`` and session validity on the ``/auth/v1/user`` check; a revoked
or expired token returns 401. We additionally assert the audience.

Security stance — fail CLOSED:

* missing token                       → :class:`AuthError` (401), no network call.
* ``SUPABASE_URL``/``SUPABASE_ANON_KEY`` unset → :class:`AuthError` (**503** —
  the JWT auth backend is simply not provisioned; the sk_am_ Postgres path may
  still be fully operational, so 503 "backend unavailable" is the honest code).
* GoTrue returns non-200 (bad/expired/revoked token) → :class:`AuthError` (401).
* GoTrue unreachable / non-JSON       → :class:`AuthError` (502).
* resolved user lacks an id (``sub``) → :class:`AuthError` (401).

Trade-off vs. local HS256: one network round-trip per protected request and a
dependency on GoTrue availability (mapped to 502) — in exchange for needing only
URL + anon key and getting server-side session-revocation checks for free.
"""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)

_DEFAULT_AUD = "authenticated"

# Conservative network timeout: connect + read must never hang a request thread
# indefinitely against a slow/dead GoTrue.
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class AuthError(Exception):
    """Authentication failure carrying an HTTP status code (default 401).

    ``detail`` is a short, caller-safe message; ``status_code`` defaults to 401
    so the FastAPI layer can translate it directly into an HTTP response.
    """

    def __init__(self, detail: str, status_code: int = 401) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _supabase_url() -> str:
    """Base Supabase URL, trailing slash stripped.

    503 if unset: the JWT auth backend is not provisioned. This is a
    deployment-mode signal, not a server fault — the app may be running
    Postgres-native (``sk_am_`` keys only), in which case this path must
    decline cleanly rather than masquerade as a crash.
    """
    url = os.environ.get("SUPABASE_URL")
    if not url:
        raise AuthError("SUPABASE_URL not configured", status_code=503)
    return url.rstrip("/")


def _anon_key() -> str:
    """Publishable/anon key. 503 if unset (JWT backend not provisioned)."""
    key = os.environ.get("SUPABASE_ANON_KEY")
    if not key:
        raise AuthError("SUPABASE_ANON_KEY not configured", status_code=503)
    return key


def _expected_audience() -> str:
    """Audience the resolved user must declare. ``SUPABASE_JWT_AUD`` overrides."""
    return os.environ.get("SUPABASE_JWT_AUD", _DEFAULT_AUD)


def _get(url: str, *, headers: dict) -> httpx.Response:
    """Single seam for the outbound GET (monkeypatchable in tests)."""
    return httpx.get(url, headers=headers, timeout=_TIMEOUT)


def verify_token(token: str) -> dict:
    """Remote-verify a Supabase user token and return its claims.

    Calls ``GET {SUPABASE_URL}/auth/v1/user`` with ``apikey: <anon>`` and
    ``Authorization: Bearer <token>``. GoTrue validates signature/exp/session;
    on success we project the user into the same claim contract the rest of the
    app consumes: ``{"sub", "email", "aud", "role"}`` (``sub`` guaranteed).

    Raises :class:`AuthError` on any failure (see module docstring).
    """
    if not token or not isinstance(token, str):
        raise AuthError("missing token")

    url = f"{_supabase_url()}/auth/v1/user"
    headers = {"apikey": _anon_key(), "Authorization": f"Bearer {token}"}

    try:
        resp = _get(url, headers=headers)
    except httpx.HTTPError as exc:
        # Upstream unreachable/timeout — distinct from an invalid token so the
        # caller can tell "your token is bad" (401) from "auth is down" (502).
        raise AuthError(f"auth upstream unreachable: {exc}", status_code=502) from exc

    if resp.status_code != 200:
        # GoTrue rejects bad/expired/revoked tokens with 401/403. We collapse
        # every non-200 into a single 401 and do not leak which check failed.
        raise AuthError("invalid token")

    try:
        user = resp.json()
    except ValueError as exc:
        raise AuthError("auth upstream returned non-JSON", status_code=502) from exc

    if not isinstance(user, dict):
        raise AuthError("invalid token")

    sub = user.get("id")
    if not sub:
        raise AuthError("invalid token: missing sub")

    aud = user.get("aud")
    if aud != _expected_audience():
        # Enforce the audience just like the previous local-verify path did.
        raise AuthError("invalid token")

    return {
        "sub": sub,
        "email": user.get("email"),
        "aud": aud,
        "role": user.get("role"),
    }


def require_user(authorization: str | None = None) -> dict:
    """FastAPI dependency: verify the ``Authorization: Bearer <token>`` header.

    Extracts the bearer token (the ``Bearer`` keyword is matched
    case-insensitively), verifies it via :func:`verify_token`, and returns the
    claims. Raises ``fastapi.HTTPException(401)`` on a missing or invalid
    credential so FastAPI renders a clean 401.

    The ``Header(...)`` default is bound lazily so this module imports without a
    running server and ``verify_token`` can be unit-tested in isolation.
    """
    # Import locally so the module stays importable even where FastAPI is not
    # the caller (e.g. pure unit tests of verify_token). The Header default is
    # bound to this function at module load (see the try-block below).
    from fastapi import HTTPException

    # When called by FastAPI as a dependency the framework injects the header
    # value; when `authorization` is still the sentinel Header object (because
    # someone called this directly without FastAPI resolving it) treat it as
    # absent. We detect the resolved-vs-unresolved case by type.
    if not isinstance(authorization, str):
        authorization = None

    if not authorization:
        raise HTTPException(status_code=401, detail="missing Authorization header")

    scheme, _, credential = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credential.strip():
        raise HTTPException(status_code=401, detail="invalid Authorization header")

    try:
        return verify_token(credential.strip())
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


# Bind the FastAPI Header default at import time *if* FastAPI is available, so
# `require_user` works as a real dependency (`Depends(require_user)`). We rebind
# the parameter default rather than declaring it inline to keep the function
# importable/callable without FastAPI present.
try:  # pragma: no cover - exercised indirectly via TestClient
    from fastapi import Header as _Header

    require_user.__defaults__ = (_Header(default=None, alias="Authorization"),)
except Exception:  # pragma: no cover - FastAPI is a core dep; defensive only
    logger.debug("FastAPI Header default binding failed", exc_info=True)
