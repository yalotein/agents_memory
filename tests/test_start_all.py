"""scripts/start_all.sh starts the app with the repo's interpreter and no conda or placeholder env (MTO-09).

The script runs from a scratch copy (no secrets.env, no git) with stub ``curl`` and ``PY``.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CURL = """#!/usr/bin/env bash
case "$*" in *"/health"*)
    grep -q -- "-m agents_memory.platform" "$PY_LOG" 2>/dev/null && echo '{"status": "ok"}' && exit 0;;
esac
exit 7
"""
PY = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$PY_LOG"
[ "$1" = -m ] && exec sleep 30
exit 0
"""


def _exe(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(0o700)
    return path


def test_start_all_needs_only_the_documented_env(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/start_all.sh", tmp_path / "scripts/start_all.sh")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _exe(bin_dir / "curl", CURL)
    pid_file, log = tmp_path / "agent.pid", tmp_path / "py.log"
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "PY": str(_exe(tmp_path / "py", PY)),
        "PY_LOG": str(log),
        "AGENT_PID_FILE": str(pid_file),
    }
    try:
        out = subprocess.run(
            ["bash", str(tmp_path / "scripts/start_all.sh")],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert out.returncode == 0, out.stdout[-500:] + out.stderr[-500:]
        assert log.read_text().splitlines() == ["-c import fastapi", "-m agents_memory.platform"]
    finally:
        if pid_file.exists():
            try:
                os.kill(int(pid_file.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass
