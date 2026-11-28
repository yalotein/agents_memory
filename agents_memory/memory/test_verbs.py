"""The verb registry is the one table every surface (MCP, HTTP, CLI, Skill) reads."""

import asyncio

from agents_memory.memory import tool_args
from agents_memory.memory.server import build_server
from agents_memory.memory.verbs import TOOL_ORDER, VERBS, ArgSpec, arg_specs, by_mcp, tool_result


def test_skill_is_kebab_mcp():
    assert all(v.skill == v.mcp.replace("_", "-") for v in VERBS if v.mcp)
    assert all(v.skill is None for v in VERBS if v.mcp is None)


def test_tool_order_matches_tools_list():
    names = [t.name for t in asyncio.run(build_server(repo=object()).list_tools())]
    assert names == list(TOOL_ORDER) and len(names) == 26


def test_only_canonical_tools_are_registered():
    mcp = build_server(repo=object())
    assert sorted(t.name for t in mcp._tool_manager.list_tools()) == sorted(TOOL_ORDER)


def test_every_verb_has_cli_path():
    paths = [v.cli_path for v in VERBS]
    assert None not in paths and len(paths) == len(set(paths))


def test_mcp_names_unique():
    names = [v.mcp for v in VERBS if v.mcp]
    assert len(names) == len(set(names))


def test_by_mcp_resolves_known_and_rejects_unknown():
    assert by_mcp("record_finding").id == "findings.record"
    for name in ("nope", "list_my_teams", "index_projection_stats"):  # retired names are unknown
        try:
            by_mcp(name)
        except KeyError:
            pass
        else:
            raise AssertionError(f"{name} resolved")


def test_arg_specs_follow_live_schema():
    assert [a.name for a in arg_specs("record_finding")] == [
        "investigation_id",
        "summary",
        "detail",
        "status",
        "workspace_id",
        "idempotency_key",
    ]
    assert arg_specs("record_finding")[
        0
    ] == ArgSpec(  # the description comes from the live schema too (MIFC-09)
        "investigation_id", "string", True, description=tool_args.ARGS["investigation_id"]
    )


def test_tool_result_unwraps_structured_tuple():
    assert tool_result(([], {"ok": 1})) == {"ok": 1} and tool_result({"a": 1}) == {"a": 1}
