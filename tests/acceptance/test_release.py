"""The release rule: at most three release runs per commit, every failure a recorded provider fault."""

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.acceptance import cleanup, main, release

SHA = "a" * 40
FAULT_LINE = "WARNING extensions.memory.ragflow_models model profile failed after retry: provider_unavailable\n"


@pytest.mark.parametrize("history, expected", [
    ([], "retry"),
    (["pass"], "retry"),
    (["fault"], "retry"),
    (["pass", "pass"], "tag"),
    (["fault", "pass"], "retry"),
    (["fault", "pass", "pass"], "tag"),
    (["pass", "fault"], "blocked"),  # two passes in a row no longer fit in three runs
    (["fault", "fault"], "blocked"),
    (["unexplained"], "blocked"),
    (["incomplete"], "blocked"),  # a killed run is not a named provider fault
    (["fault", "pass", "fault"], "blocked"),
])
def test_verdict(history, expected):
    assert release.verdict(history) == expected


def test_outcome_needs_a_fault_on_every_failed_scenario():
    ok, faulty, bare = {"status": "pass"}, {"status": "fail", "faults": ["provider_unavailable"]}, {"status": "fail"}
    assert release.outcome({"a": ok}, other_failure=False) == "pass"
    assert release.outcome({"a": ok, "b": faulty}, other_failure=False) == "fault"
    assert release.outcome({"a": faulty, "b": bare}, other_failure=False) == "unexplained"
    assert release.outcome({"a": faulty}, other_failure=True) == "unexplained"
    assert release.outcome({"a": ok}, other_failure=True) == "unexplained"  # residue or a redaction hit


def test_faults_since_reads_only_new_log_lines(tmp_path):
    (tmp_path / "platform-1.log").write_text(FAULT_LINE)
    sizes = release.log_sizes(tmp_path)
    assert release.faults_since(tmp_path, sizes) == []
    (tmp_path / "gateway-2.log").write_text("model profile failed after retry: ragflow_unavailable\n")  # started later
    with (tmp_path / "platform-1.log").open("a") as log:
        log.write("model profile not applied: provider_rejected\n")  # a key rejection is not a fault
        log.write("model profile not applied: provider_unavailable\n")  # a fault the retry absorbed is not either
    assert release.faults_since(tmp_path, sizes) == ["ragflow_unavailable"]


def test_commit_is_none_on_a_dirty_tree(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "f").write_text("x")
    git("add", "f")
    git("-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "x")
    sha = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True,
                         check=True).stdout
    assert release.commit(tmp_path) == sha.strip()
    (tmp_path / "f").write_text("y")
    assert release.commit(tmp_path) is None
    assert release.commit(tmp_path / "nope") is None


def _env():
    names = {n for reqs in main.REQUIRES.values() for r in reqs for n in r.split("|")}
    return dict.fromkeys(names, "x")


@pytest.fixture
def fake_run(monkeypatch):
    """The runner with its live edges replaced: preflight ok, scenarios as given, cleanup recorded."""
    calls = {"cleanup": 0}
    plan: dict[str, str] = {}

    def scenario(ctx, name, env, urls):
        if plan.get(name) == "fault":
            with (ctx.run_dir / "platform-1.log").open("a") as log:
                log.write(FAULT_LINE)
        return {"status": "pass" if plan.get(name, "pass") == "pass" else "fail", "checks": 1}

    def clean(ctx, env):
        calls["cleanup"] += 1
        return {"memories": 0}

    monkeypatch.setattr(main.stack, "preflight", lambda env: {"ok": True, "problems": []})
    monkeypatch.setattr(main, "_run_scenario", scenario)
    monkeypatch.setattr(main, "_cleanup", clean)
    monkeypatch.setattr(release, "commit", lambda root=None: SHA)
    return plan, calls


def _release_run(tmp_path, capsys):
    argv = ["--fleet", "existing", "--require", "all", "--evidence-dir", str(tmp_path)]
    code = main._run(main._parser().parse_args(argv), _env())
    return code, capsys.readouterr().out.strip().splitlines()[-1]


