"""MCP server (FastMCP) — the front door to the agents_memory wedge (T4).

This wires the two halves built in T1 and T2/T3 together:

* **Auth (T1).** Every tool resolves an :class:`~extensions.auth.apikey.Identity`
  from a presented ``sk_am_`` API key *before* touching the store. ``am`` is the
  authenticator: the key maps to ``(tenant, user)`` and that identity — never a
  client-supplied value — is what scopes the memory. Keys are hashed at rest in
  ``agents_memory.api_keys``; the lookup is keyed by hash. No Supabase user-JWT
  is ever in this path (``gotrue.py``/``jwt_verify.py`` are not imported).
  Per the M4 identity-unification decision, ``KeyResolver.resolve_principal``
  further maps the verified identity onto the canonical
  :class:`~extensions.auth.principal.Principal` (``principal_id = tenant``;
  provisioned keys carry ``tenant == user == sub``, the GoTrue ``sub`` namespace
  the app seam resolves to) — one principal namespace across both planes.
  Per the M5 multi-key-hosting decision, the presented key may instead be a
  ``key_alias`` resolved through the server key ring
  (:mod:`~extensions.memory.keyring`, ``$AGENTS_MEMORY_KEYRING``): explicit
  ``api_key`` > alias > env fallback, all inside ``_guard``, so an unknown
  alias degrades to the same closed envelope as any other ``MemoryError``.
* **Store (T2/T3).** Each tool delegates to :class:`~extensions.memory.repo.MemoryRepo`,
  scoped by ``Scope(identity.tenant, identity.user, investigation_id)``. By
  default the key supplies the tenant; a personal key may select a joined team
  with ``workspace_id``, which is revalidated against live membership before
  any operation. A client-supplied id alone never grants the scope.

Tool ordering is deliberate and load-bearing: the **memory verbs come first** —
``start_investigation``, ``record_finding``, ``record_ruled_out``,
``record_claim_provenance``, ``recall_investigation``, ``what_have_we_ruled_out``,
``provenance_for``, ``redact_quote``, ``list_investigations`` — then the
agent's-own-index retrieval verb ``search_memory``, then the corpus
file-ingest verbs (``corpus_upload``, ``corpus_parse``, ``corpus_documents`` —
the option-(b) thin layer over RAGFlow's ``/api/v1/datasets/{id}/documents``),
and exactly one ``search_corpus``
(a thin proxy to RAGFlow retrieval that degrades honestly when unconfigured,
never fabricates) registered *last among the retrieval verbs*. The
team-discovery verb ``list_my_teams`` and the operator's read-only
annotation operations, ``list_my_teams``, ``list_accessible_workspaces``, and
``index_projection_stats`` (index backpressure counters) follow the retrieval
verbs (additive tools). The
headline of this product is memory,
not retrieval; the registration order is what an MCP client sees in
``tools/list``, so retrieval must never sit above the memory verbs.

**Proactive-capture UX.** The tool descriptions are written so the agent
*proposes* findings / ruled-out directions / provenance to record as a
by-product of the analyst's reasoning (the analyst just confirms). Recording is
meant to be low-friction: if capture is manual extra work, the analyst skips it
under deadline pressure and the memory bet fails on empty data.

Every failure is returned as the **closed error envelope** (the
``MemoryErrorCode``/``MemoryErrorDetail`` shape from :mod:`extensions.memory.errors`),
including auth failures (``UNAUTHORIZED``) and the DSN-unreachable invariant
(``MEMORY_STORE_UNAVAILABLE``) — never a silent empty result, never a raw
traceback to the client.
"""

from __future__ import annotations

import atexit
import base64
import binascii
import logging
import os
import sys
import uuid
from collections.abc import Callable
from typing import Any, Literal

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

from . import annotations as document_annotations
from . import prompt_templates
from ._dsn import APP_DSN_ENV, resolve_dsn
from .envelope import auth_envelope as _auth_envelope
from .errors import (
    MemoryError,
    MemoryErrorCode,
    MemoryErrorDetail,
    MemoryStoreUnavailable,
    ValidationError,
)
from .keyring import Keyring
from .ragflow_index import RagflowIndex
from .recall import DEFAULT_ENVELOPE_CHAR_BUDGET
from .repo import MemoryRepo, Scope
from .scopes import scope_for
from .teams import list_teams_for_user

SCHEMA = "agents_memory"

logger = logging.getLogger(__name__)

# Where a tool finds the presented API key. A tool takes it as an explicit
# ``api_key`` argument (so the MCP client passes it per-call); if omitted we fall
# back to an env var for local/dev single-key runs.
API_KEY_ENV = "AGENTS_MEMORY_API_KEY"

# Corpus tools resolve their dataset server-side from the authenticated
# identity (see ``_corpus_bound_dataset``); there is deliberately no
# env-configured corpus dataset — a fixed default would bypass per-tenant
# binding under the server's RAGFLOW_API_KEY.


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
            row = conn.execute(
                text(
                    f"""
                    SELECT 1 FROM {SCHEMA}.memberships
                    WHERE tenant = :tenant AND user_id = :user_id
                    LIMIT 1
                    """
                ),
                {"tenant": identity.tenant, "user_id": identity.user},
            ).first()
        if row is None:
            raise MemoryError(
                "no memory scope for this identity",
                code=MemoryErrorCode.NOT_FOUND,
            )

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
    resolver: KeyResolver,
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


# ---------------------------------------------------------------------------
# Corpus file-ingest helpers (option (b) — thin layer over the RagflowIndex
# seam; the degraded-envelope contract mirrors search_corpus exactly).
# ---------------------------------------------------------------------------


