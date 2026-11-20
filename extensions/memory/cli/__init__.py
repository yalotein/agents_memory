"""``am``: the agents-memory CLI, one noun-verb tree generated from the verb registry (P4-8).

Two modes share one tree. API mode (the default profile) sends data-plane verbs
to ``POST /am/v1/tools/{mcp}`` and control-plane verbs to the ``/am/v1`` REST
routes. Local mode (``--profile local``, or the hidden ``--local``) runs the
same MCP tools in process under ``acting_as(--as)`` and the control plane over
``AGENTS_MEMORY_DSN``. Exit codes: 0 OK, the catalog ``exit`` of any error
envelope, 2 for usage errors, 130 on Ctrl-C.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from extensions.auth.apikey import AuthError

from ..envelope import auth_envelope as _auth_envelope
from ..error_catalog import error_body, exit_code
from ..verbs import Verb
from . import admin_users, auth, local, remote
from .printers import CliError, Ctx, print_error, print_result
from .remote import CREDENTIALS_PATH_ENV, ORCHESTRATOR_URL_ENV
from .tree import build_parser, check_args, rewrite_legacy, tool_arguments, version_line

__all__ = ["CREDENTIALS_PATH_ENV", "ORCHESTRATOR_URL_ENV", "build_parser", "main"]


class UsageError(Exception):
    """A command that cannot run with these flags (exit 2)."""


def _ctx(args: argparse.Namespace) -> Ctx:
    profile = args.profile or os.environ.get("AM_PROFILE") or "default"
    mode = "local" if args.local or profile == "local" else "api"
    if args.as_user and mode == "api":
        raise UsageError("--as needs the local profile (--profile local)")
    api_key = sys.stdin.readline().strip() if args.api_key_stdin else args.api_key
    return Ctx(json=args.json, lang=args.lang or "en", yes=args.yes, verbose=args.verbose, mode=mode,
               workspace=args.workspace or os.environ.get("AM_WORKSPACE") or None, as_user=args.as_user,
               api_key=api_key or None)


def _run(verb: Verb, args: argparse.Namespace, ctx: Ctx) -> int:
    if verb.id == "mcp.serve":
        from ..server import main as serve

        serve()
        return 0
    if verb.id in admin_users.HANDLERS:  # operator commands: always local
        return int(admin_users.HANDLERS[verb.id](args))
    if verb.id in ("auth.login", "auth.logout"):
        return int((auth._cmd_login if verb.id == "auth.login" else auth._cmd_logout)(args))
    if verb.id == "admin.index_stats":
        result = local.index_stats(args, ctx)
    elif verb.mcp:
        call = local.call_tool if ctx.mode == "local" else remote.call_tool
        result = call(verb.mcp, tool_arguments(verb, args, ctx), ctx)
    elif ctx.mode == "local":
        if verb.id not in local.CONTROL:
            raise UsageError(f"'am {verb.cli_path}' needs an api profile (it is not available in local mode)")
        result = local.CONTROL[verb.id](args, ctx)
    else:
        result = remote.control(verb.id, args, ctx)
    print_result(result, None, ctx)
    return 0


def _envelope(exc: Exception) -> dict:
    """Any failure as its catalog envelope (domain exceptions map as on HTTP)."""
    if isinstance(exc, CliError):
        return exc.envelope
    if isinstance(exc, AuthError):
        return _auth_envelope(exc)
    from extensions.custom_services.langchain_agent.error_handlers import classify

    code, details = classify(exc)
    if code == "INTERNAL_ERROR":
        # The type only, as on MCP: exception text can carry SQL or DSNs.
        details = {"exception": type(exc).__name__}
    return error_body(code, details=details)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    argv, warnings = rewrite_legacy(sys.argv[1:] if argv is None else argv)
    for line in warnings:
        print(line, file=sys.stderr)
    parser = build_parser()
    # Building the tree builds a FastMCP server, which turns on INFO logging (one line per HTTP call).
    logging.getLogger().setLevel(logging.WARNING)
    ctx = Ctx()
    try:
        args = parser.parse_args(argv)
        if args.version:
            print(version_line())
            return 0
        if args._verb is None:
            args._node.print_help()
            return 0
        check_args(parser, args._verb, args)
        ctx = _ctx(args)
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
