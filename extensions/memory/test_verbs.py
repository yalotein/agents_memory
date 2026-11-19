"""The verb registry is the one table every surface (MCP, HTTP, CLI, Skill) reads."""

import asyncio

from extensions.memory.server import build_server
from extensions.memory.verbs import TOOL_ORDER, VERBS, ArgSpec, arg_specs, by_mcp, tool_result


def test_skill_is_kebab_mcp():
    assert all(v.skill == v.mcp.replace("_", "-") for v in VERBS if v.mcp)
    assert all(v.skill is None for v in VERBS if v.mcp is None)


def test_tool_order_matches_tools_list():
    names = [t.name for t in asyncio.run(build_server(repo=object()).list_tools())]
    assert names == list(TOOL_ORDER) and len(names) == 26


def test_every_alias_is_registered_but_hidden():
    from extensions.memory.verbs import ALIASES

    mcp = build_server(repo=object())
    registered = [t.name for t in mcp._tool_manager.list_tools()]
    assert sorted(registered) == sorted([*TOOL_ORDER, *ALIASES])
    assert ALIASES["index_projection_stats"] == "am admin index-stats"


def test_every_verb_has_cli_path():
    paths = [v.cli_path for v in VERBS]
    assert None not in paths and len(paths) == len(set(paths))


def test_aliases_unique():
    names = [v.mcp for v in VERBS if v.mcp] + [a for v in VERBS for a in v.aliases]
    assert len(names) == len(set(names))


def test_by_mcp_resolves_known_and_rejects_unknown():
    assert by_mcp("record_finding").id == "findings.record"
    try:
        by_mcp("nope")
    except KeyError:
        pass
    else:
        raise AssertionError("unknown MCP name resolved")


def test_arg_specs_follow_live_schema():
    assert [a.name for a in arg_specs("record_finding")] == [
        "investigation_id", "summary", "detail", "status", "workspace_id", "idempotency_key"]
    assert arg_specs("record_finding")[0] == ArgSpec("investigation_id", "string", True)


def test_tool_result_unwraps_structured_tuple():
    assert tool_result(([], {"ok": 1})) == {"ok": 1} and tool_result({"a": 1}) == {"a": 1}
