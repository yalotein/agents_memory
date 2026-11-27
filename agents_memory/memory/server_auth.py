"""Auth core of the MCP server: key resolution, the ``_guard`` choke point,
scope builders and the shared tool helpers.

Moved verbatim from :mod:`agents_memory.memory.server` (P2-1);
``server`` re-exports the public names.
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from agents_memory.auth.apikey import (
    DEFAULT_PREFIX,
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    hash_key,
    verify_key,
)
from agents_memory.auth.principal import Principal, principal_from_identity, resolve_thread_id

from . import keymint, teams
from .db import SCHEMA
from .envelope import auth_envelope as _auth_envelope
from .error_catalog import error_body, hint, warning
from .errors import (
    REQUEST_ID,
    MemoryError,
    MemoryErrorCode,
    MemoryStoreUnavailable,
    ValidationError,
)
from .keyring import KEY_ALIAS_ENV, Keyring
from .repo import MemoryRepo, Scope
from .scopes import scope_for

logger = logging.getLogger(__name__)

# Credentials never travel as tool arguments: a transport that authenticated
# the caller sets CALLER_IDENTITY; a stdio server falls back to this env key.
API_KEY_ENV = "AGENTS_MEMORY_API_KEY"

CALLER_IDENTITY: ContextVar[Identity | None] = ContextVar("CALLER_IDENTITY", default=None)

SCOPE_SENTENCE = (
    "Acts in the selected workspace (workspace_id; default: the key's workspace). "
    "In a team workspace results include all members' items."
)


@contextmanager
def acting_as(identity: Identity) -> Iterator[None]:
    """Run tool calls as an already-authenticated ``identity``."""
    token = CALLER_IDENTITY.set(identity)
    try:
        yield
    finally:
        CALLER_IDENTITY.reset(token)


# ---------------------------------------------------------------------------
# Auth seam: resolve an sk_am_ key -> Identity, backed by api_keys (hashed).
# ---------------------------------------------------------------------------


class KeyResolver:
    """Resolves an ``sk_am_`` API key to an :class:`Identity` via ``api_keys``.

    The lookup is keyed by the key's **hash** (never the plaintext), per the T1
    contract. It reads the row through the same engine the repo uses, via the
    ``am_key_lookup`` definer function (no tenant context exists yet). The DB lookup is the only place this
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
        # No tenant is known yet: the definer lookup reads the key row past RLS.
        with self._repo._connect(tenant=None, user=None) as conn:
            row = conn.execute(
                text(f"SELECT * FROM {SCHEMA}.am_key_lookup(:key_hash)"),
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
        with the closed ``WORKSPACE_NOT_AVAILABLE`` code, not an auth error. Because the api_keys trigger
        makes team keys unmintable without membership, this only ever fires
        for *removed* members, so it leaks no team existence. Enforcement is
        per-request: removal takes effect on the next resolve, exactly like
        key revocation.

        A key that resolves is then stamped as used (migration 0025): its row's
        ``last_used_at`` is written at most once every
        :data:`keymint.KEY_USE_INTERVAL_S`, in the key's own context.
        """
        presented = presented_key or ""
        identity = verify_key(presented, self._lookup, prefix=self._prefix)
        if identity.tenant != identity.user:
            self._assert_membership(identity)
        self._mark_used(presented, identity)
        return identity

    def _mark_used(self, presented_key: str, identity: Identity) -> None:
        """Stamp a verified key's last use, in the key's own context.

        The stamp is advisory. This process tries at most once per interval for one key
        (:func:`keymint.use_is_due`), so the request path sends no write for a key it has just
        tried. A stamp that cannot be written (the store dropped, a schema from before 0025, a
        row held elsewhere) is logged by the error's type only and never fails, nor holds up,
        a verified key. The key itself is not logged.
        """
        key_hash = hash_key(presented_key)
        if not keymint.use_is_due(key_hash):
            return
        try:
            with self._repo._begin(tenant=identity.tenant, user=identity.user) as conn:
                keymint.mark_used(conn, key_hash)
        except (MemoryStoreUnavailable, SQLAlchemyError) as exc:
            # A store error names its cause (the class only); the text can carry SQL or a DSN.
            cause = exc.detail.details.get("cause") if isinstance(exc, MemoryError) else None
            logger.warning(
                "api_keys.last_used_at was not written (%s)", cause or type(exc).__name__
            )

    def _assert_membership(self, identity: Identity) -> None:
        """Assert the shared-scope membership grant still exists."""
        with self._repo._connect(tenant=None, user=identity.user) as conn:
            teams.assert_membership(conn, team=identity.tenant, user_id=identity.user)

    def resolve_workspace(self, identity: Identity, workspace_id: str | None) -> Identity:
        """Resolve a workspace selector against the authenticated user.

        A supplied id never grants access. Personal keys may select their own
        personal scope (``"personal"`` is an alias for it) or a team with a
        live membership. Pinned (team) keys stay within their team scope.
        """
        requested = str(workspace_id or "").strip()
        if requested == "personal":
            requested = identity.user
        if not requested or requested == identity.tenant:
            return identity
        if identity.tenant != identity.user:
            raise MemoryError(code=MemoryErrorCode.PINNED_KEY_NOT_ALLOWED)
        if requested == identity.user:
            return identity
        selected = Identity(tenant=requested, user=identity.user)
        self._assert_membership(selected)
        return selected

    def resolve_principal(self, presented_key: str | None) -> Principal:
        """Resolve ``presented_key`` to the M4 canonical :class:`Principal`.

        Thin composition of :meth:`resolve` (unchanged key verification) with
        :func:`agents_memory.auth.principal.principal_from_identity`. For keys
        provisioned via the app seam, ``principal_id == tenant == user ==
        sub`` — the same canonical namespace a native session resolves
        to, so both credentials address one memory namespace.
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
    env_credentials: bool = True

    def guard(
        self,
        work: Callable[[Identity], dict[str, Any]],
        workspace_id: str | None = None,
        *,
        scoped: bool = True,
    ) -> dict[str, Any]:
        return _guard(
            self.resolver,
            work,
            keyring=self.keyring,
            workspace_id=workspace_id,
            env_credentials=self.env_credentials,
            scoped=scoped,
        )


# ---------------------------------------------------------------------------
# Error envelope helpers — every tool returns the closed shape on failure.
# (The UNAUTHORIZED mapping itself is single-sourced in envelope.py, CQ-01.)
# ---------------------------------------------------------------------------


def _internal_envelope(exc: Exception) -> dict[str, Any]:
    # Only the exception type travels: its text can carry SQL, DSNs or argument values.
    return error_body("INTERNAL_ERROR", details={"exception": type(exc).__name__})


def _presented_key(keyring: Keyring | None) -> str | None:
    """The operator credential: ``AGENTS_MEMORY_API_KEY``, then the key-ring
    entry named by ``AGENTS_MEMORY_KEY_ALIAS`` (an unknown alias is the closed
    ``NOT_FOUND`` shape). An empty env value counts as unset."""
    key = os.environ.get(API_KEY_ENV)
    if key:
        return key
    alias = os.environ.get(KEY_ALIAS_ENV)
    if not alias:
        return None
    if keyring is None or not keyring.configured:
        raise MemoryError(
            "key_alias is not supported on this server (AGENTS_MEMORY_KEYRING unset)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"fields": [{"field": KEY_ALIAS_ENV, "reason": "keyring_unset"}]},
        )
    return keyring.resolve(alias)


def _degraded_warning(result: dict[str, Any]) -> dict[str, Any] | None:
    """Map an honest degraded/purge report onto its catalog success warning."""
    if result.get("degraded"):
        reason = str(result.get("reason") or "")
        if reason.startswith(("ragflow_not_configured", "ragflow_index_not_configured")):
            return warning("RAGFLOW_UNCONFIGURED")
        if reason.startswith("ragflow_dataset_unavailable"):
            return warning("DATASET_UNAVAILABLE")
        if reason.startswith("workspace_preparing"):
            return warning("WORKSPACE_PREPARING")
        return warning("RAGFLOW_UNAVAILABLE")
    if result.get("index_purged") is False:
        failed = str(result.get("index_warning") or "").startswith("ragflow_delete_failed")
        return warning("INDEX_PURGE_FAILED" if failed else "INDEX_PURGE_SKIPPED")
    return None


def _guard(
    resolver: KeyResolverProtocol, work: Callable[[Identity], dict[str, Any]], **kw: Any
) -> dict[str, Any]:
    """:func:`_guarded` under a request id: in process (stdio MCP, local ``am``) no HTTP middleware
    set one, so the call gets its own and the log lines it writes (provider faults) name it."""
    if REQUEST_ID.get() != "-":
        return _guarded(resolver, work, **kw)
    token = REQUEST_ID.set(str(uuid.uuid4()))
    try:
        return _guarded(resolver, work, **kw)
    finally:
        REQUEST_ID.reset(token)


def _guarded(
    resolver: KeyResolverProtocol,
    work: Callable[[Identity], dict[str, Any]],
    *,
    keyring: Keyring | None = None,
    workspace_id: str | None = None,
    env_credentials: bool = True,
    scoped: bool = True,
) -> dict[str, Any]:
    """Run ``work`` under a resolved identity, converting any failure to an envelope.

    The single choke point shared by every tool:

    1. Identity: ``CALLER_IDENTITY`` (set by an authenticating transport),
       else (only when ``env_credentials``) the operator env key or key-ring
       alias; auth failure -> ``UNAUTHORIZED`` with a hint naming the env var.
    2. Resolve the optional workspace selector against live membership, then
       invoke ``work(identity)``.
    3. Structured :class:`MemoryError` -> its closed envelope; anything else
       -> ``INTERNAL_ERROR``. Never a raw traceback.
    4. A success echoes ``workspace_id`` (scoped tools); a degraded or
       purge-skipped result becomes a ``warnings[]`` entry, and the internal
       ``degraded``/``reason`` flags never reach the caller.
    """
    try:
        identity = CALLER_IDENTITY.get()
        if identity is None:
            identity = resolver.resolve(_presented_key(keyring) if env_credentials else None)
        identity = resolver.resolve_workspace(identity, workspace_id)
    except AuthError as exc:
        envelope = _auth_envelope(exc)
        details = envelope["error"]["details"]
        details["hint"] = hint("UNAUTHORIZED", "en")
        return envelope
    except MemoryError as exc:  # e.g. unknown alias / store-unreachable during the key lookup
        return exc.to_envelope()

    try:
        result = work(identity)
    except MemoryError as exc:
        return exc.to_envelope()
    except Exception as exc:
        return _internal_envelope(exc)
    if isinstance(result, dict) and "error" not in result:
        if scoped:
            result.setdefault("workspace_id", identity.tenant)
        degraded = _degraded_warning(result)
        if degraded:
            result["warnings"] = [*result.get("warnings", ()), degraded]
        if "degraded" in result:  # record_ruled_out's own "reason" field stays
            del result["degraded"]
            result.pop("reason", None)
    return result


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


def _paged(
    key: str, limit: int, cursor: str | None, fetch: Callable[[int, int], list]
) -> dict[str, Any]:
    """``{key: rows, next_cursor}`` for one page; the cursor is the urlsafe base64 offset the
    control routes use. ``fetch(n, offset)`` reads ``limit + 1`` rows to detect a next page."""
    if not 1 <= limit <= 200:
        raise ValidationError("limit must be 1..200", details={"field": "limit"})
    try:
        offset = int(base64.urlsafe_b64decode(cursor.encode()).decode()) if cursor else 0
    except (ValueError, binascii.Error, UnicodeDecodeError):
        offset = -1
    if offset < 0:
        raise ValidationError("cursor is invalid", details={"field": "cursor"})
    rows = fetch(limit + 1, offset)
    more = len(rows) > limit
    nxt = base64.urlsafe_b64encode(str(offset + limit).encode()).decode() if more else None
    return {key: rows[:limit], "next_cursor": nxt}


# Tag keys the server owns as audit signal (design §5 T13). ``owner_override`` and
# ``actor_sub`` belong to a real owner override, which only the repository writes, as its
# own event verb, and ``am_*`` keys are reserved for the platform. A caller's tags never
# reach the event log (the repo keeps them out of the payload); the strip below keeps these
# keys out of the note's stored ``tags`` row, where one would read as the server's own
# signal. Any future reserved key takes the ``am_`` prefix, so the startswith rule covers it.
_RESERVED_TAG_KEYS = frozenset({"owner_override", "actor_sub"})


def _sanitize_tags(tags: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strip reserved keys from caller-supplied ``tags`` before the repo call.

    Stripped keys are dropped silently — never echoed back, never stored. Caller tags are
    written to the note's ``memories.tags`` row and never to the event log, and the real
    override is a repository-written verb; without this layer a member could still store
    ``{"owner_override": true, "actor_sub": ...}`` on a note, reading as the server's own.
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
