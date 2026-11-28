"""The release rule: at most three release runs per commit, every failure a recorded provider fault."""

import json
import os
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import sqlalchemy as sa
from _repo_test_support import requires_db

from scripts.acceptance import cleanup, kit, main, release

SCOPE = "acc.0123456789ab.owner"


def _fault(code="provider_unavailable", scope=SCOPE, rid="rid-1"):
    return (
        f"WARNING agents_memory.memory.ragflow_models model profile failed after retry: {code}"
        f" scope={scope} request_id={rid}\n"
    )


@pytest.mark.parametrize(
    "history, expected",
    [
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
    ],
)
def test_verdict(history, expected):
    assert release.verdict(history) == expected


def test_outcome_needs_a_fault_on_every_failed_scenario():
    ok, faulty, bare = (
        {"status": "pass"},
        {"status": "fail", "faults": ["provider_unavailable"]},
        {"status": "fail"},
    )
    assert release.outcome({"a": ok}, other_failure=False) == "pass"
    assert release.outcome({"a": ok, "b": faulty}, other_failure=False) == "fault"
    assert release.outcome({"a": faulty, "b": bare}, other_failure=False) == "unexplained"
    assert release.outcome({"a": faulty}, other_failure=True) == "unexplained"
    assert (
        release.outcome({"a": ok}, other_failure=True) == "unexplained"
    )  # residue or a redaction hit


def test_faults_count_only_the_scenarios_own_requests_and_workspaces(tmp_path):
    (tmp_path / "platform-1.log").write_text(
        _fault(rid="other-scenario")  # an earlier scenario's request
        + _fault(scope="someone-else")  # another tenant's fault, same request id
        + _fault(rid="-")  # background provisioning: no request
        + "model profile not applied: provider_rejected scope=x request_id=rid-1\n"  # never a fault
        + "model profile not applied: provider_unavailable\n"
    )  # a fault the retry absorbed is not either
    assert release.faults(tmp_path, {"rid-1"}, {SCOPE}) == []
    (tmp_path / "gateway-2.log").write_text(
        _fault("ragflow_unavailable", scope="team_1", rid="rid-2")
    )
    assert release.faults(tmp_path, {"rid-1", "rid-2"}, {SCOPE, "team_1"}) == [
        "ragflow_unavailable"
    ]


def test_a_fault_on_a_cli_or_skill_success_counts_for_the_scenario(tmp_path, monkeypatch):
    """A child's success carries no error body: the CLI prints the platform's id (--verbose), and an
    in-process child (Skill, local am) logs its own fault on stderr, which the runner keeps."""
    from scripts.acceptance import surfaces

    ctx = kit.Ctx.new(evidence_dir=tmp_path, budget=kit.Budget(1, 1))
    scope = f"acc.{ctx.nonce}.owner"
    children = {
        "cli": ('{"memories": []}', "request id: rid-cli\n"),
        "skill": (
            '{"memories": [], "warnings": [{"code": "WORKSPACE_PREPARING"}]}',
            _fault(scope=scope, rid="rid-skill") + _fault(scope=scope, rid="-"),
        ),
    }
    argv_seen = []

    def run(argv, child):
        argv_seen.append(argv)
        out, err = children["cli" if argv[0].endswith("/am") else "skill"]
        return subprocess.CompletedProcess(argv, 0, out, err)

    monkeypatch.setattr(surfaces, "_run", run)
    surfaces.cli(ctx, {}, "http://platform.invalid", "k", "memory", "recall")
    surfaces.skill(ctx, {}, "k", "recall-memory")
    assert "--verbose" in argv_seen[0] and ctx.request_ids == ["rid-cli", "rid-skill"]
    (ctx.run_dir / "platform-1.log").write_text(
        _fault(scope=scope, rid="rid-cli", code="ragflow_unavailable")
    )
    assert release.faults(ctx.run_dir, set(ctx.request_ids), {scope}) == [
        "provider_unavailable",
        "ragflow_unavailable",
    ]


