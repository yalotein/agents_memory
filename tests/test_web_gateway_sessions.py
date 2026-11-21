"""Gateway sessions in Postgres: restart survival, fail-closed without a store, bounded caches."""

import httpx

from extensions.custom_services.langchain_agent.gateway.datasets import (
    DOCUMENT_CACHE_LIMIT,
    dataset_document_ids,
)
from extensions.memory._repo_test_support import requires_db


@requires_db
def test_session_survives_gateway_restart(make_gateway):
    with make_gateway() as g1:
        cookie = g1.enter("team_a").cookies["am_workspace_session"]
    with make_gateway() as g2:
        g2.client.cookies.set("am_workspace_session", cookie)
        assert g2.client.get("/workbench/session").status_code == 200


def test_without_a_dsn_session_routes_fail_closed(gateway_without_store):
    r = gateway_without_store.get("/workbench/session")
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"
    gateway_without_store.cookies.set("am_workspace_session", "x" * 43)
    r = gateway_without_store.get("/api/v1/datasets/ds-a/documents")
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"
    assert gateway_without_store.delete("/workbench/session").status_code == 503


@requires_db
def test_document_cache_is_bounded(entered):  # 300 distinct dataset ids
    for i in range(300):
        entered.run(dataset_document_ids(entered.state, f"ds-{i}"))
    assert len(entered.state.dataset_document_cache) <= DOCUMENT_CACHE_LIMIT == 256


# -- P5-2: sessions without key minting ------------------------------------------------

SO = {"Origin": "http://testserver"}  # P0-5 same-origin check for cookie-bearing writes


def answer_401(g, request):
    return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED"}})


def delete_session_row_then_answer_200(g, request):  # the sweeper deletes the row mid-request
    g.store.delete(g.client.cookies["am_workspace_session"])
    return httpx.Response(200, json={"workspaces": g.directory})


@requires_db
def test_session_sign_in_mints_no_key(entered_by_session):  # Bearer ams_..., /am/v1/me auth_method "session"
    r = entered_by_session.response
    assert r.status_code == 200
    assert set(r.json()) == {"workspace_id", "workspace_name", "dataset_id", "expires_at", "language"}
    assert r.json()["workspace_id"] == "u_a" and r.json()["dataset_id"] is None  # personal, no preparation
    assert not [c for c in entered_by_session.platform_calls if c.url.path in ("/am/v1/keys", "/provision-key")]
    assert not [c for c in entered_by_session.platform_calls if c.url.path.endswith("/list_documents")]


@requires_db
def test_other_bearers_are_401_before_any_platform_call(make_gateway):
    with make_gateway() as g:
        r = g.put_session(bearer="eyJhbGciOiJIUzI1NiJ9.e30.sig")
        assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"
        assert not g.platform_calls


