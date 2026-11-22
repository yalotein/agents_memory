import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "gate_local.sh"
END = "== end gate_local summary =="


def _gate(root, *args):
    return subprocess.run(
        ["bash", str(root / "scripts" / "gate_local.sh"), *args],
        capture_output=True,
        text=True,
        cwd=root,
        timeout=120,
        check=False,
    )


def test_unknown_flag_is_usage_error():
    r = _gate(ROOT, "--bogus")
    assert r.returncode == 2
    assert "usage: scripts/gate_local.sh [--fast] [--no-db] [--only STEP]" in r.stderr


def test_js_step_fails_on_broken_es_module(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    web = tmp_path / "agents_memory" / "memory" / "web"
    web.mkdir(parents=True)
    (web / "ok.js").write_text('import { a } from "./b.js";\nexport const c = a;\n')
    (web / "bad.js").write_text("export const a = ;\n")
    r = _gate(tmp_path, "--only", "js")
    assert r.returncode == 1
    assert "js: FAIL" in r.stdout and "result: FAIL" in r.stdout
    assert "mode: only:js" in r.stdout and "commit: none" in r.stdout
    assert r.stdout.rstrip().endswith(END)


def test_js_step_passes_on_the_workbench_and_skips_the_rest():
    r = _gate(ROOT, "--only", "js")
    assert r.returncode == 0, r.stdout
    assert "js: PASS" in r.stdout and "result: PASS" in r.stdout
    assert "image: SKIP" in r.stdout and "memory-gates: SKIP" in r.stdout
    assert "restore: SKIP --only" in r.stdout  # the dump-and-restore drill is a gate step
    assert r.stdout.rstrip().endswith(END)


def test_unit_step_fails_on_coverage_shortfall_even_with_exit_0(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    fake_py = tmp_path / "fakepy"
    fake_py.write_text(
        "#!/bin/sh\necho 'FAIL Required test coverage of 62% not reached. Total coverage: 40.00%'\n"
        "echo '10 passed'\nexit 0\n"
    )
    fake_py.chmod(0o755)
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "unit"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={"PATH": "/usr/bin:/bin", "PY": str(fake_py)},
    )
    assert r.returncode == 1, r.stdout
    assert "unit: FAIL" in r.stdout and "result: FAIL" in r.stdout


def test_coverage_step_reports_combined_data_against_its_floor(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    (tmp_path / "half.py").write_text(
        "def f(x):\n    if x:\n        return 1\n    return 2\n\nf(1)\n"
    )
    logdir = tmp_path / "gate_local.none"  # TMPDIR=tmp_path, no git -> commit none
    logdir.mkdir()
    subprocess.run(
        [
            str(ROOT / ".venv" / "bin" / "python"),
            "-m",
            "coverage",
            "run",
            f"--data-file={logdir / 'coverage.data'}",
            "half.py",
        ],
        cwd=tmp_path,
        check=True,
    )
    env = {
        "PATH": "/usr/bin:/bin",
        "TMPDIR": str(tmp_path),
        "AGENTS_MEMORY_TEST_QA_DSN": "unused",
        "PY": str(ROOT / ".venv" / "bin" / "python"),
    }

    def gate(floor):
        return subprocess.run(
            ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "coverage"],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            timeout=120,
            check=False,
            env={**env, "COV_COMBINED_FLOOR": floor},
        )

    ok = gate("50")  # 4 of 5 statements run = 80%
    assert ok.returncode == 0, ok.stdout
    assert "coverage: PASS TOTAL" in ok.stdout and "80%" in ok.stdout
    low = gate("90")
    assert low.returncode == 1, low.stdout
    assert "coverage: FAIL Coverage failure: total of 80 is less than fail-under=90" in low.stdout


def _sandbox(tmp_path, logged="", stdout=""):
    """A copy of the gate plus a fake PY that appends its argv and ``logged`` to ``calls``, then prints ``stdout``."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    calls = tmp_path / "calls"
    fake_py = tmp_path / "fakepy"
    fake_py.write_text(f'#!/bin/sh\necho "py $*{logged}" >> "{calls}"\nprintf %s "{stdout}"\n')
    fake_py.chmod(0o755)
    return calls, fake_py


def test_db_setup_uses_container_on_path_and_provisions_the_maint_role(tmp_path):
    calls, fake_py = _sandbox(
        tmp_path, logged=" maint=$AM_MAINT_PASSWORD dsn=$AGENTS_MEMORY_MAINT_DSN"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("container", "psql"):  # stand-ins that succeed and log
        (bin_dir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{calls}"\n')
        (bin_dir / name).chmod(0o755)
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "platform-db"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "PY": str(fake_py), "TMPDIR": str(tmp_path)},
    )
    log = calls.read_text()
    assert r.returncode == 0, r.stdout + log
    assert "container run -d --name am-gate-pg-" in log
    provision = next(line for line in log.splitlines() if "agents_memory.memory.provision" in line)
    assert "maint=gate_am_maint_pw dsn=postgresql://am_maint:gate_am_maint_pw@" in provision
    tests = next(line for line in log.splitlines() if "pytest" in line)
    assert "dsn=postgresql://am_maint:" in tests  # retention and the outbox run as am_maint
    assert "container rm am-gate-pg-" in log  # removed on exit


def test_e2e_step_selects_live_tests_and_quotes_skip_reasons(tmp_path):
    calls, fake_py = _sandbox(
        tmp_path,
        stdout="SKIPPED [4] tests/ui/x.py:11: browser suite: set AM_UI_E2E=1\n"
        "1 passed, 4 skipped\n",
    )
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "e2e"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "PY": str(fake_py),
            "TMPDIR": str(tmp_path),
            "AGENTS_MEMORY_TEST_QA_DSN": "unused",
        },
    )
    assert r.returncode == 0, r.stdout
    assert "-rs -m e2e or ragflow" in calls.read_text()
    summary = r.stdout.split("== gate_local summary ==")[1]
    assert "e2e: PASS 1 passed, 4 skipped\n  SKIPPED [4] tests/ui/x.py:11: browser suite" in summary


def test_restore_without_a_container_runtime_is_a_skip_not_a_failure(tmp_path):
    _calls, fake_py = _sandbox(tmp_path)
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "restore"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "PY": str(fake_py),
            "TMPDIR": str(tmp_path),
            "C": str(tmp_path / "no-runtime"),
            "AGENTS_MEMORY_TEST_QA_DSN": "unused",
        },
    )
    assert r.returncode == 0, r.stdout
    assert "restore: SKIP restore drill needs container or docker plus psql" in r.stdout


def test_browser_suite_without_playwright_is_an_error_not_a_skip():
    code = (
        "import sys; sys.modules['playwright'] = None; import pytest; "
        "sys.exit(pytest.main(['-p', 'no:cacheprovider', '-q', '--collect-only', 'tests/ui']))"
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
        check=False,
        env={**os.environ, "AM_UI_E2E": "1"},
    )
    assert r.returncode == 2, r.stdout  # collection errors, not "no tests ran"
    assert "ModuleNotFoundError" in r.stdout or "ImportError" in r.stdout


def test_lock_step_fails_when_the_image_lock_drifts_from_uv_lock(tmp_path):  # MCQ-10
    assert shutil.which("uv"), "the gate's lock step needs uv on PATH"
    (tmp_path / "scripts").mkdir()
    (tmp_path / "deploy").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    for name in ("pyproject.toml", "uv.lock", "setup.py", "README.md"):
        shutil.copy(ROOT / name, tmp_path / name)
    lock = (ROOT / "deploy" / "requirements.platform.lock").read_text()
    (tmp_path / "deploy" / "requirements.platform.lock").write_text(lock)
    assert "lock: PASS" in _gate(tmp_path, "--only", "lock").stdout
    (tmp_path / "deploy" / "requirements.platform.lock").write_text(
        lock.replace("fastapi==", "fastapi==0.1", 1)
    )
    r = _gate(tmp_path, "--only", "lock")
    assert r.returncode == 1 and "lock: FAIL" in r.stdout


def _stub(bin_dir, name, body):
    (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
    (bin_dir / name).chmod(0o755)


def test_db_setup_prints_the_postgres_log_tail_when_it_never_gets_ready(tmp_path):
    _calls, fake_py = _sandbox(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = "FATAL:  could not write lock file: No space left on device"
    _stub(bin_dir, "container", f'[ "$1" = logs ] && echo "{log}"; exit 0')
    _stub(bin_dir, "psql", "exit 2")
    _stub(bin_dir, "sleep", "exit 0")  # the 60 one-second waits pass at once
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "platform-db"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "PY": str(fake_py), "TMPDIR": str(tmp_path)},
    )
    assert r.returncode == 1, r.stdout
    before, summary = r.stdout.split("== gate_local summary ==")
    assert "log tail:" in before and log in before
    assert "not ready after 60 s (its log tail is above)" in summary


def test_image_step_removes_the_images_a_rebuild_replaced(tmp_path):  # NEW-195
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    git = ["git", "-c", "user.name=gate", "-c", "user.email=gate@example.invalid"]
    subprocess.run([*git, "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run([*git, "add", "."], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-qm", "gate"], cwd=tmp_path, check=True)
    calls, built = tmp_path / "calls", tmp_path / "built"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Built tags get a new id after a build; postgres is pulled, never rebuilt; alpha's old image is in use.
    _stub(
        bin_dir,
        "docker",
        f'echo "docker $*" >> "{calls}"\n'
        "last=$(eval echo \\${$#})\n"
        'case "$*" in\n'
        '  *"config --images") printf "agents-memory-test-agent-alpha\\npostgres:16\\n" ;;\n'
        '  "image inspect"*) case $last in postgres*) echo sha256:pg ;;\n'
        f'    *) [ -f "{built}" ] && echo "sha256:new-$last" || echo "sha256:old-$last" ;; esac ;;\n'
        '  "image rm sha256:old-agents-memory-test-agent-alpha") exit 1 ;;\n'
        f'  "build "*|*" build") touch "{built}" ;;\n'
        "esac\n"
        "exit 0",
    )
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "image"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "TMPDIR": str(tmp_path)},
    )
    log = calls.read_text()
    assert r.returncode == 0, r.stdout + log
    assert "image: PASS" in r.stdout
    assert "docker image rm sha256:old-agents-memory-platform:gate" in log
    assert "docker image rm sha256:old-agents-memory-test-agent-alpha" in log
    assert "kept sha256:old-agents-memory-test-agent-alpha (in use)" in r.stdout
    assert "image rm sha256:pg" not in log and "image rm sha256:new" not in log


def test_js_step_fails_with_a_clear_line_when_chromium_is_missing(tmp_path):  # review F5
    calls, fake_py = _sandbox(tmp_path)
    fake_py.write_text(f'#!/bin/sh\necho "py $*" >> "{calls}"\nexit 1\n')  # Chromium cannot start
    web = tmp_path / "agents_memory" / "memory" / "web"
    web.mkdir(parents=True)
    (web / "ok.js").write_text("export const a = 1;\n")
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "js"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={**os.environ, "PY": str(fake_py), "TMPDIR": str(tmp_path)},
    )
    assert r.returncode == 1, r.stdout
    assert "js: FAIL Playwright or its Chromium is missing: uv sync --extra dev" in r.stdout
    assert "pytest" not in calls.read_text()  # the walk never ran, and nothing was skipped


def test_unit_and_platform_db_leave_the_browser_walk_to_the_js_step():
    gate = GATE.read_text()
    assert gate.count('-m "not e2e and not ragflow and not browser"') == 2
    assert "-m browser tests/test_workbench_keyboard_walk.py" in gate


def _ad_contract(tmp_path, ad_root, **env):
    (tmp_path / "scripts").mkdir(exist_ok=True)
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    return subprocess.run(
        ["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "ad-contract"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
        env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path), "GATE_AD_ROOT": str(ad_root), **env},
    )


def test_ad_contract_without_an_agents_debate_checkout_is_a_named_skip(tmp_path):  # row 8.4
    # A skip for a missing setting is not a pass: the result is INCOMPLETE and the exit non-zero.
    r = _ad_contract(tmp_path, tmp_path / "no-ad", C="/bin/sh")
    assert r.returncode == 1, r.stdout
    assert "ad-contract: SKIP SKIPPED: GATE_AD_ROOT (no agents_debate checkout" in r.stdout
    assert "result: INCOMPLETE" in r.stdout
    # A checkout but no container runtime names C, the setting that is missing (NEW-294).
    ad = tmp_path / "ad"
    (ad / "scripts").mkdir(parents=True)
    (ad / "scripts" / "gate_contract.sh").touch()
    (ad / ".venv" / "bin").mkdir(parents=True)
    _stub(ad / ".venv" / "bin", "python", "exit 0")
    r = _ad_contract(tmp_path, ad, C=str(tmp_path / "no-runtime"))
    assert r.returncode == 1, r.stdout
    assert "ad-contract: SKIP SKIPPED: C (the contract test needs container or docker" in r.stdout


def test_a_host_opts_out_of_ad_contract_with_gate_ad_root_none(tmp_path):
    r = _ad_contract(tmp_path, "none", C="/bin/sh")
    assert r.returncode == 0, r.stdout
    assert "ad-contract: SKIP GATE_AD_ROOT=none (this host opted out" in r.stdout
    assert "result: PASS" in r.stdout


def test_ad_contract_runs_agents_debate_contract_script_against_this_checkout(tmp_path):
    ad = tmp_path / "ad"
    (ad / "scripts").mkdir(parents=True)
    (ad / ".venv" / "bin").mkdir(parents=True)
    _stub(ad / ".venv" / "bin", "python", "exit 0")
    seen = tmp_path / "seen"
    _stub(ad / "scripts", "gate_contract.sh", f'env > "{seen}"\necho "8 passed in 1.00s"')
    git = ["git", "-C", str(ad), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run(["git", "init", "-q", str(ad)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "ad"], check=True)
    gate = tmp_path / "am"
    gate.mkdir()
    r = _ad_contract(gate, ad, C="/bin/sh", GATE_PG_PORT="60000", AGENTS_MEMORY_TEST_QA_DSN="x")
    assert r.returncode == 0, r.stdout
    assert re.search(
        r"ad-contract: PASS 8 passed in 1.00s \(agents_debate [0-9a-f]{12} dirty=no\)", r.stdout
    ), r.stdout
    env = dict(line.split("=", 1) for line in seen.read_text().splitlines() if "=" in line)
    assert (env["AD_GATE_AM_ROOT"], env["AD_GATE_PG_PORT"]) == (str(gate), "60001")
    assert env["PY"] == str(ad / ".venv" / "bin" / "python")
    assert "AGENTS_MEMORY_TEST_QA_DSN" not in env  # none of this gate's settings reach it
