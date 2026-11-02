"""Run real, provider-free RAGFlow Canvas operator workflows.

Requires the locked RAGFlow Python runtime. Imports the production Canvas and
component registry, exercises deterministic operators, and bypasses only the
Redis-backed cancellation lookup. It makes no model/provider call and does not
persist data.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RAGFLOW = ROOT / "ragflow"
sys.path.insert(0, str(RAGFLOW))

from agent.canvas import Canvas


def _node(
    name: str, params: dict[str, Any], downstream: list[str], upstream: list[str]
) -> dict[str, Any]:
    return {
        "obj": {"component_name": name, "params": params},
        "downstream": downstream,
        "upstream": upstream,
    }


def _workflow_dsl() -> dict[str, Any]:
    return {
        "components": {
            "begin": _node("Begin", {}, ["assign", "split"], []),
            "assign": _node(
                "VariableAssigner",
                {"variables": [{"variable": "env.counter", "operator": "+=", "parameter": 2}]},
                ["rows"],
                ["begin"],
            ),
            "split": _node(
                "StringTransform",
                {
                    "method": "split",
                    "split_ref": "sys.query",
                    "delimiters": [","],
                    "outputs": {"result": {"value": [], "type": "array<string>"}},
                },
                ["message"],
                ["begin"],
            ),
            "rows": _node(
                "ListOperations",
                {
                    "query": "env.sample_rows",
                    "operations": "sort",
                    "sort_by": "score",
                    "sort_method": "desc",
                },
                ["select"],
                ["assign"],
            ),
            "select": _node(
                "DataOperations",
                {
                    "query": ["rows@result"],
                    "operations": "select_keys",
                    "select_keys": ["name", "score"],
                },
                ["aggregate"],
                ["rows"],
            ),
            "aggregate": _node(
                "VariableAggregator",
                {"groups": [{"group_name": "top_rows", "variables": [{"value": "select@result"}]}]},
                ["switch"],
                ["select"],
            ),
            "switch": _node(
                "Switch",
                {
                    "conditions": [
                        {
                            "logical_operator": "and",
                            "items": [
                                {"cpn_id": "sys.query", "operator": "contains", "value": "gamma"}
                            ],
                            "to": ["message"],
                        }
                    ],
                    "end_cpn_ids": ["fallback"],
                },
                ["message", "fallback"],
                ["aggregate"],
            ),
            "message": _node(
                "Message",
                {
                    "content": [
                        "Split result: {split@result}; counter={env.counter}; top={aggregate@top_rows}"
                    ],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["split", "switch"],
            ),
            "fallback": _node(
                "Message",
                {
                    "content": ["Unexpected fallback"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["switch"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-operator-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.counter": 40,
            "env.sample_rows": [
                {"name": "Beta", "score": 0.88, "omit": "x"},
                {"name": "Alpha", "score": 0.95, "omit": "y"},
                {"name": "Gamma", "score": 0.76, "omit": "z"},
            ],
        },
    }


def _child_node(
    name: str,
    params: dict[str, Any],
    downstream: list[str],
    upstream: list[str],
    parent_id: str,
) -> dict[str, Any]:
    node = _node(name, params, downstream, upstream)
    node["parent_id"] = parent_id
    return node


async def _run_iteration() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["iteration"], []),
            "iteration": _node(
                "Iteration",
                {
                    "items_ref": "env.items",
                    "outputs": {
                        "collected": {
                            "value": [],
                            "type": "Array<string>",
                            "ref": "transform@result",
                        }
                    },
                },
                ["message"],
                ["begin"],
            ),
            "item": _child_node("IterationItem", {}, ["transform"], [], "iteration"),
            "transform": _child_node(
                "StringTransform",
                {
                    "method": "merge",
                    "script": "{item@index}:{item@item}",
                    "delimiters": [":"],
                    "outputs": {"result": {"value": "", "type": "string"}},
                },
                [],
                ["item"],
                "iteration",
            ),
            "message": _node(
                "Message",
                {
                    "content": ["Collected: {iteration@collected}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["iteration"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-iteration-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.items": ["red", "blue", "green"],
        },
    }
    canvas = Canvas(
        json.dumps(dsl, ensure_ascii=False),
        tenant_id="qa-iteration-smoke",
        task_id="qa-iteration-smoke",
    )
    events = [event async for event in canvas.run()]
    expected = ["0:red", "1:blue", "2:green"]
    collected = canvas.get_component_obj("iteration").output("collected")
    transform_runs = sum(
        event.get("event") == "node_started"
        and event.get("data", {}).get("component_id") == "transform"
        for event in events
    )
    message = canvas.get_component_obj("message").output("content")
    expected_message = 'Collected: ["0:red", "1:blue", "2:green"]'
    if collected != expected or transform_runs != len(expected) or message != expected_message:
        raise AssertionError(
            f"Iteration workflow mismatch: collected={collected!r}, runs={transform_runs}, message={message!r}"
        )
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError("Iteration Canvas emitted workflow_failed")
    return {"items": collected, "child_runs": transform_runs, "message": message}


async def _run_user_fillup() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["UserFillUp:1"], []),
            "UserFillUp:1": _node(
                "UserFillUp",
                {"inputs": {"answer": {"type": "line", "value": None}}, "enable_tips": False},
                ["message"],
                ["begin"],
            ),
            "message": _node(
                "Message",
                {
                    "content": ["Accepted: {UserFillUp:1@answer}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["UserFillUp:1"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-user-fillup-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
        },
    }
    canvas = Canvas(
        json.dumps(dsl, ensure_ascii=False),
        tenant_id="qa-user-fillup-smoke",
        task_id="qa-user-fillup-smoke",
    )
    waiting_events = [event async for event in canvas.run()]
    waiting = next((event for event in waiting_events if event.get("event") == "user_inputs"), None)
    if not waiting or "answer" not in waiting.get("data", {}).get("inputs", {}):
        raise AssertionError(f"UserFillUp did not request its required input: {waiting_events!r}")
    resumed_events = [
        event async for event in canvas.run(inputs={"answer": {"value": "confirmed"}})
    ]
    result = canvas.get_component_obj("message").output("content")
    if result != "Accepted: confirmed" or not any(
        event.get("event") == "workflow_finished" for event in resumed_events
    ):
        raise AssertionError(f"UserFillUp resume mismatch: {result!r}, {resumed_events!r}")
    return {"prompted_for_required_input": True, "resumed_output": result}


async def _run_loop() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["loop"], []),
            "loop": _node(
                "Loop",
                {
                    "loop_variables": [],
                    "loop_termination_condition": [
                        {
                            "variable": "env.counter",
                            "operator": "≥",
                            "input_mode": "constant",
                            "value": 3,
                        }
                    ],
                    "maximum_loop_count": 5,
                },
                ["done"],
                ["begin"],
            ),
            "loop_item": _child_node("LoopItem", {}, ["increment"], [], "loop"),
            "increment": _child_node(
                "VariableAssigner",
                {"variables": [{"variable": "env.counter", "operator": "+=", "parameter": 1}]},
                [],
                ["loop_item"],
                "loop",
            ),
            "done": _node(
                "Message",
                {
                    "content": ["Loop count: {env.counter}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["loop"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-loop-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.counter": 0,
        },
    }
    canvas = Canvas(
        json.dumps(dsl, ensure_ascii=False),
        tenant_id="qa-loop-smoke",
        task_id="qa-loop-smoke",
    )
    events = [event async for event in canvas.run()]
    result = canvas.globals["env.counter"]
    message = canvas.get_component_obj("done").output("content")
    loop_runs = sum(
        event.get("event") == "node_started"
        and event.get("data", {}).get("component_id") == "loop_item"
        for event in events
    )
    if result != 3 or loop_runs != 4 or message != "Loop count: 3":
        raise AssertionError(
            f"Loop workflow mismatch: counter={result!r}, iterations={loop_runs}, message={message!r}, events={events!r}"
        )
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError("Loop Canvas emitted workflow_failed")
    return {"iterations": loop_runs, "counter": result, "message": message}


async def _run_exit_loop() -> dict[str, Any]:
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["loop"], []),
            "loop": _node(
                "Loop",
                {
                    "loop_variables": [],
                    "loop_termination_condition": [
                        {
                            "variable": "env.counter",
                            "operator": ">",
                            "input_mode": "constant",
                            "value": 10,
                        }
                    ],
                    "maximum_loop_count": 5,
                },
                ["done"],
                ["begin"],
            ),
            "loop_item": _child_node("LoopItem", {}, ["exit"], [], "loop"),
            "exit": _child_node("ExitLoop", {}, [], ["loop_item"], "loop"),
            "done": _node(
                "Message",
                {
                    "content": ["Exited loop at {env.counter}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["loop"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-exit-loop-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.counter": 0,
        },
    }
    canvas = Canvas(
        json.dumps(dsl, ensure_ascii=False),
        tenant_id="qa-exit-loop-smoke",
        task_id="qa-exit-loop-smoke",
    )
    events = [event async for event in canvas.run()]
    message = canvas.get_component_obj("done").output("content")
    finished = {
        event.get("data", {}).get("component_id")
        for event in events
        if event.get("event") == "node_finished"
    }
    if message != "Exited loop at 0" or "exit" not in finished or "done" not in finished:
        raise AssertionError(
            f"ExitLoop workflow mismatch: message={message!r}, finished={finished!r}"
        )
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError("ExitLoop Canvas emitted workflow_failed")
    return {"exit_node_finished": True, "message": message}


async def _run_excel_transform() -> dict[str, Any]:
    rows = [
        {"product": "notebook", "quantity": 2, "unit_price": 3.5},
        {"product": "pen", "quantity": 5, "unit_price": 1.25},
    ]
    dsl = {
        "components": {
            "begin": _node("Begin", {}, ["excel"], []),
            "excel": _node(
                "ExcelProcessor",
                {"operation": "transform", "transform_data": "env.rows"},
                ["message"],
                ["begin"],
            ),
            "message": _node(
                "Message",
                {
                    "content": ["Rows: {excel@data}; summary: {excel@summary}"],
                    "stream": False,
                    "memory_ids": [],
                    "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                },
                [],
                ["excel"],
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-excel-processor-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
            "env.rows": rows,
        },
    }
    canvas = Canvas(
        json.dumps(dsl, ensure_ascii=False),
        tenant_id="qa-excel-processor-smoke",
        task_id="qa-excel-processor-smoke",
    )
    events = [event async for event in canvas.run()]
    processor = canvas.get_component_obj("excel")
    expected = rows
    if processor.output("data") != expected:
        raise AssertionError(f"ExcelProcessor transform mismatch: {processor.output('data')!r}")
    if "product" not in processor.output("markdown") or "notebook" not in processor.output(
        "markdown"
    ):
        raise AssertionError(f"ExcelProcessor markdown mismatch: {processor.output('markdown')!r}")
    if not any(event.get("event") == "workflow_finished" for event in events):
        raise AssertionError("ExcelProcessor workflow did not finish")
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError("ExcelProcessor Canvas emitted workflow_failed")
    return {"rows": processor.output("data"), "markdown_contains_fixture": True}


async def _run() -> dict[str, Any]:
    # This avoids Redis/network access while retaining the production Canvas,
    # scheduler, component constructors, checks, invoke path, and outputs.
    Canvas.is_canceled = lambda _self: False
    canvas = Canvas(
        json.dumps(_workflow_dsl(), ensure_ascii=False),
        tenant_id="qa-operator-smoke",
        task_id="qa-deterministic-operator-smoke",
    )
    events = [event async for event in canvas.run(query="alpha,beta,gamma")]
    split = canvas.get_component_obj("split")
    rows = canvas.get_component_obj("rows")
    selected = canvas.get_component_obj("select")
    aggregate = canvas.get_component_obj("aggregate")
    message = canvas.get_component_obj("message")
    split_result = split.output("result")
    message_result = message.output("content")
    expected_rows = [
        {"name": "Alpha", "score": 0.95, "omit": "y"},
        {"name": "Beta", "score": 0.88, "omit": "x"},
        {"name": "Gamma", "score": 0.76, "omit": "z"},
    ]
    expected_selected = [{"name": row["name"], "score": row["score"]} for row in expected_rows]
    expected_aggregate = expected_selected
    expected_message = 'Split result: ["alpha", "beta", "gamma"]; counter=42; top=[{"name": "Alpha", "score": 0.95}, {"name": "Beta", "score": 0.88}, {"name": "Gamma", "score": 0.76}]'
    if split_result != ["alpha", "beta", "gamma"]:
        raise AssertionError(f"StringTransform result mismatch: {split_result!r}")
    if rows.output("result") != expected_rows:
        raise AssertionError(f"ListOperations result mismatch: {rows.output('result')!r}")
    if selected.output("result") != expected_selected:
        raise AssertionError(f"DataOperations result mismatch: {selected.output('result')!r}")
    if aggregate.output("top_rows") != expected_aggregate:
        raise AssertionError(
            f"VariableAggregator result mismatch: {aggregate.output('top_rows')!r}"
        )
    if canvas.globals["env.counter"] != 42:
        raise AssertionError(f"VariableAssigner result mismatch: {canvas.globals['env.counter']!r}")
    if message_result != expected_message:
        raise AssertionError(f"Message result mismatch: {message_result!r}")
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError("Canvas emitted workflow_failed")
    finished = {
        event.get("data", {}).get("component_id")
        for event in events
        if event.get("event") == "node_finished"
    }
    expected_nodes = {
        "begin",
        "assign",
        "split",
        "rows",
        "select",
        "aggregate",
        "switch",
        "message",
    }
    if not expected_nodes.issubset(finished) or "fallback" in finished:
        raise AssertionError(f"Canvas did not finish all expected nodes: {finished!r}")
    iteration = await _run_iteration()
    user_fillup = await _run_user_fillup()
    loop = await _run_loop()
    exit_loop = await _run_exit_loop()
    excel = await _run_excel_transform()
    return {
        "status": "PASS",
        "components": {
            "Begin": "executed",
            "StringTransform": split_result,
            "VariableAssigner": canvas.globals["env.counter"],
            "ListOperations": rows.output("result"),
            "DataOperations": selected.output("result"),
            "VariableAggregator": aggregate.output("top_rows"),
            "Switch": "message branch",
            "Message": message_result,
            "Iteration": iteration,
            "IterationItem": iteration["items"],
            "UserFillUp": user_fillup,
            "Loop": loop,
            "LoopItem": loop["iterations"],
            "ExitLoop": exit_loop,
            "ExcelProcessor": excel,
        },
        "events": [event.get("event") for event in events],
        "redis_cancellation_lookup": "bypassed",
        "provider_calls": 0,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, sort_keys=True))
