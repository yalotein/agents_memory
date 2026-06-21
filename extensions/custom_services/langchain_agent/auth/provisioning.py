"""Identity → tenant resolution and best-effort user provisioning.

The Supabase ``sub`` claim is the platform's tenant identity (the
``user_provisioning`` table is keyed on ``sub`` with RLS on
``auth.jwt()->>'sub'``). :func:`tenant_for` maps verified claims to a tenant
record and, when service-role credentials are configured, upserts a row into
``user_provisioning`` via the Supabase REST API.

Provisioning is **best effort**: it never raises. If config is missing or the
upsert fails, we degrade to ``provisioned=False`` and the caller still gets a
usable tenant mapping (``tenant_id == sub``).
"""

from __future__ import annotations

import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

# Short timeout: provisioning is on the request hot path and must never block.
_TIMEOUT = httpx.Timeout(5.0, connect=3.0)

_TABLE = "user_provisioning"


def tenant_for(claims: dict) -> dict:
    """Resolve verified JWT claims to a tenant record.

    ``tenant_id`` is derived from ``claims["sub"]`` (identity == tenant here).
    Returns ``{"sub", "tenant_id", "email", "provisioned"}``.

    When ``SUPABASE_URL`` and ``SUPABASE_SERVICE_ROLE_KEY`` are both set, a
    best-effort upsert into ``user_provisioning`` is attempted and
    ``provisioned`` reflects whether it succeeded. With config missing or any
    error, ``provisioned`` is ``False`` and no exception escapes.
    """
    sub = claims.get("sub")
    if not sub:
        # Callers pass already-verified claims (verify_token guarantees sub),
        # but stay defensive: a missing sub means no tenant.
        raise ValueError("claims missing 'sub'; cannot resolve tenant")

    tenant_id = sub
    email = claims.get("email")

    record = {
        "sub": sub,
        "tenant_id": tenant_id,
        "email": email,
        "provisioned": False,
    }

    record["provisioned"] = _maybe_upsert(sub=sub, tenant_id=tenant_id, email=email)
    return record


def _maybe_upsert(*, sub: str, tenant_id: str, email: Optional[str]) -> bool:
    """Best-effort upsert into ``user_provisioning``; never raises.

    Returns ``True`` only when service-role config is present *and* the REST
    upsert returns a 2xx. Any missing config, transport error, or non-2xx
    response degrades to ``False`` (logged at debug/warning).
    """
    base_url = os.environ.get("SUPABASE_URL")
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not base_url or not service_key:
        logger.debug("provisioning skipped: SUPABASE_URL/SERVICE_ROLE_KEY not set")
        return False

    url = f"{base_url.rstrip('/')}/rest/v1/{_TABLE}"
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
        # Upsert semantics: merge on the primary key (sub) instead of erroring
        # on conflict, and don't ask PostgREST to return the row.
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    payload = {"sub": sub, "tenant_id": tenant_id}
    if email is not None:
        payload["email"] = email

    try:
        resp = _post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        logger.warning("provisioning upsert failed (transport): %s", exc)
        return False

    if 200 <= resp.status_code < 300:
        return True

    logger.warning(
        "provisioning upsert returned %s for sub=%s", resp.status_code, sub
    )
    return False


def _post(url: str, *, headers: dict, json: dict) -> httpx.Response:
    """Single seam for the outbound REST POST (monkeypatchable in tests)."""
    return httpx.post(url, headers=headers, json=json, timeout=_TIMEOUT)
