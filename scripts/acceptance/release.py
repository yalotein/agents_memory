"""The release rule for ``run.sh --fleet up --require all``.

A release run selects every scenario, uses ``--require all`` and runs on a clean tree. Each
commit gets at most :data:`MAX_RUNS` of them, and the tag needs two passes in a row. A failed
run may be followed by another only when every failed scenario names a provider fault that
the product logged while that scenario ran (:data:`PROVIDER_FAULTS`); any other failure, or
a run that never finished, blocks the tag for that commit. Each release run writes
``<run_dir>/release.json`` before its first scenario, so a killed run still counts.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from scripts.acceptance import kit

MAX_RUNS = 3
# The lines extensions/memory/ragflow_models.py::_apply_once_more logs when a transient provider
# fault outlasts its retry; a fault the retry absorbed logs only "not applied" and does not count.
PROVIDER_FAULTS = {
    "provider_unavailable": "model profile failed after retry: provider_unavailable",
    "ragflow_unavailable": "model profile failed after retry: ragflow_unavailable",
}


def commit(root: Path = kit.ROOT) -> str | None:
    """HEAD's sha on a clean tree, else ``None`` (a dirty tree is not the commit being tagged)."""
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True,
                               check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return None if dirty else sha


def log_sizes(run_dir: Path) -> dict[str, int]:
    """Bytes in each of the run's ``*.log`` files now; :func:`faults_since` reads what follows."""
    return {p.name: p.stat().st_size for p in Path(run_dir).glob("*.log")}


def faults_since(run_dir: Path, sizes: dict[str, int]) -> list[str]:
    """Provider-fault codes logged after ``sizes`` was taken, by any process of the run."""
    found: set[str] = set()
    for path in Path(run_dir).glob("*.log"):
        with path.open("rb") as log:
            log.seek(sizes.get(path.name, 0))
            text = log.read().decode(errors="replace")
        found |= {code for code, line in PROVIDER_FAULTS.items() if line in text}
    return sorted(found)


def outcome(results: dict[str, dict], *, other_failure: bool) -> str:
    """``pass``; ``fault`` when every failed scenario names a provider fault; else ``unexplained``.

    ``other_failure`` is residue, a redaction hit or an exhausted budget: never a provider fault.
    """
    failed = [r for r in results.values() if r.get("status") != "pass"]
    if not failed and not other_failure:
        return "pass"
    return "fault" if failed and not other_failure and all(r.get("faults") for r in failed) else "unexplained"


def verdict(history: list[str]) -> str:
    """``tag`` (two passes in a row), ``retry`` (a pass pair still fits in MAX_RUNS) or ``blocked``."""
    if history[-2:] == ["pass", "pass"]:
        return "tag"
    if any(o not in ("pass", "fault") for o in history):
        return "blocked"
    need = 1 if history and history[-1] == "pass" else 2
    return "retry" if len(history) + need <= MAX_RUNS else "blocked"


def history(evidence_dir: Path, sha: str) -> list[str]:
    """Outcomes of the release runs recorded for ``sha``, oldest first (``incomplete`` if killed)."""
    records = [json.loads(p.read_text()) for p in Path(evidence_dir).glob("*/release.json")
               if not p.parent.is_symlink()]  # ``latest`` points at a run already counted
    mine = sorted((r for r in records if r.get("commit") == sha), key=lambda r: r.get("started", 0))
    return [r.get("outcome", "incomplete") for r in mine]


def record(run_dir: Path, sha: str, result: str) -> None:
    """Write the run's outcome for ``sha``; the first write stamps its start, which orders :func:`history`."""
    path = Path(run_dir) / "release.json"
    started = json.loads(path.read_text())["started"] if path.is_file() else time.time_ns()
    kit._write_private(path, json.dumps({"commit": sha, "outcome": result, "started": started}))
