"""Exercise the production Browser Canvas operator with a fake local model.

By default, use a loopback HTML fixture. ``--live-httpbin`` instead navigates
real Chromium to the designated public HTTPBin test page; the model boundary
remains a local OpenAI-compatible mock.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

ROOT = Path(__file__).resolve().parents[2]
RAGFLOW = ROOT / "ragflow"
sys.path.insert(0, str(RAGFLOW))

from agent.canvas import Canvas
from agent.component import browser as browser_component


class _FixtureHandler(BaseHTTPRequestHandler):
    actions: ClassVar[list[str]] = []
    fixture_url: ClassVar[str] = ""
    fixture_hits: ClassVar[int] = 0
    requests: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/fixture":
            type(self).fixture_hits += 1
            body = (
                b"<!doctype html><html><head><title>QA fixture</title></head>"
                b"<body><main>Browser local fixture verified</main></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        size = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(size) or b"{}")
        assert request.get("model") == "qa-browser-model"
        type(self).requests.append(request)
        if not type(self).actions:
            self.send_error(500, "unexpected extra model request")
            return
        content = type(self).actions.pop(0)
        payload = {
            "id": "chatcmpl-qa-browser",
            "object": "chat.completion",
            "created": 1,
            "model": "qa-browser-model",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _node(
    name: str, params: dict[str, Any], downstream: list[str], upstream: list[str]
) -> dict[str, Any]:
    return {
        "obj": {"component_name": name, "params": params},
        "downstream": downstream,
        "upstream": upstream,
    }


async def _run(*, live_httpbin: bool = False) -> dict[str, Any]:
    _FixtureHandler.fixture_hits = 0
    telemetry_names = ("ANONYMIZED_TELEMETRY", "BROWSER_USE_CLOUD_SYNC")
    old_telemetry_env = {name: os.environ.get(name) for name in telemetry_names}
    os.environ["ANONYMIZED_TELEMETRY"] = "false"
    os.environ["BROWSER_USE_CLOUD_SYNC"] = "false"
    page_server = None
    page_thread = None
    if live_httpbin:
        page_url = "https://httpbin.org/html"
        expected_output = "Browser HTTPBin test page verified"
        task = (
            "Visit the HTTPBin test page, inspect its main text, and return the Moby-Dick marker."
        )
    else:
        page_server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
        page_thread = threading.Thread(target=page_server.serve_forever, daemon=True)
        page_thread.start()
        page_url = f"http://127.0.0.1:{page_server.server_port}/fixture"
        expected_output = "Browser local fixture verified"
        task = "Visit the local fixture and return its main text."

    provider_handler = type(
        "_ProviderHandler",
        (_FixtureHandler,),
        {
            "actions": [
                json.dumps(
                    {
                        "thinking": "Open the requested test page",
                        "evaluation_previous_goal": "Not visited",
                        "memory": "Navigate to the explicit test URL",
                        "next_goal": "Navigate",
                        "action": [{"navigate": {"url": page_url}}],
                    }
                ),
                json.dumps(
                    {
                        "thinking": "The test page is open",
                        "evaluation_previous_goal": "Page loaded",
                        "memory": "Read its main text",
                        "next_goal": "Return result",
                        "action": [{"done": {"text": expected_output, "success": True}}],
                    }
                ),
                json.dumps(
                    {
                        "reasoning": "The requested test page was visited and its main text was returned.",
                        "verdict": True,
                        "failure_reason": "",
                        "impossible_task": False,
                        "reached_captcha": False,
                    }
                ),
            ],
            "fixture_url": page_url,
            "fixture_hits": 0,
            "requests": [],
        },
    )
    provider_server = ThreadingHTTPServer(("127.0.0.1", 0), provider_handler)
    provider_thread = threading.Thread(target=provider_server.serve_forever, daemon=True)
    provider_thread.start()
    provider_url = f"http://127.0.0.1:{provider_server.server_port}/v1"

    old_cancel = Canvas.is_canceled
    old_resolve_type = browser_component.resolve_model_type
    old_resolve_config = browser_component.resolve_model_config
    old_root = browser_component.FileService.get_root_folder
    old_save_downloads = browser_component.Browser._save_downloads
    Canvas.is_canceled = lambda _self: False
    browser_component.resolve_model_type = lambda _tenant, _llm_id: ["chat"]
    browser_component.resolve_model_config = lambda _tenant, _kind, _llm_id: {
        "model_name": "qa-browser-model",
        "api_key": "local-only",
        "base_url": provider_url,
    }
    browser_component.FileService.get_root_folder = lambda _tenant: {"id": "qa-root"}
    browser_component.Browser._save_downloads = lambda _self, _dir, _parent: []

    try:
        dsl = {
            "components": {
                "begin": _node("Begin", {}, ["browser"], []),
                "browser": _node(
                    "Browser",
                    {
                        "llm_id": "qa-browser-model",
                        "prompts": task,
                        "headless": True,
                        "chromium_sandbox": False,
                        "enable_default_extensions": False,
                        "persist_session": False,
                        "max_steps": 3,
                        "upload_sources": [],
                        "outputs": {
                            "content": {"type": "string", "value": ""},
                            "downloaded_files": {"type": "Array<Object>", "value": []},
                        },
                    },
                    ["message"],
                    ["begin"],
                ),
                "message": _node(
                    "Message",
                    {
                        "content": ["{browser@content}"],
                        "stream": False,
                        "memory_ids": [],
                        "outputs": {"content": {"type": "str"}, "downloads": {"type": "list"}},
                    },
                    [],
                    ["browser"],
                ),
            },
            "history": [],
            "retrieval": [],
            "memory": [],
            "path": [],
            "globals": {
                "sys.query": "",
                "sys.user_id": "qa-browser-local",
                "sys.conversation_turns": 0,
                "sys.files": [],
                "sys.history": [],
            },
        }
        canvas = Canvas(
            json.dumps(dsl), tenant_id="qa-browser-local", task_id="qa-browser-local-e2e"
        )
        events = [event async for event in canvas.run()]
        component = canvas.get_component_obj("browser")
        output = component.output("content")
        assert output == expected_output, output
        assert not provider_handler.actions, (
            "Browser did not consume all scripted local model responses"
        )
        assert len(provider_handler.requests) == 3, (
            "Browser did not issue all scripted model requests"
        )
        if live_httpbin:
            observed = json.dumps(provider_handler.requests[1], ensure_ascii=False)
            assert page_url in observed, (
                "browser-use model context did not include the live page URL"
            )
            assert "Moby-Dick" in observed, "browser-use model context omitted the live page text"
        else:
            assert _FixtureHandler.fixture_hits > 0, (
                "real Chromium did not request the local fixture page"
            )
        from browser_use.telemetry.service import ProductTelemetry

        assert ProductTelemetry()._posthog_client is None, (
            "browser-use telemetry must stay disabled"
        )
        assert any(event.get("event") == "workflow_finished" for event in events)
        assert not any(event.get("event") == "workflow_failed" for event in events)
        return {
            "status": "PASS",
            "output": output,
            "model_requests": 3,
            "loopback_page_requests": _FixtureHandler.fixture_hits,
            "external_page_requests": 1 if live_httpbin else 0,
            "application_http_targets": "HTTPBin test page via browser; mock provider loopback"
            if live_httpbin
            else "loopback only",
            "network_egress_capture": False,
            "telemetry_enabled": False,
        }
    finally:
        Canvas.is_canceled = old_cancel
        browser_component.resolve_model_type = old_resolve_type
        browser_component.resolve_model_config = old_resolve_config
        browser_component.FileService.get_root_folder = old_root
        browser_component.Browser._save_downloads = old_save_downloads
        provider_server.shutdown()
        if page_server is not None:
            page_server.shutdown()
        provider_server.server_close()
        if page_server is not None:
            page_server.server_close()
        provider_thread.join(timeout=2)
        if page_thread is not None:
            page_thread.join(timeout=2)
        for name, value in old_telemetry_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live-httpbin",
        action="store_true",
        help="navigate Chromium to the public HTTPBin test page using the local fake model",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(_run(live_httpbin=args.live_httpbin)), ensure_ascii=False, sort_keys=True
        )
    )
