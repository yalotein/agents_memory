"""Tests for the agents-memory Skill driver (``memory_client.py``).

The skill directory has a hyphen, so the driver is loaded by file path. The
driver is generated from the verb registry; these tests pin it to ``VERBS`` and
``arg_specs`` so the Skill cannot drift from MCP. The live selftest and its
tests live in ``scripts/ci/memory_skill_selftest.py`` and
``tests/test_memory_skill_selftest.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import ClassVar
from uuid import uuid4

import pytest

HERE = Path(__file__).resolve().parent
_APP_ROOT = HERE.parents[2]

_spec = importlib.util.spec_from_file_location("memory_skill_client", HERE / "memory_client.py")
memory_client = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(memory_client)

# Imported after the driver has put the app root on sys.path.
from agents_memory.memory.verbs import VERBS, arg_specs


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return action.choices


def _subcommands(parser: argparse.ArgumentParser) -> list[str]:
    return list(_subparsers(parser))


def _dests(parser: argparse.ArgumentParser, verb: str) -> set[str]:
    """Visible flags of one subcommand (hidden compatibility flags excluded)."""
    return {
        a.dest
        for a in _subparsers(parser)[verb]._actions
        if not isinstance(a, argparse._HelpAction) and a.help != argparse.SUPPRESS
    }


class _RecordingSession:
    """Stands in for the MCP stdio transport: records env, tool and args."""

    env: ClassVar[dict[str, str]] = {}
    tool: ClassVar[str | None] = None
    args: ClassVar[dict | None] = None
    reply: ClassVar[dict] = {"ok": True}

    def __init__(self, *, env=None, timeout=60.0):
        type(self).env = dict(env or {})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def call(self, tool, args):
        type(self).tool, type(self).args = tool, dict(args)
        return memory_client._check_result(tool, dict(type(self).reply))


@pytest.fixture
def recording_session(monkeypatch):
    monkeypatch.setattr(memory_client, "MemorySession", _RecordingSession)
    _RecordingSession.env, _RecordingSession.tool, _RecordingSession.args = {}, None, None
    _RecordingSession.reply = {"ok": True}
    return _RecordingSession


# --- registry parity --------------------------------------------------------


def test_verbs_equal_registry():
    assert set(_subcommands(memory_client.build_parser())) == {v.skill for v in VERBS if v.mcp}


def test_flags_match_schema():
    for v in (v for v in VERBS if v.mcp):
        assert _dests(memory_client.build_parser(), v.skill) - {"yes"} == {
            a.name for a in arg_specs(v.mcp)
        }, v.mcp


def test_yes_flag_only_on_destructive_verbs():
    parser = memory_client.build_parser()
    for v in (v for v in VERBS if v.mcp):
        assert ("yes" in _dests(parser, v.skill)) == v.destructive, v.mcp


def test_enum_flags_carry_choices():
    sub = _subparsers(memory_client.build_parser())["record-finding"]
    status = next(a for a in sub._actions if a.dest == "status")
    assert set(status.choices) == {"open", "decided", "closed", "resolved"}


# --- behaviour --------------------------------------------------------------


def test_destructive_without_yes_exits_3(capsys):
    assert memory_client.main(["forget", "--memory-id", str(uuid4())]) == 3
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "CONFIRMATION_REQUIRED"


def test_destructive_with_yes_calls_the_tool(recording_session, capsys):
    memory_id = str(uuid4())
    assert memory_client.main(["forget", "--memory-id", memory_id, "--yes"]) == 0
    assert recording_session.tool == "forget" and recording_session.args["memory_id"] == memory_id
    assert "yes" not in recording_session.args


def test_default_workspace_notice_on_stderr(monkeypatch, capsys, recording_session):
    monkeypatch.delenv("AGENTS_MEMORY_WORKSPACE_ID", raising=False)
    monkeypatch.delenv("AM_WORKSPACE", raising=False)
    memory_client.main(["list-investigations"])
    assert "workspace: personal (default)" in capsys.readouterr().err


def test_workspace_env_is_sent_without_notice(monkeypatch, capsys, recording_session):
    monkeypatch.setenv("AGENTS_MEMORY_WORKSPACE_ID", "team-1")
    assert memory_client.main(["list-investigations"]) == 0
    assert recording_session.args == {"workspace_id": "team-1"}
    assert "workspace:" not in capsys.readouterr().err


def test_cli_workspace_name_also_works(monkeypatch, capsys, recording_session):  # MIFC-10
    monkeypatch.delenv("AGENTS_MEMORY_WORKSPACE_ID", raising=False)
    monkeypatch.setenv("AM_WORKSPACE", "team-2")
    assert memory_client.main(["list-investigations"]) == 0
    assert recording_session.args == {"workspace_id": "team-2"}


def test_api_key_sent_by_env_only(monkeypatch, recording_session, capsys):
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "sk_am_test")
    memory_client.main(["list-investigations"])
    assert (
        recording_session.env["AGENTS_MEMORY_API_KEY"] == "sk_am_test"
        and "api_key" not in recording_session.args
    )


def test_dataset_id_sent_on_dataset_verbs(recording_session, capsys):
    assert memory_client.main(["list-documents", "--dataset-id", "ds1"]) == 0
    assert recording_session.args["dataset_id"] == "ds1"
    assert "--dataset-id" not in capsys.readouterr().err


def test_dataset_id_visible_on_six_verbs():
    subs = _subparsers(memory_client.build_parser())
    shown = {name for name, sub in subs.items() if "--dataset-id" in sub.format_help()}
    assert shown == {
        "upload-document",
        "parse-document",
        "list-documents",
        "search-documents",
        "create-annotation",
        "list-annotations",
    }


def test_typed_flags_are_parsed(recording_session, capsys):
    argv = [
        "record-finding",
        "--investigation-id",
        "i",
        "--summary",
        "s",
        "--detail",
        '{"risk": "high"}',
    ]
    assert memory_client.main(argv) == 0
    assert recording_session.args["detail"] == {"risk": "high"}
    assert (
        memory_client.main(["search-memory", "--query", "q", "--top-k", "7", "--min-score", "0.5"])
        == 0
    )
    assert (recording_session.args["top_k"], recording_session.args["min_score"]) == (7, 0.5)


def test_malformed_json_flag_exits_2(capsys):
    with pytest.raises(SystemExit) as excinfo:
        memory_client.main(
            ["record-finding", "--investigation-id", "i", "--summary", "s", "--detail", "{no"]
        )
    assert excinfo.value.code == 2
    assert "detail" in capsys.readouterr().err


def test_server_error_exits_with_catalog_code(monkeypatch, recording_session, capsys):
    monkeypatch.setenv(
        "AGENTS_MEMORY_WORKSPACE_ID", "team-1"
    )  # stderr then holds only the envelope
    recording_session.reply = {
        "error": {"code": "NOT_FOUND", "message": "no investigation in scope"}
    }
    assert memory_client.main(["list-ruled-out", "--investigation-id", "i"]) == 6
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    ("argv", "tool", "expected"),
    [
        (["list-prompt-templates"], "list_prompt_templates", {}),
        (
            ["create-prompt-template", "--name", "A", "--prompt", "Cite."],
            "create_prompt_template",
            {"name": "A", "prompt": "Cite."},
        ),
        (
            ["delete-prompt-template", "--template-id", "t1", "--yes"],
            "delete_prompt_template",
            {"template_id": "t1"},
        ),
    ],
)
def test_prompt_template_verbs_call_the_expected_tools(
    monkeypatch, recording_session, capsys, argv, tool, expected
):
    monkeypatch.delenv("AGENTS_MEMORY_WORKSPACE_ID", raising=False)
    assert memory_client.main(argv) == 0
    assert (recording_session.tool, recording_session.args) == (tool, expected)
    assert json.loads(capsys.readouterr().out) == {"ok": True}


# --- transport helpers -------------------------------------------------------


def test_module_puts_app_root_on_sys_path():
    assert str(_APP_ROOT) in sys.path


def test_content_to_obj_prefers_structured_content():
    result = type("R", (), {"structuredContent": {"a": 1}, "content": []})()
    assert memory_client._content_to_obj(result) == {"a": 1}


def test_content_to_obj_falls_back_to_json_text_block():
    block = type("B", (), {"text": '{"b": 2}'})()
    result = type("R", (), {"structuredContent": None, "content": [block]})()
    assert memory_client._content_to_obj(result) == {"b": 2}


def test_content_to_obj_wraps_non_json_text():
    block = type("B", (), {"text": "not json"})()
    result = type("R", (), {"structuredContent": None, "content": [block]})()
    assert memory_client._content_to_obj(result) == {"_raw_text": "not json"}


def test_check_result_raises_tool_error_on_error_envelope():
    with pytest.raises(memory_client.ToolError) as excinfo:
        memory_client._check_result(
            "recall_investigation", {"error": {"code": "NOT_FOUND", "message": "x"}}
        )
    assert excinfo.value.code == "NOT_FOUND"
    assert "recall_investigation" in str(excinfo.value)


def test_is_error_text_result_is_a_tool_error_with_its_message():  # NEW-014
    block = type("B", (), {"text": "Error executing tool recall_investigation: boom"})()
    result = type("R", (), {"structuredContent": None, "content": [block], "isError": True})()

    class _Session:
        async def call_tool(self, tool, args):
            return result

    session = memory_client.MemorySession()
    session._session = _Session()
    with pytest.raises(memory_client.ToolError) as excinfo:
        asyncio.run(session.call("recall_investigation", {}))
    assert excinfo.value.code == "INTERNAL_ERROR" and excinfo.value.payload["message"].endswith(
        "boom"
    )


def test_session_env_pins_pythonpath():
    env = memory_client.MemorySession(env={"AGENTS_MEMORY_API_KEY": "k"})._server_env()
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(_APP_ROOT)
    assert env["AGENTS_MEMORY_API_KEY"] == "k"


# --- SKILL.md ------------------------------------------------------------------


def test_skill_md_budget_and_generated_table():
    text = (HERE / "SKILL.md").read_text()
    if os.environ.get("AM_WRITE_SKILL_DOC") == "1":  # one-shot regeneration of the verbs block
        head, rest = text.split("<!-- verbs:begin -->")
        tail = rest.split("<!-- verbs:end -->")[1]
        table = memory_client.render_verb_table()
        text = f"{head}<!-- verbs:begin -->\n{table}\n<!-- verbs:end -->{tail}"
        (HERE / "SKILL.md").write_text(text)
    assert len(text.split()) <= 900 and "apps/agents_memory" not in text
    assert (
        text.split("<!-- verbs:begin -->")[1].split("<!-- verbs:end -->")[0].strip()
        == memory_client.render_verb_table()
    )


def test_skill_word_budget():
    assert len((HERE / "SKILL.md").read_text().split()) <= 900


def test_driver_size():
    assert len((HERE / "memory_client.py").read_text().splitlines()) <= 400
