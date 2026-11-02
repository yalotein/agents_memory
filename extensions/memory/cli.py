"""``am`` CLI — thin owner/integrator wrapper over the memory core (T5) + login (T4).

The repo-backed verbs resolve the same ``sk_am_`` API-key identity as the MCP
server and delegate to the same :class:`~extensions.memory.repo.MemoryRepo`
methods, so the CLI carries the MCP contract verbatim: the
``--since``/``--until`` window flags are the repo's half-open ``[since, until)``
UTC contract (the CLI never parses time itself — it delegates to
:func:`extensions.memory.repo._parse_time_window`), and ``recall --cross-scope``
mirrors the MCP ``recall(cross_scope=true)`` opt-in. Every memory verb the CLI
exposes (``start`` / ``ruled-out`` / ``recall`` / ``investigations`` /
``redact-quote`` / ``remember`` / ``forget``) is a thin delegation to the repo —
no transport of its own.

The auth verbs have two planes:

* ``login`` / ``logout`` / ``keys list|revoke`` (without ``--local``) talk to the
  orchestrator over HTTP (Phase 4 one-tap login), and
* ``keys mint --local`` / ``keys list --local`` / ``keys revoke --local`` are the
  Postgres-native bootstrap (2026-09-27): they manage ``sk_am_`` keys **directly
  over** ``AGENTS_MEMORY_DSN`` through :mod:`extensions.memory.keymint` — no
  orchestrator, no Supabase. The ``--identity`` string becomes ``sub`` (with
  ``tenant = user = sub``, the same identity semantics provisioned keys carry).

Team administration supports authenticated HTTP and direct local-DSN paths.
``teams retention set|enforce`` (M6) use authenticated HTTP by default and
``--local`` for direct ``AGENTS_MEMORY_DSN`` access through
:mod:`extensions.memory.retention`: the owner-gated 0008 ``team_policies``
upsert and bounded-batch purge of expired team memories and derived RAGFlow
data with a surviving audit trail. The team admin API is owner-authenticated
per design §5 T12, so removing a team's last owner is rejected. ``keys mint --team <id>`` mints a team key
(``tenant=team, user=identity, tenant_origin='team'``) for an identity with
a live membership; a missing membership collapses to the same closed
``NOT_FOUND`` envelope the ``KeyResolver`` membership exchange raises, never
a team-existence signal (T2).

The repo verbs also accept ``--team <id>`` (M3): client-side key selection,
not a wire change (design §3/§6). The CLI reads the local team-key keyring
(``~/.config/agents_memory/team_keys.json``, override
``$AGENTS_MEMORY_TEAM_KEYRING`` — a JSON map of team id to ``sk_am_`` key)
and presents the key stored for the given team id; the server sees an
ordinary key presentation and the resolver exchange applies as usual.
Without ``--team`` the default resolution (``--api-key``, then
``$AGENTS_MEMORY_API_KEY``, then ``$AGENTS_MEMORY_DEMO_KEY``) is unchanged.
A team id with no keyring entry collapses to a closed ``NOT_FOUND`` envelope.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import stat
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import sqlalchemy as sa
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SATimeoutError

from extensions.auth.apikey import AuthError

from . import db, keymint, retention, teams
from ._dsn import APP_DSN_ENV, resolve_dsn
from .envelope import auth_envelope as _auth_envelope
from .errors import MemoryError, MemoryErrorCode, MemoryErrorDetail, MemoryStoreUnavailable
from .ragflow_index import RagflowIndex
from .recall import load_llm_config
from .repo import MemoryRepo, _parse_time_window
from .scopes import scope_for
from .server import API_KEY_ENV, KeyResolver

DEMO_KEY_ENV = "AGENTS_MEMORY_DEMO_KEY"
ORCHESTRATOR_URL_ENV = "AGENTS_MEMORY_ORCHESTRATOR_URL"
ORCHESTRATOR_URL_DEFAULT = "http://127.0.0.1:8009"
CREDENTIALS_PATH_ENV = "AGENTS_MEMORY_CREDENTIALS"
TEAM_KEYRING_PATH_ENV = "AGENTS_MEMORY_TEAM_KEYRING"

_EXIT_UNEXPECTED = 1
_EXIT_AUTH = 2
_EXIT_BAD_REQUEST = 3
_EXIT_STORE_UNAVAILABLE = 4

# Local-key identity contract (keys * --local): enough for emails, GoTrue-style
# UUID subs, and agent names, while staying safe in SQL params, JSON envelopes,
# and logs.
_IDENTITY_MAX_LEN = 128
_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]*$")


def _repo_from_env() -> MemoryRepo:
    """Build the runtime repo, surfacing an unset DSN before SQLAlchemy setup."""
    resolve_dsn(APP_DSN_ENV)
    return MemoryRepo.from_env()


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--api-key",
        default=argparse.SUPPRESS,
        help=f"API key. Defaults to ${API_KEY_ENV}, then ${DEMO_KEY_ENV}.",
    )

    # Repo verbs only: --team selects among locally configured keys (the
    # team-key keyring), so it must not leak onto the login/logout/keys/teams
    # admin verbs, which take no memory-scope key.
    memory = argparse.ArgumentParser(add_help=False, parents=[common])
    memory.add_argument(
        "--team",
        default=None,
        help="Client-side key selection: present the locally configured key "
        "whose tenant is this team id, read from the team-key keyring "
        "(~/.config/agents_memory/team_keys.json; override with "
        f"${TEAM_KEYRING_PATH_ENV}). Mutually exclusive with --api-key; "
        "without it the default key applies.",
    )

    parser = argparse.ArgumentParser(
        prog="am",
        description="agents_memory CLI",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command")

    investigations = sub.add_parser(
        "investigations",
        parents=[memory],
        help="List investigations visible to the resolved API-key identity.",
    )
    investigations.add_argument(
        "--since",
        default=None,
        help="Half-open window start (ISO-8601, inclusive; naive = UTC). Only "
        "investigations with in-window activity are listed.",
    )
    investigations.add_argument(
        "--until",
        default=None,
        help="Half-open window end (ISO-8601, exclusive; naive = UTC).",
    )
    investigations.add_argument("--json", action="store_true", help="Print raw JSON.")
    investigations.set_defaults(func=_cmd_investigations)

    recall = sub.add_parser(
        "recall",
        parents=[memory],
        help="Recall a compressed investigation slice (by id), or with "
        "--cross-scope, memories across every namespace/thread you own.",
    )
    recall.add_argument(
        "investigation_id",
        nargs="?",
        default=None,
        help="Investigation id to recall. Omit it (and pass --cross-scope) to "
        "recall memories across all your namespaces/threads instead.",
    )
    recall.add_argument(
        "--since",
        default=None,
        help="Half-open window start (ISO-8601, inclusive; naive = UTC).",
    )
    recall.add_argument(
        "--until",
        default=None,
        help="Half-open window end (ISO-8601, exclusive; naive = UTC).",
    )
    recall.add_argument(
        "--cross-scope",
        action="store_true",
        help="Opt in to recalling across ALL of this identity's namespaces and "
        "threads (the MCP recall(cross_scope=true) contract: never crosses the "
        "tenant/user boundary). Mutually exclusive with an investigation id.",
    )
    recall.add_argument("--json", action="store_true", help="Print raw JSON.")
    recall.add_argument(
        "--narrate",
        action="store_true",
        help="Prefer the configured LLM narrative path when available.",
    )
    recall.set_defaults(func=_cmd_recall)

    redact = sub.add_parser(
        "redact-quote",
        parents=[memory],
        help="Redact the stored quote behind one provenance citation (PII removal).",
    )
    redact.add_argument(
        "provenance_id",
        help="The provenance id returned by record_claim_provenance / provenance_for.",
    )
    redact.add_argument(
        "--investigation",
        default=None,
        help="The investigation id the provenance belongs to. Required: it scopes "
        "the redaction to your identity (another user's id is NOT_FOUND).",
    )
    redact.add_argument("--json", action="store_true", help="Print raw JSON.")
    redact.set_defaults(func=_cmd_redact_quote)

    start = sub.add_parser(
        "start",
        parents=[memory],
        help="Open a new investigation (mints the UUID) or resume an existing one.",
    )
    start.add_argument(
        "--title",
        default=None,
        help="Human title for a new investigation.",
    )
    start.add_argument(
        "--investigation-id",
        default=None,
        help="Existing UUID to resume (idempotent re-open). Omit to mint a new one.",
    )
    start.add_argument("--json", action="store_true", help="Print raw JSON.")
    start.set_defaults(func=_cmd_start)

    ruled_out = sub.add_parser(
        "ruled-out",
        parents=[memory],
        help="List the directions already eliminated in an investigation, with reasons.",
    )
    ruled_out.add_argument(
        "investigation_id",
        help="Investigation id to list ruled-out directions for.",
    )
    ruled_out.add_argument("--json", action="store_true", help="Print raw JSON.")
    ruled_out.set_defaults(func=_cmd_ruled_out)

    remember = sub.add_parser(
        "remember",
        parents=[memory],
        help="Store a durable general memory (note, preference, decision, …).",
    )
    remember.add_argument("text", help="The memory content.")
    remember.add_argument(
        "--kind",
        default="note",
        help="note|preference|fact|episode|decision|summary (default: note).",
    )
    remember.add_argument(
        "--namespace",
        default="default",
        help="Memory namespace, e.g. 'project-x' (default: 'default').",
    )
    remember.add_argument(
        "--thread",
        default="default",
        help="Memory thread id (default: 'default').",
    )
    remember.add_argument(
        "--tags",
        type=_json_object,
        default=None,
        help='JSON object of tags, e.g. \'{"team": "wedge"}\'.',
    )
    remember.add_argument("--json", action="store_true", help="Print raw JSON.")
    remember.set_defaults(func=_cmd_remember)

    forget = sub.add_parser(
        "forget",
        parents=[memory],
        help="Soft-delete a memory: mark forgotten and redact its content.",
    )
    forget.add_argument("memory_id", help="The memory id returned by remember/recall.")
    forget.add_argument("--namespace", default="default", help="The memory's namespace.")
    forget.add_argument("--thread", default="default", help="The memory's thread id.")
    forget.add_argument("--json", action="store_true", help="Print raw JSON.")
    forget.set_defaults(func=_cmd_forget)

    login = sub.add_parser(
        "login",
        parents=[common],
        help="Log in to the orchestrator, provision an API key, and save credentials.",
    )
    login.add_argument(
        "--email",
        default=argparse.SUPPRESS,
        help="User email. Defaults to prompt.",
    )
    login.add_argument(
        "--password",
        default=argparse.SUPPRESS,
        help="User password. Defaults to prompt (preferred — never pass on the CLI).",
    )
    login.add_argument(
        "--host",
        default=argparse.SUPPRESS,
        help="Optional host label to record against the provisioned key.",
    )
    login.set_defaults(func=_cmd_login)

    logout = sub.add_parser(
        "logout",
        parents=[common],
        help="Revoke the saved key and clear local credentials.",
    )
    logout.set_defaults(func=_cmd_logout)

    keys = sub.add_parser(
        "keys",
        parents=[common],
        help="Manage provisioned API keys for the logged-in user.",
    )
    keys_sub = keys.add_subparsers(dest="keys_command")

    keys_mint = keys_sub.add_parser(
        "mint",
        parents=[common],
        help="Mint a new sk_am_ key directly over AGENTS_MEMORY_DSN "
        "(Postgres-native bootstrap: no orchestrator, no Supabase).",
    )
    keys_mint.add_argument(
        "--local",
        action="store_true",
        help="Required. Mint locally over AGENTS_MEMORY_DSN via keymint.",
    )
    keys_mint.add_argument(
        "--identity",
        default=None,
        help="Local identity the key belongs to; becomes sub "
        "(tenant=user=sub), matching provisioned-key identity semantics.",
    )
    keys_mint.add_argument(
        "--team",
        default=None,
        help="With --local: mint a team key for this team id instead of a "
        "personal key. The --identity must have a live membership in the "
        "team (design §4.3); the failure envelope is the resolver's "
        "NOT_FOUND, never a team-existence signal (T2).",
    )
    keys_mint.add_argument("--label", default=None, help="Audit label for the key.")
    keys_mint.add_argument(
        "--host", default=None, help="Optional host label to record against the key."
    )
    keys_mint.add_argument("--json", action="store_true", help="Print raw JSON.")
    keys_mint.set_defaults(func=_cmd_keys_mint)

    keys_list = keys_sub.add_parser(
        "list",
        parents=[common],
        help="List provisioned API keys for the logged-in user (or --local identity).",
    )
    keys_list.add_argument(
        "--local",
        action="store_true",
        help="List keys directly over AGENTS_MEMORY_DSN for --identity (no orchestrator needed).",
    )
    keys_list.add_argument(
        "--identity",
        default=None,
        help="With --local: the identity (sub) whose keys are listed.",
    )
    keys_list.add_argument(
        "--include-revoked",
        action="store_true",
        help="Include revoked keys in the listing.",
    )
    keys_list.add_argument("--json", action="store_true", help="Print raw JSON.")
    keys_list.set_defaults(func=_cmd_keys_list)

    keys_revoke = keys_sub.add_parser(
        "revoke",
        parents=[common],
        help="Revoke provisioned API keys (or --local identity keys).",
    )
    keys_revoke.add_argument(
        "--local",
        action="store_true",
        help="Revoke keys directly over AGENTS_MEMORY_DSN for --identity (no orchestrator needed).",
    )
    keys_revoke.add_argument(
        "--identity",
        default=None,
        help="With --local: the identity (sub) whose keys are revoked.",
    )
    key_target = keys_revoke.add_mutually_exclusive_group(required=True)
    key_target.add_argument(
        "--all",
        action="store_true",
        help="Revoke every active provisioned key for the logged-in user.",
    )
    key_target.add_argument(
        "--key-id",
        dest="key_id",
        help="The specific key id to revoke.",
    )
    keys_revoke.set_defaults(func=_cmd_keys_revoke)

    teams_parser = sub.add_parser(
        "teams",
        parents=[common],
        help="Manage teams and memberships through the authenticated API; --local uses the direct database.",
    )
    teams_sub = teams_parser.add_subparsers(dest="teams_command")

    prompts_parser = sub.add_parser(
        "prompts",
        parents=[common],
        help="Manage reusable prompt templates through the authenticated API.",
    )
    prompts_sub = prompts_parser.add_subparsers(dest="prompts_command")
    prompts_list = prompts_sub.add_parser(
        "list", parents=[common], help="List templates in your authenticated scope."
    )
    prompts_list.add_argument("--json", action="store_true")
    prompts_list.set_defaults(func=_cmd_prompts_list)
    prompts_create = prompts_sub.add_parser(
        "create", parents=[common], help="Create a reusable prompt template."
    )
    prompts_create.add_argument("--name", required=True)
    prompts_create.add_argument("--prompt", required=True)
    prompts_create.add_argument("--json", action="store_true")
    prompts_create.set_defaults(func=_cmd_prompts_create)
    prompts_update = prompts_sub.add_parser(
        "update", parents=[common], help="Replace a template's name and prompt."
    )
    prompts_update.add_argument("template_id")
    prompts_update.add_argument("--name", required=True)
    prompts_update.add_argument("--prompt", required=True)
    prompts_update.add_argument("--json", action="store_true")
    prompts_update.set_defaults(func=_cmd_prompts_update)
    prompts_delete = prompts_sub.add_parser("delete", parents=[common], help="Delete a template.")
    prompts_delete.add_argument("template_id")
    prompts_delete.add_argument("--json", action="store_true")
    prompts_delete.set_defaults(func=_cmd_prompts_delete)

    teams_create = teams_sub.add_parser(
        "create",
        parents=[common],
        help="Create a team and the creator's owner membership in one "
        "transaction, printing the new team id.",
    )
    teams_create.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_create.add_argument("--name", default=None, help="Display name for the new team.")
    teams_create.add_argument(
        "--created-by",
        default=None,
        help="Creator's sub (validated like --identity); becomes the team's "
        "first owner membership.",
    )
    teams_create.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_create.set_defaults(func=_cmd_teams_create)

    teams_list = teams_sub.add_parser(
        "list",
        parents=[common],
        help="List teams where the authenticated user is a member.",
    )
    teams_list.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_list.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_list.set_defaults(func=_cmd_teams_list)

    teams_members = teams_sub.add_parser(
        "members",
        parents=[common],
        help="List the memberships of one team (user_id, role, created_at).",
    )
    teams_members.add_argument("team", help="The team id ('team_' + 32 lowercase hex chars).")
    teams_members.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_members.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_members.set_defaults(func=_cmd_teams_members)

    teams_add = teams_sub.add_parser(
        "add-member",
        parents=[common],
        help="Grant a membership in a team (--role owner|member).",
    )
    teams_add.add_argument("team", help="The team id ('team_' + 32 lowercase hex chars).")
    teams_add.add_argument(
        "--user", default=None, help="The member's sub (the membership user_id)."
    )
    teams_add.add_argument(
        "--role",
        choices=["owner", "member"],
        default="member",
        help="Membership role to grant (default: member).",
    )
    teams_add.add_argument(
        "--created-by",
        default=None,
        help="Granting operator's sub (recorded as the membership's created_by audit column).",
    )
    teams_add.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_add.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_add.set_defaults(func=_cmd_teams_add_member)

    teams_remove = teams_sub.add_parser(
        "remove-member",
        parents=[common],
        help="Delete a membership. Refuses to remove the team's last owner (design §5 T12).",
    )
    teams_remove.add_argument("team", help="The team id ('team_' + 32 lowercase hex chars).")
    teams_remove.add_argument("--user", default=None, help="The member's sub to remove.")
    teams_remove.add_argument(
        "--removed-by",
        default=None,
        help="Removing operator's sub (recorded as the revoke event's actor "
        "in the membership audit trail).",
    )
    teams_remove.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_remove.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_remove.set_defaults(func=_cmd_teams_remove_member)

    teams_retention = teams_sub.add_parser(
        "retention",
        parents=[common],
        help="Manage a team's retention policy: memories AND team corpus "
        "documents older than the policy window are purged when enforcement "
        "runs (memories from the store + derived RAGFlow index; corpus "
        "documents from the team RAGFlow dataset).",
    )
    teams_retention_sub = teams_retention.add_subparsers(dest="retention_command")

    teams_retention_set = teams_retention_sub.add_parser(
        "set",
        parents=[common],
        help="Set the team's retention window (owner-gated). Upserts the "
        "0008 team_policies row: only a team OWNER may set it (T2 closed "
        "NOT_FOUND otherwise).",
    )
    teams_retention_set.add_argument("team", help="The team id ('team_' + 32 lowercase hex chars).")
    teams_retention_set.add_argument(
        "--days",
        type=int,
        default=None,
        help="Retention window in days (positive integer). Memories older "
        "than this are purged on enforce.",
    )
    teams_retention_set.add_argument(
        "--by",
        default=None,
        help="Local mode only: owner sub recorded as the policy's set_by.",
    )
    teams_retention_set.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_retention_set.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_retention_set.set_defaults(func=_cmd_teams_retention_set)

    teams_retention_enforce = teams_retention_sub.add_parser(
        "enforce",
        parents=[common],
        help="Purge memories older than the team's retention window — "
        "index copy first, then the store row, then the audit events — and "
        "team corpus documents whose RAGFlow create_time outlives the same "
        "window (document delete first, then the audit event; the dataset "
        "always survives). Bounded committing batches; safe to rerun "
        "(idempotent).",
    )
    teams_retention_enforce.add_argument(
        "team", help="The team id ('team_' + 32 lowercase hex chars)."
    )
    teams_retention_enforce.add_argument(
        "--by",
        default=None,
        help="Local mode only: operator sub recorded in the run's audit summary.",
    )
    teams_retention_enforce.add_argument(
        "--local",
        action="store_true",
        help="Use AGENTS_MEMORY_DSN directly instead of the authenticated API.",
    )
    teams_retention_enforce.add_argument("--json", action="store_true", help="Print raw JSON.")
    teams_retention_enforce.set_defaults(func=_cmd_teams_retention_enforce)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else _EXIT_BAD_REQUEST

    if not getattr(args, "command", None):
        parser.print_help()
        return 0

    # login/logout/keys/teams do NOT build a repo: login/logout talk to the
    # orchestrator over HTTP, and keys --local / teams * open their own
    # committing connection over AGENTS_MEMORY_DSN. Branch early so a missing
    # AGENTS_MEMORY_DSN doesn't block login.
    if args.command in {"login", "logout", "keys", "teams", "prompts"}:
        try:
            return int(args.func(args))
        except MemoryError as exc:
            return _emit_error(exc.to_envelope())
        except AuthError as exc:
            return _emit_error(_auth_envelope(exc))
        except Exception as exc:
            detail = MemoryErrorDetail(
                code=MemoryErrorCode.INTERNAL_ERROR,
                message=f"unexpected memory error: {type(exc).__name__}: {exc}",
            )
            return _emit_error({"error": detail.to_dict()})

    repo: MemoryRepo | None = None
    try:
        repo = _repo_from_env()
        resolver = KeyResolver(repo)
        return int(args.func(args, repo, resolver))
    except RuntimeError as exc:
        return _emit_error(MemoryStoreUnavailable(str(exc)).to_envelope())
    except AuthError as exc:
        return _emit_error(_auth_envelope(exc))
    except MemoryError as exc:
        return _emit_error(exc.to_envelope())
    except Exception as exc:
        detail = MemoryErrorDetail(
            code=MemoryErrorCode.INTERNAL_ERROR,
            message=f"unexpected memory error: {type(exc).__name__}: {exc}",
        )
        return _emit_error({"error": detail.to_dict()})
    finally:
        if repo is not None:
            repo.dispose()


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


def _presented_key(args: argparse.Namespace) -> str | None:
    team = getattr(args, "team", None)
    if team is not None:
        # --team is client-side key selection (design §3): the wire call is an
        # ordinary key presentation; the selection happens in the local keyring.
        if getattr(args, "api_key", None):
            raise MemoryError(
                message="--team and --api-key are mutually exclusive",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"field": "team"},
            )
        return _team_key(team)
    return (
        getattr(args, "api_key", None)
        or os.environ.get(API_KEY_ENV)
        or os.environ.get(DEMO_KEY_ENV)
    )


def _team_keyring_path() -> Path:
    override = os.environ.get(TEAM_KEYRING_PATH_ENV)
    if override:
        return Path(override)
    return Path.home() / ".config" / "agents_memory" / "team_keys.json"


def _team_key(team: str) -> str:
    """Resolve ``--team <id>`` to the locally configured key for that tenant.

    The keyring is a JSON map of team id to ``sk_am_`` key (see the module
    docstring). A missing file or a missing/empty entry collapses to a closed
    ``NOT_FOUND`` envelope naming the keyring path so the operator knows where
    to add the key. A malformed keyring raises through the generic handler,
    exactly like malformed login credentials.
    """
    team = _validate_team_id(team)
    path = _team_keyring_path()
    key: Any = None
    if path.is_file():
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            key = data.get(team)
    if not isinstance(key, str) or not key:
        raise MemoryError(
            message=(
                f"no local key configured for team {team} — store it as "
                f'"{team}": "sk_am_…" in {path} (or set ${TEAM_KEYRING_PATH_ENV})'
            ),
            code=MemoryErrorCode.NOT_FOUND,
            details={"team": team, "keyring": str(path)},
        )
    return key


# --------------------------------------------------------------------------- #
# Auth commands (login / logout / keys)                                       #
# --------------------------------------------------------------------------- #


def _orchestrator_url() -> str:
    return os.environ.get(ORCHESTRATOR_URL_ENV, ORCHESTRATOR_URL_DEFAULT).rstrip("/")


def _credentials_path() -> Path:
    override = os.environ.get(CREDENTIALS_PATH_ENV)
    if override:
        return Path(override)
    return Path.home() / ".config" / "agents_memory" / "credentials.json"


def _http_post(url: str, body: dict, *, bearer: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.post(url, json=body, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _http_get(url: str, *, bearer: str | None = None) -> dict:
    headers = {}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.get(url, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _http_delete(url: str, *, bearer: str | None = None) -> dict:
    headers = {}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.delete(url, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _http_put(url: str, body: dict, *, bearer: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.put(url, json=body, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _prompt_template_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise MemoryError(
            message="template_id must be a UUID",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "template_id"},
        ) from exc


def _print_prompt_result(result: dict, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    elif "templates" in result:
        for row in result["templates"]:
            print(f"{row['template_id']}\t{row['scope']}\t{row['name']}")
        if not result["templates"]:
            print("No prompt templates.")
    else:
        print(f"{result.get('template_id', '')} {result.get('name', '')}".strip())


def _cmd_prompts_list(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts list", actor_fields=())
    _print_prompt_result(_http_get(f"{base}/prompt-templates", bearer=bearer), as_json=args.json)
    return 0


def _cmd_prompts_create(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts create", actor_fields=())
    result = _http_post(
        f"{base}/prompt-templates", {"name": args.name, "prompt": args.prompt}, bearer=bearer
    )
    _print_prompt_result(result, as_json=args.json)
    return 0


def _cmd_prompts_update(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts update", actor_fields=())
    template_id = _prompt_template_id(args.template_id)
    result = _http_put(
        f"{base}/prompt-templates/{template_id}",
        {"name": args.name, "prompt": args.prompt},
        bearer=bearer,
    )
    _print_prompt_result(result, as_json=args.json)
    return 0


def _cmd_prompts_delete(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts delete", actor_fields=())
    template_id = _prompt_template_id(args.template_id)
    result = _http_delete(f"{base}/prompt-templates/{template_id}", bearer=bearer)
    _print_prompt_result(result, as_json=args.json)
    return 0


def _raise_or_json(resp: httpx.Response) -> dict:
    if resp.status_code >= 400:
        detail = _extract_error(resp)
        if resp.status_code in (401, 403):
            raise AuthError(detail, reason="unknown")
        raise MemoryError(
            message=detail,
            code=(
                MemoryErrorCode.MEMORY_STORE_UNAVAILABLE
                if resp.status_code >= 500
                else MemoryErrorCode.VALIDATION_ERROR
            ),
        )
    if not resp.content:
        return {}
    return resp.json()


def _extract_error(resp: httpx.Response) -> str:
    try:
        data: Any = resp.json()
    except Exception:
        return f"http {resp.status_code}"
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("detail")
            if msg:
                return str(msg)
        detail = data.get("detail")
        if detail:
            return str(detail)
    return f"http {resp.status_code}"


def _save_credentials(creds: dict) -> Path:
    path = _credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: stage to a sibling .tmp, fsync, then os.replace(). A crash
    # mid-write leaves the previous file (if any) intact, never a half-written
    # credentials blob.
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    # os.fdopen takes ownership of fd and closes it when the `with` exits.
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(creds, indent=2, sort_keys=True))
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            # fsync is best-effort — some filesystems (tmpfs, some CI runners)
            # don't support it. The rename below is still atomic.
            pass
    os.replace(tmp, path)
    # replace() preserves the source file's mode; belt-and-braces.
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return path


def _load_credentials() -> dict:
    path = _credentials_path()
    if not path.is_file():
        raise MemoryError(
            message="no saved credentials — run `am login` first",
            code=MemoryErrorCode.UNAUTHORIZED,
        )
    return json.loads(path.read_text())


def _cmd_login(args: argparse.Namespace) -> int:
    email = getattr(args, "email", None) or input("Email: ").strip()
    if not email:
        raise MemoryError(message="email is required", code=MemoryErrorCode.VALIDATION_ERROR)

    password = getattr(args, "password", None)
    if password is not None:
        # argv passwords leak via shell history and `ps`. We keep the flag for
        # scripted/test use, but warn loudly so interactive users switch to the
        # getpass prompt below.
        print(
            "warning: passing --password on the command line leaks via shell history and ps; "
            "prefer the prompt.",
            file=sys.stderr,
        )
    else:
        password = getpass.getpass("Password: ")
    if not password:
        raise MemoryError(message="password is required", code=MemoryErrorCode.VALIDATION_ERROR)

    base = _orchestrator_url()
    session = _http_post(f"{base}/login", {"email": email, "password": password})
    access_token = session.get("access_token")
    if not access_token:
        raise MemoryError(
            message="orchestrator returned no access_token",
            code=MemoryErrorCode.MEMORY_STORE_UNAVAILABLE,
        )

    # Attach host/label to the FIRST and only provision call — the endpoint
    # accepts both (ProvisionKeyRequest), so no re-provision/revoke dance.
    host = getattr(args, "host", None)
    provision_payload = {"host": host, "label": _agent_label()} if host is not None else {}
    provision = _http_post(
        f"{base}/provision-key",
        provision_payload,
        bearer=access_token,
    )
    api_key = provision.get("api_key")
    key_id = provision.get("key_id")
    if not api_key or not key_id:
        raise MemoryError(
            message="provision-key did not return api_key/key_id",
            code=MemoryErrorCode.MEMORY_STORE_UNAVAILABLE,
        )

    creds = {
        "access_token": access_token,
        "refresh_token": session.get("refresh_token"),
        "key_id": key_id,
        "api_key": api_key,
        "tenant_id": provision.get("tenant_id"),
        "user_id": provision.get("user_id"),
        "email": email,
        "orchestrator_url": base,
    }
    path = _save_credentials(creds)

    print(f"Logged in as {email}.")
    print(f"Key id: {key_id}")
    print(f"Credentials saved to {path} (mode 0600).")
    print("MCP config (use api_key as ${AGENTS_MEMORY_API_KEY}):")
    print(json.dumps({"api_key": api_key}, indent=2))
    return 0


def _agent_label() -> str:
    """Best-effort label for the local agent (for key audit)."""
    return os.environ.get("AM_AGENT_LABEL") or "am-cli"


def _cmd_logout(args: argparse.Namespace) -> int:
    creds = _load_credentials()
    base = creds.get("orchestrator_url") or _orchestrator_url()
    key_id = creds.get("key_id")
    access_token = creds.get("access_token")
    if key_id and access_token:
        try:
            _http_delete(f"{base}/keys/{key_id}", bearer=access_token)
        except Exception as exc:
            # Even if the revoke call fails (key already gone, network down),
            # still clear local credentials — the user wants the host cleaned.
            # But don't swallow it silently: tell them so they can verify.
            print(
                f"warning: server did not revoke key {key_id} "
                f"({type(exc).__name__}); the key may still be valid. "
                f"Run `am login` then `am keys revoke --key-id {key_id}` to retry, "
                f"or revoke it manually from the orchestrator.",
                file=sys.stderr,
            )
    path = _credentials_path()
    if path.is_file():
        path.unlink()
    print("Logged out.")
    return 0


def _validate_local_identity(identity: str | None, *, field: str = "identity") -> str:
    """Validate a local identity/sub flag value (tenant=user=sub shape).

    ``field`` names the flag for the error envelope (``identity`` for
    ``--identity``, ``user`` for ``--user``, ``created_by`` for
    ``--created-by``). Non-empty after stripping, at most
    :data:`_IDENTITY_MAX_LEN` chars, charset ``[A-Za-z0-9._@-]`` with a leading
    alphanumeric — enough for emails, GoTrue UUID subs, and agent names, while
    keeping the value safe in SQL params, JSON envelopes, and logs.
    """
    flag = "--" + field.replace("_", "-")
    if identity is None or not identity.strip():
        raise MemoryError(
            message=f"{field} is required ({flag} <name>)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    value = identity.strip()
    if len(value) > _IDENTITY_MAX_LEN or not _IDENTITY_RE.match(value):
        raise MemoryError(
            message=(
                f"{field} must be 1-"
                f"{_IDENTITY_MAX_LEN} chars of [A-Za-z0-9._@-] "
                "starting with an alphanumeric"
            ),
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    return value


@contextmanager
def _local_store() -> Iterator[sa.Connection]:
    """Open a committing connection over ``AGENTS_MEMORY_DSN`` for local key work.

    The Postgres-native bootstrap path: same DSN the repo uses, no orchestrator
    and no Supabase. A missing DSN or an unreachable store surfaces as the
    structured ``MEMORY_STORE_UNAVAILABLE`` envelope (never a silent failure).
    """
    try:
        url = resolve_dsn(APP_DSN_ENV)
    except RuntimeError as exc:
        raise MemoryStoreUnavailable(str(exc)) from exc
    engine = db.create_engine(url)
    try:
        with engine.connect() as conn:
            yield conn
            conn.commit()
    except (OperationalError, SATimeoutError) as exc:
        raise MemoryStoreUnavailable(
            "memory store is unreachable",
            details={"cause": type(exc).__name__},
        ) from exc
    finally:
        engine.dispose()


@contextmanager
def _local_engine() -> Iterator[sa.Engine]:
    """A dispose-wrapped Engine over ``AGENTS_MEMORY_DSN`` for multi-transaction verbs.

    ``_local_store`` yields ONE committing connection; enforcement needs the
    opposite — MANY bounded committing transactions, one per batch — so it
    takes an engine and owns each transaction itself.
    """
    try:
        url = resolve_dsn(APP_DSN_ENV)
    except RuntimeError as exc:
        raise MemoryStoreUnavailable(str(exc)) from exc
    engine = db.create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


def _cmd_keys_mint(args: argparse.Namespace) -> int:
    if not args.local:
        raise MemoryError(
            message=(
                "`am keys mint` supports only --local (directly over "
                f"{APP_DSN_ENV}, no orchestrator/Supabase); orchestrator-provisioned "
                "keys come from `am login`"
            ),
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "local"},
        )
    identity = _validate_local_identity(args.identity)
    team = _validate_team_id(args.team) if args.team else None
    with _local_store() as conn:
        if team is not None:
            # Mint-time grant check (design §4.3): the membership assert runs
            # on the admin connection before the INSERT; failure is the
            # resolver's closed NOT_FOUND — "no such team" and "not a member"
            # are indistinguishable (T2). The 0005 trigger is the backstop.
            teams.assert_membership(conn, team=team, user_id=identity)
        try:
            plaintext, key_id = keymint.mint_key(
                conn,
                sub=identity,
                tenant=team or identity,
                user=identity,
                label=args.label,
                host=args.host,
                tenant_origin="team" if team else "provisioned",
            )
        except keymint.KeyLimitExceeded as exc:
            # Same cap the /provision-key endpoint enforces (409 there).
            raise MemoryError(message=str(exc), code=MemoryErrorCode.CONFLICT) from exc

    if args.json:
        body: dict[str, Any] = {
            "identity": identity,
            "key_id": key_id,
            "api_key": plaintext,
        }
        if team:
            body["team"] = team
        _print_json(body)
    else:
        if team:
            print(f"Minted team key for identity '{identity}' on team '{team}'.")
            print("Key scope: tenant=team, user=identity (tenant_origin='team').")
        else:
            print(f"Minted key for identity '{identity}' (sub=tenant=user).")
        print(f"Key id: {key_id}")
        print("API key (shown exactly once — store it now):")
        print(plaintext)
        print(f"Use it via --api-key or export {API_KEY_ENV}=<the key above>.")
        print(f"Authenticates `am` and the MCP server against {APP_DSN_ENV} directly.")
    return 0


def _print_keys_table(keys: list[dict[str, Any]]) -> None:
    if not keys:
        print("No provisioned keys.")
        return
    headers = ("key_id", "host", "label", "status", "created_at")
    rows = [
        (
            k.get("key_id", ""),
            k.get("host") or "-",
            k.get("label") or "-",
            k.get("status", ""),
            k.get("created_at") or "-",
        )
        for k in keys
    ]
    widths = [max(len(headers[i]), *(len(r[i]) for r in rows)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))


def _print_teams_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No teams.")
        return
    headers = ("tenant", "display_name", "members", "created_by", "created_at")
    table = [
        (
            row["tenant"],
            row["display_name"] or "-",
            str(row["member_count"]),
            row["created_by"],
            row["created_at"] or "-",
        )
        for row in rows
    ]
    widths = [max(len(headers[i]), *(len(r[i]) for r in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in table:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))


def _print_my_teams_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No teams.")
        return
    headers = ("team_id", "display_name", "role")
    table = [(row["team_id"], row["display_name"] or "-", row["role"]) for row in rows]
    widths = [max(len(headers[i]), *(len(r[i]) for r in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * width for width in widths))
    for row in table:
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _print_members_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No members.")
        return
    headers = ("user_id", "role", "created_by", "created_at")
    table = [
        (
            row["user_id"],
            row["role"],
            row["created_by"],
            row["created_at"] or "-",
        )
        for row in rows
    ]
    widths = [max(len(headers[i]), *(len(r[i]) for r in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in table:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))


def _cmd_keys_list(args: argparse.Namespace) -> int:
    if args.local:
        identity = _validate_local_identity(args.identity)
        with _local_store() as conn:
            keys = keymint.list_keys(conn, identity, include_revoked=args.include_revoked)
        if args.json:
            _print_json(keys)
            return 0
        _print_keys_table(keys)
        return 0

    creds = _load_credentials()
    base = creds.get("orchestrator_url") or _orchestrator_url()
    access_token = creds.get("access_token")
    if not access_token:
        raise MemoryError(
            message="no access_token in credentials — run `am login`",
            code=MemoryErrorCode.UNAUTHORIZED,
        )
    params = "?include_revoked=true" if args.include_revoked else ""
    result = _http_get(f"{base}/keys{params}", bearer=access_token)
    keys = result.get("keys", [])

    if args.json:
        _print_json(keys)
        return 0
    _print_keys_table(keys)
    return 0


def _cmd_keys_revoke(args: argparse.Namespace) -> int:
    if args.local:
        identity = _validate_local_identity(args.identity)
        with _local_store() as conn:
            if args.key_id:
                revoked = keymint.revoke_key(conn, args.key_id, identity)
                if not revoked:
                    raise MemoryError(
                        message="key not found (or not owned by this identity)",
                        code=MemoryErrorCode.NOT_FOUND,
                        details={"key_id": args.key_id},
                    )
                print(f"Revoked {args.key_id}.")
                return 0

            # --all: list then revoke each active key (keymint.list_keys
            # returns active rows only unless include_revoked=True).
            keys = keymint.list_keys(conn, identity)
            if not keys:
                print("No active keys to revoke.")
                return 0
            for k in keys:
                keymint.revoke_key(conn, k["key_id"], identity)
                print(f"Revoked {k['key_id']}.")
            return 0

    creds = _load_credentials()
    base = creds.get("orchestrator_url") or _orchestrator_url()
    access_token = creds.get("access_token")
    if not access_token:
        raise MemoryError(
            message="no access_token in credentials — run `am login`",
            code=MemoryErrorCode.UNAUTHORIZED,
        )

    if args.key_id:
        _http_delete(f"{base}/keys/{args.key_id}", bearer=access_token)
        print(f"Revoked {args.key_id}.")
        return 0

    # --all: list then revoke each active key.
    result = _http_get(f"{base}/keys", bearer=access_token)
    keys = result.get("keys", [])
    active = [k for k in keys if k.get("status") == "active"]
    if not active:
        print("No active keys to revoke.")
        return 0
    for k in active:
        _http_delete(f"{base}/keys/{k['key_id']}", bearer=access_token)
        print(f"Revoked {k['key_id']}.")
    return 0


# --------------------------------------------------------------------------- #
# Team admin commands (teams * — local DSN, design §4.2/§5 T12)               #
# --------------------------------------------------------------------------- #


def _require_local_flag(args: argparse.Namespace, verb: str) -> None:
    """The teams verbs are local-DSN admin only, like ``keys mint --local``."""
    if not args.local:
        raise MemoryError(
            message=(
                f"`am {verb}` supports only --local (directly over "
                f"{APP_DSN_ENV}, no orchestrator/Supabase)"
            ),
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "local"},
        )


def _remote_team_admin_context(
    args: argparse.Namespace,
    verb: str,
    *,
    actor_fields: tuple[str, ...] = ("by",),
) -> tuple[str, str]:
    """Return the configured API URL and logged-in bearer for remote admin."""
    for field in actor_fields:
        if getattr(args, field, None) is not None:
            flag = "--" + field.replace("_", "-")
            raise MemoryError(
                message=f"{flag} is only accepted with `am {verb} --local`; remote actor comes from login",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"field": field},
            )
    credentials = _load_credentials()
    access_token = credentials.get("access_token")
    if not access_token:
        raise MemoryError(
            message="no access_token in credentials — run `am login`",
            code=MemoryErrorCode.UNAUTHORIZED,
        )
    return credentials.get("orchestrator_url") or _orchestrator_url(), access_token


def _validate_team_id(team: str) -> str:
    """Validate a positional team id against the 0005 CHECK shape."""
    if not team or not teams.TEAM_ID_RE.match(team):
        raise MemoryError(
            message="team must look like 'team_' + 32 lowercase hex chars",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "team"},
        )
    return team


def _raise_team_error(exc: Exception) -> None:
    """Map :mod:`extensions.memory.teams` domain exceptions onto closed
    CLI envelopes (NOT_FOUND for missing rows, CONFLICT for state guards)."""
    if isinstance(exc, (teams.LastOwnerError, teams.MembershipExistsError)):
        raise MemoryError(
            message=str(exc),
            code=MemoryErrorCode.CONFLICT,
            details={"team": exc.team, "user_id": exc.user_id},
        ) from exc
    if isinstance(exc, teams.MembershipNotFoundError):
        raise MemoryError(
            message=str(exc),
            code=MemoryErrorCode.NOT_FOUND,
            details={"team": exc.team, "user_id": exc.user_id},
        ) from exc
    if isinstance(exc, teams.TeamNotFoundError):
        raise MemoryError(
            message=str(exc),
            code=MemoryErrorCode.NOT_FOUND,
            details={"team": exc.team},
        ) from exc
    raise exc


_TEAM_DOMAIN_ERRORS = (
    teams.TeamNotFoundError,
    teams.MembershipNotFoundError,
    teams.MembershipExistsError,
    teams.LastOwnerError,
)


def _cmd_teams_create(args: argparse.Namespace) -> int:
    if not args.name or not args.name.strip():
        raise MemoryError(
            message="team name is required (--name <display>)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "name"},
        )
    if args.local:
        created_by = _validate_local_identity(args.created_by, field="created_by")
        with _local_store() as conn:
            result = teams.create_team(conn, display_name=args.name.strip(), created_by=created_by)
        team_id = result["tenant"]
        creator = result["created_by"]
    else:
        base, access_token = _remote_team_admin_context(
            args, "teams create", actor_fields=("created_by",)
        )
        result = _http_post(
            f"{base}/teams", {"display_name": args.name.strip()}, bearer=access_token
        )
        team_id = result["team"]
        creator = result["created_by"]
    if args.json:
        _print_json(
            {
                "team": team_id,
                "display_name": result["display_name"],
                "created_by": creator,
            }
        )
    else:
        name = f" ({result['display_name']})" if result["display_name"] else ""
        print(f"Created team {team_id}{name}.")
        print(f"First owner: {creator} (membership created in the same transaction).")
    return 0


def _cmd_teams_list(args: argparse.Namespace) -> int:
    if args.local:
        with _local_store() as conn:
            rows = teams.list_teams(conn)
        if args.json:
            _print_json(rows)
        else:
            _print_teams_table(rows)
        return 0
    base, access_token = _remote_team_admin_context(args, "teams list", actor_fields=())
    rows = _http_get(f"{base}/teams", bearer=access_token).get("teams", [])
    if args.json:
        _print_json(rows)
    else:
        _print_my_teams_table(rows)
    return 0


def _cmd_teams_members(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    if args.local:
        with _local_store() as conn:
            try:
                rows = teams.list_members(conn, team)
            except _TEAM_DOMAIN_ERRORS as exc:
                _raise_team_error(exc)
    else:
        base, access_token = _remote_team_admin_context(args, "teams members", actor_fields=())
        rows = _http_get(f"{base}/teams/{team}/members", bearer=access_token).get("members", [])
    if args.json:
        _print_json(rows)
    else:
        _print_members_table(rows)
    return 0


def _cmd_teams_add_member(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    user = _validate_local_identity(args.user, field="user")
    if args.local:
        created_by = _validate_local_identity(args.created_by, field="created_by")
        with _local_store() as conn:
            try:
                result = teams.add_member(
                    conn,
                    team=team,
                    user_id=user,
                    role=args.role,
                    created_by=created_by,
                )
            except _TEAM_DOMAIN_ERRORS as exc:
                _raise_team_error(exc)
        role = result["role"]
    else:
        base, access_token = _remote_team_admin_context(
            args, "teams add-member", actor_fields=("created_by",)
        )
        result = _http_post(
            f"{base}/teams/{team}/members",
            {"user_id": user, "role": args.role},
            bearer=access_token,
        )
        role = result["role"]
    if args.json:
        _print_json(
            {
                "team": result.get("team", result.get("tenant")),
                "user_id": result["user_id"],
                "role": result["role"],
            }
        )
    else:
        print(f"Added {user} to {team} as {role}.")
    return 0


def _cmd_teams_remove_member(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    user = _validate_local_identity(args.user, field="user")
    if args.local:
        removed_by = _validate_local_identity(args.removed_by, field="removed_by")
        with _local_store() as conn:
            try:
                teams.remove_member(conn, team=team, user_id=user, actor=removed_by)
            except _TEAM_DOMAIN_ERRORS as exc:
                _raise_team_error(exc)
    else:
        base, access_token = _remote_team_admin_context(
            args, "teams remove-member", actor_fields=("removed_by",)
        )
        _http_delete(f"{base}/teams/{team}/members/{user}", bearer=access_token)
    if args.json:
        _print_json({"tenant": team, "removed": user})
    else:
        print(f"Removed {user} from {team}.")
    return 0


def _cmd_teams_retention_set(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    if args.local:
        by = _validate_local_identity(args.by, field="by")
        with _local_store() as conn:
            # Owner and input failures propagate as structured envelopes; the
            # context manager commits only after a successful policy upsert.
            policy = retention.set_team_retention(conn, team=team, days=args.days, actor=by)
    else:
        base, access_token = _remote_team_admin_context(args, "teams retention set")
        policy = _http_post(
            f"{base}/teams/{team}/retention",
            {"days": args.days},
            bearer=access_token,
        )
    if args.json:
        _print_json(policy)
    else:
        print(
            f"Set retention for team {policy['team']}: "
            f"{policy['retention_days']} days (set_by {policy['set_by']})."
        )
        print(
            f"Memories older than {policy['retention_days']} days purge on "
            "`am teams retention enforce`."
        )
    return 0


def _cmd_teams_retention_enforce(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    if args.local:
        by = _validate_local_identity(args.by, field="by")
        index = RagflowIndex.from_env()
        with _local_engine() as engine:
            summary = retention.enforce_team_retention(engine, index, team=team, actor=by)
    else:
        base, access_token = _remote_team_admin_context(args, "teams retention enforce")
        summary = _http_post(f"{base}/teams/{team}/retention/enforce", {}, bearer=access_token)
    if args.json:
        _print_json(summary)
    else:
        print(
            f"Enforced retention for team {team} "
            f"({summary['retention_days']} days): purged {summary['purged']}, "
            f"index_failures {summary['index_failures']} "
            f"in {summary['batches']} batch(es); "
            f"corpus purged {summary['corpus_purged']}, "
            f"corpus_failures {summary['corpus_failures']}."
        )
        if summary["index_noop"]:
            # Honest degradation, mirroring the forget verb's index purge:
            # never a silent all-good when the derived index was not purged.
            print(
                "warning: ragflow_not_configured: set RAGFLOW_API_KEY so "
                "the derived RAGFlow semantic index copy is purged too "
                "(expired store rows are kept and retried on the next run) "
                "and expired team corpus documents are purged with it"
            )
    return 0


# --------------------------------------------------------------------------- #
# Error / print helpers (shared)                                              #
# --------------------------------------------------------------------------- #
# (The UNAUTHORIZED envelope mapping is single-sourced in envelope.py, CQ-01,
# and imported above as ``_auth_envelope`` so every call site is unchanged.)


def _emit_error(envelope: dict[str, Any]) -> int:
    print(json.dumps(envelope, sort_keys=True), file=sys.stderr)
    code = envelope.get("error", {}).get("code")
    if code == MemoryErrorCode.UNAUTHORIZED.value:
        return _EXIT_AUTH
    if code in {
        MemoryErrorCode.NOT_FOUND.value,
        MemoryErrorCode.VALIDATION_ERROR.value,
        MemoryErrorCode.CONFLICT.value,
    }:
        return _EXIT_BAD_REQUEST
    if code == MemoryErrorCode.MEMORY_STORE_UNAVAILABLE.value:
        return _EXIT_STORE_UNAVAILABLE
    return _EXIT_UNEXPECTED


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, sort_keys=True))


def _print_investigations(rows: list[dict[str, Any]]) -> None:
    headers = ["id", "title", "findings", "ruled_out", "provenance", "last_activity"]
    table = [
        [
            row["id"],
            row["title"] or "-",
            str(row["finding_count"]),
            str(row["ruled_out_count"]),
            str(row["provenance_count"]),
            row["last_activity"],
        ]
        for row in rows
    ]
    if not table:
        print("No investigations.")
        return

    widths = [max(len(headers[i]), *(len(row[i]) for row in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * width for width in widths))
    for row in table:
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _print_recall(recall: dict[str, Any]) -> None:
    print(f"Investigation: {recall['investigation_id']}")
    _print_list("What matters now", recall["what_matters_now"])
    _print_list("Decided", recall["decided"])
    _print_list("Still open", recall["still_open"])
    print("Why:")
    print(recall["why"] or "-")


def _print_memories(memories: list[dict[str, Any]]) -> None:
    if not memories:
        print("No memories.")
        return
    for m in memories:
        print(f"[{m['namespace']}/{m['thread_id']}] ({m['kind']}) {m['content']}")


def _print_ruled_out(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No ruled-out directions.")
        return
    for row in rows:
        reason = row.get("reason") or "-"
        print(f"- {row['direction']} — {reason} ({row['created_at']})")


def _print_list(title: str, values: list[str]) -> None:
    print(f"{title}:")
    if not values:
        print("-")
        return
    for value in values:
        print(f"- {value}")


if __name__ == "__main__":
    raise SystemExit(main())
