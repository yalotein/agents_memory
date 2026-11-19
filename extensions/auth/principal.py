"""Canonical identity resolution: one principal, one scoping vocabulary.

This module is the M4 identity-unification seam (see
``docs/plans/2026-09-04-review-and-fix/identity-unification-decision.md``).
The platform has two authentication planes that both front the same memory
store:

* the **app seam** authenticates remote-verified Supabase GoTrue user JWTs
  (``extensions/custom_services/langchain_agent/auth/jwt_verify.py``) and roots
  identity in the ``sub`` claim;
* the **memory wedge** authenticates ``sk_am_`` API keys
  (:func:`extensions.auth.apikey.verify_key`) and roots identity in
  ``Identity(tenant, user)``.

This helper resolves *either* verified credential into ONE canonical
:class:`Principal`. It never verifies anything itself — callers pass
already-verified claims or an already-verified key identity, and every entry
point fails closed on missing/empty input.

Canonical contracts (decision record, "Canonical contracts"):

* ``principal_id`` := the GoTrue ``sub`` — the accountable human. JWT path:
  ``principal_id == tenant_id == user_id == claims["sub"]``. Key path,
  personal identity (``Identity.tenant == Identity.user``): the same,
  ``principal_id == tenant_id == user_id == sub``, so a user's JWT session
  and their provisioned keys address the SAME memory namespace. Key path,
  shared-scope identity (``Identity.tenant != Identity.user``, a team key):
  ``principal_id == user_id == Identity.user`` and
  ``tenant_id == Identity.tenant`` — the member is the principal, the team is
  only the memory namespace (team-shared memory, design §4.3).
* ``thread_id`` is the ONE canonical scoping term; ``investigation_id`` and
  ``session_id`` are edge aliases resolved by :func:`resolve_thread_id` before
  a value ever reaches the repo's :class:`~extensions.memory.repo.Scope`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .apikey import AuthError, Identity

__all__ = [
    "CANONICAL_SCOPE_TERM",
    "SCOPE_ALIASES",
    "Principal",
    "principal_from_account",
    "principal_from_claims",
    "principal_from_identity",
    "resolve_thread_id",
]

# The single scoping vocabulary. Everything downstream of this module speaks
# ``thread_id``; the aliases exist only at protocol edges.
CANONICAL_SCOPE_TERM = "thread_id"
SCOPE_ALIASES = ("investigation_id", "session_id")

# How the caller authenticated. Informational (auditing/logging); the trust
# decision has already been made by the plane-local verifier.
AuthMethod = Literal["session", "jwt", "api_key"]


@dataclass(frozen=True)
class Principal:
    """The one canonical identity every authenticated request resolves to.

    ``principal_id`` is the platform-wide identifier (the GoTrue ``sub``) —
    the accountable human. ``tenant_id``/``user_id`` carry the memory-store
    namespace dimensions so a caller can build a ``Scope`` without re-deriving
    them. For personal identities (provisioned keys, JWT sessions) all three
    are the same ``sub``. For a shared-scope (team) key, ``tenant_id`` is the
    team while ``principal_id``/``user_id`` stay the member's ``sub``.
    """

    principal_id: str
    tenant_id: str
    user_id: str
    auth_method: AuthMethod


def principal_from_claims(claims: dict) -> Principal:
    """Resolve verified GoTrue JWT claims to the canonical principal.

    ``claims`` must be the already-verified claim contract from
    :func:`jwt_verify.verify_token` (guarantees ``sub``). Fails closed:
    a missing/empty ``sub`` raises :class:`AuthError` (reason
    ``"missing_sub"``) rather than minting a principal from thin air.
    """
    sub = claims.get("sub") if isinstance(claims, dict) else None
    if not sub or not str(sub).strip():
        raise AuthError("verified claims missing 'sub'", reason="missing_sub")
    sub = str(sub)
    return Principal(
        principal_id=sub,
        tenant_id=sub,
        user_id=sub,
        auth_method="jwt",
    )


def principal_from_account(user_id: str) -> Principal:
    """Resolve a verified native session (0014) to the canonical principal.

    ``user_id`` is the account id returned by ``accounts.verify_session``;
    the account is personal, so tenant = user = principal id.
    """
    if not user_id or not str(user_id).strip():
        raise AuthError("session has no account", reason="missing_sub")
    user_id = str(user_id)
    return Principal(principal_id=user_id, tenant_id=user_id, user_id=user_id, auth_method="session")


def principal_from_identity(identity: Identity) -> Principal:
    """Resolve a verified ``sk_am_`` key identity to the canonical principal.

    ``identity`` is the :class:`Identity` returned by :func:`verify_key` for an
    ACTIVE key. Two shapes:

    * **Personal** (``Identity.tenant == Identity.user``): provisioned keys
      land in exactly the GoTrue ``sub`` namespace a JWT principal for the same
      account resolves to — ``principal_id == tenant_id == user_id``.
    * **Shared scope** (``Identity.tenant != Identity.user``, a team key): the
      *member* is the accountable principal, so ``principal_id == user_id ==
      Identity.user`` and the team is carried only by ``tenant_id``. This is
      defense-in-depth for any future HTTP route that opts into team scopes —
      the HTTP front door rejects shared identities in v1 (design §4.3, T11).
    """
    if identity is None:
        raise AuthError("no identity to resolve", reason="missing_identity")
    tenant = str(identity.tenant)
    if not tenant.strip():
        raise AuthError("identity has empty tenant", reason="missing_sub")
    user = str(identity.user)
    if tenant != user:
        return Principal(
            principal_id=user,
            tenant_id=tenant,
            user_id=user,
            auth_method="api_key",
        )
    return Principal(
        principal_id=tenant,
        tenant_id=tenant,
        user_id=user,
        auth_method="api_key",
    )


def resolve_thread_id(
    *,
    thread_id: str | None = None,
    investigation_id: str | None = None,
    session_id: str | None = None,
) -> str:
    """Resolve any scoping alias to the one canonical ``thread_id`` value.

    ``thread_id`` is canonical; ``investigation_id`` (memory MCP tool surface)
    and ``session_id`` (app seam request body) are edge aliases for the same
    dimension. Rules:

    * At most one alias may carry a value — passing two *different* non-empty
      values is a caller bug and raises :class:`AuthError` (reason
      ``"conflicting_scope"``).
    * All-empty means the caller gave no scope at all → fail closed with
      :class:`AuthError` (reason ``"missing_scope"``).

    The return value is what belongs in ``Scope(thread_id=...)``; whether it
    must be a UUID is the namespace's business (``Scope`` enforces that for
    ``namespace == "investigation"``).
    """
    values = {
        name: value
        for name, value in (
            (CANONICAL_SCOPE_TERM, thread_id),
            ("investigation_id", investigation_id),
            ("session_id", session_id),
        )
        if value is not None and str(value).strip()
    }
    if not values:
        raise AuthError(
            f"no {CANONICAL_SCOPE_TERM} (or alias) provided",
            reason="missing_scope",
        )
    distinct = set(values.values())
    if len(distinct) > 1:
        raise AuthError(
            f"conflicting scoping aliases: {sorted(values)}",
            reason="conflicting_scope",
        )
    return next(iter(distinct))
