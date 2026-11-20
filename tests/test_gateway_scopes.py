"""Characterization of gateway scope behavior; must hold before and after the package split."""

import json
from pathlib import Path

import pytest

from extensions.custom_services.langchain_agent.gateway.policy import (
    DENIED_FAMILIES,
    TENANT_FAMILIES,
)

GW = Path(__file__).resolve().parents[1] / "extensions/custom_services/langchain_agent"
GATEWAY_DIR = GW / "gateway"
WEB_GATEWAY = GW / "web_gateway.py"


def test_gateway_modules_stay_small():
    assert all(len(f.read_text().splitlines()) <= 500 for f in GATEWAY_DIR.glob("*.py"))
    assert len(WEB_GATEWAY.read_text().splitlines()) <= 10


def test_entry_names_the_workspace_dataset(entered):
    body = entered.entry_response.json()
    assert (body["workspace_id"], body["dataset_id"]) == ("team_a", "ds-a")
    assert entered.cookie_value


def test_foreign_dataset_denied_own_forwarded_with_service_key(entered):
    assert entered.client.get("/api/v1/datasets/ds-other/documents").status_code == 403
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 200
    sent = entered.ragflow_calls[-1]
    assert sent.headers["authorization"] == "Bearer ragflow-service-key" and "cookie" not in sent.headers


def test_removed_member_loses_access(entered):
    entered.directory.clear()
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 403
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 401  # session dropped


def test_owned_doc_preview(entered):
    assert entered.client.get("/api/v1/documents/doc-a").status_code == 200
    assert entered.client.get("/api/v1/documents/doc-x").status_code == 403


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

@pytest.mark.parametrize("method,path", DENIED_FAMILIES + TENANT_FAMILIES)  # legacy session: no tenant row
def test_denied_family_never_reaches_ragflow(entered, method, path):
    n = len(entered.ragflow_calls)
    r = entered.client.request(method, path, headers={"Origin": "http://testserver"})
    assert r.status_code == 403 and r.json()["code"] == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    assert len(entered.ragflow_calls) == n


def test_first_request_after_removal_is_denied_even_when_warm(entered):
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 200  # warms the directory
    assert entered.client.get("/api/v1/documents/doc-a").status_code == 200  # warms the 60 s document cache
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
    r = entered.client.patch("/api/v1/users/me", json={"language": "zh-Hans"}, headers={"Origin": "http://testserver"})
    assert r.json() == {"code": 0, "data": True} and "am_ui_language=zh" in r.headers["set-cookie"]
    assert len(entered.ragflow_calls) == n
    r = entered.client.patch("/api/v1/users/me", json={"nickname": "x"}, headers={"Origin": "http://testserver"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED" and len(entered.ragflow_calls) == n


# P0-4: residual leaks inside allowed families.

SO = {"Origin": "http://testserver"}


def test_thumbnails_require_owned_docs(entered):
    assert entered.client.get("/api/v1/thumbnails?doc_ids=doc-x").status_code == 403
    assert entered.client.get("/api/v1/thumbnails?doc_ids[]=doc-a&doc_ids[]=doc-x").status_code == 403
    assert entered.client.get("/api/v1/thumbnails?doc_ids=doc-a&doc_ids=doc-x").status_code == 403
    assert entered.client.get("/api/v1/thumbnails").status_code == 403
    assert entered.client.get("/api/v1/thumbnails?doc_ids=doc-a").status_code == 200


def test_retrieval_rejects_foreign_ids(entered):
    c = entered.client
    assert c.post("/api/v1/datasets/search", json={"question": "q", "search_id": "foreign"}, headers=SO).status_code == 403
    assert c.post("/api/v1/retrieval", json={"question": "q", "chat_id": "foreign"}, headers=SO).status_code == 403
    assert c.post("/api/v1/chat/mindmap", json={"question": "q", "kb_ids": ["ds-other"]}, headers=SO).status_code == 403
    assert c.post("/api/v1/datasets/ds-other/search", json={"question": "q"}, headers=SO).status_code == 403
    assert c.post("/api/v1/datasets/search", json={"question": "q", "x": {"kb_id": "ds-other"}}, headers=SO).status_code == 403


def test_retrieval_pins_session_dataset(entered):
    assert entered.client.post("/api/v1/chat/mindmap", json={"question": "q", "kb_ids": []}, headers=SO).status_code == 200
    assert json.loads(entered.ragflow_calls[-1].content)["kb_ids"] == ["ds-a"]
    assert entered.client.post("/api/v1/retrieval", json={"question": "q"}, headers=SO).status_code == 200
    assert json.loads(entered.ragflow_calls[-1].content)["dataset_ids"] == ["ds-a"]
    assert entered.client.post("/api/v1/datasets/ds-a/search", json={"question": "q"}, headers=SO).status_code == 200


def test_search_completion_nested_kb_ids_pinned(entered_with_owned_search):
    c = entered_with_owned_search.client
    r = c.post("/api/v1/searches/s-a/completion",
               json={"question": "q", "kb_ids": ["ds-other"], "search_config": {"kb_ids": ["ds-a"]}}, headers=SO)
    assert r.status_code == 403
    r = c.post("/api/v1/searches/s-a/completion", json={"question": "q", "kb_ids": ["ds-a"]}, headers=SO)
    assert r.status_code == 200
    r = c.post("/api/v1/chat/mindmap", json={"question": "q", "kb_ids": ["ds-a"], "search_id": "s-a"}, headers=SO)
    assert r.status_code == 200


def test_dataset_put_drops_name_and_permission(entered):
    body = {"name": "T", "permission": "team", "connectors": [{"id": "c1"}], "description": "d"}
    entered.client.put("/api/v1/datasets/ds-a", json=body, headers=SO)
    assert json.loads(entered.ragflow_calls[-1].content) == {"description": "d"}
    assert entered.client.put("/api/v1/datasets/ds-a", json=["x"], headers=SO).status_code == 400


def test_web_crawl_upload_denied(entered):
    for query in ("type=web", "type=WEB", "type=local&type=web"):
        r = entered.client.post(f"/api/v1/datasets/ds-a/documents?{query}", data={"url": "http://10.0.0.1"}, headers=SO)
        assert r.status_code == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"


@pytest.mark.parametrize("method,path", [("GET", "/api/v1/datasets/ds-a/documents/"), ("GET", "/api/v1/Datasets/ds-a"),
    ("HEAD", "/api/v1/datasets"), ("OPTIONS", "/api/v1/datasets/ds-a")])
def test_variants_denied(entered, method, path):
    assert entered.client.request(method, path, headers=SO).status_code == 403


@pytest.mark.parametrize("query", ["id=ds-a&id=ds-other", "id[]=ds-other", "id=ds-a&id[]=ds-other"])
def test_repeated_dataset_id_is_pinned(entered, query):
    entered.client.get(f"/api/v1/datasets?{query}")
    params = entered.ragflow_calls[-1].url.params
    assert params.get_list("id") in ([], ["ds-a"]) and params.get_list("id[]") == []


@pytest.mark.parametrize("extra", [{"kb_ids": ["ds-other"]}, {"meta": {"kb_id": "ds-other"}},
                                   {"search_config": {"kb_ids": ["ds-other"]}}])
def test_nested_dataset_ids_in_chat_body_denied(entered, extra):
    n = len(entered.ragflow_calls)
    assert entered.client.post("/api/v1/chats", json={"name": "c", **extra}, headers=SO).status_code == 403
    assert len(entered.ragflow_calls) == n


def test_referenced_dataset_ids_collects_nested_keys():
    from extensions.custom_services.langchain_agent.gateway.datasets import referenced_dataset_ids
    body = {"kb_ids": ["a"], "x": [{"dataset_id": "b"}, {"meta": {"kb_id": "c", "dataset_ids": ["d", 1]}}]}
    assert referenced_dataset_ids(body) == {"a", "b", "c", "d", "<non-string dataset_ids>"}
