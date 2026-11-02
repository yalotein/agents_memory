from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "in-depth test/scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "d06_watch_coverage_hold.py"
SPEC = importlib.util.spec_from_file_location("d06_watch_coverage_hold", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
GUARD = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = GUARD
SPEC.loader.exec_module(GUARD)


def _full_row(project: str, elapsed: int) -> dict:
    names = [f"{project}-{service}-1" for service in ("platform", "gateway", "postgres")]
    return {
        "project": project,
        "watch_elapsed_seconds": elapsed,
        "present_containers": names,
        "containers": {
            name: {
                "id": name,
                "status": "running",
                "health": "healthy",
                "restart_count": 0,
                "oom_killed": False,
            }
            for name in names
        },
        "stats": {
            name: {
                "cpu": "1%",
                "memory": "10MiB / 1GiB"
                if name.endswith("-platform-1")
                else "10MiB / 512MiB",
            }
            for name in names
        },
    }


def test_coverage_guard_uses_formal_healthy_observation_window(tmp_path: Path) -> None:
    project = "guard-test"
    rows = [{"project": project, "watch_elapsed_seconds": 0, "present_containers": []}]
    rows.extend(_full_row(project, elapsed) for elapsed in range(60, 86_461, 60))
    watch_log = tmp_path / "watch.jsonl"
    watch_log.write_text("\n".join(json.dumps(row) for row in rows) + "\n")

    result = GUARD._watch_coverage(watch_log, project, duration=86_400, interval=60)

    assert result["observed_duration_seconds"] >= 86_400
    assert result["healthy_service_samples"] >= 1_152
    assert "observer_duration_coverage" not in result["failures"]


def test_guard_json_reader_fails_closed_on_invalid_artifacts(tmp_path: Path) -> None:
    artifact = tmp_path / "barrier.json"
    artifact.write_text("not-json")
    assert GUARD._read_json(artifact) is None
    artifact.write_text("[]")
    assert GUARD._read_json(artifact) is None
