"""Characterization of gateway scope behavior. Since P10-12 every session runs on its workspace's own
RAGFlow tenant (``conftest.entered``: team A, ``active``, token ``tok-a``); RAGFlow tenant-checks ids."""

import json
from pathlib import Path

import pytest

from agents_memory.platform.gateway.policy import DENIED_FAMILIES

GW = Path(__file__).resolve().parents[1] / "agents_memory/platform"
GATEWAY_DIR = GW / "gateway"


def test_gateway_modules_stay_small():
    assert all(len(f.read_text().splitlines()) <= 500 for f in GATEWAY_DIR.glob("*.py"))


def test_entry_names_the_workspace_dataset(entered):
    body = entered.entry_response.json()
    assert (body["workspace_id"], body["dataset_id"]) == ("team_a", "ds-a")
    assert entered.cookie_value


def test_dataset_calls_forwarded_with_workspace_token(entered):
    for ds in ("ds-other", "ds-a"):  # the tenant holds only this workspace's datasets
        assert entered.client.get(f"/api/v1/datasets/{ds}/documents").status_code == 200
        sent = entered.ragflow_calls[-1]
        assert sent.headers["authorization"] == "Bearer tok-a" and "cookie" not in sent.headers


def test_removed_member_loses_access(entered):
    entered.directory.clear()
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 403
    assert (
        entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 401
    )  # session dropped


def test_document_preview_forwarded_with_workspace_token(entered):
    assert entered.client.get("/api/v1/documents/doc-x").status_code == 200
    assert entered.ragflow_calls[-1].headers["authorization"] == "Bearer tok-a"


def test_chat_create_is_owner_marked(entered):
    response = entered.client.post("/api/v1/chats", json={"name": "c", "dataset_ids": ["ds-a"]})
    assert response.status_code == 200
    sent = entered.ragflow_calls[-1]
    assert (sent.method, sent.url.path) == ("POST", "/api/v1/chats")
    assert json.loads(sent.content)["description"].startswith("[agents-memory-owner:")


def test_users_me_is_scrubbed(entered):
    data = entered.client.get("/api/v1/users/me").json()["data"]
    assert data["email"] == "" and data["id"] == "team_a"


# P0-3: deny-by-default routing, live membership, local language PATCH.


@pytest.mark.parametrize("method,path", DENIED_FAMILIES)
def test_denied_family_never_reaches_ragflow(entered, method, path):
    n = len(entered.ragflow_calls)
    r = entered.client.request(method, path, headers={"Origin": "http://testserver"})
    assert (
        r.status_code == 403
        and r.json()["code"] == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    )
    assert len(entered.ragflow_calls) == n


def test_first_request_after_removal_is_denied_even_when_warm(entered):
    assert (
        entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 200
    )  # warms the directory
    entered.directory.clear()
    r = entered.client.get("/api/v1/documents/doc-a")
    assert r.status_code == 403 and r.json()["error"]["code"] == "OUTSIDE_WORKSPACE"


def test_no_session_code(gateway):
    assert gateway.client.get("/api/v1/datasets").json()["error"]["code"] == "NO_SESSION"


def test_public_language_has_no_service_key(gateway):
    assert gateway.client.get("/api/v1/language").status_code == 200
    assert "authorization" not in gateway.ragflow_calls[-1].headers


def test_language_patch_is_local(entered):
    n = len(entered.ragflow_calls)
    r = entered.client.patch(
        "/api/v1/users/me", json={"language": "zh-Hans"}, headers={"Origin": "http://testserver"}
    )
    assert r.json() == {"code": 0, "data": True} and "am_ui_language=zh" in r.headers["set-cookie"]
    assert len(entered.ragflow_calls) == n
    r = entered.client.patch(
        "/api/v1/users/me", json={"nickname": "x"}, headers={"Origin": "http://testserver"}
    )
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
        and len(entered.ragflow_calls) == n
    )


# P0-4: residual leaks inside allowed families.

