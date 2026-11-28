"""P0-5: caller credentials win, cross-origin cookie mutations are refused, cookies are strict."""

import hashlib
import logging

import httpx
import pytest


def test_caller_authorization_wins_over_cookie_session(entered):
    entered.client.post(
        "/am/v1/tools/recall",
        json={},
        headers={
            "Authorization": "Bearer key-b",
            "Origin": "http://testserver",
            "X-AM-Workbench": "1",
        },
    )
    assert entered.platform_calls[-1].headers["authorization"] == "Bearer key-b"


def test_cookie_key_injected_only_without_header(entered):
    entered.client.post(
        "/am/v1/tools/recall_memory",
        json={},
        headers={"Origin": "http://testserver", "X-AM-Workbench": "1"},
    )
    assert entered.platform_calls[-1].headers["authorization"] == f"Bearer {entered.bearer}"
    n = len(entered.platform_calls)
    entered.client.post(
        "/memory/tools/recall",
        json={},
        headers={"Origin": "http://testserver", "X-AM-Workbench": "1"},
    )
    assert len(entered.platform_calls) == n  # the 0.2 root alias is not even forwarded


@pytest.mark.parametrize(
    "hdrs",
    [
        {"Origin": "http://evil.test"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_cross_origin_cookie_mutation_rejected(entered, hdrs):
    n = len(entered.ragflow_calls)
    r = entered.client.post("/api/v1/chats", json={}, headers=hdrs)
    assert r.status_code == 403 and len(entered.ragflow_calls) == n
    assert r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"


def test_cross_origin_platform_cookie_mutation_rejected(entered):
    n = len(entered.platform_calls)
    r = entered.client.post(
        "/am/v1/tools/recall_memory", json={}, headers={"Origin": "http://evil.test"}
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    assert r.json()["error"]["details"] == {"reason": "cross_origin"}
    assert len(entered.platform_calls) == n


def test_cookie_mutation_without_browser_headers_allowed(entered):
    assert entered.client.post("/api/v1/chats", json={"name": "c"}).status_code == 200


def test_session_entry_requires_json_and_same_origin(gateway):
    h = {"Authorization": "Bearer sk_am_a"}
    assert (
        gateway.client.put(
            "/workbench/session",
            content='{"workspace_id":"team_a"}',
            headers={**h, "Content-Type": "text/plain"},
        ).status_code
        == 415
    )
    assert (
        gateway.client.put(
            "/workbench/session",
            json={"workspace_id": "team_a"},
            headers={**h, "Origin": "http://evil.test"},
        ).status_code
        == 403
    )
    assert not gateway.platform_calls


def test_a_body_the_parser_cannot_take_is_a_400_on_the_gateway_too(gateway_without_store):
    """Valid JSON, within the body limit, nested far deeper than the parser takes. ``read_json``
    let the ``RecursionError`` past every route's ``ValueError`` handler, and the gateway answered
    a bare ``500 Internal Server Error`` where a malformed body gets the catalog's 400."""
    deep = b"[" * 100_000 + b"]" * 100_000
    same_origin = {"Content-Type": "application/json", "Origin": "http://testserver"}

    answered = gateway_without_store.put("/workbench/language", content=deep, headers=same_origin)

    assert answered.status_code == 400
    assert answered.json()["error"]["code"] == "VALIDATION_ERROR"
    assert answered.json()["error"]["details"] == {
        "fields": [{"field": "body", "reason": "json_invalid"}]
    }


def test_workbench_language_and_leave_require_same_origin(entered):
    assert (
        entered.client.post(
            "/workbench/language", json={"language": "en"}, headers={"Origin": "http://evil.test"}
        ).status_code
        == 403
    )
    assert (
        entered.client.delete(
            "/workbench/session", headers={"Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    assert entered.client.cookies.get("am_workspace_session")


def test_cookies_are_strict(entered):
    assert "samesite=strict" in entered.entry_response.headers["set-cookie"].lower()
    r = entered.client.put(
        "/workbench/language", json={"language": "en"}, headers={"Origin": "http://testserver"}
    )
    assert "samesite=strict" in r.headers["set-cookie"].lower()


# P6-8: decision log lines and the split short/streaming client pools.
ACCOUNT_ID = "u_a"  # conftest's account; the log carries only its hash


def test_denial_is_logged_without_secrets(entered, caplog):
    caplog.set_level(logging.INFO, logger="agents_memory.gateway")
    r = entered.client.get("/api/v1/connectors?secret=q")
    line = next(m for m in caplog.messages if "decision=deny" in m)
    assert "code=ROUTE_NOT_ALLOWED" in line and "path=/connectors " in line and "scope=deny" in line
    assert "workspace=team_a" in line and r.json()["error"]["request_id"] in line
    assert f"account={hashlib.sha256(ACCOUNT_ID.encode()).hexdigest()[:12]}" in line
    for secret in (
        entered.bearer,
        entered.cookie_value,
        "ragflow-service-key",
        ACCOUNT_ID,
        "secret=q",
    ):
        assert secret not in caplog.text


def test_allow_is_logged_once_with_upstream_status(entered, caplog):
    caplog.set_level(logging.INFO, logger="agents_memory.gateway")
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 200
    lines = [m for m in caplog.messages if "gateway decision=" in m]
    assert len(lines) == 1 and "decision=allow code=- scope=dataset method=GET" in lines[0]
    assert "path=/datasets/ds-a/documents " in lines[0] and "status=200" in lines[0]


def test_session_open_and_close_are_logged(gateway, caplog):
    caplog.set_level(logging.INFO, logger="agents_memory.gateway")
    assert gateway.enter("team_a").status_code == 200
    opened = next(m for m in caplog.messages if "decision=session_open" in m)
    assert "workspace=team_a" in opened and "method=PUT" in opened and "status=200" in opened
    cookie = gateway.client.cookies.get("am_workspace_session")
    assert gateway.client.delete("/workbench/session").status_code == 204
    closed = next(m for m in caplog.messages if "decision=session_close" in m)
    assert "workspace=team_a" in closed and "status=204" in closed
    for secret in (gateway.bearer, cookie, ACCOUNT_ID):
        assert secret not in caplog.text


def test_the_log_names_a_personal_workspace_without_its_account_id(caplog):
    """A personal workspace's id is its owner's account id (``list_workspaces``). Printed as the
    workspace, it put that id in clear on the line whose account is a hash of the same id."""
    from agents_memory.platform.gateway import proxy

    caplog.set_level(logging.INFO, logger="agents_memory.gateway")
    account = "7f3c2a10-5b4e-4c3d-9a21-0f1e2d3c4b5a"  # a throwaway
    hashed = f"account={hashlib.sha256(account.encode()).hexdigest()[:12]}"

    def log(workspace_id):
        proxy.log_decision(
            decision="allow",
            code=None,
            scope="session",
            method="GET",
            api_path="/system/version",
            workspace_id=workspace_id,
            account_id=account,
            status=200,
            request_id="00000000-0000-0000-0000-000000000000",
        )

    log(account)  # a personal workspace
    log("team_" + "a" * 32)  # a team
    log(None)  # no session
    personal, team, anonymous = caplog.messages

    assert "workspace=personal " in personal and hashed in personal
    assert "workspace=team_" + "a" * 32 + " " in team and hashed in team
    assert "workspace=- " in anonymous
    assert account not in caplog.text


def test_a_personal_workspace_session_is_logged_as_personal(entered_by_session, caplog):
    """The same through the gateway: its fixtures enter a team workspace, where the raw id never
    showed; a personal workspace is the case the account hash was meant for. Here that workspace
    has no RAGFlow scope, so the call is denied; a denial is logged like an allow."""
    caplog.set_level(logging.INFO, logger="agents_memory.gateway")
    gateway = entered_by_session
    assert gateway.put_session(bearer=gateway.bearer).status_code == 200  # opens: personal
    assert (
        gateway.client.get("/api/v1/system/version").json()["error"]["code"] == "OUTSIDE_WORKSPACE"
    )

    lines = [m for m in caplog.messages if "gateway decision=" in m]
    assert {line.split(" decision=", 1)[1].split(" ", 1)[0] for line in lines} == {
        "session_open",
        "deny",
    }
    assert all("workspace=personal " in line for line in lines)
    assert all(
        f"account={hashlib.sha256(ACCOUNT_ID.encode()).hexdigest()[:12]}" in line for line in lines
    )
    assert ACCOUNT_ID not in caplog.text


def test_forwards_use_stream_pool_and_policy_calls_short_pool(entered):
    n_platform, n_ragflow = len(entered.platform_calls), len(entered.ragflow_calls)
    entered.client.get("/api/v1/datasets/ds-a/documents")
    recorded = entered.platform_calls[n_platform:] + entered.ragflow_calls[n_ragflow:]
    timeouts = {(r.url.host, r.extensions["timeout"]["read"]) for r in recorded}
    assert ("ragflow.test", 180) in timeouts and ("platform.test", 10) in timeouts
    st = entered.client.app.state
    assert st.client._transport is not st.stream_client._transport


def test_platform_calls_carry_the_browser_address_not_a_spoofed_one(entered):
    n = len(entered.platform_calls)
    entered.client.get("/am/v1/me", headers={"X-Forwarded-For": "203.0.113.66"})
    entered.client.get("/api/v1/datasets/ds-a/documents")  # short-pool membership check
    sent = entered.platform_calls[n:]
    assert sent and {r.headers.get("x-forwarded-for") for r in sent} == {"testclient"}


async def test_unreachable_platform_is_store_unavailable(free_port):
    """A dead platform answers 503 STORE_UNAVAILABLE, never a 500 (live repro ``dead_platform_503``)."""
    from types import SimpleNamespace

    import httpx

    from agents_memory.memory.errors import MemoryError, MemoryErrorCode
    from agents_memory.platform.gateway.sessions import platform_json

    async with httpx.AsyncClient() as client:
        state = SimpleNamespace(client=client, platform=f"http://127.0.0.1:{free_port}")
        with pytest.raises(MemoryError) as raised:
            await platform_json(state, "GET", "/am/v1/workspaces", "credential")
    assert raised.value.code is MemoryErrorCode.STORE_UNAVAILABLE


def test_a_fault_the_platform_logs_under_a_gateway_request_counts_for_it(
    gateway, tenant_rows, tmp_path, caplog
):
    """Entering a workspace: the gateway asks the platform for list_documents, whose first use of the
    tenant times out twice; the gateway answers its own error. Both name one id, the one the caller got."""
    from _ragflow_test_fake import FakeHttpClient, FakeResponse
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agents_memory.memory.errors import MemoryError
    from agents_memory.memory.ragflow_models import ModelProfile, apply_model_profile
    from agents_memory.platform.error_handlers import add_error_handlers
    from scripts.acceptance import release

    timeout = FakeResponse({"code": 101, "message": "Timeout accessing embedding model(m)."})
    embedding = {
        "provider": "P",
        "instance": "i",
        "base_url": "https://p.example/v1",
        "api_key": "x",
        "model": "m",
    }
    platform = FastAPI()
    add_error_handlers(platform)  # the platform's own request-id middleware

    @platform.post("/am/v1/tools/list_documents")
    def list_documents():
        fake = (
            FakeHttpClient()
            .script("PUT", "/providers", [FakeResponse({"code": 0, "data": True})] * 2)
            .script("POST", "/providers/P/instances", [timeout, timeout])
        )
        try:
            apply_model_profile(fake, ModelProfile(embedding=embedding, chat=None), "team_a")
        except MemoryError:
            return {
                "workspace_id": "team_a",
                "dataset_id": None,
                "warnings": [{"code": "DATASET_UNAVAILABLE"}],
            }

    upstream = TestClient(platform)

    def through_platform(g, request):
        answer = upstream.post(
            request.url.path, content=request.content, headers=dict(request.headers)
        )
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)

    gateway.on("/am/v1/tools/list_documents", through_platform)
    tenant_rows("team_a", "active", "tok-a")
    r = gateway.enter("team_a")
    assert (
        r.json()["error"]["code"] == "RAGFLOW_UNAVAILABLE"
        and r.json()["error"]["request_id"] == r.headers["X-Request-ID"]
    )
    (tmp_path / "platform-1.log").write_text(caplog.text)
    assert release.faults(tmp_path, {r.headers["X-Request-ID"]}, {"team_a"}) == [
        "provider_unavailable"
    ]
