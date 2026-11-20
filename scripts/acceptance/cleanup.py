"""Guarded cleanup of everything an acceptance run registered.

``sweep`` deletes, one owner-DSN transaction per registered scope (teams first, then
the persona accounts), every row in :data:`SWEEP_ORDER` that belongs to the scope.
A team is swept only when its creator and every member are personas of this run;
anything else raises :class:`kit.ForeignTenant` before a DELETE.

    $PY -m scripts.acceptance.cleanup --resume <run_id>    # sweep a killed run, then measure
    $PY -m scripts.acceptance.cleanup --residue <run_id>   # measure only
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from extensions.memory.retention import _CLAIM_CONTENT_ORPHAN_SWEEP
from scripts.acceptance.kit import (
    PERSONA_RE,
    ROOT,
    TEAM_RE,
    ForeignTenant,
    Registry,
    assert_loopback_qa,
)

S = "agents_memory"
# Table -> rows of one scope; "{s}" becomes ":s" (sweep) or "ANY(:ids)" (residue).
_ROWS: dict[str, str] = {
    "document_annotations": "tenant = {s} OR author_user_id = {s}",
    "prompt_templates": "tenant = {s} OR team_tenant = {s} OR owner_user_id = {s}",
    "claim_provenance": "tenant = {s}",
    "sources": "tenant = {s}",
    "findings": "tenant = {s}",
    "ruled_out": "tenant = {s}",
    "memories": "tenant = {s}",
    "investigation_events": "tenant = {s}",
    "claim_content": "",  # only captured ids, see _sweep_scope
    "api_keys": "tenant = {s} OR user_id = {s} OR sub = {s}",
    "gateway_sessions": "account_id = {s} OR workspace_id = {s}",
    "auth_tokens": "user_id = {s}",
    "auth_mail_log": f"email_norm IN (SELECT email FROM {S}.accounts WHERE user_id = {{s}})",
    "accounts": "user_id = {s}",
    "team_invites": "tenant = {s} OR invitee_sub = {s}",
    "memberships": "tenant = {s} OR user_id = {s}",  # its DELETE trigger writes membership_events
    "membership_events": "tenant = {s} OR subject_sub = {s}",
    "team_policies": "tenant = {s}",
    "scope_datasets": "scope_id = {s}",
    "teams": "tenant = {s}",
}
SWEEP_ORDER: tuple[str, ...] = tuple(_ROWS)
_CONTENT_REFS = ("memories", "claim_provenance")


def _guard_team(conn: sa.Connection, team: str, personas: set[str]) -> None:
    row = conn.execute(sa.text(f"SELECT created_by FROM {S}.teams WHERE tenant = :t FOR UPDATE"),
                       {"t": team}).first()
    if row is None:  # never created (killed before the POST): only tenant-keyed rows can exist
        return
    members = conn.execute(sa.text(f"SELECT user_id FROM {S}.memberships WHERE tenant = :t"), {"t": team}).scalars()
    if any(u not in personas for u in [row.created_by, *members]):
        raise ForeignTenant("team has a creator or member that is not a persona of this run")


def _sweep_scope(conn: sa.Connection, scope: str, registry: Registry, index: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    captured: set[str] = set()
    for table in SWEEP_ORDER:
        where = _ROWS[table].format(s=":s")
        if table == "claim_content":
            ids = sorted(captured | set(registry.content_ids()))
            counts[table] = conn.execute(sa.text(_CLAIM_CONTENT_ORPHAN_SWEEP), {"ids": ids}).rowcount if ids else 0
            continue
        if table == "scope_datasets":
            deleted = 0
            for ds in conn.execute(sa.text(f"SELECT dataset_id FROM {S}.scope_datasets WHERE {where}"),
                                   {"s": scope}).scalars():
                if index is not None and not index.delete_dataset(ds):
                    continue  # left bound, so residue reports it and --resume retries
                deleted += conn.execute(sa.text(f"DELETE FROM {S}.scope_datasets WHERE dataset_id = :d"),
                                        {"d": ds}).rowcount
            counts[table] = deleted
            continue
        returning = " RETURNING content_id" if table in _CONTENT_REFS else ""
        result = conn.execute(sa.text(f"DELETE FROM {S}.{table} WHERE {where}{returning}"), {"s": scope})
        if returning:
            ids = {str(i) for i in result.scalars() if i is not None}
            registry.add_content_ids(sorted(ids))  # on disk before the orphan sweep
            captured |= ids
            counts[table] = len(ids)
        else:
            counts[table] = result.rowcount
    return counts


def _check_engine(engine: sa.Engine) -> None:
    assert_loopback_qa(engine.url.render_as_string(hide_password=False), "cleanup engine")


def _personas(registry: Registry) -> set[str]:
    users = set(registry.tenants())
    if any(not PERSONA_RE.match(u) for u in users) or len({u.split(".")[1] for u in users}) > 1:
        raise ForeignTenant("registry lists a user that is not a persona of one run")
    if any(not TEAM_RE.match(t) for t in registry.teams()):  # registry.json is re-read from disk on --resume
        raise ForeignTenant("registry lists a team id that is not a team tenant")
    return users


def sweep(engine: sa.Engine, registry: Registry, index: Any) -> dict[str, int]:
    """Delete every registered scope's rows in :data:`SWEEP_ORDER`; returns rows deleted per table."""
    _check_engine(engine)
    personas = _personas(registry)
    with engine.connect() as conn:  # refuse before any DELETE
        for team in registry.teams():
            _guard_team(conn, team, personas)
        conn.rollback()
    totals = dict.fromkeys(SWEEP_ORDER, 0)
    for scope in [*registry.teams(), *registry.tenants()]:
        with engine.begin() as conn:
            if scope in registry.teams():
                _guard_team(conn, scope, personas)  # re-read inside the sweep transaction
            for table, n in _sweep_scope(conn, scope, registry, index).items():
                totals[table] += n
    return totals


