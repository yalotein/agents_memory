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
    assert r.stdout.rstrip().endswith(END)
