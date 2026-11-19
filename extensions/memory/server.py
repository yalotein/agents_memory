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
import logging
import os
import sys
from typing import Any

from . import (
    server_tools_annotations,
    server_tools_documents,
    server_tools_investigations,
    server_tools_memory,
    server_tools_workspaces,
)
from ._dsn import APP_DSN_ENV, resolve_dsn
from .envelope import auth_envelope as _auth_envelope  # noqa: F401  (test_envelope.py pins it)
from .errors import MemoryStoreUnavailable
from .keyring import Keyring
from .ragflow_index import RagflowIndex
from .repo import MemoryRepo
from .server_auth import (
    API_KEY_ENV,
    KeyResolver,
    KeyResolverProtocol,
    ToolDeps,
    _guard,  # noqa: F401  (re-export: tests/test_a2a_boundary.py)
    _ns_scope,  # noqa: F401  (re-export: test_server.py)
)

SCHEMA = "agents_memory"

logger = logging.getLogger(__name__)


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
    # KeyResolver is read as a module global so tests can monkeypatch it here.
    deps = ToolDeps(repo, index, KeyResolver(repo), keyring)

    mcp = FastMCP(name)
    for family in (
        server_tools_investigations,
        server_tools_memory,
        server_tools_documents,
        server_tools_annotations,
        server_tools_workspaces,
    ):
        family.register(mcp, deps)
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
    "KeyResolverProtocol",
    "MemoryStoreUnavailable",
    "build_server",
    "main",
]
