"""Guard: no tracked code references the deleted QA-archive harness."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_tracked_file_references_deleted_harness():
    out = subprocess.run(
        ["git", "grep", "-l", "-e", "acceptance_case_gate", "-e", "audit_ragflow_runtime_inventory",
         "-e", "in-depth test", "--", "tests", "scripts", "extensions", ":!tests/test_repo_hygiene.py"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert out.stdout.split() == []
