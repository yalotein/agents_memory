"""Characterization of gateway scope behavior; must hold before and after the package split."""

import json
from pathlib import Path

import pytest

from extensions.custom_services.langchain_agent.gateway.policy import DENIED_FAMILIES

GW = Path(__file__).resolve().parents[1] / "extensions/custom_services/langchain_agent"
GATEWAY_DIR = GW / "gateway"
WEB_GATEWAY = GW / "web_gateway.py"


def test_gateway_modules_stay_small():
    assert all(len(f.read_text().splitlines()) <= 500 for f in GATEWAY_DIR.glob("*.py"))
    assert len(WEB_GATEWAY.read_text().splitlines()) <= 10


def test_entry_redirects_to_workspace_dataset(entered):
    assert entered.entry_response.json() == {"redirect": "/dataset/files/ds-a"}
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

@pytest.mark.parametrize("method,path", DENIED_FAMILIES)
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
