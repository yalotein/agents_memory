"""P5-2: the gateway lends the session credential only to allowlisted ``/am/v1`` paths."""

import httpx
import pytest
from _repo_test_support import requires_db

from agents_memory.platform.gateway.proxy import may_inject_identity

SO = {"Origin": "http://testserver"}


@pytest.mark.parametrize(
    "path,hdr,expected",
    [
        ("/am/v1/teams/team_a/members", {"x-am-workbench": "1"}, True),
        ("/am/v1/tools/list_annotations", {"x-am-workbench": "1"}, True),
        ("/am/v1/keys/k1/rotate", {"x-am-workbench": "1"}, True),
        ("/am/v1/teams", {}, False),  # cross-site form or the RAGFlow SPA
        (
            "/am/v1/me",
            {"x-am-workbench": "1", "authorization": "Bearer x"},
            False,
        ),  # the caller's header wins
        ("/am/v1/auth/session", {"x-am-workbench": "1"}, False),
        ("/am/v1/tools/../keys", {"x-am-workbench": "1"}, False),
        ("/teams", {"x-am-workbench": "1"}, False),  # root aliases never get the session
        ("/am/v1/workspaces/team_a/datasets", {"x-am-workbench": "1"}, True),
        ("/am/v1/workspaces/team_a/datasets/ds-n", {"x-am-workbench": "1"}, True),
        ("/am/v1/workspaces/team_a/datasets/ds-n/documents", {"x-am-workbench": "1"}, False),
        ("/am/v1/workspaces/team_a", {"x-am-workbench": "1"}, False),
    ],
)
def test_may_inject_identity(path, hdr, expected):
    assert may_inject_identity("POST", path, hdr) is expected


@requires_db
def test_cookie_without_header_forwards_no_credential(entered):
    n = len(entered.platform_calls)
    entered.client.post("/am/v1/teams", json={"name": "x"}, headers=SO)
    assert (
        len(entered.platform_calls) == n + 1
        and "authorization" not in entered.platform_calls[-1].headers
    )


@requires_db
def test_workbench_header_injects_the_session_credential(entered):
    entered.client.post("/am/v1/tools/recall", json={}, headers={"X-AM-Workbench": "1", **SO})
    assert entered.platform_calls[-1].headers["authorization"] == f"Bearer {entered.bearer}"


@requires_db
def test_platform_401_on_an_injected_call_ends_the_session(entered):
    # The platform's UNAUTHORIZED always carries WWW-Authenticate (error_handlers.render_error).
    entered.on(
        "/am/v1/teams",
        lambda g, request: httpx.Response(401, json={}, headers={"WWW-Authenticate": "Bearer"}),
    )
    r = entered.client.get("/am/v1/teams", headers={"X-AM-Workbench": "1"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "NO_SESSION"
    assert entered.store.get(entered.cookie_value) is None


@requires_db
def test_wrong_reauth_password_keeps_the_session(entered):
    refused = b'{"error": {"code": "INVALID_CREDENTIALS"}}'  # an unread stream: the gateway forwards with aiter_raw()
    entered.on(
        "/am/v1/keys",
        lambda g, request: httpx.Response(
            401, headers={"content-type": "application/json"}, stream=httpx.ByteStream(refused)
        ),
    )
    r = entered.client.post(
        "/am/v1/keys", json={"password": "typo"}, headers={"X-AM-Workbench": "1", **SO}
    )
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert entered.store.get(entered.cookie_value) is not None


@requires_db
def test_key_sign_in_minting_keeps_the_session(entered):  # NEW-015, ruling F13
    refused = b'{"error": {"code": "SESSION_REQUIRED"}}'
    entered.on(
        "/am/v1/keys",
        lambda g, request: httpx.Response(
            403, headers={"content-type": "application/json"}, stream=httpx.ByteStream(refused)
        ),
    )
    r = entered.client.post(
        "/am/v1/keys", json={"password": "pw"}, headers={"X-AM-Workbench": "1", **SO}
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "SESSION_REQUIRED"
    assert entered.store.get(entered.cookie_value) is not None


@requires_db
def test_conf_json_names_the_workspace(entered):
    conf = entered.client.get("/conf.json").json()
    assert conf.items() >= {"workspaceName": "Team A", "workspaceKind": "team"}.items()


@requires_db
def test_conf_json_without_a_session_adds_nothing(gateway):
    assert "workspaceName" not in gateway.client.get("/conf.json").json()


@requires_db
def test_gateway_never_injects_cookie_identity_into_mcp(
    entered,
):  # cookie + X-AM-Workbench: 1, no Authorization
    n = len(entered.platform_calls)
    entered.client.post(
        "/am/v1/mcp/",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"x-am-workbench": "1", **SO},
    )
    assert (
        len(entered.platform_calls) == n + 1
        and "authorization" not in entered.platform_calls[-1].headers
    )


@pytest.mark.parametrize("tool", ["list_annotations", "create_annotation", "delete_annotation"])
def test_viewer_annotation_tools_get_the_session_identity_only_with_the_header(tool):
    path = f"/am/v1/tools/{tool}"
    assert may_inject_identity("POST", path, {"x-am-workbench": "1"}) is True
    assert may_inject_identity("POST", path, {}) is False
    assert (
        may_inject_identity("POST", path, {"x-am-workbench": "1", "authorization": "Bearer caller"})
        is False
    )
