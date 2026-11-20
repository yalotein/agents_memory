"""The ``am`` argparse tree, generated from the verb registry (contract section 6).

Grammar: ``am <noun> <verb> [<positionals>] [options]``. Data-plane commands
come from each ``Verb.cli_path``; their options are the MCP arguments in
kebab-case (types, enums and ``required`` from the live schema), and the global
``--workspace`` fills ``workspace_id``. Control-plane commands take the options
in :data:`CONTROL_OPTIONS`. Global flags work before or after the verb.
"""

from __future__ import annotations

import argparse
import base64
import functools
import importlib.metadata
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..error_catalog import error_body
from ..verbs import VERBS, ArgSpec, Verb, arg_specs
from . import admin_users, auth, local, remote
from .messages import Refused, confirm, confirm_typed
from .printers import CliError

GLOBAL_FLAGS = ("--profile", "--workspace", "--json", "--lang", "--yes/-y", "--api-key-stdin",
                "--as", "--verbose", "--version")
# Operator command outside the registry (contract section 5, auth.magic_link / password_reset).
EXTRA_VERBS = (Verb("accounts.link", None, "accounts link"),)
_TYPES = {"integer": int, "number": float}
_POSITIONAL_DEST = {"file": "filename"}  # documents upload <file> sends filename + content_base64
_ROLE = ("member", "owner")


def _globals(suppress: bool) -> argparse.ArgumentParser:
    """Global flags: real defaults on the root, ``SUPPRESS`` on every subcommand."""
    p = argparse.ArgumentParser(add_help=False)

    def d(value: Any) -> Any:
        return argparse.SUPPRESS if suppress else value

    p.add_argument("--profile", default=d(None), help="Profile: 'default' (api) or 'local' "
                   "(in process over AGENTS_MEMORY_DSN). Default $AM_PROFILE, then 'default'.")
    p.add_argument("--workspace", default=d(None), metavar="ID",
                   help="Workspace for this call ('personal' or a team id). Default $AM_WORKSPACE.")
    p.add_argument("--json", action="store_true", default=d(False), help="Print JSON (errors as JSON on stderr).")
    p.add_argument("--lang", choices=("en", "zh"), default=d(None), help="Language of human output.")
    p.add_argument("-y", "--yes", action="store_true", default=d(False), help="Confirm destructive commands.")
    p.add_argument("--api-key-stdin", action="store_true", default=d(False),
                   help="Read the access key from the first stdin line.")
    p.add_argument("--as", dest="as_user", default=d(None), metavar="USER", help="Local mode: act as this user.")
    p.add_argument("--verbose", action="store_true", default=d(False), help="Print request ids and details.")
    p.add_argument("--version", action="store_true", default=d(False), help="Print the version and git sha.")
    # Hidden 0.1 spellings, still accepted.
    p.add_argument("--api-key", default=d(None), help=argparse.SUPPRESS)
    p.add_argument("--local", action="store_true", default=d(False), help=argparse.SUPPRESS)
    p.add_argument("--team", default=d(None), help=argparse.SUPPRESS)
    return p


GLOBAL_DESTS = frozenset(a.dest for a in _globals(False)._actions) | {"help"}


def _json_value(kind: str):
    want = dict if kind == "object" else list

    def parse(raw: str) -> Any:
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise argparse.ArgumentTypeError(f"invalid JSON: {exc.msg}") from exc
        if not isinstance(value, want):
            raise argparse.ArgumentTypeError(f"expected a JSON {kind}")
        return value

    return parse


def _type(spec: ArgSpec) -> Any:
    return _json_value(spec.kind) if spec.kind in ("object", "array") else _TYPES.get(spec.kind)


@functools.cache
def _tool_help() -> dict[str, str]:
    from ..server import build_server

    tools = build_server(repo=object())._tool_manager.list_tools()
    return {t.name: (t.description or "").split(". ")[0].rstrip(".") + "." for t in tools}


