"""P10-8: gateway native mode. Sessions and ``ragflow_tenants`` rows live in the real QA Postgres; RAGFlow
and the platform are the recording MockTransport from ``conftest.py``. Rows are reset after every test."""

from __future__ import annotations

import hashlib
import json

import pytest
import sqlalchemy as sa

from agents_memory.platform.gateway import policy

ORIGIN = {"Origin": "http://testserver"}
FILE = {"file": ("a.txt", b"hello", "text/plain")}
TEAM_MARKER = f"[agents-memory-owner:{hashlib.sha256(b'u_teammate').hexdigest()[:24]}]"
TEAM_SEARCH_MARKER = (
    f"[agents-memory-search-owner:{hashlib.sha256(b'u_teammate').hexdigest()[:24]}]"
)


def _set_status(engine, scope: str, status: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE agents_memory.ragflow_tenants SET status = :st WHERE scope_id = :s"),
            {"s": scope, "st": status},
        )


def _enter(g, workspace_id: str):
    response = g.enter(workspace_id)
    assert response.status_code == 200, response.text
    g.account_id = "u_a"
    return g


@pytest.fixture
def native(tenant_rows, make_gateway, qa_engine):
    """Team A entered; its tenant is ``active`` with token ``tok-a``."""
    tenant_rows("team_a", "active", "tok-a")
    with make_gateway() as g:
        g.engine = qa_engine
        yield _enter(g, "team_a")


@pytest.fixture
def native_personal(tenant_rows, make_gateway):
    tenant_rows("u_a", "active", "tok-p")
    with make_gateway() as g:
        yield _enter(g, "u_a")


@pytest.fixture
def entered_unbound(tenant_rows, make_gateway):
    with make_gateway() as g:
        _enter(g, "team_a")
        g.directory[1]["dataset_id"] = (
            None  # the directory no longer names a dataset; no tenant row
        )
        yield g


def _bearer(g) -> str:
    return g.ragflow_calls[-1].headers["authorization"]


def test_active_forwards_workspace_token(native):
    assert native.client.get("/api/v1/datasets").status_code == 200
    assert _bearer(native) == "Bearer tok-a"
    assert native.ragflow_calls[-1].url.params.get("id") is None  # no shared-tenant pin


def test_reopened_families_forwarded_with_workspace_token(native):
    for path in (
        "/api/v1/agents",
        "/api/v1/memories",
        "/api/v1/files",
        "/api/v1/workspace-files/f1/versions",
    ):
        assert (
            native.client.get(path).status_code == 200 and native.ragflow_calls[-1].url.path == path
        )
        assert _bearer(native) == "Bearer tok-a"


@pytest.mark.parametrize("status", ["ready", "migrating", "pending", "failed"])
def test_not_active_is_preparing_for_reads_and_writes(native, status):
    _set_status(native.engine, "team_a", status)  # a legacy or rolled-back scope is never served
    n = len(native.ragflow_calls)
    for method, path in (
        ("GET", "/api/v1/agents"),
        ("GET", "/api/v1/datasets/ds-a/documents"),
        ("POST", "/api/v1/datasets/ds-a/documents"),
    ):
        r = native.client.request(method, path, headers=ORIGIN)
        assert (
            r.status_code == 503
            and r.json()["error"]["code"] == "WORKSPACE_PREPARING"
            and r.headers["retry-after"] == "5"
        )
    assert len(native.ragflow_calls) == n


@pytest.mark.parametrize(
    "method,path",
    list(policy.DENIED_FAMILIES)
    + [
        ("POST", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets/ds-a"),
        ("PATCH", "/api/v1/users/me/models"),
        ("POST", "/api/v1/agents/a1/webhook"),
        ("GET", "/api/v1/agents/a1/webhook/logs"),
        ("POST", "/api/v1/agents/test_db_connection"),
        ("POST", "/api/v1/tasks/t1/cancel"),
        ("GET", "/api/v1/file/list"),
        ("PATCH", "/api/v1/files/f1"),
        ("POST", "/api/v1/chatbots/c1/completions"),
        ("GET", "/api/v1/langfuse/api-key"),
    ],
)
def test_denied_in_native_never_reaches_ragflow(native, method, path):
    n = len(native.ragflow_calls)
    r = native.client.request(method, path, headers=ORIGIN)
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
        and len(native.ragflow_calls) == n
    )


def test_web_upload_denied_in_native(native):
    n = len(native.ragflow_calls)
    r = native.client.post(
        "/api/v1/datasets/ds-a/documents?type=web", data={"url": "http://10.0.0.1"}, headers=ORIGIN
    )
    assert r.status_code == 403 and len(native.ragflow_calls) == n


def test_users_me_mass_assignment_denied(native):
    n = len(native.ragflow_calls)
    r = native.client.patch("/api/v1/users/me", json={"access_token": ""}, headers=ORIGIN)
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
        and len(native.ragflow_calls) == n
    )


