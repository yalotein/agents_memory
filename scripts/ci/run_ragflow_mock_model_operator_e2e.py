"""Run real RAGFlow Canvas operators with a fake model.

This exercises production Canvas scheduling and component/tool dispatch without
provider credentials or database access. Optional ``--live-crawler`` makes one
read-only request to the designated HTTPBin test page through the production
Crawler tool. Live model/provider acceptance remains separate.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RAGFLOW = ROOT / "ragflow"
sys.path.insert(0, str(RAGFLOW))

from agent.canvas import Canvas
from agent.component import agent_with_tools, categorize, llm
from agent.tools import duckduckgo


def _node(
    name: str, params: dict[str, Any], downstream: list[str], upstream: list[str]
) -> dict[str, Any]:
    return {
        "obj": {"component_name": name, "params": params},
        "downstream": downstream,
        "upstream": upstream,
    }


class _FakeLLMBundle:
    def __init__(self, _tenant: str, config: dict[str, str], **_kwargs: Any) -> None:
        self.scenario = config["scenario"]
        self.max_length = 8192
        self.tool_session = None
        self.tool_specs = []

    def bind_tools(self, session: Any, specs: list[dict[str, Any]]) -> None:
        self.tool_session = session
        self.tool_specs = specs

    async def async_chat(
        self, _system: str, messages: list[dict[str, Any]], _conf: dict[str, Any], **_kwargs: Any
    ) -> str:
        if self.scenario == "llm":
            assert "alpha" in json.dumps(messages)
            return "LLM fixture response"
        if self.scenario == "rewrite":
            assert "Chinese" in _system
            assert "Alice founded Acme" in json.dumps(messages)
            assert "What about its fees?" in json.dumps(messages)
            return "Acme 的收费标准是什么？"
        if self.scenario == "categorize":
            assert "billing" in _system.lower()
            assert "invoice" in json.dumps(messages).lower()
            return "Billing"
        if self.scenario == "agent":
            assert self.tool_session is not None
            assert any(s["function"]["name"] == "duckduckgo_search_0" for s in self.tool_specs)
            result = await self.tool_session.tool_call_async(
                "duckduckgo_search_0", {"query": "local fixture query", "channel": "general"}
            )
            assert result == "local search fixture"
            return "Agent fixture response using local search"
        if self.scenario == "agent_crawler":
            assert self.tool_session is not None
            assert any(s["function"]["name"] == "web_crawler_0" for s in self.tool_specs)
            result = await self.tool_session.tool_call_async(
                "web_crawler_0", {"query": "https://httpbin.org/html"}
            )
            assert "Moby-Dick" in result
            return "Agent fixture response after crawling the HTTPBin test page"
        raise AssertionError(f"Unexpected fake model scenario: {self.scenario}")


def _patch_model(monkeypatch: Any) -> None:
    def resolve_model_type(_tenant: str, llm_id: str) -> list[str]:
        return ["chat"]

    def resolve_model_config(_tenant: str, _model_type: str, llm_id: str) -> dict[str, str]:
        return {"scenario": llm_id}

    for module in (llm, categorize, agent_with_tools):
        monkeypatch.setattr(module, "resolve_model_type", resolve_model_type, raising=False)
        monkeypatch.setattr(module, "resolve_model_config", resolve_model_config)
        monkeypatch.setattr(module, "LLMBundle", _FakeLLMBundle)


class _MonkeyPatch:
    def __init__(self) -> None:
        self.undo: list[tuple[Any, str, Any]] = []

    def setattr(self, target: Any, name: str, value: Any, raising: bool = True) -> None:
        old = getattr(target, name, None)
        if raising and not hasattr(target, name):
            raise AttributeError(name)
        self.undo.append((target, name, old))
        setattr(target, name, value)

    def restore(self) -> None:
        for target, name, old in reversed(self.undo):
            if old is None:
                delattr(target, name)
            else:
                setattr(target, name, old)


async def _run_llm() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["llm"], []),
            "llm": _node(
                "LLM",
                {
                    "llm_id": "llm",
                    "sys_prompt": "Answer clearly.",
                    "prompts": [{"role": "user", "content": "{sys.query}"}],
                    "cite": False,
                    "outputs": {"content": {"type": "string", "value": ""}},
                },
                ["assign"],
                ["begin"],
            ),
            "assign": _node(
                "VariableAssigner",
                {
                    "variables": [
                        {
                            "variable": "env.answer",
                            "operator": "overwrite",
                            "parameter": "llm@content",
                        }
                    ]
                },
                ["message"],
                ["llm"],
            ),
            "message": _node(
                "Message",
                {
                    "content": ["{env.answer}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["assign"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "alpha question",
            "sys.user_id": "qa-mock-model",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.answer": "",
        },
    }
    canvas = Canvas(json.dumps(dsl), tenant_id="qa-mock-model", task_id="qa-mock-llm")
    events = [event async for event in canvas.run()]
    result = canvas.get_component_obj("message").output("content")
    assert result == "LLM fixture response"
    assert any(e.get("event") == "workflow_finished" for e in events)
    return {"output": result, "finished": True}


async def _run_categorize() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["categorize"], []),
            "categorize": _node(
                "Categorize",
                {
                    "llm_id": "categorize",
                    "query": "sys.query",
                    "category_description": {
                        "Billing": {
                            "description": "Invoice and payment questions",
                            "examples": ["Where is my invoice?"],
                            "to": ["billing"],
                        },
                        "Support": {
                            "description": "Product help",
                            "examples": [],
                            "to": ["support"],
                        },
                    },
                    "outputs": {"category_name": {"type": "string", "value": ""}},
                },
                ["billing", "support"],
                ["begin"],
            ),
            "billing": _node(
                "Message",
                {
                    "content": ["billing route"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["categorize"],
            ),
            "support": _node(
                "Message",
                {
                    "content": ["support route"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["categorize"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "Where is my invoice?",
            "sys.user_id": "qa-mock-model",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
        },
    }
    canvas = Canvas(json.dumps(dsl), tenant_id="qa-mock-model", task_id="qa-mock-categorize")
    events = [event async for event in canvas.run()]
    comp = canvas.get_component_obj("categorize")
    finished = {
        e.get("data", {}).get("component_id") for e in events if e.get("event") == "node_finished"
    }
    assert comp.output("category_name") == "Billing"
    assert comp.output("_next") == ["billing"]
    assert "billing" in finished and "support" not in finished
    assert any(e.get("event") == "workflow_finished" for e in events)
    return {"category": comp.output("category_name"), "routed_to": comp.output("_next")}


async def _run_rewrite_question() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["rewrite"], []),
            "rewrite": _node(
                "RewriteQuestion",
                {
                    "llm_id": "rewrite",
                    "language": "Chinese",
                    "message_history_window_size": 6,
                    "max_retries": 0,
                    "outputs": {"content": {"type": "string", "value": ""}},
                },
                [],
                ["begin"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "What about its fees?",
            "sys.user_id": "qa-mock-model",
            "sys.conversation_turns": 2,
            "sys.files": [],
            "sys.history": [],
        },
    }
    canvas = Canvas(json.dumps(dsl), tenant_id="qa-mock-model", task_id="qa-mock-rewrite")
    canvas.history = [
        ("user", "Who founded Acme?"),
        ("assistant", "Alice founded Acme."),
        ("user", "What about its fees?"),
    ]
    events = [event async for event in canvas.run()]
    component = canvas.get_component_obj("rewrite")
    assert component.output("content") == "Acme 的收费标准是什么？"
    assert any(event.get("event") == "workflow_finished" for event in events)
    return {"rewritten_query": component.output("content"), "workflow_finished": True}


async def _run_agent_tool() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["agent"], []),
            "agent": _node(
                "Agent",
                {
                    "llm_id": "agent",
                    "sys_prompt": "Use configured tools when useful.",
                    "prompts": [{"role": "user", "content": "{sys.query}"}],
                    "cite": False,
                    "max_rounds": 2,
                    "tools": [
                        {"component_name": "DuckDuckGo", "name": "search", "params": {"top_n": 1}}
                    ],
                    "mcp": [],
                    "outputs": {"content": {"type": "string", "value": ""}},
                },
                ["assign"],
                ["begin"],
            ),
            "assign": _node(
                "VariableAssigner",
                {
                    "variables": [
                        {
                            "variable": "env.answer",
                            "operator": "overwrite",
                            "parameter": "agent@content",
                        }
                    ]
                },
                ["message"],
                ["agent"],
            ),
            "message": _node(
                "Message",
                {
                    "content": ["{env.answer}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["assign"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "Find a local fixture",
            "sys.user_id": "qa-mock-model",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.answer": "",
        },
    }
    canvas = Canvas(json.dumps(dsl), tenant_id="qa-mock-model", task_id="qa-mock-agent")
    events = [event async for event in canvas.run()]
    result = canvas.get_component_obj("message").output("content")
    assert result == "Agent fixture response using local search"
    assert any(e.get("event") == "workflow_finished" for e in events)
    return {"output": result, "workflow_finished": True}


async def _run_agent_crawler() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["agent"], []),
            "agent": _node(
                "Agent",
                {
                    "llm_id": "agent_crawler",
                    "sys_prompt": "Use the configured crawler tool when asked to inspect a page.",
                    "prompts": [{"role": "user", "content": "Read the HTTPBin test page."}],
                    "cite": False,
                    "max_rounds": 2,
                    "tools": [
                        {
                            "component_name": "Crawler",
                            "name": "crawler",
                            "params": {"extract_type": "markdown"},
                        }
                    ],
                    "mcp": [],
                    "outputs": {"content": {"type": "string", "value": ""}},
                },
                ["assign"],
                ["begin"],
            ),
            "assign": _node(
                "VariableAssigner",
                {
                    "variables": [
                        {
                            "variable": "env.answer",
                            "operator": "overwrite",
                            "parameter": "agent@content",
                        }
                    ]
                },
                ["message"],
                ["agent"],
            ),
            "message": _node(
                "Message",
                {
                    "content": ["{env.answer}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["assign"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "Read the HTTPBin test page.",
            "sys.user_id": "qa-mock-crawler",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.answer": "",
        },
    }
    canvas = Canvas(json.dumps(dsl), tenant_id="qa-mock-crawler", task_id="qa-mock-agent-crawler")
    events = [event async for event in canvas.run()]
    result = canvas.get_component_obj("message").output("content")
    assert result == "Agent fixture response after crawling the HTTPBin test page"
    assert any(event.get("event") == "workflow_finished" for event in events)
    return {"output": result, "workflow_finished": True}


async def _run(*, live_crawler: bool = False) -> dict[str, Any]:
    monkeypatch = _MonkeyPatch()
    monkeypatch.setattr(Canvas, "is_canceled", lambda _self: False)
    tool_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        Canvas,
        "tool_use_callback",
        lambda _self, agent_id, name, arguments, result, elapsed_time=None: tool_calls.append(
            {"agent_id": agent_id, "name": name, "arguments": arguments, "result": result}
        ),
    )
    _patch_model(monkeypatch)

    def fake_search(self: Any, **kwargs: Any) -> str:
        assert kwargs.get("query") == "local fixture query"
        return "local search fixture"

    monkeypatch.setattr(duckduckgo.DuckDuckGo, "_invoke", fake_search)
    try:
        llm_result = await _run_llm()
        rewrite_result = await _run_rewrite_question()
        categorize_result = await _run_categorize()
        agent_result = await _run_agent_tool()
        crawler_result = await _run_agent_crawler() if live_crawler else None
        assert len(tool_calls) == (2 if live_crawler else 1)
        assert tool_calls[0]["name"] == "duckduckgo_search_0"
        assert tool_calls[0]["result"] == "local search fixture"
        result = {
            "status": "PASS",
            "provider_calls": 0,
            "redis_cancellation_lookup": "bypassed",
            "components": {
                "LLM": llm_result,
                "RewriteQuestion": rewrite_result,
                "Categorize": categorize_result,
                "Agent": {**agent_result, "tool_calls": tool_calls},
            },
        }
        if live_crawler:
            assert len(tool_calls) == 2
            crawler_call = tool_calls[1]
            assert crawler_call["name"] == "web_crawler_0"
            assert "Moby-Dick" in crawler_call["result"]
            result["components"]["Agent"]["tool_calls"] = [
                tool_calls[0],
                {
                    "name": crawler_call["name"],
                    "arguments": crawler_call["arguments"],
                    "result_characters": len(crawler_call["result"]),
                    "result_contains_test_page_marker": True,
                },
            ]
            result["components"]["AgentCrawler"] = {
                **crawler_result,
                "tool_calls": 1,
                "external_page_requests": 1,
                "result_contains_test_page_marker": True,
                "result_characters": len(crawler_call["result"]),
            }
        return result
    finally:
        monkeypatch.restore()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live-crawler",
        action="store_true",
        help="run one real HTTPBin Crawler tool call inside the production Agent Canvas",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(_run(live_crawler=args.live_crawler)), ensure_ascii=False, sort_keys=True
        )
    )
