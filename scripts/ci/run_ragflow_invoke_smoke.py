"""Exercise RAGFlow's real Invoke Canvas component against public HTTPBin."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

os.environ.setdefault("COMPONENT_EXEC_TIMEOUT", "15")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ragflow"))

from agent.canvas import Canvas


async def _run_case(method: str, endpoint: str, datatype: str, field: str) -> dict[str, Any]:
    marker = f"agents-memory-invoke-{method.lower()}-smoke"
    dsl = {
        "components": {
            "begin": {
                "obj": {"component_name": "Begin", "params": {}},
                "downstream": ["invoke"],
                "upstream": [],
            },
            "invoke": {
                "obj": {
                    "component_name": "Invoke",
                    "params": {
                        "url": f"https://httpbin.org/{endpoint}",
                        "method": method,
                        "variables": [{"key": "probe", "value": marker}],
                        "timeout": 8,
                        "max_retries": 0,
                        "delay_after_error": 0,
                        "headers": "",
                        "proxy": "",
                        "datatype": datatype,
                        "clean_html": False,
                        "outputs": {"result": {"value": "", "type": "string"}},
                    },
                },
                "downstream": [],
                "upstream": ["begin"],
            },
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "qa-invoke-smoke",
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
        },
    }
    task_id = f"qa-invoke-{method.lower()}-smoke"
    canvas = Canvas(json.dumps(dsl), tenant_id="qa-invoke-smoke", task_id=task_id)
    events = [event async for event in canvas.run()]
    result = canvas.get_component_obj("invoke").output("result")
    if not isinstance(result, str) or not result:
        raise AssertionError(f"Invoke returned no response text: {result!r}")
    payload = json.loads(result)
    if urlparse(payload.get("url", "")).netloc != "httpbin.org":
        raise AssertionError(f"Unexpected endpoint echoed by HTTPBin: {payload.get('url')!r}")
    expected_location = payload.get(field)
    if not isinstance(expected_location, dict) or expected_location.get("probe") != marker:
        raise AssertionError(f"Invoke {field} payload not echoed: {expected_location!r}")
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError("Canvas emitted workflow_failed")
    if not any(event.get("event") == "workflow_finished" for event in events):
        raise AssertionError("Canvas workflow did not finish")
    component = canvas.get_component_obj("invoke")
    if not component._pinned_hostname or not component._pinned_ip:
        raise AssertionError("Invoke did not retain the validated DNS pin")
    return {
        "status": "PASS",
        "method": method.upper(),
        "payload_mode": "query" if method.lower() == "get" else datatype,
        "httpbin_response_received": True,
        "payload_echo_matches": True,
        "ssrf_hostname_pinned": component._pinned_hostname,
        "ssrf_ip_pinned": component._pinned_ip,
        "credential_headers": "none",
        "external_http_requests": 1,
    }


async def _run() -> dict[str, Any]:
    # Public echo endpoints receive only fixed, non-sensitive QA markers.
    Canvas.is_canceled = lambda _self: False
    cases = [
        await _run_case("get", "get", "json", "args"),
        await _run_case("post", "post", "json", "json"),
        await _run_case("put", "put", "formdata", "form"),
    ]
    return {
        "status": "PASS",
        "cases": cases,
        "external_http_requests": len(cases),
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, sort_keys=True))
