"""Supabase user-token verification (removed with the JWT plane in P5-2).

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
The platform renders every :class:`AuthError` as ``UNAUTHORIZED`` (P4-2).

Trade-off vs. local HS256: one network round-trip per protected request and a
dependency on GoTrue availability (mapped to 502) — in exchange for needing only
URL + anon key and getting server-side session-revocation checks for free.
"""

from __future__ import annotations

import os

import httpx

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
