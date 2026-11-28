"""``am admin users`` and ``am accounts link``: operator account admin over the host DSN (0014, P3-10, P3-11).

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

from .. import accounts, auth_links, mail, rls
from .local import _local_store
from .printers import _print_json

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
        with _local_store(tenant=None, user=None) as conn:
            acct = accounts.create_account(
                conn, email=args.email, password=password, user_id=args.user_id
            )
            token = (
                None
                if password is not None
                else accounts.issue_token(conn, acct["user_id"], "invite")
            )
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


def _cmd_disable(args: argparse.Namespace) -> int:  # confirmed by tree.confirm_destructive
    try:
        with _local_store(tenant=None, user=None) as conn:
            user_id = _resolve(conn, args)
            if user_id:  # the account's keys are visible to its own user context only (RLS)
                rls.set_context(conn, tenant=None, user=user_id)
            result = accounts.disable(conn, user_id) if user_id else None
    except ValueError as exc:
        return _fail(str(exc))
    if result is None:
        return _fail("account not found")
    _emit(
        args,
        result,
        f"Disabled {user_id}: {result['sessions_revoked']} sessions and "
        f"{result['keys_revoked']} keys revoked.",
    )
    return 0


def _cmd_reset_password(args: argparse.Namespace) -> int:
    password = _read_password() if args.password_stdin else None
    try:
        with _local_store(tenant=None, user=None) as conn:
            user_id = _resolve(conn, args)
            if user_id is None or not accounts.exists(conn, user_id):
                return _fail("account not found")
            if password is not None:
                accounts.set_password(conn, user_id, password)
                token = None
            else:
                token = accounts.issue_token(conn, user_id, "reset")
    except accounts.AccountNotFound:
        return _fail(
            "account not found (an account needs an email first: am admin users create --user-id)"
        )
    except ValueError as exc:  # WeakPassword or a malformed --email
        return _fail(str(exc))
    if token is None:
        _emit(
            args,
            {"user_id": user_id, "password_set": True},
            f"Password set for {user_id}; its sessions were revoked.",
        )
    else:
        link = accounts.link_for(token)
        _emit(
            args,
            {"user_id": user_id, "link": link},
            f"Reset link (valid 1 hour, shown once): {link}",
        )
    return 0


def _cmd_accounts_link(args: argparse.Namespace) -> int:
    try:
        with _local_store(tenant=None, user=None) as conn:
            link = auth_links.operator_link(
                conn, email=args.email, purpose=args.purpose, lang=args.lang or "both"
            )
    except accounts.AccountNotFound:
        return _fail("account not found (or disabled; magic links need an active account)")
    except auth_links.RateLimited as exc:
        return _fail(f"rate limited; retry after {exc.retry_after}s")
    except (mail.MailSendError, ValueError) as exc:  # ValueError: a malformed email
        return _fail(str(exc))
    print(link if link is not None else f"Sent the {args.purpose} link to {args.email}.")
    return 0


def _who(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--email", default=None, help="The account's email.")
    group.add_argument("--user-id", default=None, help="The account's user id.")


def add_options(verb_id: str, parser: argparse.ArgumentParser) -> None:
    """The options of ``admin users *`` and ``accounts link`` (global flags come from the tree)."""
    if verb_id == "admin.users.create":
        parser.add_argument("--email", required=True, help="The new account's email.")
        parser.add_argument(
            "--user-id",
            default=None,
            help="Claim this pending (pre-0014) user id instead of a new id.",
        )
    elif verb_id == "accounts.link":
        parser.add_argument("email", help="The account's email.")
        parser.add_argument("--purpose", required=True, choices=sorted(auth_links.TTL_MINUTES))
    else:
        _who(parser)
    if verb_id in ("admin.users.create", "admin.users.reset_password"):
        parser.add_argument(
            "--password-stdin",
            action="store_true",
            help="Read the password from the first stdin line.",
        )


HANDLERS = {
    "admin.users.create": _cmd_create,
    "admin.users.disable": _cmd_disable,
    "admin.users.reset_password": _cmd_reset_password,
    "accounts.link": _cmd_accounts_link,
}