def test_commit_is_none_on_a_dirty_tree(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "f").write_text("x")
    git("add", "f")
    git("-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "x")
    sha = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert release.commit(tmp_path) == sha.strip()
    (tmp_path / "f").write_text("y")
    assert release.commit(tmp_path) is None
    assert release.commit(tmp_path / "nope") is None


def _env():
    names = {n for reqs in main.REQUIRES.values() for r in reqs for n in r.split("|")}
    return dict.fromkeys(names, "x")


@pytest.fixture
def sha():
    return uuid.uuid4().hex + "00000000"


@pytest.fixture
def ledger(sha):
    """The QA database's ledger engine; this test's commit rows are removed afterwards."""
    engine = release.ledger_engine(os.environ)
    yield engine
    with engine.begin() as conn:
        conn.execute(sa.text(f"DELETE FROM {release.LEDGER} WHERE sha = :c"), {"c": sha})
    engine.dispose()


@pytest.fixture
def fake_run(monkeypatch, sha):
    """The runner with its live edges replaced: preflight ok, scenarios as given, cleanup recorded.

    A ``fault`` scenario fails with a provider fault logged on one of its own requests for one of
    the run's workspaces; ``foreign`` fails with one logged for another tenant's request."""
    calls = {"cleanup": 0}
    plan: dict[str, str] = {}

    def scenario(ctx, name, env, urls):
        if plan.get(name) in ("fault", "foreign"):
            ctx.registry.add_user(f"acc.{ctx.nonce}.owner")
            rid = uuid.uuid4().hex
            if plan[name] == "fault":
                kit.saw(ctx, rid)
            with (ctx.run_dir / "platform-1.log").open("a") as log:
                log.write(
                    _fault(
                        scope=f"acc.{ctx.nonce}.owner" if plan[name] == "fault" else "other",
                        rid=rid,
                    )
                )
        return {"status": "pass" if plan.get(name, "pass") == "pass" else "fail", "checks": 1}

    def clean(ctx, env):
        calls["cleanup"] += 1
        return {"memories": 0}

    monkeypatch.setattr(main.stack, "preflight", lambda env: {"ok": True, "problems": []})
    monkeypatch.setattr(main, "_run_scenario", scenario)
    monkeypatch.setattr(main, "_cleanup", clean)
    monkeypatch.setattr(release, "commit", lambda root=None: sha)
    return plan, calls


def _release_run(evidence_dir, capsys):
    argv = ["--fleet", "existing", "--require", "all", "--evidence-dir", str(evidence_dir)]
    env = {**_env(), "AGENTS_MEMORY_MIGRATE_DSN": os.environ["AGENTS_MEMORY_MIGRATE_DSN"]}
    code = main._run(main._parser().parse_args(argv), env)
    out = capsys.readouterr()
    return code, out.out.strip().splitlines()[-1], out.err


@requires_db
def test_release_runs_stop_at_three_in_any_evidence_dir(tmp_path, capsys, fake_run, ledger, sha):
    plan, calls = fake_run
    plan["repros"] = "fault"
    code, line, _ = _release_run(tmp_path / "a", capsys)
    assert (
        code == 1 and calls["cleanup"] == 0
    )  # the failed run's tenants and indexes stay for inspection
    assert "selected=all" in line and "residue=kept release=retry attempt=1/3" in line
    evidence = json.loads(next((tmp_path / "a").glob("*/evidence.json")).read_text())
    assert evidence["kept"] is True and evidence["scenarios"]["repros"]["faults"] == [
        "provider_unavailable"
    ]

    plan.clear()  # a fresh evidence dir (or a deleted .acceptance/) does not reset the count
    code, line, _ = _release_run(tmp_path / "b", capsys)
    assert code == 0 and calls["cleanup"] == 1 and "residue=0 release=retry attempt=2/3" in line
    code, line, _ = _release_run(tmp_path / "c", capsys)
    assert code == 0 and "release=tag attempt=3/3" in line
    code, line, _ = _release_run(tmp_path / "d", capsys)
    assert code == 1 and line == f"ACCEPTANCE REFUSED commit={sha[:12]} release=tag attempt=3/3"
    assert not list((tmp_path / "d").glob("2*"))  # a refused run leaves no run directory
    assert release.history(ledger, sha) == ["fault", "pass", "pass"]


@requires_db
def test_only_a_failed_release_run_keeps_its_data(tmp_path, capsys, fake_run, ledger):
    plan, calls = fake_run
    plan["documents"] = "fail"
    argv = ["--only", "documents", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), _env()) == 1
    assert calls["cleanup"] == 1 and "residue=0" in capsys.readouterr().out  # a dev run cleans up
    code, _, err = _release_run(tmp_path, capsys)
    assert code == 1 and calls["cleanup"] == 1 and f"--evidence-dir {tmp_path}" in err


@requires_db
@pytest.mark.parametrize("kind", ["fail", "foreign"])
def test_a_failure_without_its_own_provider_fault_blocks_the_commit(
    tmp_path, capsys, fake_run, ledger, kind
):
    plan, _ = fake_run
    plan["documents"] = (
        kind  # "foreign": another tenant's fault while the scenario ran is not its own
    )
    code, line, _ = _release_run(tmp_path, capsys)
    assert code == 1 and "release=blocked attempt=1/3" in line
    plan.clear()
    code, line, _ = _release_run(tmp_path, capsys)
    assert code == 1 and line.startswith("ACCEPTANCE REFUSED") and "release=blocked" in line


