from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "in-depth test/scripts/wait_then_audit_d06.py"
SPEC = importlib.util.spec_from_file_location("wait_then_audit_d06", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_process_matches_expected_command_without_pid_reuse(tmp_path: Path) -> None:
    cmdline = tmp_path / "123" / "cmdline"
    cmdline.parent.mkdir()
    cmdline.write_bytes(b"python\0-u\0run_d06_soak_candidate.py\0")

    assert MODULE.process_matches(123, "run_d06_soak_candidate.py", tmp_path)
    assert not MODULE.process_matches(123, "d06_runtime_watch.py", tmp_path)
    assert not MODULE.process_matches(456, "run_d06_soak_candidate.py", tmp_path)


def test_empty_cmdline_is_not_treated_as_expected_process(tmp_path: Path) -> None:
    cmdline = tmp_path / "123" / "cmdline"
    cmdline.parent.mkdir()
    cmdline.write_bytes(b"")

    assert not MODULE.process_matches(123, "run_d06_soak_candidate.py", tmp_path)


def test_run_audit_records_invalid_auditor_output_as_failure(monkeypatch) -> None:
    class Completed:
        returncode = 2
        stdout = "not-json"
        stderr = "traceback tail"

    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        return Completed()

    monkeypatch.setattr(MODULE.subprocess, "run", fake_run)

    result = MODULE.run_audit()

    assert result["status"] == "FAIL"
    assert result["failures"] == ["final_auditor_invalid_output"]
    assert result["auditor_exit_code"] == 2
    assert result["auditor_stderr"] == "traceback tail"
    assert commands[0][commands[0].index("--snapshot-barrier") + 1] == str(MODULE.SNAPSHOT_BARRIER)


def test_main_waits_then_atomically_records_audit(monkeypatch, tmp_path: Path) -> None:
    events = []
    output = tmp_path / "audit.json"
    monkeypatch.setattr(MODULE, "TARGETS", {"runner": (123, "runner.py")})
    monkeypatch.setattr(MODULE, "process_matches", lambda *_args: True)

    def wait(_targets, *, interval_seconds):
        events.append(("wait", interval_seconds))

    def audit():
        events.append(("audit", None))
        return {"status": "PASS", "auditor_exit_code": 0}

    monkeypatch.setattr(MODULE, "wait_for_targets", wait)
    monkeypatch.setattr(MODULE, "run_audit", audit)
    monkeypatch.setattr("sys.argv", ["wait_then_audit_d06.py", "--output", str(output)])

    assert MODULE.main() == 0
    assert events[0][0] == "wait"
    assert events[1] == ("audit", None)
    assert json.loads(output.read_text())["status"] == "PASS"
    assert not output.with_suffix(".json.tmp").exists()


def test_wait_for_targets_includes_every_process_until_observer_exits(monkeypatch) -> None:
    observed = []
    state = {"runner": True, "observer": True}
    sleep_count = 0

    def process_matches(pid, _marker):
        name = "runner" if pid == 1 else "observer"
        observed.append(name)
        return state[name]

    def sleep(_interval):
        nonlocal sleep_count
        sleep_count += 1
        state["runner"] = False
        if sleep_count == 2:
            state["observer"] = False

    monkeypatch.setattr(MODULE, "process_matches", process_matches)
    monkeypatch.setattr(MODULE.time, "sleep", sleep)
    MODULE.wait_for_targets(
        {"runner": (1, "runner.py"), "observer": (2, "observer.py")}, interval_seconds=0.1
    )

    assert observed == ["runner", "runner", "observer", "runner", "observer"]