SO = {"Origin": "http://testserver"}


def test_thumbnails_forwarded_with_workspace_token(entered):
    assert entered.client.get("/api/v1/thumbnails?doc_ids=doc-a&doc_ids=doc-x").status_code == 200
    sent = entered.ragflow_calls[-1]
    assert (
        sent.url.params.get_list("doc_ids") == ["doc-a", "doc-x"]
        and sent.headers["authorization"] == "Bearer tok-a"
    )


def test_retrieval_rejects_teammates_search_and_chat_ids(entered):
    c = entered.client
    assert (
        c.post(
            "/api/v1/datasets/search", json={"question": "q", "search_id": "foreign"}, headers=SO
        ).status_code
        == 403
    )
    assert (
        c.post(
            "/api/v1/retrieval", json={"question": "q", "chat_id": "foreign"}, headers=SO
        ).status_code
        == 403
    )
    assert (
        c.post(
            "/api/v1/retrieval", json={"question": "q", "chat_id": "chat-a"}, headers=SO
        ).status_code
        == 200
    )


def test_retrieval_body_forwarded_unpinned(entered):
    body = {"question": "q", "kb_ids": ["ds-other"]}
    assert entered.client.post("/api/v1/chat/mindmap", json=body, headers=SO).status_code == 200
    assert json.loads(entered.ragflow_calls[-1].content) == body  # the tenant scopes the ids
    assert (
        entered.client.post(
            "/api/v1/datasets/ds-other/search", json={"question": "q"}, headers=SO
        ).status_code
        == 200
    )
    assert entered.ragflow_calls[-1].headers["authorization"] == "Bearer tok-a"


def test_owned_search_completion_and_mindmap(entered_with_owned_search):
    c = entered_with_owned_search.client
    assert (
        c.post("/api/v1/searches/s-x/completion", json={"question": "q"}, headers=SO).status_code
        == 403
    )
    r = c.post(
        "/api/v1/searches/s-a/completion", json={"question": "q", "kb_ids": ["ds-a"]}, headers=SO
    )
    assert r.status_code == 200
    r = c.post(
        "/api/v1/chat/mindmap",
        json={"question": "q", "kb_ids": ["ds-a"], "search_id": "s-a"},
        headers=SO,
    )
    assert r.status_code == 200


def test_dataset_put_drops_name_and_permission(entered):
    body = {"name": "T", "permission": "team", "connectors": [{"id": "c1"}], "description": "d"}
    entered.client.put("/api/v1/datasets/ds-a", json=body, headers=SO)
    assert json.loads(entered.ragflow_calls[-1].content) == {"description": "d"}
    assert entered.client.put("/api/v1/datasets/ds-a", json=["x"], headers=SO).status_code == 400


def test_web_crawl_upload_denied(entered):
    for query in ("type=web", "type=WEB", "type=local&type=web"):
        r = entered.client.post(
            f"/api/v1/datasets/ds-a/documents?{query}", data={"url": "http://10.0.0.1"}, headers=SO
        )
        assert r.status_code == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/datasets/ds-a/documents/"),
        ("GET", "/api/v1/Datasets/ds-a"),
        ("HEAD", "/api/v1/datasets"),
        ("OPTIONS", "/api/v1/datasets/ds-a"),
    ],
)
def test_variants_denied(entered, method, path):
    assert entered.client.request(method, path, headers=SO).status_code == 403


def test_dataset_list_query_forwarded_as_is(entered):
    entered.client.get("/api/v1/datasets?id=ds-a&id=ds-other")
    assert entered.ragflow_calls[-1].url.params.get_list("id") == ["ds-a", "ds-other"]


def test_chat_dataset_ids_must_be_a_list(entered):
    n = len(entered.ragflow_calls)
    assert (
        entered.client.post(
            "/api/v1/chats", json={"name": "c", "dataset_ids": "ds-a"}, headers=SO
        ).status_code
        == 403
    )
    assert len(entered.ragflow_calls) == n