CONTROL_HELP = {
    "admin.index_stats": "Operator: projection index counters (local only).",
    "auth.login": "Sign in and save an access key.", "auth.logout": "Revoke the saved key and sign out.",
    "auth.whoami": "Show who the credential is.", "admin.users.create": "Operator: create an account.",
    "admin.users.disable": "Operator: disable an account.",
    "admin.users.reset_password": "Operator: reset a password.", "keys.list": "List your access keys.",
    "keys.create": "Create an access key (--workspace pins it).", "keys.revoke": "Revoke access keys.",
    "keys.rotate": "Replace a key with a new one.", "workspaces.use": "Check and select a workspace.",
    "teams.create": "Create a team.", "teams.list": "List your teams.", "teams.show": "Show one team.",
    "teams.delete": "Delete a team (archive, then purge).", "members.leave": "Leave a team.",
    "teams.transfer": "Hand team ownership to a member.", "members.list": "List team members.",
    "members.add": "Add a member by email or user id.", "members.update_role": "Change a member's role.",
    "members.remove": "Remove a member.", "invites.create": "Invite an account.",
    "invites.list": "List a team's invites, or your own.", "invites.revoke": "Revoke an invite.",
    "invites.accept": "Accept an invite.", "invites.decline": "Decline an invite.",
    "retention.show": "Show a team's retention policy.", "retention.set": "Set a team's retention policy.",
    "retention.run": "Run retention (purges; --dry-run only counts).", "mcp.serve": "Serve MCP over stdio.",
    "datasets.list": "List the workspace's datasets.", "datasets.create": "Create a named dataset (owner).",
    "datasets.update": "Rename a dataset (owner).", "datasets.delete": "Delete a dataset and its annotations (owner).",
    "accounts.link": "Operator: mail or print a one-time sign-in, invite or reset link.",
}

# verb id -> extra options: (flags, argparse kwargs).
CONTROL_OPTIONS: dict[str, tuple[tuple[tuple[str, ...], dict], ...]] = {
    "auth.login": ((("--email",), {"help": "Account email (prompted when absent)."}),
                   (("--host",), {"help": argparse.SUPPRESS})),
    "auth.logout": ((("--keep-key",), {"action": "store_true", "help": "Keep the saved key valid."}),),
    "keys.list": ((("--include-revoked",), {"action": "store_true", "help": "Include revoked keys."}),
                  (("--limit",), {"type": int, "help": "Page size (default 50)."}),
                  (("--cursor",), {"help": "next_cursor of the previous page."})),
    "keys.create": ((("--label",), {"help": "Key label."}), (("--host",), {"help": "Host the key runs on."})),
    "keys.revoke": ((("--all",), {"action": "store_true", "help": "Revoke every active key."}),),
    "members.add": ((("--role",), {"choices": _ROLE, "default": "member"}),),
    "invites.create": ((("--role",), {"choices": _ROLE, "default": "member"}),),
    "retention.set": ((("--document-days",), {"type": int, "help": "Purge documents after N days."}),),
    "retention.run": ((("--dry-run",), {"action": "store_true", "help": "Only count what would go."}),),
}


def _add_positional(leaf: argparse.ArgumentParser, raw: str, specs: dict[str, ArgSpec]) -> None:
    name = raw.rstrip("?.")
    kwargs: dict[str, Any] = {"metavar": name.replace("_", "-")}
    if raw.endswith("?"):
        kwargs["nargs"] = "?"
    elif raw.endswith("..."):
        kwargs["nargs"] = "*"  # keys revoke <key-id>... or --all (checked after parsing)
    if name in specs and _type(specs[name]):
        kwargs["type"] = _type(specs[name])
    if name == "days":
        kwargs["type"] = int
    if name == "role":
        kwargs["choices"] = _ROLE
    leaf.add_argument(_POSITIONAL_DEST.get(name, name), **kwargs)


def _add_leaf(sub: Any, word: str, verb: Verb, parent: argparse.ArgumentParser) -> None:
    help_text = _tool_help().get(verb.mcp, "") if verb.mcp else CONTROL_HELP.get(verb.id, "")
    leaf = sub.add_parser(word, parents=[parent], help=help_text, description=help_text)
    leaf.set_defaults(_verb=verb, _node=leaf)
    specs = {s.name: s for s in arg_specs(verb.mcp)} if verb.mcp else {}
    taken = {_POSITIONAL_DEST.get(p.rstrip("?."), p.rstrip("?.")) for p in verb.positionals}
    for raw in verb.positionals:
        _add_positional(leaf, raw, specs)
    for spec in specs.values():
        if spec.name in taken or spec.name == "workspace_id":
            continue
        flag = "--" + spec.name.replace("_", "-")
        if spec.kind == "boolean":
            leaf.add_argument(flag, dest=spec.name, action="store_true", default=None, help=spec.description)
            continue
        leaf.add_argument(flag, dest=spec.name, type=_type(spec), choices=spec.enum or None,
                          required=spec.required, default=None, help=spec.description)
    for flags, kwargs in CONTROL_OPTIONS.get(verb.id, ()):
        leaf.add_argument(*flags, **kwargs)
    if verb.id.startswith(("admin.users.", "accounts.")):
        admin_users.add_options(verb.id, leaf)


