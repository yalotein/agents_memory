"""``am`` CLI — thin owner/integrator wrapper over the memory core (T5)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from extensions.auth.apikey import AuthError

from ._dsn import APP_DSN_ENV, resolve_dsn
from .errors import MemoryError, MemoryErrorCode, MemoryErrorDetail, MemoryStoreUnavailable
from .recall import load_llm_config
from .repo import MemoryRepo, Scope
from .server import API_KEY_ENV, KeyResolver

DEMO_KEY_ENV = "AGENTS_MEMORY_DEMO_KEY"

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
