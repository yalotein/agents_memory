"""Thin CLI driver for the agents_memory MCP server — the executable half of
the ``memory`` skill (see SKILL.md next to this file).

The driver launches the real server (``python -m extensions.memory mcp serve``) as a
subprocess and speaks MCP over stdio with the official ``mcp`` client — the
exact transport any MCP host (Claude Code included) uses, so what the skill
drives is what production serves. The server owns authentication (the
``sk_am_`` key -> identity -> scope) and the closed error envelope; this file
never interprets keys, scopes, or SQL on the request path.

Usage (from the app root, under the project venv):

    python extensions/claude-code-skills/memory/memory_client.py selftest
    python extensions/claude-code-skills/memory/memory_client.py start --title "FTO scan"
    python extensions/claude-code-skills/memory/memory_client.py record-finding \
        --investigation-id <UUID> --summary "claim 1 is anticipated by ref A"

Every command prints one JSON document (the tool result) on stdout. Failures
print the server's closed error envelope on stderr and exit 1; usage errors
exit 2. The ``sk_am_`` key comes from ``--api-key`` or the
``AGENTS_MEMORY_API_KEY`` environment variable — never from a flag default,
and never echoed to output.

``selftest`` is the live check: it mints a throwaway ``sk_am_`` key, runs a
write session and a separate read session against the real Postgres, asserts
each memory verb, and then removes its rows with clearly marked test-only
direct SQL (the store is append-only; the selftest is the one sanctioned
exception, scoped to its run-unique ``selftest`` identity). The plaintext key
is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Any, Self

# This file lives at extensions/claude-code-skills/memory/memory_client.py;
# the app root (which holds the importable ``extensions`` package and
# secrets.env) is three directories up. ``python path/to/script.py`` puts the
# script's own directory — not the CWD — on sys.path, so add it explicitly.
APP_ROOT = Path(__file__).resolve().parents[3]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

API_KEY_ENV = "AGENTS_MEMORY_API_KEY"

# The selftest's throwaway identity namespace. The cleanup guard below refuses
# to build DELETE statements for any other tenant.
SELFTEST_TENANT = "selftest"
SELFTEST_TITLE = "memory skill selftest (throwaway)"
SELFTEST_CLAIM = "selftest claim: the coupling reads on the 2019 manual"
SELFTEST_QUOTE = "the model Y19 employs a rotary coupling between drive and output stages"
SELFTEST_FINDING = "selftest finding: the 2019 manual is prior art for the claim"
SELFTEST_DIRECTION = "selftest direction: design-around via magnetic coupling"
SELFTEST_NOTE = "selftest note: prefer pytest for the wedge test suite"
SELFTEST_NOTE_NS = "selftest-ns"
SELFTEST_NOTE_THREAD = "selftest-thread"


class ToolError(Exception):
    """The server returned its closed ``{"error": {...}}`` envelope (or the
    local equivalent, e.g. a missing API key).

    ``payload`` is the envelope body; ``code`` is the stable
    :class:`~extensions.memory.errors.MemoryErrorCode` string so callers can
    branch without string-matching the human message. The payload never
    contains key material.
    """

    def __init__(self, tool: str, payload: dict[str, Any]) -> None:
        self.tool = tool
        self.payload = payload
        self.code = str(payload.get("code", "INTERNAL_ERROR"))
        super().__init__(f"{tool}: {self.code}: {payload.get('message', '')}")


def _content_to_obj(result: Any) -> dict[str, Any] | None:
    """Extract the structured dict a FastMCP tool returned.

    FastMCP returns ``structuredContent`` for dict-returning tools; fall back
    to parsing the first text content block as JSON, else wrap the raw text so
    the caller can still see it. Same contract as ``scripts/ci/smoke_live_stdio.py``.
    """
    sc = getattr(result, "structuredContent", None)
    if sc is not None:
        return sc
    for block in result.content:
        text = getattr(block, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"_raw_text": text}
    return None


def _check_result(tool: str, obj: dict[str, Any] | None) -> dict[str, Any]:
    """Raise :class:`ToolError` on the closed error envelope; pass success through."""
    if isinstance(obj, dict) and "error" in obj:
        payload = obj["error"] if isinstance(obj["error"], dict) else {"message": obj["error"]}
        raise ToolError(tool, payload)
    if obj is None:
        raise ToolError(tool, {"code": "INTERNAL_ERROR", "message": "empty tool result"})
    return obj


class MemorySession:
    """One stdio session against the real ``python -m extensions.memory mcp serve`` server.

    Each session is a fresh server subprocess, so any sequence of sessions
    proves cross-session persistence through Postgres rather than in-process
    state. The environment (including ``AGENTS_MEMORY_DSN``) is inherited;
    ``PYTHONPATH`` is pinned to the app root so the server imports
    ``extensions.*`` regardless of the caller's CWD.
    """

    def __init__(
        self, *, env: dict[str, str] | None = None, timeout: float = 60.0, api_key: str | None = None
    ) -> None:
        self._env = env
        self._api_key = api_key  # the server reads credentials from its env, never tool arguments
        self._timeout = timeout
        self._transport: Any = None
        self._session: Any = None
        self._errlog: Any = None

    def _server_env(self) -> dict[str, str]:
        env = dict(os.environ) if self._env is None else dict(self._env)
        pythonpath = str(APP_ROOT)
        if env.get("PYTHONPATH"):
            pythonpath = pythonpath + os.pathsep + env["PYTHONPATH"]
        env["PYTHONPATH"] = pythonpath
        if self._api_key:
            env[API_KEY_ENV] = self._api_key
        return env

    async def __aenter__(self) -> Self:
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "extensions.memory", "mcp", "serve"],
            env=self._server_env(),
        )
        # mcp pipes the server's stderr into ``errlog`` (default: sys.stderr,
        # bound at mcp import time). Under pytest's output capture that stream
        # has no fileno, and Popen needs one to spawn the child — fall back to
        # devnull so the driver also runs inside captured test environments.
        self._errlog = None
        try:
            sys.stderr.fileno()
        except (OSError, ValueError):
            # The handle outlives this method (closed in __aexit__), so a
            # context manager is not an option; run the blocking open off the
            # event loop instead.
            self._errlog = await asyncio.to_thread(open, os.devnull, "w")
            errlog = self._errlog
        else:
            errlog = sys.stderr
        self._transport = stdio_client(params, errlog=errlog)
        read, write = await self._transport.__aenter__()
        self._session = ClientSession(read, write)
        await self._session.__aenter__()
        await self._session.initialize()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if self._session is not None:
            await self._session.__aexit__(exc_type, exc, tb)
        if self._transport is not None:
            await self._transport.__aexit__(exc_type, exc, tb)
        if self._errlog is not None:
            self._errlog.close()
        return False

    async def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        # shortcut: selftest steps still pass api_key in args; P4-11 rewrites this client.
        args = {k: v for k, v in args.items() if k != "api_key"}
        result = await asyncio.wait_for(self._session.call_tool(tool, args), timeout=self._timeout)
        return _check_result(tool, _content_to_obj(result))


def call_tool(
    tool: str, args: dict[str, Any], *, api_key: str, timeout: float = 60.0
) -> dict[str, Any]:
    """One-shot helper: one fresh server session, one tool call."""
    payload = args

    async def _run() -> dict[str, Any]:
        # A ToolError is captured and re-raised only AFTER the session has
        # exited cleanly: propagating it through mcp's stdio cancel scope
        # makes anyio log teardown noise (GeneratorExit across tasks).
        error: ToolError | None = None
        async with MemorySession(timeout=timeout, api_key=api_key) as session:
            try:
                return await session.call(tool, payload)
            except ToolError as exc:
                error = exc
        raise error

    return asyncio.run(_run())


def resolve_api_key(ns: argparse.Namespace) -> str:
    """Resolve the ``sk_am_`` key from ``--api-key`` or ``AGENTS_MEMORY_API_KEY``."""
    key = ns.api_key or os.environ.get(API_KEY_ENV)
    if not key:
        raise ToolError(
            "config",
            {
                "code": "UNAUTHORIZED",
                "message": f"no API key: pass --api-key or set {API_KEY_ENV}",
            },
        )
    return key


# ---------------------------------------------------------------------------
# CLI verb surface. Keys are CLI flag names (dashes); values map to the MCP
# tool name and the argument names to forward (underscored keys are tool args).
# ---------------------------------------------------------------------------

# Investigation verbs come first (the server's memory-verbs-first order), then
# general memory, then retrieval last — the same ranking the MCP server presents
# in tools/list. ``recall`` stays bound to ``recall_investigation`` for backward
# compatibility; the generic memory recall is exposed as ``recall-memories``
# (MCP tool ``recall``) so the two never collide.
_VERBS: dict[str, tuple[str, tuple[str, ...]]] = {
    "start": ("start_investigation", ("investigation_id", "title")),
    "record-finding": (
        "record_finding",
        ("investigation_id", "summary", "detail", "status"),
    ),
    "record-ruled-out": ("record_ruled_out", ("investigation_id", "direction", "reason")),
    "record-provenance": (
        "record_claim_provenance",
        (
            "investigation_id",
            "claim",
            "source",
            "quote",
            "stance",
            "locator",
            "patent_claim_no",
            "confidence",
            "jurisdiction",
        ),
    ),
    "recall": ("recall_investigation", ("investigation_id", "since", "until")),
    "ruled-out": ("what_have_we_ruled_out", ("investigation_id",)),
    "provenance": ("provenance_for", ("investigation_id", "claim")),
    "redact-quote": ("redact_quote", ("investigation_id", "provenance_id")),
    "list": ("list_investigations", ("since", "until")),
    "remember": ("remember", ("text", "kind", "namespace", "thread_id", "tags")),
    "recall-memories": (
        "recall",
        ("query", "namespace", "thread_id", "kind", "top_k", "since", "until", "cross_scope"),
    ),
    "forget": ("forget", ("memory_id", "namespace", "thread_id")),
    "recall-latest": ("recall_latest", ()),
    "list-my-memory": ("list_my_memory", ("since", "until")),
    "search-memory": ("search_memory", ("query", "top_k", "threshold")),
    "search-corpus": ("search_corpus", ("query", "top_k", "dataset_id")),
    "corpus-upload": (
        "corpus_upload",
        ("filename", "content", "content_base64", "dataset_id"),
    ),
    "corpus-parse": ("corpus_parse", ("document_id", "dataset_id")),
    "corpus-documents": ("corpus_documents", ("dataset_id", "page", "page_size")),
    "annotation-create": (
        "create_annotation",
        ("document_id", "quote", "body", "locator", "visibility", "dataset_id"),
    ),
    "annotation-list": ("list_annotations", ("document_id", "dataset_id", "limit")),
    "annotation-delete": ("delete_annotation", ("annotation_id",)),
    "index-projection-stats": ("index_projection_stats", ()),
    # Team discovery and accessible-workspace discovery follow the retrieval
    # verbs, then index/projection and prompt-template operations.
    "list-my-teams": ("list_my_teams", ()),
    "workspaces": ("list_accessible_workspaces", ()),
    "prompts-list": ("list_prompt_templates", ()),
    "prompts-create": ("create_prompt_template", ("name", "prompt")),
    "prompts-update": ("update_prompt_template", ("template_id", "name", "prompt")),
    "prompts-delete": ("delete_prompt_template", ("template_id",)),
}

_WINDOW_ARGS = ("since", "until")
_WORKSPACE_TOOLS = {
    "start_investigation", "record_finding", "record_ruled_out",
    "record_claim_provenance", "recall_investigation", "what_have_we_ruled_out",
    "provenance_for", "redact_quote", "list_investigations", "remember", "recall",
    "forget", "recall_latest", "list_my_memory", "search_memory", "corpus_upload",
    "corpus_parse", "corpus_documents", "search_corpus", "list_prompt_templates",
    "create_prompt_template", "update_prompt_template", "delete_prompt_template",
    "create_annotation", "list_annotations", "delete_annotation",
}


def _json_object(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"invalid JSON object: {exc}") from exc
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError("expected a JSON object, e.g. '{\"page\": 12}'")
    return value


def _add_window_flags(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--since", help="ISO-8601 window start (inclusive)")
    sub.add_argument("--until", help="ISO-8601 window end (exclusive)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="memory_client.py",
        description="CLI driver for the agents_memory MCP server (see SKILL.md).",
    )
    sub = parser.add_subparsers(dest="verb", required=True)

    sub.add_parser("selftest", help="live round-trip check against Postgres")

    p = sub.add_parser("start", help="open (or resume) an investigation")
    p.add_argument("--investigation-id", help="existing UUID to resume; omit to mint a new one")
    p.add_argument("--title", help="human title for a new investigation")

    p = sub.add_parser("record-finding", help="record a durable finding")
    p.add_argument("--investigation-id", required=True)
    p.add_argument("--summary", required=True)
    p.add_argument("--detail", type=_json_object, help="JSON object with nuance")
    p.add_argument("--status", choices=("open", "decided"), default="open")

    p = sub.add_parser("record-ruled-out", help="record an eliminated direction")
    p.add_argument("--investigation-id", required=True)
    p.add_argument("--direction", required=True)
    p.add_argument("--reason")

    p = sub.add_parser("record-provenance", help="pin a claim to a source + quote")
    p.add_argument("--investigation-id", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--source", help="source ref, e.g. a patent/document id")
    p.add_argument("--quote", help="verbatim quote (stored redactable)")
    p.add_argument("--stance", choices=("support", "contradict", "uncertain"), default="uncertain")
    p.add_argument("--locator", type=_json_object, help="JSON object, e.g. '{\"page\": 12}'")
    p.add_argument("--patent-claim-no")
    p.add_argument("--confidence", type=float)
    p.add_argument("--jurisdiction")

    p = sub.add_parser("recall", help="recall an investigation's compressed state")
    p.add_argument("--investigation-id", required=True)
    _add_window_flags(p)

    p = sub.add_parser("ruled-out", help="list directions already eliminated")
    p.add_argument("--investigation-id", required=True)

    p = sub.add_parser("provenance", help="show citations pinned to a claim")
    p.add_argument("--investigation-id", required=True)
    p.add_argument("--claim", required=True)

    p = sub.add_parser("redact-quote", help="redact the stored quote behind a citation")
    p.add_argument("--investigation-id", required=True)
    p.add_argument("--provenance-id", required=True)

    p = sub.add_parser("list", help="list your investigations")
    _add_window_flags(p)

    # -- General memory verbs (MCP remember / recall / forget family) --------

    p = sub.add_parser("remember", help="store a durable memory (note, preference, decision, …)")
    p.add_argument("--text", required=True, help="the memory content")
    p.add_argument("--kind", default="note", help="note|preference|fact|episode|decision|summary")
    p.add_argument("--namespace", default="default", help="group memories (default: 'default')")
    p.add_argument("--thread-id", default="default", help="session thread (default: 'default')")
    p.add_argument("--tags", type=_json_object, help="JSON object of tags")

    p = sub.add_parser(
        "recall-memories",
        help="recall general memories (MCP 'recall'; the investigation verb stays 'recall')",
    )
    p.add_argument("--query", help="substring filter over content/tags")
    p.add_argument("--namespace", default="default")
    p.add_argument("--thread-id", default="default")
    p.add_argument("--kind", help="filter by kind")
    p.add_argument("--top-k", type=int, default=10, help="max memories (default: 10)")
    _add_window_flags(p)
    p.add_argument(
        "--cross-scope",
        action="store_true",
        help="recall across ALL of your namespaces/threads (opt-in; never crosses users)",
    )

    p = sub.add_parser("forget", help="soft-delete (redact) a memory by id")
    p.add_argument("--memory-id", required=True)
    p.add_argument("--namespace", default="default")
    p.add_argument("--thread-id", default="default")

    sub.add_parser("recall-latest", help="recall the most recently active memory namespace/thread")

    p = sub.add_parser("list-my-memory", help="list your memory namespaces/threads with counts")
    _add_window_flags(p)

    # -- Retrieval verbs (honest degraded envelope passes through) -----------

    p = sub.add_parser("search-memory", help="semantic search over your own memory index")
    p.add_argument("--query", required=True)
    p.add_argument("--top-k", type=int, default=3)
    p.add_argument("--threshold", type=float, default=0.0)

    p = sub.add_parser("search-corpus", help="search the document corpus (thin RAGFlow proxy)")
    p.add_argument("--query", required=True)
    p.add_argument("--top-k", type=int, default=3)
    p.add_argument("--dataset-id", help="RAGFlow dataset id scoping the search")

    p = sub.add_parser("corpus-upload", help="upload a document into the current corpus")
    p.add_argument("--filename", required=True, help="document name, including its file extension")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--content", help="UTF-8 text content")
    source.add_argument("--content-base64", help="base64-encoded binary content")
    source.add_argument("--file", help="read a local file and encode its bytes as base64")
    p.add_argument("--dataset-id", help="optional confirmation of the identity-bound dataset")

    p = sub.add_parser("corpus-parse", help="parse an uploaded document")
    p.add_argument("--document-id", required=True)
    p.add_argument("--dataset-id", help="optional confirmation of the identity-bound dataset")

    p = sub.add_parser("corpus-documents", help="list corpus documents and parse status")
    p.add_argument("--dataset-id", help="optional confirmation of the identity-bound dataset")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--page-size", type=int, default=30)

    p = sub.add_parser("annotation-create", help="save a document highlight/comment")
    p.add_argument("--document-id", required=True)
    p.add_argument("--dataset-id", help="optional confirmation of the bound dataset")
    p.add_argument("--quote", help="verbatim selected text")
    p.add_argument("--body", help="comment text")
    p.add_argument("--locator", type=_json_object, help="JSON anchor, e.g. '{\"page\": 4}'")
    p.add_argument("--visibility", choices=("private", "team"))

    p = sub.add_parser("annotation-list", help="list visible annotations on a document")
    p.add_argument("--document-id", required=True)
    p.add_argument("--dataset-id", help="optional confirmation of the bound dataset")
    p.add_argument("--limit", type=int, default=100)

    p = sub.add_parser("annotation-delete", help="delete an annotation you created")
    p.add_argument("--annotation-id", required=True)

    sub.add_parser("index-projection-stats", help="show memory search-index projection status")

    # -- Team and workspace discovery ----------------------------------------

    sub.add_parser(
        "list-my-teams",
        help="list your teams (id, display name, your role) — team discovery",
    )
    sub.add_parser(
        "workspaces",
        help="list your personal and team workspaces and their bound document datasets",
    )

    sub.add_parser(
        "prompts-list", help="list reusable prompt templates in your personal or team scope"
    )
    p = sub.add_parser("prompts-create", help="create a reusable prompt template")
    p.add_argument("--name", required=True)
    p.add_argument("--prompt", required=True)
    p = sub.add_parser("prompts-update", help="replace a reusable prompt template")
    p.add_argument("--template-id", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--prompt", required=True)
    p = sub.add_parser("prompts-delete", help="delete a reusable prompt template")
    p.add_argument("--template-id", required=True)

    for name in list(_VERBS) + ["selftest"]:
        sub.choices[name].add_argument(
            "--api-key",
            help=f"sk_am_ key (default: {API_KEY_ENV} env var)",
        )
        tool_name = _VERBS.get(name, (None, ()))[0]
        if tool_name in _WORKSPACE_TOOLS:
            sub.choices[name].add_argument(
                "--workspace-id",
                help="personal user id or joined team id from `workspaces`",
            )
    return parser


def main(argv: list[str] | None = None) -> int:
    ns = build_parser().parse_args(argv)
    if ns.verb == "selftest":
        return cmd_selftest()

    tool, arg_names = _VERBS[ns.verb]
    try:
        api_key = resolve_api_key(ns)
        args = {
            name: getattr(ns, name) for name in arg_names if getattr(ns, name, None) is not None
        }
        if getattr(ns, "workspace_id", None) and tool in _WORKSPACE_TOOLS:
            args["workspace_id"] = ns.workspace_id
        if ns.verb == "corpus-upload" and ns.file:
            import base64

            args["content_base64"] = base64.b64encode(Path(ns.file).read_bytes()).decode("ascii")
        result = call_tool(tool, args, api_key=api_key)
    except ToolError as exc:
        print(json.dumps({"error": exc.payload}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Selftest — the live round-trip the user can run (see SKILL.md).
# ---------------------------------------------------------------------------


def _resolve_app_dsn() -> str:
    """Resolve the runtime DSN (env or secrets.env). Never prints it."""
    from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

    return resolve_dsn(APP_DSN_ENV)


def _mint_selftest_key() -> tuple[str, str, str, str]:
    """Mint a throwaway ``sk_am_`` key. Returns ``(plaintext, key_id, tenant, user)``.

    The plaintext is returned to the caller for use as the ``api_key`` tool
    argument and is never printed. ``sub``/``tenant``/``user`` carry a
    run-unique suffix so the per-sub active-key cap can never collide across
    runs. The identity is self-consistent (``tenant == user``): the api_keys
    shared-scope trigger (migration 0005) rejects any other non-team key.
    """
    import sqlalchemy as sa

    from extensions.memory import keymint

    run = uuid.uuid4().hex[:12]
    tenant = user = f"{SELFTEST_TENANT}-{run}"
    engine = sa.create_engine(_resolve_app_dsn())
    try:
        with engine.begin() as conn:
            plaintext, key_id = keymint.mint_key(
                conn,
                sub=f"{SELFTEST_TENANT}:{run}",
                tenant=tenant,
                user=user,
                label="memory-skill-selftest",
                agent_id="memory-skill-selftest",
            )
    finally:
        engine.dispose()
    return plaintext, key_id, tenant, user


def _content_id_select(
    tenant: str, user_id: str, investigation_id: str | None
) -> tuple[str, dict[str, Any]]:
    """TEST-ONLY scoped SELECT of the claim_content ids this identity's rows point
    at — from provenance citations AND general memories (``remember`` stores its
    content redactably, so a memory row also references ``claim_content``).
    ``claim_content`` has no scope columns, so its rows are reachable only through
    these scoped joins."""
    if tenant != SELFTEST_TENANT and not tenant.startswith(f"{SELFTEST_TENANT}-"):
        raise ValueError(f"refusing test cleanup for tenant {tenant!r}")
    params: dict[str, Any] = {"tenant": tenant, "user_id": user_id}
    inv = ""
    if investigation_id:
        params["investigation_id"] = investigation_id
        inv = " AND p.investigation_id = :investigation_id"
    return (
        (
            "SELECT p.content_id FROM agents_memory.claim_provenance p "
            f"WHERE p.tenant = :tenant AND p.user_id = :user_id{inv}"
            " AND p.content_id IS NOT NULL"
            " UNION SELECT m.content_id FROM agents_memory.memories m"
            " WHERE m.tenant = :tenant AND m.user_id = :user_id"
            " AND m.content_id IS NOT NULL"
        ),
        params,
    )


def _cleanup_statements(
    tenant: str, user_id: str, investigation_id: str | None, content_ids: list[str]
) -> list[tuple[str, dict[str, Any]]]:
    """TEST-ONLY, identity-scoped DELETEs for the selftest's rows.

    The store is append-only by design; this is the one sanctioned exception
    and it only ever targets the run-unique ``selftest`` identity. The guard
    refuses any other tenant. Statements are FK-ordered: provenance first (its
    ``content_id``/``source_id`` references would otherwise block the deletes
    of the rows they point at), then the general-memory rows (``memories``
    also references ``claim_content``, so it must go before the collected
    quote rows — ``claim_content`` is global, so it is only ever addressed
    through the ids selected under the same scope), then the other
    projections, the event log (investigation events scoped to the id, plus
    the identity's memory-verb events, whose event-group id is a uuid5 that
    never equals the investigation UUID), and the minted key.
    """
    if tenant != SELFTEST_TENANT and not tenant.startswith(f"{SELFTEST_TENANT}-"):
        raise ValueError(f"refusing test cleanup for tenant {tenant!r}")
    params: dict[str, Any] = {"tenant": tenant, "user_id": user_id}
    inv = ""
    if investigation_id:
        params["investigation_id"] = investigation_id
        inv = " AND investigation_id = :investigation_id"
    scope = "tenant = :tenant AND user_id = :user_id"
    stmts: list[tuple[str, dict[str, Any]]] = [
        (f"DELETE FROM agents_memory.claim_provenance WHERE {scope}{inv}", params),
        # General-memory rows have no investigation scope: their event-group id
        # is a uuid5 of (tenant, user, namespace, thread), never the inv UUID.
        (f"DELETE FROM agents_memory.memories WHERE {scope}", params),
    ]
    if content_ids:
        stmts.append(
            (
                "DELETE FROM agents_memory.claim_content WHERE id = ANY(CAST(:content_ids AS uuid[]))",
                {**params, "content_ids": [str(c) for c in content_ids]},
            )
        )
    stmts.extend(
        [
            (f"DELETE FROM agents_memory.findings WHERE {scope}{inv}", params),
            (f"DELETE FROM agents_memory.ruled_out WHERE {scope}{inv}", params),
            (f"DELETE FROM agents_memory.sources WHERE {scope}{inv}", params),
            (f"DELETE FROM agents_memory.investigation_events WHERE {scope}{inv}", params),
            (
                f"DELETE FROM agents_memory.investigation_events WHERE {scope}"
                + " AND verb IN ('memory_recorded', 'memory_forgotten')",
                params,
            ),
            (
                "DELETE FROM agents_memory.api_keys"
                + " WHERE id = :key_id AND tenant = :tenant AND user_id = :user_id",
                params,
            ),
        ]
    )
    return stmts


def _run_cleanup(tenant: str, user_id: str, investigation_id: str | None, key_id: str) -> int:
    """Execute the test-only cleanup; returns the number of rows removed."""
    import sqlalchemy as sa
    from sqlalchemy import text

    engine = sa.create_engine(_resolve_app_dsn())
    removed = 0
    try:
        with engine.begin() as conn:
            select_sql, select_params = _content_id_select(tenant, user_id, investigation_id)
            content_ids = [str(r) for r in conn.execute(text(select_sql), select_params).scalars()]
            for sql, params in _cleanup_statements(tenant, user_id, investigation_id, content_ids):
                result = conn.execute(text(sql), {**params, "key_id": key_id})
                removed += result.rowcount or 0
    finally:
        engine.dispose()
    return removed


def _record(steps: list[tuple[str, bool, str]], name: str, ok: bool, evidence: str) -> None:
    steps.append((name, ok, evidence))
    print(f"{'PASS' if ok else 'FAIL'} {name} — {evidence}")


async def _call_step(
    steps: list[tuple[str, bool, str]],
    name: str,
    session: MemorySession,
    tool: str,
    args: dict[str, Any],
) -> dict[str, Any] | None:
    """Call a tool, recording a FAIL step on the closed envelope; else return the result."""
    try:
        return await session.call(tool, args)
    except ToolError as exc:
        _record(steps, name, False, str(exc))
        return None


def _recall_text(obj: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("what_matters_now", "decided", "still_open"):
        parts.extend(str(p) for p in (obj.get(key) or []))
    parts.append(str(obj.get("why") or ""))
    return "\n".join(parts)


def _honest_retrieval(obj: dict[str, Any]) -> tuple[bool, str]:
    """The retrieval trust contract: a ``degraded`` envelope must carry a human
    reason and EMPTY results; a live answer must carry a results list (and for
    the corpus, the ``ragflow_corpus`` source tag)."""
    if obj.get("degraded"):
        return (
            bool(obj.get("reason")) and obj.get("results") == [],
            f"degraded: {obj.get('reason')}",
        )
    if "results" not in obj:
        return False, "no results key"
    if obj.get("source") not in (None, "ragflow_corpus"):
        return False, f"unexpected source {obj.get('source')!r}"
    return True, f"{len(obj.get('results') or [])} result(s)"


async def _selftest_roundtrip(plaintext: str, steps: list[tuple[str, bool, str]]) -> str | None:
    """Write session, then a SEPARATE read session (a fresh server subprocess),
    so a green run proves the rows persisted to Postgres — not to process state.
    Returns the investigation id, or None if ``start`` never succeeded.
    """
    inv_id: str | None = None
    prov_id: str | None = None
    memory_id: str | None = None

    async with MemorySession(api_key=plaintext) as session:
        obj = await _call_step(
            steps, "list-baseline", session, "list_investigations", {"api_key": plaintext}
        )
        if obj is not None:
            rows = obj.get("investigations") or []
            _record(
                steps,
                "list-baseline",
                len(rows) == 0,
                f"{len(rows)} investigations for the fresh throwaway identity",
            )

        obj = await _call_step(
            steps, "list-my-teams", session, "list_my_teams", {"api_key": plaintext}
        )
        if obj is not None:
            rows = obj.get("teams") or []
            _record(
                steps,
                "list-my-teams",
                len(rows) == 0,
                f"{len(rows)} team(s) for the fresh throwaway identity",
            )

        obj = await _call_step(
            steps,
            "start",
            session,
            "start_investigation",
            {"title": SELFTEST_TITLE, "api_key": plaintext},
        )
        if obj is not None:
            raw = str(obj.get("investigation_id") or "")
            try:
                inv_id = str(uuid.UUID(raw))
                started_ok = True
            except ValueError:
                started_ok = False
            _record(
                steps,
                "start",
                started_ok,
                f"server-minted investigation_id={raw or '<missing>'} title={obj.get('title')!r}",
            )
        if inv_id is None:
            return None

        args = {"investigation_id": inv_id, "api_key": plaintext}
        obj = await _call_step(
            steps,
            "record-finding",
            session,
            "record_finding",
            {**args, "summary": SELFTEST_FINDING, "status": "open"},
        )
        if obj is not None:
            _record(
                steps,
                "record-finding",
                obj.get("summary") == SELFTEST_FINDING and obj.get("status") == "open",
                f"summary echoed, status={obj.get('status')!r}",
            )

        obj = await _call_step(
            steps,
            "record-ruled-out",
            session,
            "record_ruled_out",
            {**args, "direction": SELFTEST_DIRECTION, "reason": "fails the torque spec"},
        )
        if obj is not None:
            _record(
                steps,
                "record-ruled-out",
                obj.get("direction") == SELFTEST_DIRECTION,
                f"direction echoed: {obj.get('direction')!r}",
            )

        obj = await _call_step(
            steps,
            "record-provenance",
            session,
            "record_claim_provenance",
            {
                **args,
                "claim": SELFTEST_CLAIM,
                "source": "Y19-manual",
                "quote": SELFTEST_QUOTE,
                "stance": "support",
                "locator": {"page": 12},
                "confidence": 0.5,
            },
        )
        if obj is not None:
            raw = str(obj.get("provenance_id") or "")
            try:
                prov_id = str(uuid.UUID(raw))
                prov_ok = True
            except ValueError:
                prov_ok = False
            _record(steps, "record-provenance", prov_ok, f"provenance_id={raw or '<missing>'}")

        obj = await _call_step(
            steps,
            "remember",
            session,
            "remember",
            {
                "text": SELFTEST_NOTE,
                "kind": "note",
                "namespace": SELFTEST_NOTE_NS,
                "thread_id": SELFTEST_NOTE_THREAD,
                "tags": {"origin": "selftest"},
                "api_key": plaintext,
            },
        )
        if obj is not None:
            raw = str(obj.get("memory_id") or "")
            try:
                memory_id = str(uuid.UUID(raw))
                memory_ok = True
            except ValueError:
                memory_ok = False
            _record(steps, "remember", memory_ok, f"memory_id={raw or '<missing>'}")

    # ---- session B: a fresh subprocess; reads must come from Postgres ----
    async with MemorySession(api_key=plaintext) as session:
        base = {"investigation_id": inv_id, "api_key": plaintext}

        obj = await _call_step(steps, "recall", session, "recall_investigation", dict(base))
        if obj is not None:
            text_ = _recall_text(obj)
            _record(
                steps,
                "recall",
                SELFTEST_FINDING in text_,
                "finding present in the compressed recall state"
                if SELFTEST_FINDING in text_
                else "finding missing from the compressed recall state",
            )

        now = datetime.now(UTC)
        obj = await _call_step(
            steps,
            "recall-window",
            session,
            "recall_investigation",
            {
                **base,
                "since": (now - timedelta(hours=1)).isoformat(),
                "until": (now + timedelta(hours=1)).isoformat(),
            },
        )
        if obj is not None:
            _record(
                steps,
                "recall-window",
                SELFTEST_FINDING in _recall_text(obj),
                "finding present inside a since/until window covering now",
            )

        obj = await _call_step(
            steps,
            "provenance",
            session,
            "provenance_for",
            {**base, "claim": SELFTEST_CLAIM},
        )
        rows = (obj or {}).get("provenance") or []
        row = rows[0] if rows else {}
        _record(
            steps,
            "provenance",
            bool(rows) and row.get("quote") == SELFTEST_QUOTE and row.get("redacted") is False,
            f"{len(rows)} citation(s), quote stored unredacted"
            if rows
            else "no citations returned",
        )

        obj = await _call_step(
            steps,
            "redact-quote",
            session,
            "redact_quote",
            {**base, "provenance_id": prov_id or ""},
        )
        if obj is not None:
            _record(
                steps,
                "redact-quote",
                obj.get("redacted") is True,
                f"redacted={obj.get('redacted')!r}",
            )

        obj = await _call_step(
            steps,
            "provenance-after-redact",
            session,
            "provenance_for",
            {**base, "claim": SELFTEST_CLAIM},
        )
        rows = (obj or {}).get("provenance") or []
        row = rows[0] if rows else {}
        _record(
            steps,
            "provenance-after-redact",
            bool(rows) and row.get("redacted") is True and row.get("quote") is None,
            "structural citation survives, quote text gone" if rows else "citation disappeared",
        )

        obj = await _call_step(
            steps,
            "ruled-out",
            session,
            "what_have_we_ruled_out",
            dict(base),
        )
        rows = (obj or {}).get("ruled_out") or []
        _record(
            steps,
            "ruled-out",
            any(r.get("direction") == SELFTEST_DIRECTION for r in rows),
            f"{len(rows)} ruled-out direction(s) recalled"
            if rows
            else "no ruled-out directions recalled",
        )

        obj = await _call_step(
            steps, "list-after", session, "list_investigations", {"api_key": plaintext}
        )
        if obj is not None:
            rows = obj.get("investigations") or []
            mine = next((r for r in rows if r.get("id") == inv_id), None)
            _record(
                steps,
                "list-after",
                mine is not None
                and mine.get("finding_count", 0) >= 1
                and mine.get("ruled_out_count", 0) >= 1
                and mine.get("provenance_count", 0) >= 1,
                f"investigation listed with counts "
                f"{(mine or {}).get('finding_count')}/{(mine or {}).get('ruled_out_count')}"
                f"/{(mine or {}).get('provenance_count')}"
                if mine
                else "investigation missing from the list",
            )

        # ---- general memory verbs (remember / recall / forget family) ----
        note_scope = {
            "namespace": SELFTEST_NOTE_NS,
            "thread_id": SELFTEST_NOTE_THREAD,
            "api_key": plaintext,
        }

        obj = await _call_step(steps, "recall-memories", session, "recall", dict(note_scope))
        rows = (obj or {}).get("memories") or []
        _record(
            steps,
            "recall-memories",
            any(r.get("content") == SELFTEST_NOTE and r.get("kind") == "note" for r in rows),
            f"{len(rows)} memory(ies) in the exact namespace/thread"
            if rows
            else "no memories returned",
        )

        obj = await _call_step(
            steps,
            "recall-cross-scope",
            session,
            "recall",
            {**note_scope, "cross_scope": True, "query": "pytest"},
        )
        rows = (obj or {}).get("memories") or []
        _record(
            steps,
            "recall-cross-scope",
            any(r.get("content") == SELFTEST_NOTE for r in rows),
            "note found across namespaces via opt-in cross_scope"
            if any(r.get("content") == SELFTEST_NOTE for r in rows)
            else "note missing under cross_scope",
        )

        obj = await _call_step(
            steps, "list-my-memory", session, "list_my_memory", {"api_key": plaintext}
        )
        rows = (obj or {}).get("summaries") or []
        mine = next((r for r in rows if r.get("namespace") == SELFTEST_NOTE_NS), None)
        _record(
            steps,
            "list-my-memory",
            mine is not None and mine.get("memory_count", 0) >= 1,
            f"namespace listed with memory_count={(mine or {}).get('memory_count')}"
            if mine
            else "namespace missing from the summaries",
        )

        obj = await _call_step(
            steps, "recall-latest", session, "recall_latest", {"api_key": plaintext}
        )
        if obj is not None:
            latest_rows = obj.get("memories") or []
            _record(
                steps,
                "recall-latest",
                obj.get("namespace") == SELFTEST_NOTE_NS
                and obj.get("thread_id") == SELFTEST_NOTE_THREAD
                and any(r.get("content") == SELFTEST_NOTE for r in latest_rows),
                f"latest = {obj.get('namespace')!r}/{obj.get('thread_id')!r} "
                f"with {len(latest_rows)} memory(ies)",
            )

        obj = await _call_step(
            steps,
            "search-memory",
            session,
            "search_memory",
            {"query": "pytest", "api_key": plaintext},
        )
        if obj is not None:
            ok, evidence = _honest_retrieval(obj)
            _record(steps, "search-memory", ok, evidence)

        obj = await _call_step(
            steps,
            "search-corpus",
            session,
            "search_corpus",
            {"query": "coupling", "api_key": plaintext},
        )
        if obj is not None:
            ok, evidence = _honest_retrieval(obj)
            _record(steps, "search-corpus", ok, evidence)

        obj = await _call_step(
            steps,
            "forget",
            session,
            "forget",
            {**note_scope, "memory_id": memory_id or ""},
        )
        if obj is not None:
            _record(
                steps,
                "forget",
                obj.get("status") == "forgotten",
                f"status={obj.get('status')!r}",
            )

        obj = await _call_step(steps, "recall-after-forget", session, "recall", dict(note_scope))
        rows = (obj or {}).get("memories") or []
        _record(
            steps,
            "recall-after-forget",
            all(r.get("content") != SELFTEST_NOTE for r in rows),
            "forgotten note no longer recalled"
            if all(r.get("content") != SELFTEST_NOTE for r in rows)
            else "forgotten note still recalled",
        )

    return inv_id


def cmd_selftest() -> int:
    """Run the live round-trip; print PASS/FAIL per step; exit 0 only if all pass."""
    try:
        _resolve_app_dsn()
    except RuntimeError as exc:
        print(f"selftest cannot run: {exc}", file=sys.stderr)
        return 2

    steps: list[tuple[str, bool, str]] = []
    plaintext = key_id = tenant = user = None
    inv_id: str | None = None
    try:
        plaintext, key_id, tenant, user = _mint_selftest_key()
        print(
            f"selftest: minted throwaway identity tenant={tenant} user={user} "
            "(key material is never printed)"
        )
        inv_id = asyncio.run(_selftest_roundtrip(plaintext, steps))
    except Exception as exc:
        _record(steps, "selftest-run", False, f"unexpected {type(exc).__name__}: {exc}")
    finally:
        if key_id is not None:
            try:
                removed = _run_cleanup(tenant, user, inv_id, key_id)
            except Exception as exc:
                _record(steps, "cleanup", False, f"{type(exc).__name__}: {exc}")
            else:
                _record(
                    steps,
                    "cleanup",
                    removed >= 1,
                    f"test-only direct SQL removed {removed} row(s) for the throwaway identity",
                )

    passed = sum(1 for _, ok, _ in steps if ok)
    total = len(steps)
    verdict = "PASS" if passed == total else "FAIL"
    print(f"SELFTEST: {verdict} ({passed}/{total} steps)")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
