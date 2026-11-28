"""The release rule for ``run.sh --fleet up --require all``.

A release run selects every scenario, uses ``--require all`` and runs on a clean tree. Each
commit gets at most :data:`MAX_RUNS` of them, and the tag needs two passes in a row. A failed
run may be followed by another only when every failed scenario names a provider fault that
the product logged for one of the run's workspaces while serving one of that scenario's
requests (:func:`faults`); any other failure, or a run that never finished, blocks the tag
for that commit.

The runs are counted in :data:`LEDGER`, a table in the QA database the runner already uses
(``AGENTS_MEMORY_MIGRATE_DSN``), keyed by commit: a fresh ``--evidence-dir`` or a deleted
``.acceptance/`` does not reset the count. :func:`claim` checks the count and records the new
run under one advisory lock, so two runs started together cannot both pass the check; the
row is written before the first scenario, so a killed run still counts.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

import sqlalchemy as sa

from scripts.acceptance import kit

MAX_RUNS = 3
# The line agents_memory/memory/ragflow_models.py::_apply_once_more logs when a transient provider
# fault outlasts its retry; a fault the retry absorbed logs only "not applied" and does not count.
# Background provisioning logs request_id=-, which no scenario request carries.
FAULT_LINE = re.compile(
    r"model profile failed after retry: (provider_unavailable|ragflow_unavailable)"
    r" scope=(\S+) request_id=(\S+)"
)
LEDGER = "am_acceptance.release_runs"
_DDL = (
    "CREATE SCHEMA IF NOT EXISTS am_acceptance",
    (
        f"CREATE TABLE IF NOT EXISTS {LEDGER} (id bigserial PRIMARY KEY, sha text NOT NULL, run_id text NOT NULL,"
        " outcome text NOT NULL DEFAULT 'incomplete', started timestamptz NOT NULL DEFAULT now())"
    ),
)
_LOCK = 7_261_696_301  # one advisory lock for every claim (it also covers the first CREATE)


def commit(root: Path = kit.ROOT) -> str | None:
    """HEAD's sha on a clean tree, else ``None`` (a dirty tree is not the commit being tagged)."""
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return None if dirty else sha


def faults(run_dir: Path, request_ids: set[str], scopes: set[str]) -> list[str]:
    """Provider-fault codes any process of the run logged for a workspace in ``scopes``
    while serving a request in ``request_ids``; another tenant's or a background fault is not one."""
    found: set[str] = set()
    for path in Path(run_dir).glob("*.log"):
        for m in FAULT_LINE.finditer(path.read_text(errors="replace")):
            if m[2] in scopes and m[3] in request_ids:
                found.add(m[1])
    return sorted(found)


def outcome(results: dict[str, dict], *, other_failure: bool) -> str:
    """``pass``; ``fault`` when every failed scenario names a provider fault; else ``unexplained``.

    ``other_failure`` is residue, a redaction hit or an exhausted budget: never a provider fault.
    """
    failed = [r for r in results.values() if r.get("status") != "pass"]
    if not failed and not other_failure:
        return "pass"
    return (
        "fault"
        if failed and not other_failure and all(r.get("faults") for r in failed)
        else "unexplained"
    )


def verdict(history: list[str]) -> str:
    """``tag`` (two passes in a row), ``retry`` (a pass pair still fits in MAX_RUNS) or ``blocked``."""
    if history[-2:] == ["pass", "pass"]:
        return "tag"
    if any(o not in ("pass", "fault") for o in history):
        return "blocked"
    need = 1 if history and history[-1] == "pass" else 2
    return "retry" if len(history) + need <= MAX_RUNS else "blocked"


def ledger_engine(env: Mapping[str, str]) -> sa.Engine:
    """Engine over ``AGENTS_MEMORY_MIGRATE_DSN`` (it may create the ledger schema); loopback QA only."""
    from agents_memory.memory import db
    from agents_memory.memory._dsn import to_sqlalchemy_url

    dsn = env.get("AGENTS_MEMORY_MIGRATE_DSN", "")
    kit.assert_loopback_qa(dsn, "AGENTS_MEMORY_MIGRATE_DSN")
    return db.create_engine(to_sqlalchemy_url(dsn))


def _history(conn: sa.Connection, sha: str) -> list[str]:
    return list(
        conn.execute(
            sa.text(f"SELECT outcome FROM {LEDGER} WHERE sha = :c ORDER BY id"), {"c": sha}
        ).scalars()
    )


def claim(engine: sa.Engine, sha: str, run_id: str) -> tuple[int | None, list[str]]:
    """``(ledger row, history)`` with the new run counted as ``incomplete``, or ``(None, history)``
    when the verdict refuses another run; check and insert happen under one lock."""
    with engine.begin() as conn:
        conn.execute(sa.text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK})
        for ddl in _DDL:
            conn.execute(sa.text(ddl))
        past = _history(conn, sha)
        if verdict(past) != "retry":
            return None, past
        row = conn.execute(
            sa.text(f"INSERT INTO {LEDGER} (sha, run_id) VALUES (:c, :r) RETURNING id"),
            {"c": sha, "r": run_id},
        ).scalar_one()
    return row, [*past, "incomplete"]


def record(engine: sa.Engine, row: int, result: str) -> None:
    """Set the claimed run's outcome."""
    with engine.begin() as conn:
        conn.execute(
            sa.text(f"UPDATE {LEDGER} SET outcome = :o WHERE id = :i"), {"o": result, "i": row}
        )


def history(engine: sa.Engine, sha: str) -> list[str]:
    """Outcomes of the release runs recorded for ``sha``, oldest first (``incomplete`` if killed)."""
    with engine.connect() as conn:
        return _history(conn, sha)
