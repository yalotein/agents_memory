"""Operator CLI for the per-workspace RAGFlow tenants (P10-5).

``python -m extensions.memory.ragflow_tenants_cli status [--json] | reconcile [--limit N]
| rotate-token (--scope S | --all) [--grace 60] | rekey | retire --scope S [--delete-user]``

Exit codes: 0 ok, 1 a scope failed, 2 usage or configuration, 4 the admin server or
RAGFlow is unavailable. Output carries counts and statuses only, never a token.
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx

from .ragflow_admin import RagflowAdminError
from .ragflow_tenants import RagflowTenants, status_counts, unavailable
from .repo import MemoryRepo


def _store() -> MemoryRepo:
    return MemoryRepo.from_env()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ragflow_tenants_cli", description="Per-workspace RAGFlow tenants.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("--json", action="store_true")
    sub.add_parser("reconcile").add_argument("--limit", type=int, default=50)
    rot = sub.add_parser("rotate-token")
    which = rot.add_mutually_exclusive_group(required=True)
    which.add_argument("--scope")
    which.add_argument("--all", action="store_true")
    rot.add_argument("--grace", type=int, default=60)
    sub.add_parser("rekey")
    ret = sub.add_parser("retire")
    ret.add_argument("--scope", required=True)
    ret.add_argument("--delete-user", action="store_true")
    return p


def _run(args: argparse.Namespace, store: MemoryRepo) -> int:
    if args.cmd == "status":
        counts = status_counts(store)
        print(json.dumps(counts) if args.json else "\n".join(f"{k}: {v}" for k, v in counts.items()))
        return 0
    tenants = RagflowTenants.from_env(store)
    if tenants is None:
        print("AM_RAGFLOW_TOKEN_KEYS and AM_RAGFLOW_TENANT_SALT must be set", file=sys.stderr)
        return 2
    if args.cmd == "reconcile":
        out = tenants.reconcile(limit=args.limit)
        print(json.dumps(out))
        return 4 if out["unavailable"] else 1 if out["failed"] else 0
    if args.cmd == "rekey":
        print(json.dumps({"resealed": tenants.rekey()}))
        return 0
    if args.cmd == "retire":
        print(json.dumps(tenants.retire(args.scope, delete_user=args.delete_user)))
        return 0
    if args.scope:
        tenants.rotate_token(args.scope, grace_s=args.grace)
    rotated = 1 if args.scope else tenants.rotate_all(grace_s=args.grace)
    print(json.dumps({"rotated": rotated}))
    return 0


def main(argv: list[str] | None = None, *, store: MemoryRepo | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    store = store or _store()
    try:
        return _run(args, store)
    except LookupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (RagflowAdminError, httpx.HTTPError) as exc:
        status = getattr(exc, "status", 0)
        print(f"error: {type(exc).__name__}:{status}", file=sys.stderr)
        return 4 if unavailable(f"x:{status}") else 1


if __name__ == "__main__":
    sys.exit(main())