def build_parser(verbs: tuple[Verb, ...] = VERBS) -> argparse.ArgumentParser:
    """The whole ``am`` tree: one leaf per verb, one group per noun prefix."""
    root = argparse.ArgumentParser(prog="am", description="agents-memory CLI: am <noun> <verb> [options]",
                                   parents=[_globals(False)])
    root.set_defaults(_verb=None, _node=root)
    parent = _globals(True)
    groups: dict[tuple[str, ...], Any] = {(): root.add_subparsers(metavar="<command>")}
    for verb in (*verbs, *EXTRA_VERBS):
        words = tuple(verb.cli_path.split())
        for depth in range(1, len(words)):
            if words[:depth] not in groups:
                node = groups[words[:depth - 1]].add_parser(words[depth - 1], parents=[parent],
                                                            help=f"{' '.join(words[:depth])} commands")
                node.set_defaults(_verb=None, _node=node)
                groups[words[:depth]] = node.add_subparsers(metavar="<verb>")
        _add_leaf(groups[words[:-1]], words[-1], verb, parent)
    return root


def check_args(parser: argparse.ArgumentParser, verb: Verb, args: argparse.Namespace) -> None:
    """Cross-field usage rules argparse cannot express (exit 2 before any I/O)."""
    if verb.id == "keys.revoke" and bool(args.key_id) == bool(args.all):
        args._node.error("give key ids or --all, not both or neither")


# verb id -> (impact message key, message values from the parsed args).
_IMPACT: dict[str, Any] = {
    "teams.delete": lambda a: ("impact.teams.delete", {"team": a.team_id}),
    "members.leave": lambda a: ("impact.teams.leave", {"team": a.team_id}),
    "teams.transfer": lambda a: ("impact.teams.transfer", {"team": a.team_id, "user": a.user_id}),
    "members.remove": lambda a: ("impact.members.remove", {"team": a.team_id, "user": a.user_id}),
    "retention.run": lambda a: ("impact.retention.run", {"team": a.team_id}),
    "memory.forget": lambda a: ("impact.memory.forget", {"id": a.memory_id}),
    "provenance.redact": lambda a: ("impact.provenance.redact", {"id": a.provenance_id}),
    "annotations.delete": lambda a: ("impact.annotations.delete", {"id": a.annotation_id}),
    "prompts.delete": lambda a: ("impact.prompts.delete", {"id": a.template_id}),
    "admin.users.disable": lambda a: ("impact.users.disable", {"user": a.email or a.user_id}),
}


def confirm_destructive(verb: Verb, args: argparse.Namespace, ctx: Any) -> None:
    """Ask before any request of a destructive command; raise ``Refused`` unless confirmed."""
    if not verb.destructive or (verb.id == "retention.run" and args.dry_run):
        return
    if verb.id == "datasets.delete":
        tty = not ctx.json and sys.stdin.isatty()
        if not (ctx.yes or tty):  # refuse before the name lookup: no request without a confirmation path
            raise Refused("impact.datasets.delete")
        args.confirm_name = _dataset_name(args, ctx)
        if not ctx.json:
            confirm_typed("impact.datasets.delete", args.confirm_name, ctx.lang, yes=ctx.yes, tty=tty,
                          name=args.confirm_name)
        return
    if verb.id == "keys.revoke":
        key, kw = ("impact.keys.revoke_all", {}) if args.all else ("impact.keys.revoke", {"ids": ", ".join(args.key_id)})
    elif verb.id == "auth.logout":
        key, kw = "impact.auth.logout", {"id": auth.saved_key_id(ctx.profile) or "-"}
    else:
        key, kw = _IMPACT[verb.id](args)
    if ctx.json:  # stderr stays one JSON envelope: no impact line, no prompt; scripts pass --yes
        if not ctx.yes:
            raise Refused(key)
        return
    confirm(key, ctx.lang, yes=ctx.yes, tty=sys.stdin.isatty(), **kw)


def _dataset_name(args: argparse.Namespace, ctx: Any) -> str:
    """``datasets delete``: the name to confirm, read from ``datasets list``."""
    if ctx.mode == "local":
        rows = local.CONTROL["datasets.list"](args, ctx)["datasets"]
    else:
        rows = remote.control("datasets.list", args, ctx)["datasets"]
    row = next((r for r in rows if r["dataset_id"] == args.dataset_id), None)
    if row is None:
        raise CliError(error_body("NOT_FOUND", details={"object": "dataset"}))
    if row["is_default"]:
        raise CliError(error_body("CONFLICT", details={"reason": "default_dataset"}))
    return row["name"]


def tool_arguments(verb: Verb, args: argparse.Namespace, ctx: Any) -> dict:
    """The MCP arguments of a data-plane command: given options, stdin and file reads, and the workspace."""
    out = {s.name: getattr(args, s.name) for s in arg_specs(verb.mcp)
           if getattr(args, s.name, None) is not None}
    if verb.id == "memory.remember" and out.get("text") == "-":
        out["text"] = sys.stdin.read().strip()
    if verb.id == "documents.upload" and "content" not in out and "content_base64" not in out:
        path = out["filename"]
        data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
        out["filename"] = "stdin.txt" if path == "-" else Path(path).name
        out["content_base64"] = base64.b64encode(data).decode()
    if ctx.workspace:
        out["workspace_id"] = ctx.workspace
    return out


