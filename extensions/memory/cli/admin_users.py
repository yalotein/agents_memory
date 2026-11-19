"""``am admin users``: operator account admin over the host DSN (0014, P3-10).

Local only (``AGENTS_MEMORY_DSN`` through :func:`.local._local_store`), never
over HTTP. With ``--password-stdin`` the password is the first stdin line,
or a ``getpass`` prompt when stdin is a terminal; it is never a flag and
never echoed. Set-password links are printed once and not stored.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from typing import Any

from .. import accounts
from .local import _local_store
from .printers import _EXIT_BAD_REQUEST, _print_json

_EXIT_ERROR = 1


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return _EXIT_ERROR


def _read_password() -> str:
    """First stdin line without its newline, or a no-echo prompt on a terminal."""
    if sys.stdin.isatty():
        return getpass.getpass("Password: ")
    return sys.stdin.readline().rstrip("\r\n")


def _resolve(conn: Any, args: argparse.Namespace) -> str | None:
    """The account's user_id from ``--email`` or ``--user-id``, or None."""
    if args.user_id:
        return args.user_id if accounts.lookup(conn, [args.user_id]) else None
    found = accounts.find_by_email(conn, args.email)
    return found["user_id"] if found else None


def _emit(args: argparse.Namespace, body: dict, text: str) -> None:
    if args.json:
        _print_json(body)
    else:
        print(text)


def _cmd_create(args: argparse.Namespace) -> int:
    password = _read_password() if args.password_stdin else None
    try:
        with _local_store() as conn:
            acct = accounts.create_account(conn, email=args.email, password=password, user_id=args.user_id)
            token = None if password is not None else accounts.issue_token(conn, acct["user_id"], "invite")
    except accounts.EmailTaken:
        return _fail("email already has an account")
    except accounts.AccountNotFound:
        return _fail("account not found (--user-id must be a pending account with no email)")
    except (accounts.WeakPassword, ValueError) as exc:
        return _fail(str(exc))
    body: dict[str, Any] = dict(acct)
    text = f"Created account {acct['user_id']} ({acct['email']}, {acct['status']})."
    if token is not None:
        body["link"] = accounts.link_for(token)
        text += f"\nSet-password link (valid 7 days, shown once): {body['link']}"
    _emit(args, body, text)
    return 0


def _cmd_disable(args: argparse.Namespace) -> int:
    if not args.yes:
        print("error: disabling revokes every session and API key; re-run with --yes", file=sys.stderr)
        return _EXIT_BAD_REQUEST
    try:
        with _local_store() as conn:
            user_id = _resolve(conn, args)
            result = accounts.disable(conn, user_id) if user_id else None
    except ValueError as exc:
        return _fail(str(exc))
    if result is None:
        return _fail("account not found")
    _emit(args, result, f"Disabled {user_id}: {result['sessions_revoked']} sessions and "
                        f"{result['keys_revoked']} keys revoked.")
    return 0


def _cmd_reset_password(args: argparse.Namespace) -> int:
    password = _read_password() if args.password_stdin else None
    try:
        with _local_store() as conn:
            user_id = _resolve(conn, args)
            if user_id is None or not accounts.exists(conn, user_id):
                return _fail("account not found")
            if password is not None:
                accounts.set_password(conn, user_id, password)
                token = None
            else:
                token = accounts.issue_token(conn, user_id, "reset")
    except accounts.AccountNotFound:
        return _fail("account not found (an account needs an email first: am admin users create --user-id)")
    except ValueError as exc:  # WeakPassword or a malformed --email
        return _fail(str(exc))
    if token is None:
        _emit(args, {"user_id": user_id, "password_set": True}, f"Password set for {user_id}; its sessions were revoked.")
    else:
        link = accounts.link_for(token)
        _emit(args, {"user_id": user_id, "link": link}, f"Reset link (valid 1 hour, shown once): {link}")
    return 0


def _who(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--email", default=None, help="The account's email.")
    group.add_argument("--user-id", default=None, help="The account's user id.")


def _add_admin_users_parser(sub: Any, common: argparse.ArgumentParser) -> None:
    admin = sub.add_parser("admin", parents=[common], help="Operator administration over AGENTS_MEMORY_DSN.")
    admin_sub = admin.add_subparsers(dest="admin_command")
    users = admin_sub.add_parser("users", parents=[common], help="Create, disable and reset native accounts.")
    users_sub = users.add_subparsers(dest="users_command")

    create = users_sub.add_parser(
        "create", parents=[common],
        help="Create an account; prints a one-time set-password link unless --password-stdin.",
    )
    create.add_argument("--email", required=True, help="The new account's email.")
    create.add_argument("--user-id", default=None, help="Claim this pending (pre-0014) user id instead of a new id.")
    create.add_argument("--password-stdin", action="store_true", help="Read the password from the first stdin line.")
    create.add_argument("--json", action="store_true", help="Print raw JSON.")
    create.set_defaults(func=_cmd_create)

    disable = users_sub.add_parser(
        "disable", parents=[common], help="Disable an account and revoke its sessions and API keys."
    )
    _who(disable)
    disable.add_argument("--yes", action="store_true", help="Confirm; without it nothing changes.")
    disable.add_argument("--json", action="store_true", help="Print raw JSON.")
    disable.set_defaults(func=_cmd_disable)

    reset = users_sub.add_parser(
        "reset-password", parents=[common],
        help="Print a one-time reset link, or set the password from stdin and revoke sessions.",
    )
    _who(reset)
    reset.add_argument("--password-stdin", action="store_true", help="Read the password from the first stdin line.")
    reset.add_argument("--json", action="store_true", help="Print raw JSON.")
    reset.set_defaults(func=_cmd_reset_password)
