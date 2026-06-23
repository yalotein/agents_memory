"""Auth seam for the orchestrator front door.

Three small, independently testable modules:

* :mod:`jwt_verify` — HS256 verification of Supabase user JWTs + a FastAPI
  ``require_user`` dependency.
* :mod:`gotrue` — server-side GoTrue broker (``password_login`` / ``refresh``).
* :mod:`provisioning` — ``sub`` → ``tenant_id`` mapping with best-effort
  ``user_provisioning`` upsert via the Supabase REST API.

Importing this package does not import the submodules eagerly, so a consumer
that only needs ``jwt_verify`` does not pay for ``httpx`` (gotrue/provisioning)
unless it imports those modules explicitly.
"""

__all__ = ["jwt_verify", "gotrue", "provisioning"]