def _listed(index: Any, dataset_id: str) -> bool:
    body = index._client.get("/datasets", params={"id": dataset_id}).json()
    return body.get("code") == 0 and bool(body.get("data"))


def residue(engine: sa.Engine, registry: Registry, index: Any = None) -> dict[str, int]:
    """Rows still present for the registered scopes, plus ``ragflow_datasets_left``.

    ``ragflow_datasets_left`` counts registered document datasets RAGFlow still lists
    (0 without ``index``); bound datasets show up as ``scope_datasets`` rows.
    """
    _check_engine(engine)
    ids = [*registry.teams(), *registry.tenants()]
    out: dict[str, int] = {}
    with engine.connect() as conn:
        for table in SWEEP_ORDER:
            if table == "claim_content":
                sql, params = f"SELECT count(*) FROM {S}.claim_content WHERE id = ANY(:ids)", \
                    {"ids": registry.content_ids()}
            else:
                sql, params = f"SELECT count(*) FROM {S}.{table} WHERE {_ROWS[table].format(s='ANY(:ids)')}", \
                    {"ids": ids}
            out[table] = int(conn.execute(sa.text(sql), params).scalar_one())
    datasets = sorted({d for d, _ in registry.documents()})
    out["ragflow_datasets_left"] = sum(_listed(index, d) for d in datasets) if index is not None else 0
    return out


def stop_processes(registry: Registry, timeout_s: float = 10) -> int:
    """SIGTERM (then SIGKILL) each registered child still running with its recorded start time.

    A pid whose start time differs was reused by another process and is left alone.
    Returns the number of processes signalled.
    """
    from scripts.acceptance.stack import started_at

    live = [p["pid"] for p in registry.processes() if p.get("started") and started_at(p["pid"]) == p["started"]]
    for pid in live:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and any(started_at(pid) for pid in live):
        time.sleep(0.2)
    for pid in live:
        if started_at(pid):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
    return len(live)


def index_from_env(env: dict[str, str]) -> Any:
    """A RAGFlow client for dataset deletes, or ``None`` when RAGFlow is not configured."""
    from extensions.memory.ragflow_index import RagflowIndex

    if not env.get("RAGFLOW_API_KEY"):
        return None
    return RagflowIndex(api_key=env["RAGFLOW_API_KEY"],
                        base_url=env.get("RAGFLOW_BASE_URL") or "http://127.0.0.1:9380")


def owner_engine(env: dict[str, str]) -> sa.Engine:
    """Engine over ``AGENTS_MEMORY_MIGRATE_DSN``; raises ``RuntimeError`` unless it is loopback QA."""
    from extensions.memory import db
    from extensions.memory._dsn import to_sqlalchemy_url

    dsn = env.get("AGENTS_MEMORY_MIGRATE_DSN", "")
    assert_loopback_qa(dsn, "AGENTS_MEMORY_MIGRATE_DSN")
    return db.create_engine(to_sqlalchemy_url(dsn))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.acceptance.cleanup")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--resume", metavar="RUN_ID", help="sweep a run's registry, then report residue")
    mode.add_argument("--residue", metavar="RUN_ID", help="report residue only")
    parser.add_argument("--evidence-dir", type=Path, default=ROOT / ".acceptance")
    args = parser.parse_args(argv)
    from scripts.acceptance.stack import derive, read_secrets

    env = derive({**read_secrets(ROOT / "secrets.env"), **os.environ})
    run_id = args.resume or args.residue
    run_dir = args.evidence_dir / run_id
    if not (run_dir / "registry.json").is_file():
        print(json.dumps({"error": "no registry.json for this run"}))
        return 1
    try:
        registry = Registry.open(run_dir, nonce=run_id.rsplit("-", 1)[-1])
    except ForeignTenant as exc:
        print(json.dumps({"error": f"ForeignTenant: {exc}"}))
        return 1
    out: dict[str, Any] = {}
    if args.resume:  # stop the killed run's platform/gateway before sweeping their rows
        out["stopped"] = stop_processes(registry)
    try:
        engine = owner_engine(env)
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    index = index_from_env(env)
    try:
        if args.resume:
            out["swept"] = sweep(engine, registry, index)
        out["residue"] = residue(engine, registry, index)
    except ForeignTenant as exc:
        print(json.dumps({"error": f"ForeignTenant: {exc}"}))
        return 1
    finally:
        engine.dispose()
    print(json.dumps(out))
    return 0 if not any(out["residue"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
