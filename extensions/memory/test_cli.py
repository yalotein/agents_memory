"""The ``am`` tree (P4-8): registry-generated commands, global flags, exit codes and aliases.

No database: usage errors stop before any I/O, and catalog exits are driven by a
platform stub that answers one error envelope. Data-plane round trips live in
``test_cli_data.py`` (local mode, real Postgres); the control plane against the
real app lives in ``test_cli_admin.py``.
"""

from __future__ import annotations

import argparse
import base64
import io
import re
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from extensions.memory import cli
from extensions.memory.cli import local, main, remote
from extensions.memory.cli.printers import Ctx
from extensions.memory.cli.tree import build_parser, rewrite_legacy, tool_arguments
from extensions.memory.error_catalog import error_body, http_status
from extensions.memory.verbs import VERBS

TEAM = "team_" + "0" * 32


@pytest.fixture(autouse=True)
def isolated_cli_env(tmp_path, monkeypatch):
    """No ambient key, profile, workspace or saved credentials leak into a test."""
    for name in ("AGENTS_MEMORY_API_KEY", "AM_PROFILE", "AM_WORKSPACE", "AM_LANG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(remote.CREDENTIALS_PATH_ENV, str(tmp_path / "credentials.json"))


@pytest.fixture
def no_network(monkeypatch):
    """Fail the test on any platform request or local tool call."""

    def refuse(request):
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    monkeypatch.setattr(remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(refuse)))
    monkeypatch.setattr(local, "call_tool", lambda *a, **k: pytest.fail("unexpected local tool call"))


@pytest.fixture
def fake_remote_error(monkeypatch):
    """Make the platform answer every request with one catalog error envelope."""

    def install(code: str) -> None:
        def answer(request):
            return httpx.Response(http_status(code), json=error_body(code, request_id="req-1"))

        monkeypatch.setattr(remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(answer)))

    return install


def test_cli_is_a_package_of_bounded_modules():
    for path in Path(cli.__file__).parent.glob("*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name


def test_bare_group_prints_help_exit0(capsys):
    assert main(["teams"]) == 0 and "members" in capsys.readouterr().out


def test_no_command_prints_root_help(capsys):
    assert main([]) == 0 and "investigations" in capsys.readouterr().out


@pytest.mark.parametrize("argv,code", [(["memory", "forget"], 2),               # missing positional, no I/O
                                       (["findings", "add", "x", "--status", "maybe"], 2),
                                       (["findings", "add", "x"], 2),          # --summary is required
                                       (["keys", "revoke"], 2),                # ids or --all
                                       (["keys", "revoke", "k1", "--all"], 2)])
def test_usage_errors_exit2_before_io(argv, code, no_network):
    assert main(argv) == code


@pytest.mark.parametrize("code,want", [("UNAUTHORIZED", 5), ("WORKSPACE_NOT_AVAILABLE", 6),
                                       ("LAST_OWNER", 7), ("STORE_UNAVAILABLE", 4), ("VALIDATION_ERROR", 3)])
def test_error_exit_codes_from_catalog(code, want, fake_remote_error):
    fake_remote_error(code)
    assert main(["teams", "list"]) == want


def test_tool_error_exit_code_and_json_envelope_on_stderr(fake_remote_error, capsys):
    fake_remote_error("WORKSPACE_NOT_AVAILABLE")
    assert main(["--json", "memory", "threads"]) == 6
    captured = capsys.readouterr()
    assert captured.out == "" and '"code": "WORKSPACE_NOT_AVAILABLE"' in captured.err


def test_human_error_line_and_hint(fake_remote_error, capsys):
    fake_remote_error("LAST_OWNER")
    assert main(["teams", "leave", TEAM, "--yes"]) == 7
    err = capsys.readouterr().err
    assert "error: A team needs at least one owner. [LAST_OWNER]" in err and "hint: " in err


def test_unreachable_platform_is_exit4(monkeypatch, capsys):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(down)))
    assert main(["teams", "list"]) == 4


def test_json_flag_position_independent():
    p = build_parser()
    assert p.parse_args(["--json", "teams", "list"]).json and p.parse_args(["teams", "list", "--json"]).json
    args = p.parse_args(["teams", "members", "list", TEAM, "--workspace", "personal", "-y"])
    assert args.workspace == "personal" and args.yes and args.team_id == TEAM


