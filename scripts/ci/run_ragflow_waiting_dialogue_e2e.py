"""Exercise the Await Response pause/resume path with the production Canvas."""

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


async def _run() -> dict[str, Any]:
    canvas = Canvas(
        json.dumps(
            {
                "components": {
                    "begin": _node("Begin", {}, ["await"], []),
                    "await": _node(
                        "WaitingDialogue",
                        {
                            "enable_tips": True,
                            "tips": "Please confirm the plan.",
                            "inputs": {
                                "answer": {
                                    "type": "line",
                                    "name": "Answer",
                                    "value": None,
                                    "optional": False,
                                    "options": [],
                                }
                            },
                        },
                        ["message"],
                        ["begin"],
                    ),
                    "message": _node(
                        "Message",
                        {
                            "content": ["Confirmation: {await@answer}"],
                            "stream": False,
                            "memory_ids": [],
                            "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                        },
                        [],
                        ["await"],
                    ),
                },
                "history": [],
                "retrieval": [],
                "memory": [],
                "path": [],
                "globals": {
                    "sys.query": "Review deployment plan",
                    "sys.user_id": "qa-waiting-dialogue",
                    "sys.conversation_turns": 0,
                    "sys.files": [],
                    "sys.history": [],
                },
            }
        ),
        tenant_id="qa-waiting-dialogue",
        task_id="qa-waiting-dialogue",
    )
    canvas.is_canceled = lambda: False

    first_events = [event async for event in canvas.run(query="Review deployment plan")]
    user_input_events = [event for event in first_events if event.get("event") == "user_inputs"]
    assert len(user_input_events) == 1
    assert "answer" in user_input_events[0]["data"]["inputs"]
    assert not any(event.get("event") == "workflow_finished" for event in first_events)
    assert canvas.path[0] == "await"

    resumed_events = [
        event
        async for event in canvas.run(
            inputs={"answer": {"value": "Approved"}},
            query="Approved",
        )
    ]
    assert any(event.get("event") == "workflow_finished" for event in resumed_events)
    result = canvas.get_component_obj("message").output("content")
    assert result == "Confirmation: Approved"
    return {
        "status": "PASS",
        "pause_event": "user_inputs",
        "submitted_value": "Approved",
        "final_message": result,
        "workflow_resumed": True,
        "external_service_calls": 0,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, sort_keys=True))
