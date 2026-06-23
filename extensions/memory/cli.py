"""``am`` CLI — thin owner/integrator wrapper over the memory core (T5) + login (T4)."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import httpx

from extensions.auth.apikey import AuthError

from ._dsn import APP_DSN_ENV, resolve_dsn
from .errors import MemoryError, MemoryErrorCode, MemoryErrorDetail, MemoryStoreUnavailable
from .recall import load_llm_config
from .repo import MemoryRepo, Scope
from .server import API_KEY_ENV, KeyResolver

DEMO_KEY_ENV = "AGENTS_MEMORY_DEMO_KEY"
ORCHESTRATOR_URL_ENV = "AGENTS_MEMORY_ORCHESTRATOR_URL"
ORCHESTRATOR_URL_DEFAULT = "http://127.0.0.1:8009"
CREDENTIALS_PATH_ENV = "AGENTS_MEMORY_CREDENTIALS"

_EXIT_UNEXPECTED = 1
_EXIT_AUTH = 2
_EXIT_BAD_REQUEST = 3
_EXIT_STORE_UNAVAILABLE = 4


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

    parser = argparse.ArgumentParser(
        prog="am",
        description="agents_memory CLI",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command")

    investigations = sub.add_parser(
        "investigations",
        parents=[common],
        help="List investigations visible to the resolved API-key identity.",
    )
    investigations.add_argument("--json", action="store_true", help="Print raw JSON.")
    investigations.set_defaults(func=_cmd_investigations)

    recall = sub.add_parser(
        "recall",
        parents=[common],
        help="Recall a compressed investigation slice.",
    )
    recall.add_argument("investigation_id")
    recall.add_argument("--json", action="store_true", help="Print raw JSON.")
    recall.add_argument(
        "--narrate",
        action="store_true",
        help="Prefer the configured LLM narrative path when available.",
    )
    recall.set_defaults(func=_cmd_recall)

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

    keys_list = keys_sub.add_parser(
        "list",
        parents=[common],
        help="List provisioned API keys for the logged-in user.",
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
        help="Revoke provisioned API keys.",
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

    # login/logout/keys do NOT need a repo: they talk to the orchestrator over
    # HTTP. Branch early so a missing AGENTS_MEMORY_DSN doesn't block login.
    if args.command in {"login", "logout", "keys"}:
        try:
            return int(args.func(args))
        except MemoryError as exc:
            return _emit_error(exc.to_envelope())
        except AuthError as exc:
            return _emit_error(_auth_envelope(exc))
        except Exception as exc:  # noqa: BLE001 - closed CLI envelope, never traceback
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
    except Exception as exc:  # noqa: BLE001 - closed CLI envelope, never traceback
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


def _cmd_investigations(
    args: argparse.Namespace,
    repo: MemoryRepo,
    resolver: KeyResolver,
) -> int:
    ident = resolver.resolve(_presented_key(args))
    rows = repo.list_investigations(tenant=ident.tenant, user_id=ident.user)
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
    use_llm = bool(args.narrate and load_llm_config().usable)
    recall = repo.recall(
        Scope(
            ident.tenant,
            ident.user,
            namespace="investigation",
            thread_id=args.investigation_id,
        ),
        use_llm=use_llm,
    ).to_dict()

    if args.json:
        _print_json(recall)
    else:
        _print_recall(recall)
    return 0


def _presented_key(args: argparse.Namespace) -> str | None:
    return getattr(args, "api_key", None) or os.environ.get(API_KEY_ENV) or os.environ.get(
        DEMO_KEY_ENV
    )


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
        raise MemoryError(
            message="password is required", code=MemoryErrorCode.VALIDATION_ERROR
        )

    base = _orchestrator_url()
    session = _http_post(f"{base}/login", {"email": email, "password": password})
    access_token = session.get("access_token")
    if not access_token:
        raise MemoryError(
            message="orchestrator returned no access_token",
            code=MemoryErrorCode.MEMORY_STORE_UNAVAILABLE,
        )

    provision = _http_post(
        f"{base}/provision-key",
        {},
        bearer=access_token,
    )
    api_key = provision.get("api_key")
    key_id = provision.get("key_id")
    if not api_key or not key_id:
        raise MemoryError(
            message="provision-key did not return api_key/key_id",
            code=MemoryErrorCode.MEMORY_STORE_UNAVAILABLE,
        )

    host = getattr(args, "host", None)
    if host is not None:
        # Re-provision with the host label so the audit row carries it.
        provision = _http_post(
            f"{base}/provision-key",
            {"host": host, "label": _agent_label()},
            bearer=access_token,
        )
        # Revoke the unlabeled key so we don't leave a duplicate behind.
        if provision.get("key_id") and provision["key_id"] != key_id:
            try:
                _http_delete(f"{base}/keys/{key_id}", bearer=access_token)
            except Exception as exc:  # noqa: BLE001
                # Warn, don't block: the new labeled key is already provisioned
                # and the user's primary flow must succeed. They can clean the
                # orphan up later with `am keys revoke --key-id ...`.
                print(
                    f"warning: could not revoke unlabeled key {key_id} "
                    f"({type(exc).__name__}); run `am keys revoke --key-id {key_id}` "
                    f"to clean it up.",
                    file=sys.stderr,
                )
        api_key = provision["api_key"]
        key_id = provision["key_id"]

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
        except Exception as exc:  # noqa: BLE001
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


def _cmd_keys_list(args: argparse.Namespace) -> int:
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
    if not keys:
        print("No provisioned keys.")
        return 0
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
    widths = [
        max(len(headers[i]), *(len(r[i]) for r in rows))
        for i in range(len(headers))
    ]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))
    return 0


def _cmd_keys_revoke(args: argparse.Namespace) -> int:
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
# Error / print helpers (shared)                                              #
# --------------------------------------------------------------------------- #


def _auth_envelope(exc: AuthError) -> dict[str, Any]:
    detail = MemoryErrorDetail(
        code=MemoryErrorCode.UNAUTHORIZED,
        message=str(exc) or "authentication failed",
        details={"reason": exc.reason},
    )
    return {"error": detail.to_dict()}


def _emit_error(envelope: dict[str, Any]) -> int:
    print(json.dumps(envelope, sort_keys=True), file=sys.stderr)
    code = envelope.get("error", {}).get("code")
    if code == MemoryErrorCode.UNAUTHORIZED.value:
        return _EXIT_AUTH
    if code in {MemoryErrorCode.NOT_FOUND.value, MemoryErrorCode.VALIDATION_ERROR.value}:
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

    widths = [
        max(len(headers[i]), *(len(row[i]) for row in table))
        for i in range(len(headers))
    ]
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


def _print_list(title: str, values: list[str]) -> None:
    print(f"{title}:")
    if not values:
        print("-")
        return
    for value in values:
        print(f"- {value}")


if __name__ == "__main__":
    raise SystemExit(main())
