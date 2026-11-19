"""In-process repo verbs for ``am`` (investigations, recall, memory writes)."""

from __future__ import annotations

import argparse
import json
import uuid
from typing import Any

from .._dsn import APP_DSN_ENV, resolve_dsn
from ..errors import MemoryError, MemoryErrorCode
from ..recall import load_llm_config
from ..repo import MemoryRepo, _parse_time_window
from ..scopes import scope_for
from ..server import KeyResolver
from .auth import _presented_key
from .printers import (
    _print_investigations,
    _print_json,
    _print_memories,
    _print_recall,
    _print_ruled_out,
)


def _repo_from_env() -> MemoryRepo:
    """Build the runtime repo, surfacing an unset DSN before SQLAlchemy setup."""
    resolve_dsn(APP_DSN_ENV)
    return MemoryRepo.from_env()


# --------------------------------------------------------------------------- #
# Repo-backed commands (investigations / recall)                              #
# --------------------------------------------------------------------------- #


def _json_object(raw: str) -> dict[str, Any]:
    """argparse type for a JSON object flag (``--tags``)."""
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"invalid JSON object: {exc}") from exc
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError('expected a JSON object, e.g. \'{"team": "wedge"}\'')
    return value


def _check_window(since: str | None, until: str | None) -> None:
    """Validate ``--since``/``--until`` by delegating to the repo's window parser.

    The CLI never parses time itself: :func:`extensions.memory.repo._parse_time_window`
    owns the half-open ``[since, until)`` UTC contract shared with the MCP
    surface (``since`` inclusive, ``until`` exclusive; naive values read as UTC),
    so a malformed or empty/reversed window raises the same field-tagged
    :class:`ValidationError` the MCP tools return. The original strings are then
    passed through to the repo verb, which re-parses them identically for SQL.
    """
    _parse_time_window(since, until)


def _is_investigation_row(row: dict[str, Any]) -> bool:
    """True when a ``list_investigations`` row is a real investigation scope.

    General-memory event groups (deterministic uuid5 group ids for non-
    ``investigation`` namespaces) surface from the repo listing as title-less
    rows with zero finding/ruled-out/provenance counts; they are memory, not
    investigations, so the CLI drops them here. Edge case: an investigation
    started WITHOUT a title and with nothing recorded yet looks identical at
    this layer and is filtered too — the durable fix is a namespace filter in
    ``repo.list_investigations`` (tracked for the repo owner; see the report).
    """
    return bool(row.get("title")) or any(
        int(row.get(name) or 0) > 0
        for name in ("finding_count", "ruled_out_count", "provenance_count")
    )


def _cmd_investigations(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    _check_window(args.since, args.until)
    rows = repo.list_investigations(
        # Listing precedes id selection: the scope's namespace/thread are a
        # neutral placeholder; under a team key the shared scope lists the
        # whole team's investigations (design §4.4).
        scope_for(ident, namespace="default", thread_id="default"),
        since=args.since,
        until=args.until,
    )
    rows = [row for row in rows if _is_investigation_row(row)]
    if args.json:
        _print_json(rows)
    else:
        _print_investigations(rows)
    return 0


def _cmd_recall(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    _check_window(args.since, args.until)

    if args.cross_scope:
        if args.investigation_id:
            raise MemoryError(
                message="pass either an investigation_id or --cross-scope, not both",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"field": "cross_scope"},
            )
        # MCP recall(cross_scope=true) parity: union every namespace/thread this
        # identity owns. The (tenant, user) conditions are always enforced, so
        # cross-scope recall can never cross a user. The namespace/thread on the
        # scope are the MCP defaults and are ignored under cross_scope=True.
        memories = repo.recall_memories(
            scope_for(ident, namespace="default", thread_id="default"),
            since=args.since,
            until=args.until,
            cross_scope=True,
        )
        if args.json:
            _print_json(memories)
        else:
            _print_memories(memories)
        return 0

    if not args.investigation_id:
        raise MemoryError(
            message="investigation_id is required (or pass --cross-scope)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "investigation_id"},
        )

    use_llm = bool(args.narrate and load_llm_config().usable)
    recall = repo.recall(
        scope_for(ident, namespace="investigation", thread_id=args.investigation_id),
        use_llm=use_llm,
        since=args.since,
        until=args.until,
    ).to_dict()

    if args.json:
        _print_json(recall)
    else:
        _print_recall(recall)
    return 0


def _cmd_redact_quote(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    if not args.investigation or not str(args.investigation).strip():
        raise MemoryError(
            message="--investigation is required (it scopes the redaction to your identity)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "investigation"},
        )
    # Scope construction validates the investigation UUID (Scope owns format
    # validation); redact_claim_content collapses a cross-user provenance id to
    # NOT_FOUND, so another user's id leaks nothing about the row's existence.
    scope = scope_for(ident, namespace="investigation", thread_id=args.investigation)
    result = repo.redact_claim_content(scope, provenance_id=args.provenance_id)
    if args.json:
        _print_json(result)
    else:
        print(
            f"Redacted quote behind provenance {result['provenance_id']} "
            f"(content {result['content_id']})."
        )
    return 0


def _cmd_start(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    """Open (or resume) an investigation — the MCP ``start_investigation`` contract.

    With no ``--investigation-id`` the CLI mints a fresh UUID, exactly what the
    MCP server does for an empty id; re-opening an existing id is an idempotent
    no-op at the repo.
    """
    ident = resolver.resolve(_presented_key(args))
    investigation_id = args.investigation_id or str(uuid.uuid4())
    scope = scope_for(ident, namespace="investigation", thread_id=investigation_id)
    result = repo.start_investigation(scope, title=args.title)
    if args.json:
        _print_json(result)
    else:
        suffix = f" — {args.title}" if args.title else ""
        print(f"Started investigation {result['investigation_id']}{suffix}.")
        print("Reuse that exact id in later calls (--investigation-id).")
    return 0


def _cmd_ruled_out(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    scope = scope_for(ident, namespace="investigation", thread_id=args.investigation_id)
    rows = repo.what_have_we_ruled_out(scope)
    if args.json:
        _print_json(rows)
    else:
        _print_ruled_out(rows)
    return 0


def _cmd_remember(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    scope = scope_for(ident, namespace=args.namespace, thread_id=args.thread)
    result = repo.record_memory(scope, content=args.text, kind=args.kind, tags=args.tags)
    if args.json:
        _print_json(result)
    else:
        print(
            f"Remembered {result['kind']} in "
            f"[{result['namespace']}/{result['thread_id']}] "
            f"(memory {result['memory_id']})."
        )
    return 0


def _cmd_forget(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    scope = scope_for(ident, namespace=args.namespace, thread_id=args.thread)
    result = repo.forget_memory(scope, memory_id=args.memory_id)
    if args.json:
        _print_json(result)
    else:
        print(f"Forgot memory {result['memory_id']} (status {result['status']}; content redacted).")
    return 0
