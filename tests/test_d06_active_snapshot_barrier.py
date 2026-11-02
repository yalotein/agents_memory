from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "in-depth test/scripts/d06_active_snapshot_barrier.py"
)
SPEC = importlib.util.spec_from_file_location("d06_active_snapshot_barrier", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
BARRIER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = BARRIER
SPEC.loader.exec_module(BARRIER)


def test_proc_info_reports_current_process_identity() -> None:
    info = BARRIER._proc_info(os.getpid())

    assert info is not None
    assert info["ppid"] == os.getppid()
    assert info["start_ticks"] > 0
    assert info["state"] not in {"T", "t"}


def test_process_age_uses_boot_relative_start_ticks() -> None:
    ticks_per_second = os.sysconf("SC_CLK_TCK")

    assert BARRIER._process_age_seconds(100 * ticks_per_second, uptime_seconds=150) == 50
    assert BARRIER._process_age_seconds(200 * ticks_per_second, uptime_seconds=150) == 0


def test_observer_match_resolves_arguments_against_observer_cwd(tmp_path: Path) -> None:
    workload_log = tmp_path / "results with spaces" / "workload.jsonl"
    snapshot = tmp_path / "results with spaces" / "snapshot.json"
    observer = {
        "cwd": str(tmp_path),
        "cmdline": [
            "python",
            "in-depth test/scripts/d06_final_db_snapshot.py",
            "--pid",
            "1234",
            "--workload-log",
            "results with spaces/workload.jsonl",
            "--output",
            "results with spaces/snapshot.json",
        ],
    }

    assert BARRIER._observer_matches(
        observer, workload_pid=1234, workload_log=workload_log, snapshot=snapshot
    )
    assert not BARRIER._observer_matches(
        observer, workload_pid=4321, workload_log=workload_log, snapshot=snapshot
    )


def test_snapshot_validation_requires_matching_terminal_counts(tmp_path: Path) -> None:
    summary = {
        "status": "PASS",
        "duration_seconds": 86400,
        "target_duration_seconds": 86400,
        "cycles": 10,
        "writes_attempted": 250,
        "writes_succeeded": 250,
        "recalls_attempted": 50,
        "recalls_succeeded": 50,
        "error_count": 0,
        "isolation_violations": 0,
        "users": 5,
    }
    artifact = {
        "status": "PASS",
        "captured_at_utc": "2026-10-16T00:00:00+00:00",
        "workload": {key: value for key, value in summary.items() if key != "users"},
        "database": {
            "active_rows": 250,
            "threads": 10,
            "tenants": 5,
            "users": 5,
            "nonactive_rows": 0,
            "null_identity_rows": 0,
            "malformed_threads": 0,
            "per_identity_anomalies": 0,
        },
    }
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(artifact), encoding="utf-8")

    assert BARRIER._valid_snapshot(path, summary) == (True, "PASS")
    artifact["database"]["active_rows"] = 249
    path.write_text(json.dumps(artifact), encoding="utf-8")
    assert BARRIER._valid_snapshot(path, summary) == (False, None)


def test_pidfd_watchdog_resumes_only_its_stopped_child(tmp_path: Path) -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    pidfd = os.pidfd_open(child.pid, 0)
    output = tmp_path / "watchdog.json"
    try:
        signal.pidfd_send_signal(pidfd, signal.SIGSTOP)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            info = BARRIER._proc_info(child.pid)
            if info is not None and info["state"] in {"T", "t"}:
                break
            time.sleep(0.01)
        else:
            raise AssertionError("test child did not stop")

        assert BARRIER._watchdog_main(pidfd, child.pid, output, 0.1) == 0
        assert json.loads(output.read_text(encoding="utf-8"))["status"] == "AUTO_CONTINUED_TIMEOUT"
        info = BARRIER._proc_info(child.pid)
        assert info is not None and info["state"] not in {"T", "t"}
    finally:
        if child.poll() is None:
            signal.pidfd_send_signal(pidfd, signal.SIGCONT)
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)
        os.close(pidfd)


def test_pidfd_watchdog_leaves_running_child_untouched(tmp_path: Path) -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    pidfd = os.pidfd_open(child.pid, 0)
    output = tmp_path / "watchdog.json"
    try:
        assert BARRIER._watchdog_main(pidfd, child.pid, output, 0.1) == 0
        assert json.loads(output.read_text(encoding="utf-8"))["status"] == "DISARMED_OR_NOT_STOPPED"
        assert child.poll() is None
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)
        os.close(pidfd)
