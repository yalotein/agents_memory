"""The ``am`` argparse tree."""

from __future__ import annotations

import argparse

from ..server import API_KEY_ENV
from .admin_users import _add_admin_users_parser
from .auth import DEMO_KEY_ENV, TEAM_KEYRING_PATH_ENV, _add_keys_parser, _cmd_login, _cmd_logout
from .local import (
    _cmd_teams_add_member,
    _cmd_teams_create,
    _cmd_teams_list,
    _cmd_teams_members,
    _cmd_teams_remove_member,
    _cmd_teams_retention_enforce,
    _cmd_teams_retention_set,
)
from .remote import _cmd_prompts_create, _cmd_prompts_delete, _cmd_prompts_list, _cmd_prompts_update
from .repo_verbs import (
    _cmd_forget,
    _cmd_investigations,
    _cmd_recall,
    _cmd_redact_quote,
    _cmd_remember,
    _cmd_ruled_out,
    _cmd_start,
    _json_object,
)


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
    _add_keys_parser(sub, common)

    teams_parser = sub.add_parser(
        "teams",
        parents=[common],
        help="Manage teams and memberships through the authenticated API; --local uses the direct database.",
    )
    teams_sub = teams_parser.add_subparsers(dest="teams_command")
    _add_admin_users_parser(sub, common)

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
        "--document-days",
        type=int,
        default=None,
        help="Opt team documents into purging after N days. Omitted keeps documents.",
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
