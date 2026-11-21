"""P0-5: caller credentials win, cross-origin cookie mutations are refused, cookies are strict."""

import pytest


def test_caller_authorization_wins_over_cookie_session(entered):
    entered.client.post("/memory/tools/recall", json={}, headers={"Authorization": "Bearer key-b", "Origin": "http://testserver"})
    assert entered.platform_calls[-1].headers["authorization"] == "Bearer key-b"


def test_cookie_key_injected_only_without_header(entered):
    entered.client.post("/memory/tools/recall", json={}, headers={"Origin": "http://testserver"})
    assert entered.platform_calls[-1].headers["authorization"] == "Bearer am-key-a"


@pytest.mark.parametrize("hdrs", [{"Origin": "http://evil.test"}, {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "cross-site"}])
def test_cross_origin_cookie_mutation_rejected(entered, hdrs):
    n = len(entered.ragflow_calls)
    r = entered.client.post("/api/v1/chats", json={}, headers=hdrs)
    assert r.status_code == 403 and len(entered.ragflow_calls) == n
    assert r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"


def test_cross_origin_platform_cookie_mutation_rejected(entered):
    n = len(entered.platform_calls)
    r = entered.client.post("/memory/tools/recall", json={}, headers={"Origin": "http://evil.test"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    assert r.json()["error"]["details"] == {"reason": "cross_origin"}
    assert len(entered.platform_calls) == n


def test_cookie_mutation_without_browser_headers_allowed(entered):
    assert entered.client.post("/api/v1/chats", json={"name": "c"}).status_code == 200


def test_session_entry_requires_json_and_same_origin(gateway):
    h = {"Authorization": "Bearer am-key-a"}
    assert gateway.client.post("/workbench/session", content='{"workspace_id":"team_a"}', headers={**h, "Content-Type": "text/plain"}).status_code == 400
    assert gateway.client.post("/workbench/session", json={"workspace_id": "team_a"}, headers={**h, "Origin": "http://evil.test"}).status_code == 403
    assert not gateway.platform_calls


def test_workbench_language_and_leave_require_same_origin(entered):
    assert entered.client.post("/workbench/language", json={"language": "en"}, headers={"Origin": "http://evil.test"}).status_code == 403
    assert entered.client.delete("/workbench/session", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert entered.client.cookies.get("am_workspace_session")


def test_cookies_are_strict(entered):
    assert "samesite=strict" in entered.entry_response.headers["set-cookie"].lower()
    r = entered.client.post("/workbench/language", json={"language": "en"}, headers={"Origin": "http://testserver"})
    assert "samesite=strict" in r.headers["set-cookie"].lower()