def _corpus_gate(index: Any) -> str | None:
    """Unconfigured-index check shared by the corpus tools.

    Returns the honest degraded reason, or ``None`` when the index is live.
    A caller must be able to trust that a non-degraded corpus result is real
    retrieval/ingest against RAGFlow — never fabricated placeholder data.
    """
    if index is None or getattr(index, "is_noop", False):
        return "ragflow_not_configured: set RAGFLOW_API_KEY to use the real corpus"
    return None


def _corpus_bound_dataset(index: Any, identity: Identity, explicit: str | None) -> str | None:
    """Resolve the corpus dataset server-side from the authenticated identity.

    Follows the wedge write-through convention (``RagflowIndex.ensure_dataset``):
    the tenant's dataset is resolved — created if first seen — per identity,
    exactly the path ``upsert_memory`` takes.  A caller-supplied ``dataset_id``
    is honored only when it matches that resolved id; any other id collapses
    to the ownership-404 ``NOT_FOUND`` envelope — the same shape as a
    cross-tenant repo read — and is never probed against RAGFlow, so it leaks
    nothing about other tenants' datasets.

    Returns the bound dataset id, or ``None`` when the live index could not
    resolve it (the caller degrades honestly — that is a failure, not a
    binding violation).
    """
    bound = index.ensure_dataset(identity.tenant)
    if bound is None:
        return None
    requested = explicit.strip() if explicit else ""
    if requested and requested != bound:
        raise MemoryError(
            "corpus dataset is not bound to this identity",
            code=MemoryErrorCode.NOT_FOUND,
            details={"dataset_id": requested},
        )
    return bound


def _corpus_dataset_unavailable() -> dict[str, Any]:
    return {
        "degraded": True,
        "reason": (
            "ragflow_dataset_unavailable: the tenant corpus dataset could not "
            "be resolved (see server logs)"
        ),
    }


def _decode_file_content(*, content: str | None, content_base64: str | None) -> bytes:
    """Resolve the corpus_upload file body; bad input -> closed VALIDATION_ERROR."""
    if content is not None and content_base64 is not None:
        raise ValidationError("pass either content or content_base64, not both")
    if content is None and content_base64 is None:
        raise ValidationError("file content is required: pass content or content_base64")
    if content is not None:
        if not content:
            raise ValidationError("content must not be empty")
        return content.encode("utf-8")
    assert content_base64 is not None
    if not content_base64.strip():
        raise ValidationError("content_base64 must not be empty")
    try:
        return base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError(f"content_base64 is not valid base64: {exc}") from exc


# ---------------------------------------------------------------------------
# Server construction + tool registration (ORDER MATTERS — memory verbs first).
# ---------------------------------------------------------------------------


