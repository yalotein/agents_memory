"""Auth core of the MCP server: key resolution, the ``_guard`` choke point,
scope builders and the shared tool helpers.

Moved verbatim from :mod:`extensions.memory.server` (P2-1);
``server`` re-exports the public names.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import text

from extensions.auth.apikey import (
    DEFAULT_PREFIX,
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    verify_key,
)
from extensions.auth.principal import Principal, principal_from_identity, resolve_thread_id

from . import teams
from .db import SCHEMA
from .envelope import auth_envelope as _auth_envelope
from .errors import MemoryError, MemoryErrorCode, MemoryErrorDetail
from .keyring import Keyring
from .repo import MemoryRepo, Scope
from .scopes import scope_for

# Where a tool finds the presented API key. A tool takes it as an explicit
# ``api_key`` argument (so the MCP client passes it per-call); if omitted we fall
# back to an env var for local/dev single-key runs.
API_KEY_ENV = "AGENTS_MEMORY_API_KEY"


# ---------------------------------------------------------------------------
# Auth seam: resolve an sk_am_ key -> Identity, backed by api_keys (hashed).
# ---------------------------------------------------------------------------


class KeyResolver:
    """Resolves an ``sk_am_`` API key to an :class:`Identity` via ``api_keys``.

    The lookup is keyed by the key's **hash** (never the plaintext), per the T1
    contract. It reads the row through the same engine the repo uses (am_app has
    SELECT on ``agents_memory.api_keys``). The DB lookup is the only place this
    server touches an identity store — there is no JWT path.

    A store-unreachable error during the lookup surfaces as
    :class:`MemoryStoreUnavailable` (structured), not a silent auth failure, so
    "DB is down" never looks like "bad key".
    """

    def __init__(self, repo: MemoryRepo, *, prefix: str = DEFAULT_PREFIX) -> None:
        self._repo = repo
        self._prefix = prefix

    def _lookup(self, key_hash: str) -> KeyRecord | None:
        """Map a key *hash* to a :class:`KeyRecord`, or ``None`` if unknown.

        Pluggable lookup for :func:`verify_key`. Reuses the repo's connection
        machinery so a dead DSN raises :class:`MemoryStoreUnavailable` rather
        than returning ``None`` (which would masquerade as an unknown key).
        """
        with self._repo._connect() as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT key_hash, tenant, user_id, status
                    FROM {SCHEMA}.api_keys
                    WHERE key_hash = :key_hash
                    """
                ),
                {"key_hash": key_hash},
            ).first()
        if row is None:
            return None
        status = KeyStatus.ACTIVE if row.status == "active" else KeyStatus.REVOKED
        return KeyRecord(
            key_hash=row.key_hash,
            identity=Identity(tenant=row.tenant, user=row.user_id),
            status=status,
        )

    def resolve(self, presented_key: str | None) -> Identity:
        """Verify ``presented_key`` and return its :class:`Identity`.

        Raises :class:`AuthError` (mapped to ``UNAUTHORIZED`` by the envelope)
        on a missing/malformed/unknown/revoked key.

        The membership exchange (design §4.3): a shared-scope identity
        (``tenant != user`` — a team key) additionally needs a live
        ``memberships(tenant, user)`` row. Failure raises :class:`MemoryError`
        with the ``NOT_FOUND`` code — deliberately the same closed envelope as
        a cross-tenant read, not an auth error. Because the api_keys trigger
        makes team keys unmintable without membership, this only ever fires
        for *removed* members, so it leaks no team existence. Enforcement is
        per-request: removal takes effect on the next resolve, exactly like
        key revocation.
        """
        identity = verify_key(presented_key or "", self._lookup, prefix=self._prefix)
        if identity.tenant != identity.user:
            self._assert_membership(identity)
        return identity

    def _assert_membership(self, identity: Identity) -> None:
        """Assert the shared-scope membership grant still exists."""
        with self._repo._connect() as conn:
            teams.assert_membership(conn, team=identity.tenant, user_id=identity.user)

    def resolve_workspace(self, identity: Identity, workspace_id: str | None) -> Identity:
        """Resolve a workspace selector against the authenticated user.

        A supplied id never grants access. Personal keys may select their own
        personal scope or a team with a live membership. Team keys stay within
        their already-authenticated team scope.
        """
        requested = str(workspace_id or "").strip()
        if not requested or requested == identity.tenant:
            return identity
        if identity.tenant != identity.user:
            raise MemoryError("no memory scope for this identity", code=MemoryErrorCode.NOT_FOUND)
        if requested == identity.user:
            return identity
        selected = Identity(tenant=requested, user=identity.user)
        self._assert_membership(selected)
        return selected

    def resolve_principal(self, presented_key: str | None) -> Principal:
        """Resolve ``presented_key`` to the M4 canonical :class:`Principal`.

        Thin composition of :meth:`resolve` (unchanged key verification) with
        :func:`extensions.auth.principal.principal_from_identity`. For keys
        provisioned via the app seam, ``principal_id == tenant == user ==
        sub`` — the same canonical namespace a GoTrue-JWT principal resolves
        to, so both identity planes address one memory namespace.
        """
        return principal_from_identity(self.resolve(presented_key))


