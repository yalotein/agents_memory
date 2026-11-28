"""``am``: the agents-memory CLI, one noun-verb tree generated from the verb registry (P4-8).

Two modes share one tree. API mode (the default profile) sends data-plane verbs
to ``POST /am/v1/tools/{mcp}`` and control-plane verbs to the ``/am/v1`` REST
routes. Local mode (``--profile local``) runs the same MCP tools in process
under ``acting_as(--as)`` and the control plane over ``AGENTS_MEMORY_DSN``. Exit codes: 0 OK,
the catalog ``exit`` of any error envelope, 2 for usage errors, 130 on Ctrl-C.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from agents_memory.auth.apikey import AuthError

from ..envelope import auth_envelope as _auth_envelope
from ..error_catalog import DEFAULT_DATASET_NAME, error_body, exit_code
from ..verbs import Verb
from . import admin_users, auth, local, remote
from .messages import Refused, pick_cli_lang
from .printers import COLUMNS, CliError, Ctx, print_error, print_result
from .remote import CREDENTIALS_PATH_ENV, ORCHESTRATOR_URL_ENV
from .tree import (
    build_parser,
    check_args,
    confirm_destructive,
    tool_arguments,
    version_line,
)

__all__ = ["CREDENTIALS_PATH_ENV", "ORCHESTRATOR_URL_ENV", "build_parser", "main"]


class UsageError(Exception):
    """A command that cannot run with these flags (exit 2)."""


def _ctx(args: argparse.Namespace) -> Ctx:
    env = os.environ
    profile = auth.active_profile(args, env)
    if args.as_user and profile.mode == "api":
        raise UsageError("--as needs the local profile (--profile local)")
    cred = auth.resolve_credential(args, env, profile) if profile.mode == "api" else None
    lang = pick_cli_lang(args.lang, env)
    return Ctx(
        json=args.json,
        lang=lang,
        yes=args.yes,
        verbose=args.verbose,
        mode=profile.mode,
        workspace=auth.chosen_workspace(args, env, profile, lang),
        as_user=args.as_user or profile.identity,
        api_key=cred.secret if cred else None,
        url=profile.url,
        profile=profile.name,
    )


def _run(verb: Verb, args: argparse.Namespace, ctx: Ctx) -> int:
    if verb.id == "mcp.serve":
        from ..server import API_KEY_ENV
        from ..server import main as serve

        if ctx.api_key and not os.environ.get(API_KEY_ENV):  # the resolved key serves too (MIFC-04)
            os.environ[API_KEY_ENV] = ctx.api_key
        serve()
        return 0
    if verb.id in admin_users.HANDLERS:  # operator commands: always local
        return int(admin_users.HANDLERS[verb.id](args))
    if verb.id in auth.HANDLERS and ctx.mode == "api":
        return auth.HANDLERS[verb.id](args, ctx)
    if verb.id in ("keys.create", "keys.rotate"):
        auth.require_tty_for_plaintext(ctx)
    if verb.id == "admin.index_stats":
        result = local.index_stats(args, ctx)
    elif verb.id == "admin.teams.list":  # operator view: always local
        result = local.admin_teams_list(args, ctx)
    elif verb.mcp:
        call = local.call_tool if ctx.mode == "local" else remote.call_tool
        result = call(verb.mcp, tool_arguments(verb, args, ctx), ctx)
    elif ctx.mode == "local":
        if verb.id not in local.CONTROL:
            raise UsageError(
                f"'am {verb.cli_path}' needs an api profile (it is not available in local mode)"
            )
        result = local.CONTROL[verb.id](args, ctx)
    elif verb.id in ("keys.create", "keys.rotate"):
        result = auth.mint(verb.id, args, ctx)
    else:
        result = remote.control(verb.id, args, ctx)
    if verb.id == "keys.list" and not ctx.json:
        result = auth.with_scope(result, ctx)
    if verb.id == "datasets.list" and not ctx.json:  # the default dataset has no stored name
        result = {
            **result,
            "datasets": [
                {**d, "name": d["name"] or DEFAULT_DATASET_NAME[ctx.lang]}
                for d in result["datasets"]
            ],
        }
    print_result(result, COLUMNS.get(verb.id), ctx)
    return 0


def _envelope(exc: Exception) -> dict:
    """Any failure as its catalog envelope (domain exceptions map as on HTTP)."""
    if isinstance(exc, CliError):
        return exc.envelope
    if isinstance(exc, Refused):
        return error_body("CONFIRMATION_REQUIRED")
    if isinstance(exc, AuthError):
        return _auth_envelope(exc)
    from agents_memory.platform.error_handlers import classify

    code, details = classify(exc)
    if code == "INTERNAL_ERROR":
        # The type only, as on MCP: exception text can carry SQL or DSNs.
        details = {"exception": type(exc).__name__}
    return error_body(code, details=details)


def _lang_flag(argv: list[str]) -> str | None:
    """``--lang`` read before the parser exists, so ``--help`` is in that language too."""
    for i, word in enumerate(argv):
        if word.startswith("--lang="):
            return word.partition("=")[2]
        if word == "--lang" and i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_parser(
        lang=pick_cli_lang(_lang_flag(sys.argv[1:] if argv is None else argv), os.environ)
    )
    # Building the tree builds a FastMCP server, which turns on INFO logging (one line per HTTP call).
    logging.getLogger().setLevel(logging.WARNING)
    ctx = Ctx()
    try:
        args = parser.parse_args(argv)
        # Errors before the credential resolves (a bad key, no store) still speak the chosen language (I18N-06).
        ctx = Ctx(json=args.json, lang=pick_cli_lang(args.lang, os.environ))
        if args.version:
            print(version_line())
            return 0
        if args._verb is None:
            args._node.print_help()
            return 0
        check_args(parser, args._verb, args)
        ctx = _ctx(args)
        confirm_destructive(args._verb, args, ctx)
        return _run(args._verb, args, ctx)
    except SystemExit as exc:  # argparse usage errors and --help
        return exc.code if isinstance(exc.code, int) else 2
    except KeyboardInterrupt:
        return 130
    except UsageError as exc:
        print(f"am: error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        envelope = _envelope(exc)
        print_error(envelope, ctx)
        return exit_code(envelope["error"]["code"])