def _dispose_server_resources(repo: MemoryRepo, index: Any) -> None:
    """Best-effort disposal of the server-owned resource pools at process exit.

    Registered with :func:`atexit.register` ONLY on ``build_server``'s
    env-default construction path — an injected repo/index is caller-owned
    (tests dispose it themselves). Without this hook the repo's SQLAlchemy
    engine pool and the ``RagflowIndex`` httpx connection pool (when the SDK
    is absent, its only real transport) are constructed but never disposed,
    leaking connections across the app's lifetime. Never raises: a shutdown
    hook that fails must not mask the real exit path.
    """
    try:
        repo.dispose()
    except Exception:
        logger.debug("server exit: repo disposal failed", exc_info=True)
    client = getattr(index, "_client", None)
    close = getattr(client, "aclose", None) or getattr(client, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            logger.debug("server exit: index client close failed", exc_info=True)


# The canonical registration order. Tests assert the live tool list matches this
# and that no search/retrieve verb sits above the memory verbs.
TOOL_ORDER: tuple[str, ...] = (
    "start_investigation",
    "record_finding",
    "record_ruled_out",
    "record_claim_provenance",
    "recall_investigation",
    "what_have_we_ruled_out",
    "provenance_for",
    "redact_quote",
    "list_investigations",
    "remember",
    "recall",
    "forget",
    "recall_latest",
    "list_my_memory",
    "search_memory",
    "corpus_upload",
    "corpus_parse",
    "corpus_documents",
    "search_corpus",
    "create_annotation",
    "list_annotations",
    "delete_annotation",
    "list_my_teams",
    "list_accessible_workspaces",
    "index_projection_stats",
    "list_prompt_templates",
    "create_prompt_template",
    "update_prompt_template",
    "delete_prompt_template",
)


def build_server(
    *,
    repo: MemoryRepo | None = None,
    index: RagflowIndex | None = None,
    name: str = "agents_memory",
    keyring: Keyring | None = None,
):
    """Construct the FastMCP server with all tools registered in canonical order.

    ``repo`` is injectable for tests (pass a ``MemoryRepo.bound(conn)`` running in
    a rolled-back transaction); in production it defaults to
    :meth:`MemoryRepo.from_env` (am_app over ``AGENTS_MEMORY_DSN``). On that
    env-default path the server OWNS the constructed resources and registers
    an ``atexit`` hook disposing the repo engine pool and the index httpx pool
    at process exit (FastMCP stdio has no shutdown hook); an injected repo is
    caller-owned and registers nothing.
    ``index`` is the corpus seam (upload/parse/list) the corpus tools call; it
    defaults to :meth:`RagflowIndex.from_env`, or — when a repo is injected —
    to whatever index that repo was bound to (tests pass a recording stub).
    ``keyring`` is the alias -> ``sk_am_`` key map consulted when a tool is
    called with ``key_alias`` (M5 multi-key hosting); it is injectable for
    tests and defaults to a lazy load from ``AGENTS_MEMORY_KEYRING``, so a
    server built while that env var is unset never touches the filesystem.
    """
    from mcp.server.fastmcp import FastMCP

    if repo is None:
        if index is None:
            index = RagflowIndex.from_env()
        repo = MemoryRepo.from_env(index=index)
        # REL-05: the env-default path owns these resources (an injected repo
        # is caller-owned). FastMCP stdio has no shutdown hook, so dispose the
        # engine pool + httpx pool at process exit.
        atexit.register(_dispose_server_resources, repo, index)
    elif index is None:
        # Injected repo (tests): reuse the index it was bound to, if any.
        index = getattr(repo, "_index", None)
    if keyring is None:
        keyring = Keyring.lazy_from_env()
    resolver = KeyResolver(repo)

    mcp = FastMCP(name)

    # -- 1. start_investigation -------------------------------------------
    @mcp.tool(
        name="start_investigation",
        description=(
            "Open (or resume) a long-running investigation — the unit of memory "
            "that spans many sessions. Call this the moment the analyst frames a "
            "new question (e.g. an FTO/invalidity study on a patent or product) "
            "so every later finding, ruled-out direction, and citation attaches "
            "to it. LEAVE investigation_id EMPTY to open a NEW investigation — the "
            "server mints a fresh UUID and returns it; reuse that exact id in all "
            "later calls. To RESUME, pass an existing UUID (a malformed id is "
            "rejected with VALIDATION_ERROR, not a crash). Idempotent: re-opening "
            "the same id is a safe no-op, so you can call it freely to re-attach."
        ),
    )
    def start_investigation(
        investigation_id: str | None = None,
        title: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        # Server-generated id when the client opens a NEW investigation: a fresh
        # UUID is minted here and echoed back. A *provided* id is validated by
        # Scope (bad UUID -> VALIDATION_ERROR), never reaching the DB as an
        # opaque INTERNAL_ERROR.
        inv = (
            investigation_id
            if (investigation_id and investigation_id.strip())
            else str(uuid.uuid4())
        )
        return _guard(
            resolver,
            lambda ident: repo.start_investigation(
                _scope(ident, inv),
                title=title,
                idempotency_key=idempotency_key,
            ),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 2. record_finding -------------------------------------------------
    @mcp.tool(
        name="record_finding",
        description=(
            "Capture a durable finding — a conclusion or working hypothesis the "
            "analyst has reached. PROPOSE this proactively: whenever the "
            "conversation reaches a conclusion ('so claim 1 is anticipated by "
            "ref A', 'the design-around looks viable'), offer to record it and let "
            "the analyst confirm — do not make them ask. Keep `summary` short and "
            "skimmable; put nuance in `detail`. Use status='open' for a live "
            "thread to revisit and status='decided' once it is settled. This is "
            "what a future session recalls, so recording is the point — capture "
            "it as a by-product, not extra homework."
        ),
    )
    def record_finding(
        investigation_id: str,
        summary: str,
        detail: dict[str, Any] | None = None,
        status: str = "open",
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: repo.record_finding(
                _scope(ident, investigation_id),
                summary=summary,
                detail=detail,
                status=status,
                idempotency_key=idempotency_key,
            ),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 3. record_ruled_out ----------------------------------------------
    @mcp.tool(
        name="record_ruled_out",
        description=(
            "Record a direction the analyst has eliminated, with the reason. "
            "PROPOSE this proactively the instant a path is dismissed ('we can "
            "rule out a material swap — too costly', 'that prior-art line doesn't "
            "apply outside the US'). Ruled-out memory is as valuable as findings: "
            "it stops a future session from re-litigating dead ends. Always "
            "capture the `reason` so `recall` can explain *why* the door is "
            "closed. Low-friction by design — one confirmation, not a form."
        ),
    )
    def record_ruled_out(
        investigation_id: str,
        direction: str,
        reason: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: repo.record_ruled_out(
                _scope(ident, investigation_id),
                direction=direction,
                reason=reason,
                idempotency_key=idempotency_key,
            ),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 4. record_claim_provenance ---------------------------------------
    @mcp.tool(
        name="record_claim_provenance",
        description=(
            "Link a claim to its source with a supporting/contradicting quote — "
            "the provenance moat. PROPOSE this whenever the analyst leans on a "
            "specific document ('per US1234567 col.4, the flange is disclosed'): "
            "offer to pin the claim to that source and exact `quote` so the "
            "citation survives into later sessions. Set `stance` to "
            "support|contradict|uncertain, pass `source` (e.g. a patent/document "
            "ref) and the verbatim `quote`; add `locator` (page/figure/table) "
            "when known. The quote is stored as redactable content (forgettable on "
            "request); the structural link persists. Capture as a by-product of "
            "citing — never make the analyst transcribe it twice."
        ),
    )
    def record_claim_provenance(
        investigation_id: str,
        claim: str,
        source: str | None = None,
        quote: str | None = None,
        stance: str = "uncertain",
        locator: dict[str, Any] | None = None,
        source_version: str | None = None,
        source_title: str | None = None,
        source_metadata: dict[str, Any] | None = None,
        patent_claim_no: str | None = None,
        confidence: float | None = None,
        jurisdiction: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: repo.record_claim_provenance(
                _scope(ident, investigation_id),
                claim=claim,
                source_ref=source,
                source_version=source_version,
                source_title=source_title,
                source_metadata=source_metadata,
                locator=locator,
                patent_claim_no=patent_claim_no,
                stance=stance,
                confidence=confidence,
                jurisdiction=jurisdiction,
                quote=quote,
                idempotency_key=idempotency_key,
            ),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 5. recall_investigation ------------------------------------------
    @mcp.tool(
        name="recall_investigation",
        description=(
            "Resume an investigation by recalling its COMPRESSED state — NOT a "
            "raw timeline. Call this FIRST at the start of any session on an "
            "existing investigation_id to reload context. Returns what matters "
            "now, what's already been decided, what's still open, and a `why` "
            "rationale carrying the real citations (source + quote + stance) "
            "behind the contended conclusions — a summary the "
            "agent can act on immediately, not a dump of every event. This "
            "summarization is the core of the product: it lets a session a week "
            "later pick up exactly where the last one left off. Optional "
            "half-open time window `since`/`until` (ISO-8601, `since` "
            "inclusive / `until` exclusive; date-only = midnight UTC): the "
            "compression then covers only findings, ruled-out directions, and "
            "citations CREATED inside the window — your weekly-delta view of "
            "what changed — while the investigation itself must still exist. "
            "Optional `budget_chars` (default 6000) bounds the compressed "
            "envelope's size deterministically: highest-salience items are "
            "packed first, whatever does not fit is dropped (never truncated "
            "mid-item), and the envelope reports the outcome honestly under "
            "a `budget` block: {limit, used, dropped per axis, and fetch "
            "{limit, returned} for the bounded SQL reads}."
        ),
    )
    def recall_investigation(
        investigation_id: str,
        since: str | None = None,
        until: str | None = None,
        budget_chars: int = DEFAULT_ENVELOPE_CHAR_BUDGET,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: repo.recall(
                _scope(ident, investigation_id),
                since=since,
                until=until,
                budget_chars=budget_chars,
            ).to_dict(),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 6. what_have_we_ruled_out ----------------------------------------
    @mcp.tool(
        name="what_have_we_ruled_out",
        description=(
            "List the directions already eliminated in this investigation, each "
            "with its reason. Call this before proposing a new line of attack so "
            "the analyst doesn't re-explore a path a previous session already "
            "closed — and so you can say *why* it was closed."
        ),
    )
    def what_have_we_ruled_out(
        investigation_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: {
                "investigation_id": investigation_id,
                "ruled_out": repo.what_have_we_ruled_out(_scope(ident, investigation_id)),
            },
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 7. provenance_for -------------------------------------------------
    @mcp.tool(
        name="provenance_for",
        description=(
            "Retrieve the recorded source provenance for a specific claim: every "
            "source, stance, locator, and (non-redacted) quote pinned to it. Use "
            "this to produce a citation-backed answer — to show the analyst "
            "exactly which document and passage supports or contradicts a claim, "
            "with the receipts a later session can trust."
        ),
    )
    def provenance_for(
        investigation_id: str,
        claim: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: {
                "investigation_id": investigation_id,
                "claim": claim,
                "provenance": repo.provenance_for(_scope(ident, investigation_id), claim),
            },
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 8. redact_quote -----------------------------------------------------
    @mcp.tool(
        name="redact_quote",
        description=(
            "Redact the stored quote text behind one provenance citation — "
            "the privacy moat's forget-what-you-cited verb. Pass the `provenance_id` "
            "returned by `record_claim_provenance` or `provenance_for`. This "
            "sets the content redacted and drops the stored text in the memory "
            "store; the structural citation (claim -> source link, locator, "
            "stance) remains so the audit trail stays intact. The embedded "
            "copy in the RAGFlow semantic index is purged in the same call "
            "and the envelope carries the same honest purge report as `forget` "
            "(index_purged, or index_purged false + an index_warning reason — "
            "never a fabricated success). Idempotent: re-redacting is a no-op "
            "success. Scoped to the caller's identity: another user's "
            "provenance_id is NOT_FOUND. Under a team scope a team OWNER may "
            "redact a member's citation (the override is audited); a plain "
            "member's cross-member attempt is NOT_FOUND."
        ),
    )
    def redact_quote(
        investigation_id: str,
        provenance_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            result = dict(
                repo.redact_claim_content(
                    _scope(ident, investigation_id),
                    provenance_id=provenance_id,
                )
            )
            # Same surfacing rule as forget: the owner override is escalation
            # signal and appears only when the repo's role check fired.
            if result.get("owner_override"):
                result["owner_override"] = True
            else:
                result.pop("owner_override", None)
            # T6: the quote's index copy is keyed by the provenance record
            # event — purge it exactly like forget reports its purge.
            result.update(_index_purge_result(index, ident.tenant, result.get("event_id")))
            return result

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 9. list_investigations ---------------------------------------------
    @mcp.tool(
        name="list_investigations",
        description=(
            "List YOUR investigations — every long-running study this identity "
            "has opened, with title, finding/ruled-out/provenance counts, and "
            "last activity (newest first). Call this at the start of a session "
            "to discover which investigation_id to resume with "
            "`recall_investigation` — you cannot recall what you cannot list. "
            "Scoped to the caller's identity: another user's investigations "
            "never appear. By default only the `investigation` namespace is "
            "listed (de-noised: general-memory event groups stay hidden); "
            "pass `namespace` explicitly to list event groups of another "
            "namespace instead. Optional half-open window `since`/`until` "
            "(ISO-8601, `since` inclusive / `until` exclusive) lists only "
            "investigations with activity inside the window."
        ),
    )
    def list_investigations(
        since: str | None = None,
        until: str | None = None,
        namespace: str = "investigation",
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: {
                "investigations": repo.list_investigations(
                    # Listing happens before the caller picks an id, so the
                    # scope's namespace/thread are a neutral placeholder; the
                    # repo reads only (tenant, user, shared) — under a team
                    # key the shared scope relaxes to the whole team.
                    _ns_scope(ident, "default", "default"),
                    since=since,
                    until=until,
                    namespace=namespace,
                ),
            },
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 10. remember -------------------------------------------------------
    @mcp.tool(
        name="remember",
        description=(
            "Store a durable memory — a preference, fact, episode, decision, or "
            "quick note. PROPOSE this whenever the analyst settles something "
            "('we always use pytest', 'service runs on :8009', 'ruled out material "
            "swap'). Pass only `text` for the fastest capture; `kind` defaults to "
            "'note' and `namespace` to 'default'. Use `namespace` to group related "
            "memories (e.g. 'project-x') and `thread_id` to keep sessions separate."
        ),
    )
    def remember(
        text: str,
        kind: str = "note",
        namespace: str = "default",
        thread_id: str = "default",
        tags: dict[str, Any] | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: repo.record_memory(
                _ns_scope(ident, namespace, thread_id),
                content=text,
                kind=kind,
                # T13: reserved audit-signal keys never enter the payload.
                tags=_sanitize_tags(tags),
            ),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 11. recall ---------------------------------------------------------
    @mcp.tool(
        name="recall",
        description=(
            "Retrieve active memories scoped to this namespace/thread. Call at "
            "the start of a session to reload context, or mid-session to recall "
            "what is known about a topic. Returns the newest memories first. "
            "Optional half-open time window `since`/`until` (ISO-8601, `since` "
            "inclusive / `until` exclusive; date-only = midnight UTC) returns "
            "only memories created inside the window. Set `cross_scope=true` to "
            "opt in to recalling across ALL of this identity's namespaces and "
            "threads at once — this bridges the silos ('default' for MCP-captured "
            "memory, 'agent' for orchestrator-written episodes) but is strictly "
            "opt-in: the default remains the exact namespace/thread scope, and "
            "cross-scope NEVER crosses the (tenant, user) boundary. Under a "
            "team scope, `cross_scope=true` spans all members' memories "
            "across all team namespaces — the boundary that never gets "
            "crossed is the team tenant itself."
        ),
    )
    def recall(
        query: str | None = None,
        namespace: str = "default",
        thread_id: str = "default",
        kind: str | None = None,
        top_k: int = 10,
        since: str | None = None,
        until: str | None = None,
        cross_scope: bool = False,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: {
                "namespace": namespace,
                "thread_id": thread_id,
                "memories": repo.recall_memories(
                    _ns_scope(ident, namespace, thread_id),
                    query=query,
                    kind=kind,
                    limit=top_k,
                    since=since,
                    until=until,
                    cross_scope=cross_scope,
                ),
            },
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 12. forget ---------------------------------------------------------
    @mcp.tool(
        name="forget",
        description=(
            "Soft-delete a memory by id: mark it forgotten and redact its content. "
            "The structural record stays (audit trail) but it will no longer be "
            "returned by `recall`. The embedded copy in the RAGFlow semantic "
            "index is purged in the same call. HONEST PURGE REPORT: the envelope "
            "carries `index_purged: true` when the index copy was removed; when "
            "the index is unconfigured or the purge fails it carries "
            "`index_purged: false` plus an `index_warning` reason — the Postgres "
            "forget itself still succeeded either way (Postgres is the source "
            "of truth)."
        ),
    )
    def forget(
        memory_id: str,
        namespace: str = "default",
        thread_id: str = "default",
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            scope = _ns_scope(ident, namespace, thread_id)
            result = dict(repo.forget_memory(scope, memory_id=memory_id))
            # owner_override is escalation signal (design §4.6): surface it
            # only when the repo's in-transaction role check actually fired.
            if result.get("owner_override"):
                result["owner_override"] = True
            else:
                result.pop("owner_override", None)
            # The index document is keyed by the memory's ORIGINAL record
            # event (see RagflowIndex.upsert_memory); the repo's row lookup
            # returns it (no recall pre-scan), and under a team scope the
            # tenant is the team — so the purge targets the team dataset.
            result.update(_index_purge_result(index, ident.tenant, result.get("event_id")))
            return result

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 13. recall_latest --------------------------------------------------
    @mcp.tool(
        name="recall_latest",
        description=(
            "Recall the most recently active memory namespace/thread. Use this "
            "when you don't know the thread_id — it surfaces the freshest context."
        ),
    )
    def recall_latest(
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            summaries = repo.list_memories(_ns_scope(ident, "default", "default"))
            if not summaries:
                return {"namespace": None, "thread_id": None, "memories": []}
            latest = summaries[0]
            return {
                "namespace": latest["namespace"],
                "thread_id": latest["thread_id"],
                "memories": repo.recall_memories(
                    _ns_scope(ident, latest["namespace"], latest["thread_id"]),
                    limit=10,
                ),
            }

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 14. list_my_memory -------------------------------------------------
    @mcp.tool(
        name="list_my_memory",
        description=(
            "List the memory namespaces and threads you have access to, with "
            "counts and last activity. Use this to discover where to `recall`. "
            "Optional half-open window `since`/`until` (ISO-8601, `since` "
            "inclusive / `until` exclusive) reflects in-window activity only."
        ),
    )
    def list_my_memory(
        since: str | None = None,
        until: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: {
                "summaries": repo.list_memories(
                    _ns_scope(ident, "default", "default"),
                    since=since,
                    until=until,
                ),
            },
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 15. search_memory --------------------------------------------------
    @mcp.tool(
        name="search_memory",
        description=(
            "Semantic search across the AGENT'S OWN memory index (not the document "
            "corpus). Use this to find prior reasoning, preferences, facts, or "
            "decisions that relate to the current question. Every hit carries "
            "its scope metadata under `metadata` — `event_id`, `namespace`, "
            "`thread_id`, `kind` — so a hit traces back to its source: when "
            "`metadata.namespace` is 'investigation', `metadata.thread_id` IS "
            "the investigation_id to resume with `recall_investigation`. "
            "Returns an honest degraded flag if the RAGFlow index is not "
            "configured or unreachable."
        ),
    )
    def search_memory(
        query: str,
        top_k: int = 3,
        threshold: float = 0.0,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        return _guard(
            resolver,
            lambda ident: repo.search_index(
                ident.tenant,
                query,
                top_k=top_k,
                threshold=threshold,
            ),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 16. corpus_upload (file ingest into the RAGFlow corpus) ------------
    @mcp.tool(
        name="corpus_upload",
        description=(
            "Upload a FILE into the document corpus — the first step of "
            "upload -> parse -> chunks, so source files become retrievable "
            "through `search_corpus`. Pass the bytes either as utf-8 `content` "
            "(text/markdown/code) or as `content_base64` (binary files like "
            "PDF/DOCX — RAGFlow picks the parser from the `filename` suffix). "
            "The document lands UNPARSED (run='UNSTART'); follow with "
            "`corpus_parse`. Target dataset: resolved server-side from your "
            "identity — pass `dataset_id` only to confirm it; an id not bound "
            "to your tenant is NOT_FOUND. When RAGFlow is unconfigured or the "
            "upload fails, returns an honest degraded envelope (degraded=true "
            "+ reason), never a fabricated success."
        ),
    )
    def corpus_upload(
        filename: str,
        content: str | None = None,
        content_base64: str | None = None,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not filename or not filename.strip():
                raise ValidationError("filename must not be empty")
            degraded = _corpus_gate(index)
            if degraded is not None:
                return {"filename": filename, "degraded": True, "reason": degraded}
            ds_id = _corpus_bound_dataset(index, ident, dataset_id)
            if ds_id is None:
                return {"filename": filename, **_corpus_dataset_unavailable()}
            blob = _decode_file_content(content=content, content_base64=content_base64)
            doc = index.upload_document(ds_id, filename.strip(), blob)
            if doc is None:
                return {
                    "filename": filename,
                    "degraded": True,
                    "reason": "ragflow_upload_failed (see server logs)",
                }
            return {"filename": filename, "dataset_id": ds_id, "document": doc}

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 17. corpus_parse (trigger parse + bounded poll) ---------------------
    @mcp.tool(
        name="corpus_parse",
        description=(
            "Parse an uploaded corpus file so it becomes chunks: triggers the "
            "RAGFlow parse task for `document_id`, then polls with a bounded "
            "loop (~30s) and reports the OBSERVED run status. run='DONE' (with "
            "chunk_count) means the file is retrievable via `search_corpus`; "
            "run='FAIL' carries progress_msg with the parser error — fix the "
            "cause and call again (re-parse is supported, a FAILED document "
            "re-runs from scratch); run='RUNNING' means the bounded poll "
            "expired — check later with `corpus_documents`. Target dataset: "
            "resolved server-side from your identity — pass `dataset_id` only "
            "to confirm it; an id not bound to your tenant is NOT_FOUND. When "
            "RAGFlow is unconfigured or unreachable, returns an honest "
            "degraded envelope, never a fake DONE."
        ),
    )
    def corpus_parse(
        document_id: str,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if not document_id or not document_id.strip():
                raise ValidationError("document_id must not be empty")
            degraded = _corpus_gate(index)
            if degraded is not None:
                return {"document_id": document_id, "degraded": True, "reason": degraded}
            ds_id = _corpus_bound_dataset(index, ident, dataset_id)
            if ds_id is None:
                return {"document_id": document_id, **_corpus_dataset_unavailable()}
            result = index.parse_document(ds_id, document_id.strip())
            if result is None:
                return {
                    "document_id": document_id,
                    "degraded": True,
                    "reason": "ragflow_parse_failed (see server logs)",
                }
            return {"dataset_id": ds_id, **result}

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 18. corpus_documents (list + parse status) --------------------------
    @mcp.tool(
        name="corpus_documents",
        description=(
            "List the documents in the corpus dataset with their parse status "
            "(run: UNSTART/RUNNING/DONE/FAIL/CANCEL) and chunk counts — the "
            "operator's view of what has been ingested and what failed. Use it "
            "to find a document_id for `corpus_parse`, or to check a parse "
            "that was still RUNNING when `corpus_parse`'s bounded poll expired. "
            "Target dataset: resolved server-side from your identity — pass "
            "`dataset_id` only to confirm it; an id not bound to your tenant "
            "is NOT_FOUND. When RAGFlow is unconfigured or unreachable, "
            "returns an honest degraded envelope with an empty document list — "
            "never fabricated entries."
        ),
    )
    def corpus_documents(
        dataset_id: str | None = None,
        page: int = 1,
        page_size: int = 30,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            if page < 1 or page_size < 1:
                raise ValidationError("page and page_size must be >= 1")
            degraded = _corpus_gate(index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            ds_id = _corpus_bound_dataset(index, ident, dataset_id)
            if ds_id is None:
                return dict(_corpus_dataset_unavailable())
            result = index.list_documents(ds_id, page=page, page_size=page_size)
            if result is None:
                return {
                    "dataset_id": ds_id,
                    "degraded": True,
                    "reason": "ragflow_list_failed (see server logs)",
                }
            return {"dataset_id": ds_id, **result}

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 19. search_corpus (thin proxy to RAGFlow artifact retrieval) -------
    @mcp.tool(
        name="search_corpus",
        description=(
            "Search the document/artifact corpus for passages relevant to a query. "
            "This is a thin proxy to RAGFlow's own retrieval (port 9380). The "
            "dataset is resolved server-side from your identity and scoped to "
            "it — pass `dataset_id` only to confirm it; an id not bound to "
            "your tenant is NOT_FOUND and never probed against RAGFlow. "
            "Each hit carries `rank`, `source_ref` (the corpus document's "
            "filename), `document_id` + `dataset_id` (trace it back with "
            "`corpus_documents`), `snippet`, and `score`. Corpus documents "
            "are files, not scoped memory — they carry NO namespace/thread_id. "
            "Results are tagged with source='ragflow_corpus'. If RAGFlow is "
            "not configured or the retrieval call fails, it returns an HONEST "
            "degraded envelope — degraded=true, an empty results list, and a "
            "human-readable reason — never fabricated placeholder results."
        ),
    )
    def search_corpus(
        query: str,
        top_k: int = 3,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        ragflow_key = os.environ.get("RAGFLOW_API_KEY")
        ragflow_base = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380")

        def _work(ident: Identity) -> dict[str, Any]:
            # Unconfigured: the honest degraded envelope — the same contract as
            # search_memory — never fabricated MOCK-DOC results. A caller must
            # be able to trust that a non-empty results list is real retrieval.
            degraded = _corpus_gate(index)
            if degraded is not None:
                return {"query": query, "degraded": True, "reason": degraded, "results": []}
            # The dataset is bound server-side to the authenticated identity
            # (tenant convention, same path as the wedge write-through index);
            # a caller-supplied id that does not match collapses to NOT_FOUND.
            ds_id = _corpus_bound_dataset(index, ident, dataset_id)
            if ds_id is None:
                return {"query": query, **_corpus_dataset_unavailable(), "results": []}

            try:
                import httpx

                resp = httpx.post(
                    f"{ragflow_base}/api/v1/retrieval",
                    headers={"Authorization": f"Bearer {ragflow_key}"},
                    json={
                        "dataset_ids": [ds_id],
                        "question": query,
                        "page_size": top_k,
                        "similarity_threshold": 0.0,
                    },
                    timeout=60,
                )
                resp.raise_for_status()
                data = resp.json().get("data") or {}
                chunks = data.get("chunks") or []
                return {
                    "query": query,
                    "source": "ragflow_corpus",
                    "results": [
                        {
                            "rank": i + 1,
                            "source_ref": c.get("document_keyword") or c.get("docnm_kwd", ""),
                            # Trace-back refs: corpus documents are NOT scoped
                            # memory — they honestly carry no namespace /
                            # thread_id — but the chunk knows its corpus
                            # document and dataset, so a hit resolves through
                            # `corpus_documents`.
                            "document_id": c.get("document_id") or c.get("doc_id", ""),
                            "dataset_id": c.get("dataset_id") or c.get("kb_id") or ds_id,
                            "snippet": (c.get("content") or "")[:400],
                            "score": c.get("similarity", 0.0),
                        }
                        for i, c in enumerate(chunks[:top_k])
                    ],
                }
            except Exception as exc:
                return {
                    "query": query,
                    "source": "ragflow_corpus",
                    "degraded": True,
                    "reason": f"ragflow_retrieval_failed: {type(exc).__name__}: {exc}",
                    "results": [],
                }

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    # -- 20-22. document annotations ----------------------------------------
    @mcp.tool(
        name="create_annotation",
        description=(
            "Save a document highlight/comment in the selected workspace. "
            "Provide document_id, a verbatim selected quote and/or body, and an "
            "optional JSON locator (1-based page; zero-based half-open character "
            "offsets into extracted text; normalized page rectangles). Visibility "
            "defaults to team in a team workspace and private in a personal "
            "workspace; team annotations are visible to members, private ones "
            "only to their author. dataset_id, when supplied, must match the "
            "workspace's server-bound corpus dataset."
        ),
    )
    def create_annotation(
        document_id: str,
        quote: str | None = None,
        body: str | None = None,
        locator: dict[str, Any] | None = None,
        visibility: Literal["private", "team"] | None = None,
        dataset_id: str | None = None,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            degraded = _corpus_gate(index)
            if degraded is not None:
                return {"degraded": True, "reason": degraded}
            bound_dataset = _corpus_bound_dataset(index, ident, dataset_id)
            if bound_dataset is None:
                return _corpus_dataset_unavailable()
            with repo._begin() as conn:
                saved = document_annotations.create_annotation(
                    conn,
                    ident,
                    dataset_id=bound_dataset,
                    document_id=document_id,
                    quote=quote,
                    body=body,
                    locator=locator,
                    visibility=visibility,
                )
            return saved

        return _guard(
            resolver,
            _work,
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    @mcp.tool(
        name="list_annotations",
        description=(
            "List annotations for one document in the selected workspace. Returns "
            "team-visible annotations plus your own private annotations; it never "
            "returns another member's private annotations. The dataset id is "
            "resolved and ownership-checked by the server."
        ),
    )
    def list_annotations(
        document_id: str,
        dataset_id: str | None = None,
        limit: int = 100,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            degraded = _corpus_gate(index)
            if degraded is not None:
                return {"document_id": document_id, "degraded": True, "reason": degraded, "annotations": []}
            bound_dataset = _corpus_bound_dataset(index, ident, dataset_id)
            if bound_dataset is None:
                return {"document_id": document_id, **_corpus_dataset_unavailable(), "annotations": []}
            with repo._connect() as conn:
                return document_annotations.list_annotations(
                    conn,
                    ident,
                    dataset_id=bound_dataset,
                    document_id=document_id,
                    limit=limit,
                )

        return _guard(
            resolver,
            _work,
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    @mcp.tool(
        name="delete_annotation",
        description=(
            "Delete an annotation you created in the selected workspace. Even a "
            "team owner cannot delete another member's annotation through this tool."
        ),
    )
    def delete_annotation(
        annotation_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with repo._begin() as conn:
                return document_annotations.delete_annotation(
                    conn, ident, annotation_id=annotation_id
                )

        return _guard(
            resolver,
            _work,
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
            workspace_id=workspace_id,
        )

    # -- 23. list_my_teams (team discovery, design §6) ----------------------
    @mcp.tool(
        name="list_my_teams",
        description=(
            "Discover the teams your identity belongs to — each entry carries "
            "the team id, display name, and your role (owner|member). Call "
            "this to inspect membership before selecting a team workspace; "
            "under a team key it returns the "
            "same list for the underlying user. Only YOUR memberships are "
            "returned: a user with no teams gets an empty list, and team "
            "existence is never observable to outsiders (T2)."
        ),
    )
    def list_my_teams(
        api_key: str | None = None,
        key_alias: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            # The discovery query keys on the authenticated user's sub — the
            # same rows a personal key of that user would return. Under a
            # team key the membership exchange in resolve() has already
            # passed for the calling team, so no extra gate is needed here.
            with repo._connect() as conn:
                return {"teams": list_teams_for_user(conn, ident.user)}

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias)

    # -- 24. Accessible workspaces (personal + live team memberships) ------
    @mcp.tool(
        name="list_accessible_workspaces",
        description=(
            "List workspaces accessible through this credential. A personal key "
            "sees its personal workspace and joined teams; a team key sees only "
            "its authenticated team workspace. Each entry includes workspace_id and the already-bound "
            "RAGFlow dataset_id, if one exists. Use workspace_id on scope-bound "
            "tools to select a workspace; membership is rechecked on every call."
        ),
    )
    def list_accessible_workspaces(
        api_key: str | None = None,
        key_alias: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with repo._connect() as conn:
                teams = list_teams_for_user(conn, ident.user)
            find_dataset = getattr(index, "find_dataset", None)
            personal_key = ident.tenant == ident.user
            workspaces = []
            if personal_key:
                workspaces.append({
                    "workspace_id": ident.user,
                    "name": "Personal",
                    "kind": "personal",
                    "role": "owner",
                    "dataset_id": find_dataset(ident.user) if callable(find_dataset) else None,
                })
            for team in teams:
                if not personal_key and team["team_id"] != ident.tenant:
                    continue
                workspaces.append({
                    "workspace_id": team["team_id"],
                    "name": team.get("display_name") or team["team_id"],
                    "kind": "team",
                    "role": team["role"],
                    "dataset_id": find_dataset(team["team_id"]) if callable(find_dataset) else None,
                })
            return {"current_workspace_id": ident.tenant, "workspaces": workspaces}

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias)

    # -- 25. index_projection_stats (operator stats, read-only) --------------
    @mcp.tool(
        name="index_projection_stats",
        description=(
            "Operator stats for the background RAGFlow semantic-index "
            "projection: status (disabled, unknown, busy, idle, degraded), enabled, "
            "pending, succeeded, failed, dropped, and cap. Idle means only "
            "that this process has no queued work; it does not certify that "
            "the external index is globally healthy. Read-only: it never "
            "mutates memory and never touches the corpus."
        ),
    )
    def index_projection_stats(
        api_key: str | None = None,
        key_alias: str | None = None,
    ) -> dict[str, Any]:
        # Auth/scope handling matches every neighboring tool: _guard resolves
        # the credential first (bad key -> closed UNAUTHORIZED envelope) and
        # maps a structured repo failure onto its own closed envelope. The
        # counters themselves are process-global backpressure state, so the
        # identity gates ACCESS but does not scope the numbers.
        return _guard(
            resolver,
            lambda ident: repo.index_projection_stats(),
            keyring=keyring,
            api_key=api_key,
            key_alias=key_alias,
        )

    # -- 26-29. prompt template library ------------------------------------
    @mcp.tool(
        name="list_prompt_templates",
        description=(
            "List prompt templates in the authenticated personal or team scope. "
            "A team key sees shared team templates; a personal key sees only "
            "the caller's personal templates."
        ),
    )
    def list_prompt_templates(
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with repo._connect() as conn:
                return prompt_templates.list_templates(conn, ident)

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    @mcp.tool(
        name="create_prompt_template",
        description=(
            "Create a reusable prompt template in the authenticated personal or "
            "team scope. Select it for a model-backed conversation with "
            "POST /agent and prompt_template_id."
        ),
    )
    def create_prompt_template(
        name: str,
        prompt: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with repo._begin() as conn:
                return prompt_templates.create_template(conn, ident, name, prompt)

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    @mcp.tool(
        name="update_prompt_template",
        description=(
            "Update a template you created. Team owners may also update any template in their team."
        ),
    )
    def update_prompt_template(
        template_id: str,
        name: str,
        prompt: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with repo._begin() as conn:
                return prompt_templates.update_template(
                    conn, ident, template_id, name=name, prompt=prompt
                )

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    @mcp.tool(
        name="delete_prompt_template",
        description=(
            "Delete a template you created. Team owners may also delete any template in their team."
        ),
    )
    def delete_prompt_template(
        template_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with repo._begin() as conn:
                return prompt_templates.delete_template(conn, ident, template_id)

        return _guard(resolver, _work, keyring=keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    return mcp


def main() -> None:
    """Entrypoint: build the server from env and run it over stdio."""
    # resolve_dsn raises a clear RuntimeError if AGENTS_MEMORY_DSN is unset,
    # rather than failing obscurely later.
    resolve_dsn(APP_DSN_ENV)
    # Name the credential source once at startup, on stderr only — stdout
    # carries the MCP stdio JSON-RPC stream and a stray line there would
    # corrupt framing. An empty AGENTS_MEMORY_API_KEY= is falsy, so it lands
    # on the no-env line and the fallback stays off (same rule as
    # _presented_key). The line names the source, never key material.
    if os.environ.get(API_KEY_ENV):
        print(f"credential source: {API_KEY_ENV} env", file=sys.stderr)
    else:
        print("credential source: no env key — per-call arguments only", file=sys.stderr)
    server = build_server()
    server.run()


__all__ = [
    "API_KEY_ENV",
    "TOOL_ORDER",
    "KeyResolver",
    "MemoryStoreUnavailable",
    "build_server",
    "main",
]
