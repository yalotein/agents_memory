"""Characterization of gateway scope behavior; must hold before and after the package split."""

import json
from pathlib import Path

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
