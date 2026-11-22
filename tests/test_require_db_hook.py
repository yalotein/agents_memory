"""The repo pytest policy plugin reports DB-gated skips and fails them under AGENTS_MEMORY_REQUIRE_DB."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]
ROOT = Path(__file__).resolve().parents[1]
DEAD_QA = "postgresql://am_app:x@127.0.0.1:1/agents_memory_qa"  # valid shape, never connected
GATED = (
    "import pytest\n"
    '@pytest.mark.skip(reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)")\n'
    "def test_db(): pass\n"
    "def test_plain(): pass\n"
)


@pytest.fixture
def run(pytester, monkeypatch):
    pytester.makepyfile(test_gated=GATED)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(ROOT), str(ROOT / "tests/_support")]))
    for name in [n for n in os.environ if n.startswith("AGENTS_MEMORY_")]:
        monkeypatch.delenv(name)

    def _run(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return pytester.runpytest_subprocess(
            "-p", "agents_memory_policy", "-p", "no:cacheprovider", "-q"
        )

    return _run


def test_db_skip_is_reported(run):
    result = run(AGENTS_MEMORY_TEST_QA_DSN=DEAD_QA)
    assert result.ret == 0
    result.stdout.fnmatch_lines(
        ["agents_memory: 1 DB-backed test(s) skipped (set AGENTS_MEMORY_TEST_QA_DSN)"]
    )


def test_require_db_fails_session_on_db_skip(run):
    result = run(AGENTS_MEMORY_TEST_QA_DSN=DEAD_QA, AGENTS_MEMORY_REQUIRE_DB="1")
    assert result.ret == 1
    result.stdout.fnmatch_lines(["*AGENTS_MEMORY_REQUIRE_DB=1*"])


def test_require_db_without_qa_dsn_is_usage_error(run):
    assert run(AGENTS_MEMORY_REQUIRE_DB="1").ret == 4
