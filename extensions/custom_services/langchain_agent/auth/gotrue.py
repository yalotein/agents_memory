"""Server-side GoTrue (Supabase Auth) broker.

The orchestrator owns login: a client posts credentials to *our* backend, and
the backend talks to GoTrue here. That keeps the anon key server-side and gives
us one place to broker password + refresh-token grants.

Reads ``SUPABASE_URL`` and ``SUPABASE_ANON_KEY`` from the environment. The HTTP
call goes through the module-level :func:`_post` helper so tests can monkeypatch
it without a live network.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from .jwt_verify import AuthError

# Conservative network timeout: connect + read should never hang a request
# thread indefinitely against a slow/dead GoTrue.
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


def _supabase_url() -> str:
    url = os.environ.get("SUPABASE_URL")
    if not url:
        raise AuthError("SUPABASE_URL not configured", status_code=500)
    return url.rstrip("/")


def _anon_key() -> str:
    key = os.environ.get("SUPABASE_ANON_KEY")
    if not key:
        raise AuthError("SUPABASE_ANON_KEY not configured", status_code=500)
    return key


def _post(url: str, *, headers: dict, json: dict) -> httpx.Response:
    """Single seam for the outbound POST.

    Isolated as a module-level function so tests can monkeypatch
    ``gotrue._post`` (or ``httpx.post``) and assert request shape / inject
    canned responses with no live network.
    """
    return httpx.post(url, headers=headers, json=json, timeout=_TIMEOUT)


def _token_request(grant_type: str, body: dict) -> dict:
    """POST a token grant to GoTrue and normalise the response.

    Returns the parsed JSON on HTTP 200. Any non-200 (or transport error) is
    surfaced as :class:`AuthError` carrying the upstream status and a best-effort
    detail message extracted from the GoTrue error body.
    """
    url = f"{_supabase_url()}/auth/v1/token?grant_type={grant_type}"
    headers = {
        "apikey": _anon_key(),
        "Content-Type": "application/json",
    }

    try:
        resp = _post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise AuthError(f"auth upstream unreachable: {exc}", status_code=502) from exc

    if resp.status_code != 200:
        detail = _error_detail(resp)
        # Map GoTrue 4xx (bad creds, etc.) to 401 for the client; preserve 5xx.
        status = resp.status_code if resp.status_code >= 500 else 401
        raise AuthError(detail, status_code=status)

    try:
        return resp.json()
    except ValueError as exc:
        # httpx raises json.JSONDecodeError (a ValueError subclass) on a body
        # that 200'd but isn't JSON — treat as a bad gateway.
        raise AuthError("auth upstream returned non-JSON", status_code=502) from exc


def _error_detail(resp: httpx.Response) -> str:
    """Extract a caller-safe error message from a GoTrue error response."""
    try:
        data: Any = resp.json()
    except Exception:
        return f"auth failed (status {resp.status_code})"

    if isinstance(data, dict):
        for key in ("error_description", "msg", "error", "message"):
            val = data.get(key)
            if isinstance(val, str) and val:
                return val
    return f"auth failed (status {resp.status_code})"


def password_login(email: str, password: str) -> dict:
    """Exchange email + password for a Supabase session.

    POSTs ``grant_type=password`` to GoTrue. On success returns the parsed
    session JSON (``access_token``, ``refresh_token``, ``expires_in``, ``user``,
    …). On failure raises :class:`AuthError` with the upstream status/detail.
    """
    return _token_request("password", {"email": email, "password": password})


def refresh(refresh_token: str) -> dict:
    """Exchange a refresh token for a fresh session.

    POSTs ``grant_type=refresh_token`` to GoTrue. Same success/failure contract
    as :func:`password_login`.
    """
    return _token_request("refresh_token", {"refresh_token": refresh_token})


def magic_link(email: str) -> dict:
    """Request a Supabase magic-link/OTP email for the given address.

    POSTs to ``/auth/v1/otp``. On success GoTrue queues the email and returns a
    lightweight acknowledgement; we surface ``{"sent": True}``. Failures are
    surfaced as :class:`AuthError` with the upstream status/detail.
    """
    url = f"{_supabase_url()}/auth/v1/otp"
    headers = {
        "apikey": _anon_key(),
        "Content-Type": "application/json",
    }

    try:
        resp = _post(url, headers=headers, json={"email": email})
    except httpx.HTTPError as exc:
        raise AuthError(f"auth upstream unreachable: {exc}", status_code=502) from exc

    if resp.status_code != 200:
        detail = _error_detail(resp)
        status = resp.status_code if resp.status_code >= 500 else 401
        raise AuthError(detail, status_code=status)

    try:
        return resp.json()
    except ValueError as exc:
        raise AuthError("auth upstream returned non-JSON", status_code=502) from exc
