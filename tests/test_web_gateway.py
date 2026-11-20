"""Same-origin routing and credential forwarding at the private Web boundary."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.gateway import app as gateway_app
from extensions.custom_services.langchain_agent.gateway import datasets, ownership


class Body(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b'{"forwarded":true}'


def test_personal_chat_names_are_namespaced_without_changing_the_visible_title():
    owner_a = "[agents-memory-owner:0123456789abcdef01234567]"
    owner_b = "[agents-memory-owner:fedcba9876543210fedcba98]"
    chat_a = ownership._add_chat_owner({"name": "try", "description": ""}, owner_a)
    chat_b = ownership._add_chat_owner({"name": "try", "description": ""}, owner_b)

    assert chat_a["name"] != chat_b["name"]
    assert chat_a["name"].startswith("try")
    assert chat_b["name"].startswith("try")
    ownership._strip_chat_owner(chat_a, owner_a)
    ownership._strip_chat_owner(chat_b, owner_b)
    assert chat_a == {"name": "try", "description": ""}
    assert chat_b == {"name": "try", "description": ""}


def test_same_account_chat_name_remains_stable_and_long_names_are_not_truncated():
    owner = "[agents-memory-owner:0123456789abcdef01234567]"
    first = ownership._add_chat_owner({"name": "try"}, owner)
    second = ownership._add_chat_owner({"name": "try"}, owner)
    long_title = "x" * 255
    long_chat = ownership._add_chat_owner({"name": long_title}, owner)

    assert first["name"] == second["name"]
    assert long_chat["name"] == long_title


def test_gateway_maps_workbench_chinese_locale_to_ragflow_locale(gateway):
    client, _ = gateway
    client.cookies.set("am_ui_language", "zh")
    client.cookies.set("am_workspace_session", "demo-session")
    response = client.get("/dataset/files/demo-dataset")

    assert response.status_code == 200
    assert 'localStorage.setItem("lng", "zh-Hans")' in response.text


def test_workspace_dataset_filter_preserves_ragflow_id_or_ids_shape():
    assert datasets._workspace_dataset_query_params(
        {"ids": "foreign", "page": "1"}, "workspace-dataset"
    ) == {"ids": "workspace-dataset", "page": "1"}
    assert datasets._workspace_dataset_query_params(
        {"id": "foreign", "page": "2"}, "workspace-dataset"
    ) == {"id": "workspace-dataset", "page": "2"}


def test_only_chat_configuration_names_are_namespaced():
    assert ownership._is_chat_config_path("/chats/chat-123")
    assert not ownership._is_chat_config_path("/chats/chat-123/sessions")


def test_workspace_retrieval_body_is_pinned_to_the_selected_dataset():
    assert datasets._workspace_retrieval_body(
        {"dataset_ids": ["workspace-dataset"], "question": "Q"}, "workspace-dataset"
    ) == {"dataset_ids": ["workspace-dataset"], "question": "Q"}
    assert datasets._workspace_retrieval_body(
        {"dataset_ids": ["foreign-dataset"], "question": "Q"}, "workspace-dataset"
    ) is None
    assert datasets._workspace_retrieval_body(
        {"question": "Q"}, "workspace-dataset"
    ) == {"question": "Q", "dataset_ids": ["workspace-dataset"]}


def test_workspace_dataset_metadata_query_is_pinned_and_rejects_foreign_ids():
    assert datasets._workspace_dataset_ids_query(
        {"dataset_ids": "workspace-dataset", "page": "1"}, "workspace-dataset"
    ) == {"dataset_ids": "workspace-dataset", "page": "1"}
    assert datasets._workspace_dataset_ids_query(
        {"dataset_ids": "foreign-dataset", "page": "1"}, "workspace-dataset"
    ) is None


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html><head></head><body>application shell</body></html>")
    (tmp_path / "asset.js").write_text("console.log('asset')")
    (tmp_path / "conf.json").write_text('{"appName":"RAGFlow"}')
    monkeypatch.setenv("AM_RAGFLOW_WEB_DIST", str(tmp_path))
    monkeypatch.setenv("AM_PLATFORM_URL", "http://platform.test")
    monkeypatch.setenv("RAGFLOW_BASE_URL", "http://ragflow.test")
    requests = []

    def upstream(request):
        requests.append(request)
        return httpx.Response(
            200,
            stream=Body(),
            headers=[
                ("content-type", "application/json"),
                ("set-cookie", "first=1; HttpOnly"),
                ("set-cookie", "second=2; HttpOnly"),
            ],
        )

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        gateway_app.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(upstream), **kwargs),
    )
    with TestClient(gateway_app.create_app()) as client:
        yield client, requests


def test_login_navigation_returns_to_workbench_but_submission_is_platform(gateway):
    client, requests = gateway
    navigation = client.get("/login", follow_redirects=False)
    assert navigation.status_code == 307
    assert navigation.headers["location"] == "/workbench"
    client.post("/login", json={"email": "example"})
    assert requests[-1].url.host == "platform.test"


def test_agent_navigation_and_submission_use_correct_backends(gateway):
    client, requests = gateway
    navigation = client.get("/agent", follow_redirects=False)
    assert navigation.status_code == 307
    assert navigation.headers["location"] == "/workbench"
    client.post("/agent", json={"message": "question"})
    assert requests[-1].url.host == "platform.test"
    forwarded_count = len(requests)
    unauthenticated = client.get("/api/v1/datasets?page=2")
    assert unauthenticated.status_code == 401
    assert len(requests) == forwarded_count


def test_a2a_workbench_calls_are_routed_to_the_authenticated_platform(gateway):
    client, requests = gateway
    client.get("/a2a/peers")
    assert requests[-1].url.host == "platform.test"
    client.post("/a2a/call", json={"peer_id": "alpha", "action": "health_check", "params": {}})
    assert requests[-1].url.host == "platform.test"


def test_gateway_forwards_only_callers_credentials_and_preserves_cookies(gateway, monkeypatch):
    client, requests = gateway
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "operator-credential")
    response = client.post(
        "/memory/tools/recall", json={}, headers={"Authorization": "Bearer caller-credential"}
    )
    assert requests[-1].headers["authorization"] == "Bearer caller-credential"
    assert response.headers.get_list("set-cookie") == [
        "first=1; HttpOnly",
        "second=2; HttpOnly",
    ]
    client.get("/keys")
    assert "authorization" not in requests[-1].headers


def test_assets_and_path_boundary(gateway):
    client, requests = gateway
    assert "asset" in client.get("/asset.js").text
    assert client.get("/missing.js").status_code == 404
    assert client.get("/%2e%2e/private.env").status_code == 404
    assert client.post("/unknown").status_code == 405
    assert not requests


def test_gateway_advertises_same_origin_workbench_from_runtime_config(gateway):
    client, requests = gateway
    response = client.get("/conf.json")
    assert response.status_code == 200
    assert response.json() == {"appName": "RAGFlow", "workbenchUrl": "/workbench"}
    assert not requests


def test_gateway_deny_keeps_ragflow_shape_and_localizes(gateway):
    client, _ = gateway
    client.cookies.set("am_ui_language", "zh")
    r = client.get("/api/v1/datasets")
    body = r.json()
    assert r.status_code == 401 and {k: body[k] for k in ("code", "message", "data")} == {
        "code": 401, "message": "agents-memory 会话已结束。", "data": False}
    # Contract section 7: the RAGFlow shape plus the catalog `error` object.
    assert body["error"]["code"] == "NO_SESSION" and body["error"]["message_zh"] == body["message"]


def test_gateway_proxies_am_prefix(gateway):
    from extensions.custom_services.langchain_agent.gateway import proxy as gateway_proxy

    client, requests = gateway
    client.get("/am/v1/me", headers={"Authorization": "Bearer caller-credential"})
    assert requests[-1].url.host == "platform.test" and requests[-1].url.path == "/am/v1/me"
    assert requests[-1].headers["authorization"] == "Bearer caller-credential"
    client.post("/am/v1/auth/session", json={"email": "a@example.com"})
    assert requests[-1].url.path == "/am/v1/auth/session"
    assert not hasattr(gateway_proxy, "PLATFORM_PATHS")


@pytest.fixture
def gateway_factory(gateway, monkeypatch):
    """A fresh gateway app over the same recording upstream, with one setting changed."""
    _client, requests = gateway
    opened = []

    def build(*, ragflow_api_key: str = "ragflow-service-key"):
        monkeypatch.setenv("RAGFLOW_API_KEY", ragflow_api_key)
        opened.append(TestClient(gateway_app.create_app()))
        return SimpleNamespace(client=opened[-1].__enter__(), requests=requests)

    yield build
    for client in opened:
        client.__exit__(None, None, None)


def test_healthz_is_local_and_names_failures(gateway_factory):
    r = gateway_factory(ragflow_api_key="").client.get("/healthz")
    assert r.status_code == 503 and r.json()["error"]["details"]["failed"] == ["ragflow_api_key"]
    assert r.json()["error"]["code"] == "RAGFLOW_UNAVAILABLE"


def test_healthz_pings_ragflow_and_platform(gateway_factory):
    built = gateway_factory()
    r = built.client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    paths = {(q.url.host, q.url.path) for q in built.requests}
    assert {("ragflow.test", "/api/v1/system/ping"), ("platform.test", "/ready")} <= paths


def test_put_language_sets_cookie_and_post_is_a_deprecated_alias(gateway):
    client, _ = gateway
    r = client.put("/workbench/language", json={"language": "zh"})
    assert r.status_code == 204 and "am_ui_language=zh" in r.headers["set-cookie"]
    assert "deprecation" not in r.headers
    r = client.post("/workbench/language", json={"language": "en"})
    assert r.status_code == 204 and r.headers["deprecation"] == "true"
    assert r.headers["link"] == '</workbench/language>; rel="successor-version"'
    r = client.put("/workbench/language", json={"language": "ja"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("language", ["ja", "zh-Hant"])
def test_other_ragflow_languages_delete_the_cookie_so_the_workbench_falls_through(gateway, language):
    client, requests = gateway
    client.cookies.set("am_ui_language", "zh")
    r = client.patch("/api/v1/users/me", json={"language": language})
    assert "Max-Age=0" in r.headers["set-cookie"] and requests == []