def test_messages_user_id_overwritten(native):
    body = {"memory_id": ["m1"], "user_id": "other", "agent_id": "a", "session_id": "s"}
    assert native.client.post("/api/v1/messages", json=body, headers=ORIGIN).status_code == 200
    sent = native.ragflow_calls[-1]
    assert (
        json.loads(sent.content)["user_id"] == native.account_id
        and sent.headers["authorization"] == "Bearer tok-a"
    )


def test_team_body_ids_need_owner_marker(native):
    native.searches["s-mate"] = {
        "id": "s-mate",
        "description": f"{TEAM_SEARCH_MARKER}\ntheirs",
        "search_config": {},
    }
    native.searches["s-a"] = {
        "id": "s-a",
        "search_config": {"kb_ids": ["ds-tenant"]},
        "description": f"[agents-memory-search-owner:{hashlib.sha256(b'u_a').hexdigest()[:24]}]",
    }
    c = native.client
    r = c.post(
        "/api/v1/chat/completions", json={"chat_id": "chat-mate", "question": "q"}, headers=ORIGIN
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "OUTSIDE_WORKSPACE"
    assert (
        c.post(
            "/api/v1/chat/completions", json={"chat_id": "chat-a", "question": "q"}, headers=ORIGIN
        ).status_code
        == 200
    )
    assert (
        native.ragflow_calls[-1].url.path == "/api/v1/chat/completions"
        and _bearer(native) == "Bearer tok-a"
    )
    for path in ("/api/v1/chat/mindmap", "/api/v1/chat/recommendation"):
        r = c.post(path, json={"question": "q", "search_id": "s-mate"}, headers=ORIGIN)
        assert r.status_code == 403 and r.json()["error"]["code"] == "OUTSIDE_WORKSPACE"
        assert (
            c.post(path, json={"question": "q", "search_id": "s-a"}, headers=ORIGIN).status_code
            == 200
        )
    assert c.get("/api/v1/chats/chat-mate/sessions").status_code == 403


def test_personal_native_needs_no_marker(native_personal):
    c = native_personal.client
    assert (
        c.post(
            "/api/v1/chat/completions", json={"chat_id": "chat-x", "question": "q"}, headers=ORIGIN
        ).status_code
        == 200
    )
    assert (
        native_personal.ragflow_calls[-1].url.path == "/api/v1/chat/completions"
        and _bearer(native_personal) == "Bearer tok-p"
    )
    assert json.loads(native_personal.ragflow_calls[-1].content)["chat_id"] == "chat-x"


def test_status_flip_seen_next_request(native):
    assert (
        native.client.post(
            "/api/v1/datasets/ds-a/documents", files=FILE, headers=ORIGIN
        ).status_code
        == 200
    )
    assert _bearer(native) == "Bearer tok-a"
    _set_status(native.engine, "team_a", "migrating")
    assert (
        native.client.post(
            "/api/v1/datasets/ds-a/documents", files=FILE, headers=ORIGIN
        ).status_code
        == 503
    )
    _set_status(native.engine, "team_a", "retiring")
    assert native.client.get("/api/v1/datasets").status_code == 503


def test_unbound_inactive_scope_503_never_service_key(entered_unbound):
    n = len(entered_unbound.ragflow_calls)
    r = entered_unbound.client.get("/api/v1/datasets")
    assert r.status_code == 503 and r.json()["error"]["code"] == "WORKSPACE_PREPARING"
    assert len(entered_unbound.ragflow_calls) == n


def test_dataset_rebind_keeps_session(native):
    native.directory[1]["dataset_id"] = "ds-n"
    assert native.client.get("/api/v1/datasets").status_code == 200
    assert (
        native.client.get("/api/v1/datasets/ds-n/documents").status_code == 200
        and _bearer(native) == "Bearer tok-a"
    )


def test_removed_member_first_request(native):
    native.directory.clear()
    assert native.client.get("/api/v1/datasets").json()["error"]["code"] == "OUTSIDE_WORKSPACE"
    assert native.client.get("/api/v1/datasets").json()["error"]["code"] == "NO_SESSION"


def test_missing_key_ring_fails_closed(native):
    native.state.tenant_tokens._vault = None
    n = len(native.ragflow_calls)
    r = native.client.get("/api/v1/datasets")
    assert r.status_code == 503 and r.json()["error"]["code"] == "RAGFLOW_UNAVAILABLE"
    assert (
        r.json()["error"]["details"]["reason"] == "token_keys_missing"
        and len(native.ragflow_calls) == n
    )


def test_decision_log_names_tenant_scope_without_token(native, caplog):
    with caplog.at_level("INFO", logger="agents_memory.gateway"):
        native.client.get("/api/v1/agents")
        native.client.post("/api/v1/system/tokens", headers=ORIGIN)
    lines = [r.getMessage() for r in caplog.records if r.name == "agents_memory.gateway"]
    assert any("decision=allow" in line and "scope=tenant" in line for line in lines)
    assert any("decision=deny code=ROUTE_NOT_ALLOWED" in line for line in lines)
    assert not any("tok-a" in line for line in lines)