def test_old_spellings_alias_with_warning(capsys):
    argv, warnings = rewrite_legacy(["teams", "members", "team_" + "0" * 32])
    assert argv[:3] == ["teams", "members", "list"] and "deprecated" in warnings[0]


@pytest.mark.parametrize("old,new", [
    (["start", "--title", "T"], ["investigations", "start", "--title", "T"]),
    (["investigations"], ["investigations", "list"]),
    (["investigations", "--since", "2026-01-01"], ["investigations", "list", "--since", "2026-01-01"]),
    (["investigations", "recall", "i1"], ["investigations", "recall", "i1"]),
    (["recall", "i1"], ["investigations", "recall", "i1"]),
    (["recall", "--cross-scope"], ["memory", "recall", "--all-threads"]),
    (["ruled-out", "i1"], ["ruled-out", "list", "i1"]),
    (["redact-quote", "p1", "--investigation", "i1"], ["provenance", "redact", "i1", "p1"]),
    (["remember", "x", "--thread", "t"], ["memory", "remember", "x", "--thread-id", "t"]),
    (["forget", "m1", "--namespace", "n", "--thread", "t"], ["memory", "forget", "m1"]),
    (["--json", "login"], ["--json", "auth", "login"]),
    (["keys", "mint", "--label", "x"], ["keys", "create", "--label", "x"]),
    (["teams", "add-member", TEAM, "--user", "u1"], ["teams", "members", "add", TEAM, "u1"]),
    (["teams", "remove-member", TEAM, "--user", "u1"], ["teams", "members", "remove", TEAM, "u1"]),
    (["teams", "retention", "enforce", TEAM], ["teams", "retention", "run", TEAM]),
    (["teams", "members"], ["teams", "members"]),
])
def test_legacy_rewrites(old, new):
    argv, warnings = rewrite_legacy(old)
    assert argv == new and bool(warnings) == (old != new)


def test_legacy_alias_runs_with_stderr_line(capsys):
    assert main(["investigations", "--help"]) == 0
    assert "am: 'investigations' is deprecated; use 'investigations list'" in capsys.readouterr().err


def test_kind_choices_and_version(capsys):
    assert build_parser().parse_args(["memory", "remember", "x", "--kind", "fact"]).kind == "fact"
    assert main(["--version"]) == 0 and re.match(r"am \d+\.\d+\.\S+ \(\w+\)", capsys.readouterr().out)


def test_tool_arguments_follow_the_schema(tmp_path, monkeypatch):
    p = build_parser()
    v = {verb.id: verb for verb in VERBS}
    ctx = Ctx(workspace=TEAM)
    args = p.parse_args(["findings", "add", "inv", "--summary", "s", "--detail", '{"a": 1}', "--status", "decided"])
    assert tool_arguments(v["findings.record"], args, ctx) == {
        "investigation_id": "inv", "summary": "s", "detail": {"a": 1}, "status": "decided", "workspace_id": TEAM}
    args = p.parse_args(["memory", "recall", "--all-threads", "--limit", "3"])
    assert tool_arguments(v["memory.recall"], args, Ctx()) == {"all_threads": True, "limit": 3}
    doc = tmp_path / "notes.md"
    doc.write_bytes(b"# hi\n")
    args = p.parse_args(["documents", "upload", str(doc)])
    assert tool_arguments(v["documents.upload"], args, Ctx()) == {
        "filename": "notes.md", "content_base64": base64.b64encode(b"# hi\n").decode()}
    monkeypatch.setattr(sys, "stdin", io.StringIO("from stdin\n"))
    args = p.parse_args(["memory", "remember", "-"])
    assert tool_arguments(v["memory.remember"], args, Ctx())["text"] == "from stdin"


def test_bad_json_flag_is_usage_error(no_network):
    assert main(["findings", "add", "inv", "--summary", "s", "--detail", "[1]"]) == 2


def test_documented_flags_are_kebab_mcp_names():
    leaf = {a.dest: a for a in _leaf(build_parser(), ["memory", "recall"])._actions}
    assert leaf["thread_id"].option_strings == ["--thread-id"] and "workspace_id" not in leaf


def test_module_main_prints_help():
    r = subprocess.run([sys.executable, "-m", "extensions.memory"], capture_output=True, text=True, check=False)
    assert r.returncode == 0 and "mcp" in r.stdout


def _leaf(parser: argparse.ArgumentParser, path: list[str]) -> argparse.ArgumentParser:
    for word in path:
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        parser = sub.choices[word]
    return parser