@runtime_checkable
class KeyResolverProtocol(Protocol):
    """What ``_guard`` needs from a resolver (``KeyResolver`` and the test doubles)."""

    def resolve(self, presented_key: str | None) -> Identity: ...

    def resolve_workspace(self, identity: Identity, workspace_id: str | None) -> Identity: ...


@dataclass(frozen=True)
class ToolDeps:
    """What every tool-family registrar closes over."""

    repo: MemoryRepo
    index: Any  # RagflowIndex | stub | None
    resolver: KeyResolverProtocol
    keyring: Keyring | None


# ---------------------------------------------------------------------------
# Error envelope helpers — every tool returns the closed shape on failure.
# (The UNAUTHORIZED mapping itself is single-sourced in envelope.py, CQ-01.)
# ---------------------------------------------------------------------------


def _internal_envelope(message: str) -> dict[str, Any]:
    detail = MemoryErrorDetail(
        code=MemoryErrorCode.INTERNAL_ERROR,
        message=message,
    )
    return {"error": detail.to_dict()}


def _presented_key(
    keyring: Keyring | None,
    api_key: str | None,
    key_alias: str | None,
) -> str | None:
    """Pick the credential to present, in resolution order.

    1. an explicit ``api_key`` (the MCP client passes it per-call),
    2. a named ``key_alias`` looked up in the server key ring (M5 multi-key
       hosting — an unknown alias is the closed ``NOT_FOUND`` shape),
    3. the ``AGENTS_MEMORY_API_KEY`` env fallback for local/dev single-key runs.

    An empty-string ``api_key``/``key_alias`` is ignored, exactly the way the
    pre-M5 ``api_key or env`` fallback treated an empty key.
    """
    if api_key:
        return api_key
    if key_alias:
        if keyring is None:
            raise MemoryError(
                "key aliases are not configured on this server",
                code=MemoryErrorCode.NOT_FOUND,
                details={"alias": key_alias},
            )
        return keyring.resolve(key_alias)
    return os.environ.get(API_KEY_ENV)


