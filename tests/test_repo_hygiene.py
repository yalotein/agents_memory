"""Guard: no tracked code references the deleted QA-archive harness."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_tracked_file_references_deleted_harness():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-l",
            "-e",
            "acceptance_case_gate",
            "-e",
            "audit_ragflow_runtime_inventory",
            "-e",
            "in-depth test",
            "--",
            "tests",
            "scripts",
            "agents_memory",
            ":!tests/test_repo_hygiene.py",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.stdout.split() == []


def test_no_binary_media_tracked_under_docs():
    tracked = subprocess.run(
        ["git", "ls-files", "docs"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    videos = [p for p in tracked if p.endswith((".mp4", ".mov", ".webm", ".gif"))]
    images = [p for p in tracked if p.startswith("docs/assets/") and p.endswith((".png", ".jpg"))]
    assert videos + images == []
