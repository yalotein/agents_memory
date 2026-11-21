import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "gate_local.sh"
END = "== end gate_local summary =="

def _gate(root, *args):
    return subprocess.run(["bash", str(root / "scripts" / "gate_local.sh"), *args],
                          capture_output=True, text=True, cwd=root, timeout=120, check=False)

def test_unknown_flag_is_usage_error():
    r = _gate(ROOT, "--bogus")
    assert r.returncode == 2
    assert "usage: scripts/gate_local.sh [--fast] [--no-db] [--only STEP]" in r.stderr

def test_js_step_fails_on_broken_es_module(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    web = tmp_path / "extensions" / "memory" / "web"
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
    fake_py.write_text("#!/bin/sh\necho 'FAIL Required test coverage of 62% not reached. Total coverage: 40.00%'\n"
                       "echo '10 passed'\nexit 0\n")
    fake_py.chmod(0o755)
    r = subprocess.run(["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "unit"],
                       capture_output=True, text=True, cwd=tmp_path, timeout=120, check=False,
                       env={"PATH": "/usr/bin:/bin", "PY": str(fake_py)})
    assert r.returncode == 1, r.stdout
    assert "unit: FAIL" in r.stdout and "result: FAIL" in r.stdout

def test_coverage_step_reports_combined_data_against_its_floor(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    (tmp_path / "half.py").write_text("def f(x):\n    if x:\n        return 1\n    return 2\n\nf(1)\n")
    logdir = tmp_path / "gate_local.none"  # TMPDIR=tmp_path, no git -> commit none
    logdir.mkdir()
    subprocess.run([str(ROOT / ".venv" / "bin" / "python"), "-m", "coverage", "run",
                    f"--data-file={logdir / 'coverage.data'}", "half.py"], cwd=tmp_path, check=True)
    env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path), "AGENTS_MEMORY_TEST_QA_DSN": "unused",
           "PY": str(ROOT / ".venv" / "bin" / "python")}

    def gate(floor):
        return subprocess.run(["bash", str(tmp_path / "scripts" / "gate_local.sh"), "--only", "coverage"],
                              capture_output=True, text=True, cwd=tmp_path, timeout=120, check=False,
                              env={**env, "COV_COMBINED_FLOOR": floor})

    ok = gate("50")  # 4 of 5 statements run = 80%
    assert ok.returncode == 0, ok.stdout
    assert "coverage: PASS TOTAL" in ok.stdout and "80%" in ok.stdout
    low = gate("90")
    assert low.returncode == 1, low.stdout
    assert "coverage: FAIL Coverage failure: total of 80 is less than fail-under=90" in low.stdout