def _guard(
    resolver: KeyResolverProtocol,
    work: Callable[[Identity], dict[str, Any]],
    *,
    keyring: Keyring | None = None,
    api_key: str | None = None,
    key_alias: str | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Run ``work`` under a resolved identity, converting any failure to an envelope.

    The single choke point shared by every tool:

    1. Resolve the presented credential -> :class:`Identity` (explicit key >
       key-ring alias > env fallback; auth failure -> ``UNAUTHORIZED``).
    2. Resolve the optional workspace selector against live membership, then
       invoke ``work(identity)`` (the per-tool repo call).
    3. Map structured :class:`MemoryError` (NOT_FOUND / VALIDATION_ERROR /
       MEMORY_STORE_UNAVAILABLE / ...) onto its own closed envelope — this is
       also how an unknown alias or a malformed key-ring file surfaces, never
       as a raw traceback.
    4. Catch anything unexpected as ``INTERNAL_ERROR`` — the client never sees a
       raw traceback, and a result is *always* either ``{...}`` or ``{"error": ...}``.
    """
    try:
        identity = resolver.resolve(_presented_key(keyring, api_key, key_alias))
        identity = resolver.resolve_workspace(identity, workspace_id)
    except AuthError as exc:
        return _auth_envelope(exc)
    except MemoryError as exc:  # e.g. unknown alias / store-unreachable during the key lookup
        return exc.to_envelope()

    try:
        return work(identity)
    except MemoryError as exc:
        return exc.to_envelope()
    except Exception as exc:
        return _internal_envelope(f"unexpected memory error: {type(exc).__name__}: {exc}")


def _scope(identity: Identity, investigation_id: str) -> Scope:
    """Build the investigation scope from the *authenticated* identity.

    ``investigation_id`` is the edge alias for the canonical ``thread_id``
    (M4 identity-unification decision); :func:`resolve_thread_id` performs the
    alias resolution and ``Scope`` still owns UUID/format validation. An empty
    id is passed through untouched so the ``VALIDATION_ERROR`` contract for a
    bad scope is unchanged. The scope itself comes from the one shared
    builder, :func:`scope_for` (design §4.4).
    """
    thread_id = (
        resolve_thread_id(investigation_id=investigation_id)
        if investigation_id and str(investigation_id).strip()
        else investigation_id
    )
    return scope_for(identity, namespace="investigation", thread_id=thread_id)


def _ns_scope(identity: Identity, namespace: str, thread_id: str) -> Scope:
    """Build a general-memory scope from the authenticated identity."""
    return scope_for(identity, namespace=namespace, thread_id=thread_id)


# Tag keys the server owns as audit signal (design §5 T13). A caller must
# never be able to forge them into the append-only event payload through
# caller-supplied tags — the real override is a repo-emitted event verb, and
# ``actor_sub``/``am_*`` keys are reserved for the platform. Any future
# reserved key takes the ``am_`` prefix, so the startswith rule covers it.
_RESERVED_TAG_KEYS = frozenset({"owner_override", "actor_sub"})


def _sanitize_tags(tags: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strip reserved keys from caller-supplied ``tags`` before the repo call.

    Stripped keys are dropped silently — never echoed back, never stored. The
    repo writes ``tags`` verbatim into the append-only event payload, so
    without this layer any member could fabricate
    ``{"owner_override": true, "actor_sub": ...}`` audit trail entries.
    """
    if not tags:
        return tags
    return {
        key: value
        for key, value in tags.items()
        if key not in _RESERVED_TAG_KEYS and not str(key).startswith("am_")
    }


def _index_purge_result(index: Any, tenant: str, event_id: str | None) -> dict[str, Any]:
    """Purge one derived-index copy and report the outcome honestly.

    Shared by ``forget`` and ``redact_quote`` (design §4.6, T6): Postgres is
    the source of truth — the caller's store mutation already succeeded — so
    the purge outcome is *reported*, never swallowed and never fabricated:
    ``index_purged: true`` only when the delete ran, otherwise
    ``index_purged: false`` plus a machine-readable ``index_warning`` reason
    (unconfigured index, unavailable record event_id, or a RAGFlow-side
    failure).
    """
    if index is None or getattr(index, "is_noop", False):
        return {
            "index_purged": False,
            "index_warning": (
                "ragflow_not_configured: set RAGFLOW_API_KEY so the derived "
                "RAGFlow semantic index copy is purged too"
            ),
        }
    if event_id is None:
        return {
            "index_purged": False,
            "index_warning": (
                "index_purge_skipped: the record event_id is not available "
                "from the store result — the index copy may still exist"
            ),
        }
    try:
        purged = index.delete_memory(tenant, event_id)
    except Exception as exc:
        return {
            "index_purged": False,
            "index_warning": f"ragflow_delete_failed: {type(exc).__name__}: {exc}",
        }
    if not purged:
        return {
            "index_purged": False,
            "index_warning": "ragflow_delete_failed (see server logs)",
        }
    return {"index_purged": True}
