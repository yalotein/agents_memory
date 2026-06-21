"""Supabase user-JWT verification + a FastAPI ``require_user`` dependency.

The self-hosted Supabase stack signs user JWTs with **HS256** using the shared
``JWT_SECRET``. This module verifies those tokens and exposes the decoded
claims (notably ``sub``, the intended tenant identity).

Security stance — fail CLOSED:

* ``JWT_SECRET`` unset  → raise (never skip verification).
* algorithm pinned to ``["HS256"]`` → ``alg=none`` and RS/HS confusion rejected.
* ``aud`` required (``authenticated`` by default; override via
  ``SUPABASE_JWT_AUD``) and ``exp`` enforced.
* any decode/validation failure → :class:`AuthError` (HTTP 401).
"""

from __future__ import annotations

import os
from typing import Optional

import jwt

# Algorithms are hard-pinned. This is the single defence against the classic
# "alg: none" bypass and HS/RS algorithm-confusion attacks — do NOT widen this
# to read from the token header or env.
_ALGORITHMS = ["HS256"]

_DEFAULT_AUD = "authenticated"


class AuthError(Exception):
    """Authentication failure carrying an HTTP status code (default 401).

    ``detail`` is a short, caller-safe message; ``status_code`` defaults to 401
    so the FastAPI layer can translate it directly into an HTTP response.
    """

    def __init__(self, detail: str, status_code: int = 401) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _expected_audience() -> str:
    """Audience the token must declare. ``SUPABASE_JWT_AUD`` overrides default."""
    return os.environ.get("SUPABASE_JWT_AUD", _DEFAULT_AUD)


def verify_token(token: str) -> dict:
    """HS256-verify a Supabase user JWT and return its claims.

    Verifies the signature against ``JWT_SECRET``, requires the configured
    audience (default ``authenticated``), and enforces ``exp``. The decoded
    claim set is returned and is guaranteed to contain ``sub``.

    Raises :class:`AuthError` (status 401) on any failure, including a missing
    ``JWT_SECRET`` (fail closed) or a token lacking ``sub``.
    """
    if not token or not isinstance(token, str):
        raise AuthError("missing token")

    secret = os.environ.get("JWT_SECRET")
    if not secret:
        # Fail CLOSED: without a secret we cannot verify anything, so we must
        # reject rather than silently accept unverified tokens.
        raise AuthError("server auth not configured")

    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=_ALGORITHMS,
            audience=_expected_audience(),
            options={
                "require": ["exp", "sub"],
                "verify_aud": True,
                "verify_exp": True,
                "verify_signature": True,
            },
        )
    except jwt.PyJWTError as exc:
        # Collapse every PyJWT failure mode (bad signature, expired, wrong aud,
        # malformed, missing required claim) into a single 401. We do not leak
        # which check failed.
        raise AuthError("invalid token") from exc

    # Defensive: `require` above already enforces sub, but never trust it blind.
    if not claims.get("sub"):
        raise AuthError("invalid token: missing sub")

    return claims


def require_user(authorization: Optional[str] = None) -> dict:
    """FastAPI dependency: verify the ``Authorization: Bearer <jwt>`` header.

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
    from fastapi import HTTPException  # noqa: PLC0415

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
    pass
