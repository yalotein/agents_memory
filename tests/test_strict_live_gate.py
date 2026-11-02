"""A missing live stack must never look release-ready because it exited zero."""

import json
import subprocess
import sys

from scripts.ci.strict_live_gate import verdict


def test_zero_exit_skip_fails_release_wrapper():
    child = subprocess.run(
        [sys.executable, "-m", "scripts.ci.strict_live_gate", "--expected-passes", "1",
         "--", sys.executable, "-c", "print('SKIP: live service missing')"],
        capture_output=True, text=True, check=False,
    )
    assert child.returncode == 1
    assert json.loads(child.stdout)["skips"] == 1


def test_incomplete_and_failed_checks_cannot_pass():
    assert verdict("PASS first\n", 0, 2)["status"] == "FAIL"
    assert verdict("PASS first\nFAIL second\n", 0, 1)["status"] == "FAIL"
    assert verdict("PASS first\n", 1, 1)["status"] == "FAIL"


def test_complete_run_passes_and_summary_has_no_child_secrets():
    result = verdict("PASS first\nPASS second\nsecret: do-not-publish\n", 0, 2)
    assert result["status"] == "PASS"
    assert "do-not-publish" not in json.dumps(result)