def version_line() -> str:
    """``am <package version> (<git sha or unknown>)``."""
    try:
        version = importlib.metadata.version("agents-memory")
    except importlib.metadata.PackageNotFoundError:
        version = "unknown"
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).resolve().parents[3],
                             capture_output=True, text=True, timeout=5, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        sha = ""
    return f"am {version} ({sha or 'unknown'})"


# Old argv prefix -> new prefix; each rewrite prints a deprecation line (0.2.x only).
LEGACY_ARGV: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("start",), ("investigations", "start")),
    (("investigations",), ("investigations", "list")),
    (("recall", "--cross-scope"), ("memory", "recall", "--all-threads")),
    (("recall",), ("investigations", "recall")),
    (("ruled-out",), ("ruled-out", "list")),
    (("redact-quote",), ("provenance", "redact")),
    (("remember",), ("memory", "remember")),
    (("forget",), ("memory", "forget")),
    (("login",), ("auth", "login")),
    (("logout",), ("auth", "logout")),
    (("keys", "mint"), ("keys", "create")),
    (("teams", "add-member"), ("teams", "members", "add")),
    (("teams", "remove-member"), ("teams", "members", "remove")),
    (("teams", "members"), ("teams", "members", "list")),
    (("teams", "retention", "enforce"), ("teams", "retention", "run")),
)
_VALUE_FLAGS = {"--profile", "--workspace", "--lang", "--as", "--api-key", "--team"}
_ACTOR_FLAGS = ("--identity", "--created-by", "--removed-by", "--by")  # 0.1 spellings of --as


def _children(prefix: tuple[str, ...]) -> set[str]:
    paths = [tuple(v.cli_path.split()) for v in (*VERBS, *EXTRA_VERBS)]
    return {p[len(prefix)] for p in paths if p[:len(prefix)] == prefix and len(p) > len(prefix)}


def rewrite_legacy(argv: list[str]) -> tuple[list[str], list[str]]:
    """Rewrite 0.1 spellings to the new tree: ``(new argv, stderr warnings)``."""
    argv, warnings = list(argv), []
    for i, token in enumerate(argv):
        if token in ("--thread",) or token.startswith("--thread="):
            argv[i] = token.replace("--thread", "--thread-id", 1)
            warnings.append("am: '--thread' is deprecated; use '--thread-id'")
        flag = token.split("=", 1)[0]
        if flag in _ACTOR_FLAGS:
            argv[i] = token.replace(flag, "--as", 1)
            warnings.append(f"am: '{flag}' is deprecated; use '--as'")
    start = 0
    while start < len(argv) and argv[start].startswith("-"):
        start += 2 if argv[start] in _VALUE_FLAGS else 1
    head, cmd = argv[:start], argv[start:]
    for old, new in LEGACY_ARGV:
        if old == ("recall", "--cross-scope"):
            if cmd[:1] != ["recall"] or "--cross-scope" not in cmd:
                continue
            rest = [t for t in cmd[1:] if t != "--cross-scope"]
        elif tuple(cmd[:len(old)]) != old:
            continue
        else:
            rest = cmd[len(old):]
            if _children(old):  # old is a group of the new tree: rewrite only a missing verb
                missing = rest[0] not in _children(old) if rest else old == ("investigations",)
                if not missing:
                    continue
        rest = _fix_args(old, rest)
        warnings.append(f"am: '{' '.join(old)}' is deprecated; use '{' '.join(new)}'")
        return [*head, *new, *rest], warnings
    return argv, warnings


def _fix_args(old: tuple[str, ...], rest: list[str]) -> list[str]:
    """Move 0.1 flags that became positionals, and drop ones the new verb does not take."""
    rest = list(rest)
    if old == ("redact-quote",):
        inv = _take(rest, "--investigation")
        return [inv, *rest] if inv is not None else rest
    if old in (("teams", "add-member"), ("teams", "remove-member")):
        user = _take(rest, "--user")
        if user is not None:
            first = next((i for i, t in enumerate(rest) if not t.startswith("-")), len(rest) - 1)
            rest.insert(first + 1, user)
        return rest
    if old == ("forget",):
        _take(rest, "--namespace")
        _take(rest, "--thread-id")
    return rest


def _take(tokens: list[str], flag: str) -> str | None:
    """Remove ``flag VALUE`` (or ``flag=VALUE``) from ``tokens`` and return the value."""
    for i, token in enumerate(tokens):
        if token == flag and i + 1 < len(tokens):
            value = tokens[i + 1]
            del tokens[i:i + 2]
            return value
        if token.startswith(flag + "="):
            del tokens[i]
            return token.split("=", 1)[1]
    return None
