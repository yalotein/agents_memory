"""Same-origin routing and credential forwarding at the private Web boundary."""

import httpx
import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent import web_gateway


class Body(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b'{"forwarded":true}'


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html>application shell</html>")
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
        web_gateway.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(upstream), **kwargs),
    )
    with TestClient(web_gateway.create_app()) as client:
        yield client, requests


def test_login_navigation_is_spa_but_login_submission_is_platform(gateway):
    client, requests = gateway
    assert "application shell" in client.get("/login").text
    assert not requests
    client.post("/login", json={"email": "example"})
    assert requests[-1].url.host == "platform.test"


def test_agent_navigation_and_submission_use_correct_backends(gateway):
    client, requests = gateway
    assert "application shell" in client.get("/agent").text
    client.post("/agent", json={"message": "question"})
    assert requests[-1].url.host == "platform.test"
    client.get("/api/v1/datasets?page=2")
    assert str(requests[-1].url) == "http://ragflow.test/api/v1/datasets?page=2"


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
