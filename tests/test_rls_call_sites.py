"""Every product connection to the memory store goes through ``rls.connect`` (P12-4, no DB).

A raw ``engine.connect()``/``.begin()`` opens a session without a checked ``am.tenant``/``am.user``
context, which under 0019 sees nothing (or, worse, is a path that skips the membership gate).
"""

from __future__ import annotations

import re
from pathlib import Path

OPENERS = re.compile(r"(\w*eng\w*(\(\))?|engine_factory\(\)|\bbind)\.(connect|begin)\(")
ALLOW = {  # owner DSN (P12-5), the exempt gateway_sessions table, or the helpers themselves
    "agents_memory/memory/rls.py",
    "agents_memory/memory/repo_base.py",
    "agents_memory/memory/migrate.py",
    "agents_memory/memory/retention_job.py",
    "agents_memory/memory/move_projections.py",
    "agents_memory/memory/index_outbox.py",
    "agents_memory/memory/ragflow_tenants_cli.py",
    "agents_memory/memory/ragflow_migrate.py",
    "agents_memory/memory/ragflow_migrate_chats.py",
    "agents_memory/platform/gateway/sessions.py",
}


def _is_test_code(name: str) -> bool:
    # Shared test fixtures live in tests/_support, outside the scanned package.
    return name.startswith("test_") or name == "conftest.py"


def _src_files():
    for p in Path("agents_memory").rglob("*.py"):
        if _is_test_code(p.name):
            continue  # no "ragflow" substring filter: ragflow_*.py modules are scanned
        yield p.as_posix(), p.read_text().splitlines()


def test_no_raw_connections_outside_rls():
    hits = [
        f"{s}:{i}"
        for s, lines in _src_files()
        if s not in ALLOW
        for i, line in enumerate(lines, 1)
        if OPENERS.search(line)
    ]
    assert hits == []


def test_unchecked_context_and_raw_guc_are_confined():
    files = dict(_src_files())
    assert {s for s, ls in files.items() if any("_unchecked_context(" in line for line in ls)} <= {
        "agents_memory/memory/rls.py",
        "agents_memory/memory/teams.py",
        "agents_memory/memory/team_invites.py",
    }
    assert [
        s
        for s, ls in files.items()
        if s != "agents_memory/memory/rls.py"
        and any(re.search(r"set_config\('am\.(tenant|user)'", line) for line in ls)
    ] == []
