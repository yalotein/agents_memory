"""Auth seam for the orchestrator front door.

Three small, independently testable modules:

* :mod:`jwt_verify` — **remote** verification of Supabase user JWTs via
  ``GET {SUPABASE_URL}/auth/v1/user`` with the anon key (GoTrue enforces
  signature, ``exp``, and session revocation; the app holds no ``JWT_SECRET``
  and never decodes HS256 locally) + a FastAPI ``require_user`` dependency.
* :mod:`gotrue` — server-side GoTrue broker (``password_login`` / ``refresh`` /
  ``magic_link``).
* :mod:`provisioning` — ``sub`` → ``tenant_id`` mapping. Server-side upsert of
  a ``user_provisioning`` row is disabled on the URL+anon-key integration (it
  would require a service-role key, which this seam deliberately does not
  hold); ``provisioned`` is therefore always ``False``.

Importing this package does not import the submodules eagerly, so a consumer
that only needs ``jwt_verify`` does not pay for ``httpx`` (gotrue/provisioning)
unless it imports those modules explicitly.
"""

__all__ = ["gotrue", "jwt_verify", "provisioning"]