@requires_db
def test_pinned_key_cannot_open_a_session(make_gateway):  # /am/v1/me: pinned_workspace_id="team_a"
    with make_gateway() as g:
        r = g.put_session(bearer="sk_am_pinned", body={"workspace_id": "team_a"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "PINNED_KEY_NOT_ALLOWED"


@requires_db
def test_workspace_outside_the_directory_is_404(make_gateway):
    with make_gateway() as g:
        r = g.put_session(body={"workspace_id": "team_x"})
        assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@requires_db
def test_get_returns_the_session_shape(entered):
    r = entered.client.get("/workbench/session")
    assert r.status_code == 200
    assert r.json() | {"expires_at": None} == {"workspace_id": "team_a", "workspace_name": "Team A",
                                               "dataset_id": "ds-a", "expires_at": None, "language": None}


@requires_db
def test_get_after_leaving_the_workspace_is_404_and_keeps_the_session(entered):
    entered.directory[:] = [w for w in entered.directory if w["workspace_id"] != "team_a"]
    r = entered.client.get("/workbench/session")
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
    assert entered.store.get(entered.cookie_value) is not None


@requires_db
def test_platform_401_ends_the_session(entered_by_session):
    entered_by_session.on("/am/v1/workspaces", answer_401)
    sid = entered_by_session.client.cookies["am_workspace_session"]
    r = entered_by_session.client.get("/workbench/session")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NO_SESSION"
    assert entered_by_session.store.get(sid) is None


@requires_db
def test_delete_revokes_the_platform_session(entered_by_session):
    bearer = entered_by_session.bearer
    assert entered_by_session.client.delete("/workbench/session", headers=SO).status_code == 204
    last = entered_by_session.platform_calls[-1]
    assert (last.method, last.url.path) == ("DELETE", "/am/v1/auth/session")
    assert last.headers["authorization"] == f"Bearer {bearer}"


@requires_db
def test_row_swept_mid_request_is_401_no_session(entered_by_session):
    entered_by_session.on("/am/v1/workspaces", delete_session_row_then_answer_200)
    r = entered_by_session.client.get("/workbench/session")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NO_SESSION"


@requires_db
def test_switch_reuses_the_sealed_credential_and_rotates_the_cookie(entered):
    old = entered.client.cookies["am_workspace_session"]
    r = entered.client.put("/workbench/session", json={"workspace_id": "team_a"},
                           headers={"X-AM-Workbench": "1", **SO})
    assert r.status_code == 200 and r.json()["dataset_id"] == "ds-a"
    assert entered.platform_calls[-1].headers["authorization"] == f"Bearer {entered.bearer}"
    assert entered.client.cookies["am_workspace_session"] != old and entered.store.get(old) is None


@requires_db
def test_delete_is_204_and_post_alias_is_deprecated(entered):
    r = entered.client.post("/workbench/session", json={"workspace_id": "team_a"},
                            headers={"X-AM-Workbench": "1", **SO})
    assert r.status_code == 200 and r.headers["deprecation"] == "true"
    assert r.headers["link"] == '</workbench/session>; rel="successor-version"'
    bad = entered.client.put("/workbench/session", content="{}", headers={"Content-Type": "text/plain", **SO})
    assert bad.status_code == 415
    assert entered.client.delete("/workbench/session", headers=SO).status_code == 204
    assert entered.client.get("/workbench/session").json()["error"]["code"] == "NO_SESSION"


@requires_db
def test_switching_workspace_does_not_evict_another_browser(make_gateway):  # cap 5 per account
    with make_gateway() as g:
        others = []
        for _ in range(4):
            g.client.cookies.clear()
            assert g.put_session().status_code == 200
            others.append(g.client.cookies["am_workspace_session"])
        g.client.cookies.clear()
        assert g.put_session().status_code == 200  # the fifth browser, then it switches workspace
        r = g.client.put("/workbench/session", json={"workspace_id": "team_a"}, headers={"X-AM-Workbench": "1", **SO})
        assert r.status_code == 200
        assert all(g.store.get(sid) is not None for sid in others)


@requires_db
def test_ragflow_logout_revokes_the_platform_session(gateway):
    r = gateway.put_session(bearer="ams_session_a", body={"workspace_id": "team_a"})
    assert r.status_code == 200, r.text
    sid = gateway.client.cookies["am_workspace_session"]
    assert gateway.client.post("/api/v1/auth/logout", headers=SO).json()["data"] is True
    assert gateway.store.get(sid) is None
    last = gateway.platform_calls[-1]
    assert (last.method, last.url.path) == ("DELETE", "/am/v1/auth/session")
    assert last.headers["authorization"] == "Bearer ams_session_a"


@requires_db
def test_ragflow_logout_revokes_even_after_the_workspace_is_gone(gateway):  # user removed from team_a
    r = gateway.put_session(bearer="ams_session_a", body={"workspace_id": "team_a"})
    assert r.status_code == 200, r.text
    sid = gateway.client.cookies["am_workspace_session"]
    gateway.directory[:] = [w for w in gateway.directory if w["workspace_id"] != "team_a"]
    r = gateway.client.post("/api/v1/auth/logout", headers=SO)
    assert r.status_code == 200 and r.json()["data"] is True
    assert gateway.store.get(sid) is None
    last = gateway.platform_calls[-1]
    assert (last.method, last.url.path) == ("DELETE", "/am/v1/auth/session")
    assert last.headers["authorization"] == "Bearer ams_session_a"
