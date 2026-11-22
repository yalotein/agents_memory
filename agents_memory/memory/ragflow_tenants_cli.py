"""Operator CLI for the per-workspace RAGFlow tenants (P10-5).

``python -m agents_memory.memory.ragflow_tenants_cli status [--json] | reconcile [--limit N]
| rotate-token (--scope S | --all) [--grace 60] | rekey | retire --scope S [--delete-user]
| migrate (--scope S | --all) [--apply] [--json] [--settle-s 10] | rollback --scope S [--apply]
| purge-legacy (--scope S | --all) [--apply]`` (P10-9; every migration command is a dry run
without ``--apply``). ``migrate`` runs the chats step (P10-10) after the documents cutover; a
re-run on an ``active`` scope runs only the chats step, and ``--all`` also revisits migrated scopes.

Exit codes: 0 ok, 1 a scope failed, 2 usage or configuration, 4 the admin server or
RAGFlow is unavailable. Output carries counts and statuses only, never a token.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import httpx

from . import ragflow_migrate as mig
from . import ragflow_migrate_chats as mig_chats
from ._dsn import read_secrets_env
from .ragflow_admin import RagflowAdminError
from .ragflow_index import RagflowIndex
from .ragflow_migrate import _engine
from .ragflow_tenants import STATUSES, RagflowTenants, status_counts, unavailable
from .repo import MemoryRepo

TENANT_LIMIT_ENV = "AM_RAGFLOW_TENANT_LIMIT"


def _store() -> MemoryRepo:
    """Status, the reconciler and the migrators read every scope, so they run as the owner."""
    return MemoryRepo(_engine())


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ragflow_tenants_cli", description="Per-workspace RAGFlow tenants."
    )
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
    for name in ("migrate", "rollback", "purge-legacy"):
        cmd = sub.add_parser(name)
        if name == "rollback":
            cmd.add_argument("--scope", required=True)
        else:
            which = cmd.add_mutually_exclusive_group(required=True)
            which.add_argument("--scope")
            which.add_argument("--all", action="store_true")
        cmd.add_argument("--apply", action="store_true")
        cmd.add_argument("--json", action="store_true")
        cmd.add_argument("--settle-s", type=float, default=10.0)
    return p


def _migration(args: argparse.Namespace, store: MemoryRepo, tenants: RagflowTenants) -> int:
    """Run migrate / rollback / purge-legacy per scope; prints counts and ids, never a token."""
    index = RagflowIndex.from_env()
    if index.is_noop:
        print("RAGFLOW_API_KEY must be set", file=sys.stderr)
        return 2
    index.attach_bindings(store)
    index.attach_tenants(tenants)
    ctx = mig.MigrateCtx(store, index, tenants)
    if args.scope:
        scopes = [args.scope]
    else:
        scopes = mig.migrated_scopes(store)
        if args.cmd == "migrate":  # migrated scopes rerun only the chats step (deferred exports)
            scopes = sorted(set(scopes) | set(mig.legacy_scopes(store)))
    results = []
    for scope in scopes:
        try:
            if args.cmd == "migrate":
                r = mig.migrate_scope(ctx, scope, apply=args.apply, settle_s=args.settle_s)
                results.append(r)
                pair = mig_chats.cutover_pair(ctx, scope) if r.get("status") == "active" else None
                if pair:
                    r.update(mig_chats.migrate_chats(ctx, scope, *pair, apply=args.apply))
                    if any(s["reason"] == "ragflow_error" for s in r["skipped"]):
                        r["error"] = "chats_failed"
            elif args.cmd == "rollback":
                results.append(
                    mig.rollback_scope(ctx, scope, apply=args.apply, settle_s=args.settle_s)
                )
            else:
                results.append(mig.purge_legacy(ctx, scope, apply=args.apply))
        except (
            LookupError,
            RuntimeError,
            httpx.HTTPError,
        ) as exc:  # one broken scope never stops --all
            if (
                results and results[-1].get("scope_id") == scope
            ):  # the chats step failed after the cutover
                results[-1]["error"] = f"chats:{type(exc).__name__}"
            else:
                results.append({"scope_id": scope, "error": type(exc).__name__})
    for r in results:  # stranded names are user content: the operator sees kind and id only
        if r.get("stranded"):
            r["stranded"] = [{"kind": s["kind"], "id": s["id"]} for s in r["stranded"]]
    if args.json:
        print(json.dumps({"apply": args.apply, "scopes": results}))
    else:
        for r in results:
            print(" ".join(f"{k}={json.dumps(v)}" for k, v in r.items()))
    return 1 if any(r.get("error") or r.get("action") == "refused" for r in results) else 0


def _tenant_limit() -> int | None:
    """``AM_RAGFLOW_TENANT_LIMIT``: tenants (one Elasticsearch index each) the deployment plans for.

    Display-only, so a bad value warns and shows no limit instead of failing ``status``."""
    raw = (os.environ.get(TENANT_LIMIT_ENV) or read_secrets_env(TENANT_LIMIT_ENV) or "").strip()
    if not raw:
        return None
    if not raw.isdigit() or int(raw) < 1:
        print(f"warning: {TENANT_LIMIT_ENV} must be a positive integer; ignored", file=sys.stderr)
        return None
    return int(raw)


def _run(args: argparse.Namespace, store: MemoryRepo) -> int:
    if args.cmd == "status":
        counts = status_counts(store)
        limit = _tenant_limit()
        # Tenants not yet retired; a pending or failed row may have no index yet, and a retired
        # row's ragflow_<user id> index stays in Elasticsearch until it is dropped.
        counts["tenants"] = sum(n for s, n in counts.items() if s in STATUSES and s != "retired")
        counts["tenant_limit"] = limit
        if args.json:
            print(json.dumps(counts))
        else:
            shown = {
                **counts,
                "tenants": f"{counts['tenants']}/{limit}" if limit else counts["tenants"],
            }
            print("\n".join(f"{k}: {v}" for k, v in shown.items() if k != "tenant_limit"))
        return 0
    tenants = RagflowTenants.from_env(store)
    if tenants is None:
        print("AM_RAGFLOW_TOKEN_KEYS and AM_RAGFLOW_TENANT_SALT must be set", file=sys.stderr)
        return 2
    if args.cmd == "reconcile":
        out = tenants.reconcile(limit=args.limit)
        print(json.dumps(out))
        return 4 if out["unavailable"] else 1 if out["failed"] else 0
    if args.cmd in ("migrate", "rollback", "purge-legacy"):
        return _migration(args, store, tenants)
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
