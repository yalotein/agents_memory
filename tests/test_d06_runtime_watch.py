import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WATCH_PATH = ROOT / "in-depth test/scripts/d06_runtime_watch.py"
SPEC = importlib.util.spec_from_file_location("d06_runtime_watch", WATCH_PATH)
assert SPEC is not None and SPEC.loader is not None
WATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WATCH)


def test_sample_records_health_restart_oom_and_stats(monkeypatch):
    project = "qa"
    names = [f"{project}-{service}-1" for service in ("platform", "gateway", "postgres")]

    def fake_run(command):
        if command[:3] == ["docker", "ps", "-a"]:
            return "\n".join(names)
        if command[:2] == ["docker", "inspect"]:
            name = command[2]
            return json.dumps(
                [
                    {
                        "Id": f"{name}-container-id",
                        "State": {
                            "Status": "running",
                            "Health": {"Status": "healthy"},
                            "OOMKilled": False,
                        },
                        "RestartCount": 0,
                    }
                ]
            )
        if command[:2] == ["docker", "stats"]:
            return "\n".join(f"{name}\t0.1%\t12MiB / 512MiB" for name in names)
        raise AssertionError(command)

    monkeypatch.setattr(WATCH, "_run", fake_run)
    monkeypatch.setattr(WATCH.time, "monotonic", lambda: 8.0)
    row = WATCH.sample(project, 5.0)

    assert row["watch_elapsed_seconds"] == 3.0
    assert set(row["containers"]) == set(names)
    assert all(container["health"] == "healthy" for container in row["containers"].values())
    assert all(container["restart_count"] == 0 for container in row["containers"].values())
    assert all(not container["oom_killed"] for container in row["containers"].values())
    assert set(row["stats"]) == set(names)


def test_watcher_records_project_teardown_and_exits(monkeypatch, tmp_path):
    output = tmp_path / "watch.jsonl"
    base = {"time_utc": "2026-10-15T00:00:00+00:00", "watch_elapsed_seconds": 0}
    rows = [
        {**base, "present_containers": ["qa-platform-1"]},
        {**base, "present_containers": []},
    ]
    monkeypatch.setattr(WATCH, "sample", lambda *_args: rows.pop(0))
    monkeypatch.setattr(WATCH.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        sys,
        "argv",
        ["watch", "--project", "qa", "--output", str(output), "--interval-seconds", "1"],
    )

    assert WATCH.main() == 0
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(records) == 2
    assert records[-1]["present_containers"] == []


def test_watcher_times_out_before_any_project_container(monkeypatch, tmp_path):
    output = tmp_path / "watch.jsonl"
    monkeypatch.setattr(
        WATCH,
        "sample",
        lambda *_args: {
            "time_utc": "2026-10-15T00:00:00+00:00",
            "watch_elapsed_seconds": 10,
            "present_containers": [],
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "watch",
            "--project",
            "qa",
            "--output",
            str(output),
            "--interval-seconds",
            "1",
            "--startup-timeout-seconds",
            "5",
        ],
    )

    assert WATCH.main() == 3
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records == [
        {
            "time_utc": "2026-10-15T00:00:00+00:00",
            "watch_elapsed_seconds": 10,
            "present_containers": [],
            "terminal": "startup_timeout_without_containers",
        }
    ]
