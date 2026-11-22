"""MIFC-09: every MCP tool argument carries one description, and the CLI shows a human summary."""

from __future__ import annotations

from agents_memory.memory import tool_args
from agents_memory.memory.cli import main
from agents_memory.memory.cli.help_text import TOOL_HELP
from agents_memory.memory.cli.tree import build_parser
from agents_memory.memory.server import build_server
from agents_memory.memory.verbs import TOOL_ORDER


def _tools():
    return {t.name: t.parameters.get("properties", {}) for t in build_server(repo=object())._tool_manager.list_tools()}


def test_every_argument_is_described_and_every_row_is_used():
    tools = _tools()
    missing = [(t, a) for t, props in tools.items() for a, p in props.items() if not p.get("description")]
    assert missing == []
    used = {a for props in tools.values() for a in props}
    assert set(tool_args.ARGS) <= used, set(tool_args.ARGS) - used
    assert all(a in tools.get(t, {}) for t, a in tool_args.BY_TOOL), [k for k in tool_args.BY_TOOL
                                                                      if k[1] not in tools.get(k[0], {})]


def test_cli_help_is_the_summary_and_the_argument_text(capsys):
    assert set(TOOL_HELP) == set(TOOL_ORDER)
    parser = build_parser()
    try:
        parser.parse_args(["memory", "remember", "--help"])
    except SystemExit:
        pass
    out = " ".join(capsys.readouterr().out.split())  # argparse wraps help lines
    assert TOOL_HELP["remember"][0] in out and tool_args.ARGS["idempotency_key"] in out
    assert "Use when" not in out  # the person's summary, not the agent's prompt


def test_help_in_chinese(capsys):  # I18N-06
    assert main(["--lang", "zh", "memory", "--help"]) == 0
    out = " ".join(capsys.readouterr().out.split())  # argparse wraps help lines
    assert TOOL_HELP["remember"][1] in out and "本次调用的空间" in out
