"""P11-8: the gateway shows Postgres dataset names inside RAGFlow and opens any visible dataset.

Sessions and tenant rows live in the real QA Postgres; RAGFlow and the platform are the recording
MockTransport from ``conftest.py`` (``g.on(path, fn)`` answers one path of either)."""

from __future__ import annotations

import json

import httpx
import pytest

ORIGIN = {"Origin": "http://testserver"}
ORIGIN_WB = {**ORIGIN, "X-AM-Workbench": "1"}
DATASETS = [
    {"dataset_id": "ds-a", "name": None, "is_default": True},
    {"dataset_id": "ds-a2", "name": "Contracts", "is_default": False},
]
RAGFLOW_LIST = {
    "code": 0,
    "data": [
        {"id": "ds-a", "name": "agent-memory::team_a"},
        {"id": "ds-a2", "name": "agent-memory::team_a::ds::0123456789ab"},
        {"id": "ds-x", "name": "opaque"},
    ],
}


def _response(payload, status: int = 200) -> httpx.Response:
    # An unread stream: the gateway forwards with aiter_raw(), which a pre-read body refuses.
    return httpx.Response(
        status,
        headers={"content-type": "application/json"},
        stream=httpx.ByteStream(json.dumps(payload).encode()),
    )


def _reply(payload, status: int = 200):
    return lambda g, request: _response(payload, status)


def _list_documents(g, request):
    wanted = json.loads(request.content).get("dataset_id", "ds-a")
    if wanted not in {"ds-a", "ds-a2"}:
        return _response({"error": {"code": "NOT_FOUND", "details": {"object": "dataset"}}}, 404)
    return _response({"workspace_id": "team_a", "dataset_id": wanted, "documents": []})


@pytest.fixture
def named(entered):
    entered.on(
        "/am/v1/workspaces/team_a/datasets",
        _reply({"workspace_id": "team_a", "datasets": DATASETS}),
    )
    entered.on("/am/v1/tools/list_documents", _list_documents)
    entered.on("/api/v1/datasets", _reply(RAGFLOW_LIST))
    entered.on(
        "/api/v1/datasets/ds-a2",
        _reply({"code": 0, "data": {"id": "ds-a2", "name": "agent-memory::x"}}),
    )
    return entered


def test_list_shows_postgres_names(named):
    assert [d["name"] for d in named.client.get("/api/v1/datasets").json()["data"]] == [
        "General",
        "Contracts",
        "opaque",
    ]
    named.client.cookies.set("am_ui_language", "zh")
    assert named.client.get("/api/v1/datasets").json()["data"][0]["name"] == "通用"


def test_names_fetched_per_response(named):
    named.client.get("/api/v1/datasets")
    named.client.get("/api/v1/datasets")
    assert sum(c.url.path == "/am/v1/workspaces/team_a/datasets" for c in named.platform_calls) == 2


def test_detail_shows_postgres_name(named):
    assert named.client.get("/api/v1/datasets/ds-a2").json()["data"]["name"] == "Contracts"


def test_unknown_id_name_untouched(named):
    named.on("/api/v1/datasets/ds-x", _reply({"code": 0, "data": {"id": "ds-x", "name": "opaque"}}))
    assert named.client.get("/api/v1/datasets/ds-x").json()["data"]["name"] == "opaque"


def test_error_reply_not_rewritten(named):
    named.on("/api/v1/datasets", _reply({"code": 102, "data": [{"id": "ds-a", "name": "raw"}]}))
    assert named.client.get("/api/v1/datasets").json()["data"][0]["name"] == "raw"
    assert not any(c.url.path == "/am/v1/workspaces/team_a/datasets" for c in named.platform_calls)


def test_open_named_dataset(named):
    r = named.client.put(
        "/workbench/session",
        json={"workspace_id": "team_a", "dataset_id": "ds-a2"},
        headers=ORIGIN_WB,
    )
    assert r.status_code == 200 and r.json()["dataset_id"] == "ds-a2"
    sent = json.loads(named.platform_calls[-1].content)
    assert sent == {"workspace_id": "team_a", "dataset_id": "ds-a2", "limit": 1}
    assert named.client.get("/workbench/session").json()["dataset_id"] == "ds-a2"
    assert named.client.get("/api/v1/datasets/ds-a2/documents").status_code == 200


def test_open_foreign_dataset_is_404(named):
    r = named.client.put(
        "/workbench/session",
        json={"workspace_id": "team_a", "dataset_id": "ds-b"},
        headers=ORIGIN_WB,
    )
    assert r.status_code == 404
    assert (
        r.json()["error"]["code"] == "NOT_FOUND"
        and r.json()["error"]["details"]["object"] == "dataset"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"dataset_id": "ds-a2"},
        {"workspace_id": "team_a", "dataset_id": ""},
        {"workspace_id": "team_a", "dataset_id": 7},
    ],
)
def test_dataset_id_needs_workspace_and_string(named, body):
    r = named.client.put("/workbench/session", json=body, headers=ORIGIN_WB)
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets/ds-a2"),
        ("DELETE", "/api/v1/datasets/ds-a2/"),
    ],
)
def test_create_and_delete_stay_denied(named, method, path):
    n = len(named.ragflow_calls)
    r = named.client.request(method, path, json={"ids": ["ds-a2"]}, headers=ORIGIN)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    assert len(named.ragflow_calls) == n


def test_put_named_dataset_strips_name(named):
    body = {"name": "x", "permission": "team", "description": "d"}
    assert named.client.put("/api/v1/datasets/ds-a2", json=body, headers=ORIGIN).status_code == 200
    assert json.loads(named.ragflow_calls[-1].content) == {"description": "d"}


def test_removed_member_denied_on_first_request(named):
    named.directory.clear()
    assert named.client.get("/api/v1/datasets").json()["error"]["code"] == "OUTSIDE_WORKSPACE"
    assert named.client.get("/api/v1/datasets").json()["error"]["code"] == "NO_SESSION"


def test_platform_error_fails_closed(named):
    named.on("/am/v1/workspaces/team_a/datasets", _reply({}, status=500))
    r = named.client.get("/api/v1/datasets")
    body = r.json()
    assert (
        r.status_code == 503 and body["code"] == 503 and body["data"] is False and body["message"]
    )
    assert "agent-memory::" not in r.text