@requires_db
def test_a_killed_release_run_counts_and_blocks(tmp_path, capsys, fake_run, ledger, sha):
    assert (
        release.claim(ledger, sha, "20261121T000000Z-000000000000")[0] is not None
    )  # never finished
    code, line, _ = _release_run(tmp_path, capsys)
    assert code == 1 and line == f"ACCEPTANCE REFUSED commit={sha[:12]} release=blocked attempt=1/3"


@requires_db
def test_two_runs_started_together_cannot_both_pass_the_check(ledger, sha):
    """claim reads the count and inserts under one lock: a second claim waits, then sees the first."""
    result = {}
    with ledger.connect() as holder:
        holder.execute(
            sa.text("SELECT pg_advisory_xact_lock(:k)"), {"k": release._LOCK}
        )  # the first run's claim
        for ddl in release._DDL:
            holder.execute(sa.text(ddl))
        second = threading.Thread(
            target=lambda: result.update(row=release.claim(ledger, sha, "run-2"))
        )
        second.start()
        time.sleep(0.5)
        assert second.is_alive()  # waiting for the lock, not reading a stale count
        holder.execute(
            sa.text(f"INSERT INTO {release.LEDGER} (sha, run_id) VALUES (:c, 'run-1')"), {"c": sha}
        )
        holder.commit()
    second.join(10)
    assert result["row"] == (None, ["incomplete"])


def test_partial_runs_are_not_release_runs(tmp_path, capsys, fake_run, monkeypatch):
    monkeypatch.setattr(
        release, "claim", lambda *a: pytest.fail("a partial run touched the ledger")
    )
    argv = ["--only", "documents", "--require", "all", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), _env()) == 0
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert "scenarios=2/2 selected=partial" in line and "release=none" in line


def test_require_all_stops_before_any_spend_when_a_name_is_missing(tmp_path, capsys, fake_run):
    env = _env()
    del env["A2A_ALPHA_KEY"]
    argv = ["--fleet", "existing", "--require", "all", "--evidence-dir", str(tmp_path)]
    assert main._run(main._parser().parse_args(argv), env) == 2
    assert (
        capsys.readouterr().out.strip().splitlines()[-1]
        == "ACCEPTANCE FAIL not_configured=1 selected=all"
    )
    assert not list(tmp_path.iterdir())  # no run directory, so no release run was used up


def test_list_kept_shows_kept_and_unfinished_runs_until_resumed(tmp_path, capsys):
    for run, evidence in [
        ("r1-kept", {"kept": True}),
        ("r2-clean", {"kept": False, "residue": {"memories": 0}}),
        ("r3-killed", None),
        ("r4-resumed", {"kept": True}),
        ("r5-residue", {"kept": False, "residue": {"ragflow_indexes_left": 1}}),
    ]:
        (tmp_path / run).mkdir()
        (tmp_path / run / "registry.json").write_text("{}")
        if evidence is not None:
            (tmp_path / run / "evidence.json").write_text(json.dumps(evidence))
    (tmp_path / "r4-resumed" / cleanup.CLEANED).touch()
    (tmp_path / "latest").symlink_to("r1-kept")
    assert cleanup.main(["--list-kept", "--evidence-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"kept": ["r1-kept", "r3-killed", "r5-residue"]}


def test_a_run_in_progress_is_neither_listed_nor_resumable(tmp_path, capsys, monkeypatch):
    """Its runner (here this test process) is alive: --resume would kill its platform and sweep its tenants."""
    ctx = kit.Ctx.new(evidence_dir=tmp_path, budget=kit.Budget(1, 1))
    assert cleanup.main(["--list-kept", "--evidence-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"kept": []}
    monkeypatch.setattr(
        cleanup, "stop_processes", lambda registry: pytest.fail("stopped a live run's children")
    )
    monkeypatch.setattr("scripts.acceptance.stack.read_secrets", lambda path: {})
    assert cleanup.main(["--resume", ctx.run_id, "--evidence-dir", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out) == {"error": "the run is still in progress"}
    data = json.loads((ctx.run_dir / "registry.json").read_text())
    data["runner"]["started"] = "Thu Jan  1 00:00:00 1970"  # the pid now belongs to another process
    (ctx.run_dir / "registry.json").write_text(json.dumps(data))
    assert cleanup.main(["--list-kept", "--evidence-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"kept": [ctx.run_id]}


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
        assert (
            cleanup.indexes_left(url, ["locked", "gone"]) == 1
        )  # a secured cluster's 401 is not "gone"
        assert cleanup.indexes_left("", ["kept"]) == 0
    finally:
        server.shutdown()
