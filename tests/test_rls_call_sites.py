"""Every product connection to the memory store goes through ``rls.connect`` (P12-4, no DB).

A raw ``engine.connect()``/``.begin()`` opens a session without a checked ``am.tenant``/``am.user``
context, which under 0019 sees nothing (or, worse, is a path that skips the membership gate).
"""

from __future__ import annotations

import re
from pathlib import Path

OPENERS = re.compile(r"(\w*eng\w*(\(\))?|engine_factory\(\)|\bbind)\.(connect|begin)\(")
ALLOW = {  # owner DSN (P12-5), the exempt gateway_sessions table, or the helpers themselves
    "extensions/memory/rls.py", "extensions/memory/repo_base.py", "extensions/memory/migrate.py",
    "extensions/memory/retention_job.py", "extensions/memory/move_projections.py",
    "extensions/memory/index_outbox.py",
    "extensions/memory/ragflow_tenants_cli.py", "extensions/memory/ragflow_migrate.py",
    "extensions/memory/ragflow_migrate_chats.py",
    "extensions/platform/gateway/sessions.py",
}


def _is_test_code(name: str) -> bool:
    # ``_<suite>_support.py`` holds fixtures split out of test modules (500-line limit).
    return (name.startswith("test_") or name == "conftest.py" or name == "_ragflow_test_fake.py"
            or (name.startswith("_") and name.endswith("_support.py")))


def _src_files():
    for p in Path("extensions").rglob("*.py"):
        if _is_test_code(p.name):
            continue  # no "ragflow" substring filter: ragflow_*.py modules are scanned
        yield p.as_posix(), p.read_text().splitlines()


def test_no_raw_connections_outside_rls():
    hits = [f"{s}:{i}" for s, lines in _src_files() if s not in ALLOW
            for i, line in enumerate(lines, 1) if OPENERS.search(line)]
    assert hits == []


def test_unchecked_context_and_raw_guc_are_confined():
    files = dict(_src_files())
    assert {s for s, ls in files.items() if any("_unchecked_context(" in line for line in ls)} <= {
        "extensions/memory/rls.py", "extensions/memory/teams.py", "extensions/memory/team_invites.py"}
    assert [s for s, ls in files.items() if s != "extensions/memory/rls.py"
            and any(re.search(r"set_config\('am\.(tenant|user)'", line) for line in ls)] == []
