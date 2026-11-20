"""``am`` data plane in local mode (P4-8): the in-process MCP server on the real QA Postgres.

``--profile local --as <user>`` runs each tool under ``acting_as`` over
``AGENTS_MEMORY_DSN``. The CLI commits, so every test uses fresh ids and the
fixture deletes what its identities wrote.
"""

from __future__ import annotations

import io
import json
import sys
import uuid

import pytest
import sqlalchemy as sa

from extensions.custom_services.langchain_agent._teams_api_support import _unseed_team
from extensions.memory._repo_test_support import _APP_URL, requires_db
from extensions.memory.cli import main, remote

ME = "qa-cli"


@pytest.fixture(autouse=True)
def local_profile(tmp_path, monkeypatch):
    """Local mode for every call; no ambient key or credentials; rows of ``ME`` removed afterwards."""
    for name in ("AGENTS_MEMORY_API_KEY", "AM_WORKSPACE", "AM_LANG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AM_PROFILE", "local")
    monkeypatch.setenv(remote.CREDENTIALS_PATH_ENV, str(tmp_path / "credentials.json"))
    yield
    if _APP_URL is not None:
        eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
        try:
            _unseed_team(eng, ME)  # a personal scope is tenant == user; the team row DELETE is a no-op
            with eng.begin() as conn:
                conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE sub = :u"), {"u": ME})
        finally:
            eng.dispose()


def _json(capsys, argv: list[str]) -> dict:
    capsys.readouterr()  # drop output of earlier commands
    assert main(argv) == 0, capsys.readouterr().err
    return json.loads(capsys.readouterr().out)


@requires_db
def test_investigation_loop_from_cli(local_profile, capsys):
    inv = _json(capsys, ["--as", "qa-cli", "--json", "investigations", "start", "--title", "FTO"])["investigation_id"]
    for _ in range(2):
        assert main(["--as", "qa-cli", "findings", "add", inv, "--summary", "claim 1 anticipated",
                     "--idempotency-key", "k-1"]) == 0
    assert len(_json(capsys, ["--as", "qa-cli", "--json", "investigations", "recall", inv])["still_open"]) == 1


@requires_db
def test_workspace_without_membership_exit6(local_profile):
    assert main(["--as", "qa-cli", "--workspace", "team_" + "0" * 32, "memory", "threads"]) == 6


@requires_db
def test_memory_round_trip_reads_stdin_and_forgets_by_id(monkeypatch, capsys):
    thread = f"t-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(sys, "stdin", io.StringIO("prefers metric units\n"))
    made = _json(capsys, ["--as", ME, "--json", "memory", "remember", "-", "--kind", "preference",
                          "--thread-id", thread])
    assert made["workspace_id"] == ME
    recalled = _json(capsys, ["memory", "recall", "--thread-id", thread, "--as", ME, "--json"])
    assert [m["content"] for m in recalled["memories"]] == ["prefers metric units"]
    assert main(["--as", ME, "--yes", "memory", "forget", made["memory_id"]]) == 0
    capsys.readouterr()
    assert _json(capsys, ["--as", ME, "--json", "memory", "recall", "--thread-id", thread])["memories"] == []


@requires_db
def test_human_output_and_missing_identity(capsys):
    assert main(["--as", ME, "investigations", "start", "--title", "Readable"]) == 0
    assert "investigation_id: " in capsys.readouterr().out
    assert main(["investigations", "list"]) == 3          # local mode needs --as
    assert "[VALIDATION_ERROR]" in capsys.readouterr().err


@requires_db
def test_local_keys_create_list_revoke(capsys):
    made = _json(capsys, ["--as", ME, "--json", "keys", "create", "--label", "p4-8"])
    assert made["key_id"] and made["api_key"].startswith("sk_am_") and made["pinned_workspace_id"] is None
    listed = _json(capsys, ["--as", ME, "--json", "keys", "list"])["keys"]
    assert made["key_id"] in {k["key_id"] for k in listed}
    assert main(["--as", ME, "--yes", "keys", "revoke", made["key_id"]]) == 0
    capsys.readouterr()
    assert made["key_id"] not in {k["key_id"] for k in _json(capsys, ["--as", ME, "--json", "keys", "list"])["keys"]}


@requires_db
def test_api_only_command_in_local_mode_is_usage_error(capsys):
    assert main(["--as", ME, "teams", "show", "team_" + "0" * 32]) == 2
    assert "api profile" in capsys.readouterr().err
