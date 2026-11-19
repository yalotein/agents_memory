"""Key presentation, team keyring, login/logout and ``keys`` verbs for ``am``."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import accounts, keymint, teams
from .._dsn import APP_DSN_ENV
from ..errors import MemoryError, MemoryErrorCode
from ..server import API_KEY_ENV
from . import remote
from .local import _local_store, _validate_local_identity, _validate_team_id
from .printers import _print_json, _print_keys_table

DEMO_KEY_ENV = "AGENTS_MEMORY_DEMO_KEY"
TEAM_KEYRING_PATH_ENV = "AGENTS_MEMORY_TEAM_KEYRING"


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

    base = remote._orchestrator_url()
    session = remote._http_post(f"{base}/login", {"email": email, "password": password})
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
    provision = remote._http_post(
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
    path = remote._save_credentials(creds)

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
    creds = remote._load_credentials()
    base = creds.get("orchestrator_url") or remote._orchestrator_url()
    key_id = creds.get("key_id")
    access_token = creds.get("access_token")
    if key_id and access_token:
        try:
            remote._http_delete(f"{base}/keys/{key_id}", bearer=access_token)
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
    path = remote._credentials_path()
    if path.is_file():
        path.unlink()
    print("Logged out.")
    return 0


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
        except accounts.AccountDisabled as exc:
            raise MemoryError(message="account disabled", code=MemoryErrorCode.UNAUTHORIZED) from exc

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

    creds = remote._load_credentials()
    base = creds.get("orchestrator_url") or remote._orchestrator_url()
    access_token = creds.get("access_token")
    if not access_token:
        raise MemoryError(
            message="no access_token in credentials — run `am login`",
            code=MemoryErrorCode.UNAUTHORIZED,
        )
    params = "?include_revoked=true" if args.include_revoked else ""
    result = remote._http_get(f"{base}/keys{params}", bearer=access_token)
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

    creds = remote._load_credentials()
    base = creds.get("orchestrator_url") or remote._orchestrator_url()
    access_token = creds.get("access_token")
    if not access_token:
        raise MemoryError(
            message="no access_token in credentials — run `am login`",
            code=MemoryErrorCode.UNAUTHORIZED,
        )

    if args.key_id:
        remote._http_delete(f"{base}/keys/{args.key_id}", bearer=access_token)
        print(f"Revoked {args.key_id}.")
        return 0

    # --all: list then revoke each active key.
    result = remote._http_get(f"{base}/keys", bearer=access_token)
    keys = result.get("keys", [])
    active = [k for k in keys if k.get("status") == "active"]
    if not active:
        print("No active keys to revoke.")
        return 0
    for k in active:
        remote._http_delete(f"{base}/keys/{k['key_id']}", bearer=access_token)
        print(f"Revoked {k['key_id']}.")
    return 0


def _add_keys_parser(sub: Any, common: argparse.ArgumentParser) -> None:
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
