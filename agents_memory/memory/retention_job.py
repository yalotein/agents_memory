"""All-teams retention job: ``python -m agents_memory.memory.retention_job --by <actor>``.

Runs a real (not dry) :func:`retention.enforce_team_retention` for every team
with a policy row, archived teams included, and prints one JSON summary. Exit
code 0 when no team failed, 1 otherwise, 2 on a usage error or when RAGFlow is
configured without the tenant key ring and salt. The compose
``retention`` ops service and ``scripts/platform_deploy.py retention`` run it;
operator guide: ``docs/usage/operations.md``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

import sqlalchemy as sa

from . import db, retention
from ._dsn import maint_dsn
from .error_catalog import WARNINGS
from .ragflow_index import RagflowIndex
from .repo import MemoryRepo

_ACTOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$")


def _engine() -> sa.Engine:
    """The maintenance (am_maint) engine: every team's rows, which RLS hides from am_app."""
    return db.create_engine(maint_dsn())


def enforce_all(bind: sa.Engine | sa.Connection, index: Any, *, actor: str) -> dict[str, Any]:
    """Enforce retention for every team with a policy; one failing team never stops the rest."""
    query = sa.text(f"SELECT tenant FROM {retention.SCHEMA}.team_policies ORDER BY tenant")
    if isinstance(bind, sa.Connection):
        team_ids = list(bind.execute(query).scalars())
    else:
        with bind.connect() as conn:
            team_ids = list(conn.execute(query).scalars())
    summaries: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    for team in team_ids:
        try:
            summary = retention.enforce_team_retention(
                bind, index, team=team, actor=actor, dry_run=False
            )
        except Exception as exc:  # the type is reported, the message never is
            failed.append({"team": team, "error": type(exc).__name__})
            continue
        summaries.append(summary)
        if summary["failures"]:
            failed.append({"team": team, "error": "failures"})
    purged = sum(s["memories"] + s["documents"] for s in summaries)
    return {"teams": summaries, "purged": purged, "failed": failed}


def exit_code(summary: dict[str, Any]) -> int:
    return 1 if summary["failed"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="retention_job", description=__doc__.splitlines()[0])
    parser.add_argument("--by", required=True, help="actor recorded in the retention ledger events")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if not _ACTOR_RE.fullmatch(args.by):
        print("error: --by must match ^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$", file=sys.stderr)
        return 2
    try:
        engine = _engine()
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        index = RagflowIndex.from_env(bindings=MemoryRepo(engine))
        if getattr(index, "is_noop", False):
            print(
                f"warning: {WARNINGS['RAGFLOW_UNCONFIGURED'][0]} [RAGFLOW_UNCONFIGURED]",
                file=sys.stderr,
            )
        elif index.tenants is None:  # a live index without tenants cannot reach workspace documents
            print(
                "error: RAGFLOW_API_KEY is set but AM_RAGFLOW_TOKEN_KEYS or AM_RAGFLOW_TENANT_SALT "
                "is not; retention cannot run",
                file=sys.stderr,
            )
            return 2
        summary = enforce_all(engine, index, actor=args.by)
    finally:
        engine.dispose()
    print(json.dumps(summary, ensure_ascii=False, default=str))
    return exit_code(summary)


if __name__ == "__main__":
    raise SystemExit(main())
