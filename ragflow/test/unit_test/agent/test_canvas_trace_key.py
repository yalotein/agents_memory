import json

from agent import canvas as canvas_module


def test_tool_trace_uses_canvas_id_for_chat_sessions(monkeypatch):
    stored = {}

    class RedisStub:
        def get(self, key):
            return stored.get(key)

        def set_obj(self, key, value, ttl):
            assert ttl == 600
            stored[key] = json.dumps(value).encode()

    monkeypatch.setattr(canvas_module, "REDIS_CONN", RedisStub())
    canvas = object.__new__(canvas_module.Canvas)
    canvas._id = "canvas-id"
    canvas.task_id = "session-id"
    canvas.message_id = "message-id"
    canvas.get_component_name = lambda component_id: component_id

    canvas.tool_use_callback("tool-node", "lookup", {"q": "safe"}, {"ok": True})

    expected_key = "canvas-id-message-id-logs"
    assert expected_key in stored
    assert "session-id-message-id-logs" not in stored
    assert json.loads(stored[expected_key]) == [
        {
            "component_id": "tool-node",
            "trace": [
                {
                    "path": "tool-node",
                    "tool_name": "lookup",
                    "arguments": {"q": "safe"},
                    "result": {"ok": True},
                    "elapsed_time": None,
                }
            ],
        }
    ]


def test_sensitive_canvas_values_are_redacted_in_traces_and_dsl_snapshots():
    canary = "R26_SECRET_CANARY_DO_NOT_PERSIST"
    payload = {
        "inputs": {"credential": {"api_key": canary, "label": "safe"}},
        "params": {
            "inputs": {
                "credential": {
                    "key": "credential",
                    "type": "object",
                    "optional": False,
                    "value": {"nested": {"api_key": canary}},
                }
            },
            "password": {"type": "string", "optional": False, "value": canary},
        },
    }

    sanitized = canvas_module.sanitize_sensitive_values(payload)

    assert canary not in json.dumps(sanitized)
    assert sanitized["inputs"]["credential"] == "<redacted>"
    assert sanitized["params"]["inputs"]["credential"]["type"] == "object"
    assert sanitized["params"]["inputs"]["credential"]["value"] == "<redacted>"
    assert sanitized["params"]["password"]["value"] == "<redacted>"


def test_tool_trace_redacts_secret_arguments_and_results(monkeypatch):
    stored = {}
    canary = "R26_SECRET_CANARY_DO_NOT_PERSIST"

    class RedisStub:
        def get(self, key):
            return stored.get(key)

        def set_obj(self, key, value, ttl):
            stored[key] = json.dumps(value).encode()

    monkeypatch.setattr(canvas_module, "REDIS_CONN", RedisStub())
    canvas = object.__new__(canvas_module.Canvas)
    canvas._id = "canvas-id"
    canvas.task_id = "session-id"
    canvas.message_id = "message-id"
    canvas.get_component_name = lambda component_id: component_id

    canvas.tool_use_callback("tool-node", "lookup", {"api_key": canary}, {"access_token": canary})

    payload = stored["canvas-id-message-id-logs"].decode()
    assert canary not in payload
    trace = json.loads(stored["canvas-id-message-id-logs"])[0]["trace"][0]
    assert trace["arguments"]["api_key"] == "<redacted>"
    assert trace["result"]["access_token"] == "<redacted>"
