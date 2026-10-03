"""Identity → tenant resolution.

The Supabase ``sub`` claim is the platform's tenant identity. :func:`tenant_for`
maps verified claims to a tenant record (``tenant_id == sub``).

Server-side provisioning (writing a ``user_provisioning`` row) is **disabled** in
the URL+anon-only integration: it would require a service-role key, which the app
deliberately does not hold. ``provisioned`` is therefore always ``False`` from
:func:`tenant_for` (the JWT plane). ``GET /tenant`` in ``app.py`` reports
``provisioned: True`` for ``sk_am_`` key-plane callers — the presented key is
itself the provisioned credential. To
re-enable provisioning without a service-role key, have the caller pass the
user's own validated Bearer token and upsert under an RLS policy on
``auth.jwt()->>'sub'`` (see docs/SUPABASE_PIGSTY_INTEGRATION.md, Option B).
"""

from __future__ import annotations


def tenant_for(claims: dict) -> dict:
    """Resolve verified JWT claims to a tenant record.

    ``tenant_id`` is derived from ``claims["sub"]`` (identity == tenant here).
    Returns ``{"sub", "tenant_id", "email", "provisioned"}`` with
    ``provisioned`` always ``False`` (no service-role write on the URL+anon path).
    """
    sub = claims.get("sub")
    if not sub:
        # Callers pass already-verified claims (verify_token guarantees sub),
        # but stay defensive: a missing sub means no tenant.
        raise ValueError("claims missing 'sub'; cannot resolve tenant")

    return {
        "sub": sub,
        "tenant_id": sub,
        "email": claims.get("email"),
        "provisioned": False,
    }