def test_release_runs_stop_at_three_and_failed_runs_keep_their_data(tmp_path, capsys, fake_run):
    plan, calls = fake_run
    plan["repros"] = "fault"
    code, line = _release_run(tmp_path, capsys)
    assert code == 1 and calls["cleanup"] == 0  # the failed run's tenants and indexes stay for inspection
    assert "selected=all" in line and "residue=kept release=retry attempt=1/3" in line
    run = next(tmp_path.glob("*/evidence.json"))
    evidence = json.loads(run.read_text())
    assert evidence["kept"] is True and evidence["scenarios"]["repros"]["faults"] == ["provider_unavailable"]

    plan.clear()
    code, line = _release_run(tmp_path, capsys)
    assert code == 0 and calls["cleanup"] == 1 and "residue=0 release=retry attempt=2/3" in line
    code, line = _release_run(tmp_path, capsys)
    assert code == 0 and "release=tag attempt=3/3" in line
    code, line = _release_run(tmp_path, capsys)
    assert code == 1 and line == f"ACCEPTANCE REFUSED commit={SHA[:12]} release=tag attempt=3/3"


def test_only_a_failed_release_run_keeps_its_data(tmp_path, capsys, fake_run):
    plan, calls = fake_run
    plan["documents"] = "fail"
    argv = ["--only", "documents", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), _env()) == 1
    assert calls["cleanup"] == 1 and "residue=0" in capsys.readouterr().out  # a dev run cleans up
    argv = ["--fleet", "existing", "--require", "all", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), _env()) == 1
    assert calls["cleanup"] == 1 and f"--evidence-dir {tmp_path}" in capsys.readouterr().err


def test_a_failure_without_a_provider_fault_blocks_the_commit(tmp_path, capsys, fake_run):
    plan, _ = fake_run
    plan["documents"] = "fail"
    code, line = _release_run(tmp_path, capsys)
    assert code == 1 and "release=blocked attempt=1/3" in line
    plan.clear()
    code, line = _release_run(tmp_path, capsys)
    assert code == 1 and line.startswith("ACCEPTANCE REFUSED") and "release=blocked" in line


def test_a_killed_release_run_counts_and_blocks(tmp_path, capsys, fake_run):
    (tmp_path / "20261121T000000Z-000000000000").mkdir()
    release.record(tmp_path / "20261121T000000Z-000000000000", SHA, "incomplete")
    code, line = _release_run(tmp_path, capsys)
    assert code == 1 and line == f"ACCEPTANCE REFUSED commit={SHA[:12]} release=blocked attempt=1/3"


def test_partial_runs_are_not_release_runs(tmp_path, capsys, fake_run):
    argv = ["--only", "documents", "--require", "all", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), _env()) == 0
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert "scenarios=2/2 selected=partial" in line and "release=none" in line
    assert not list(tmp_path.glob("*/release.json"))


def test_require_all_stops_before_any_spend_when_a_name_is_missing(tmp_path, capsys, fake_run):
    env = _env()
    del env["A2A_ALPHA_KEY"]
    argv = ["--fleet", "existing", "--require", "all", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), env) == 2
    assert capsys.readouterr().out.strip().splitlines()[-1] == "ACCEPTANCE FAIL not_configured=1 selected=all"
    assert not list(tmp_path.iterdir())  # no run directory, so no release run was used up


def test_indexes_left_counts_the_indexes_elasticsearch_still_holds():
    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response({"/ragflow_kept": 200, "/ragflow_locked": 401}.get(self.path, 404))
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        assert cleanup.indexes_left(url, ["kept", "gone"]) == 1
        assert cleanup.indexes_left(url, ["locked", "gone"]) == 1  # a secured cluster's 401 is not "gone"
        assert cleanup.indexes_left("", ["kept"]) == 0
    finally:
        server.shutdown()
