"""HTTP ``/am/v1`` core (P4-5): identity, keys, workspaces, tools RPC and root aliases.

Real QA Postgres (``AGENTS_MEMORY_TEST_QA_DSN``); fixtures in ``_api_v1_support``. Sign-in,
magic links and password reset are in test_api_v1_auth.py.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
import sqlalchemy as sa
from _api_v1_support import (  # noqa: F401 (fixtures)
    PW,
    _as,
    account,
    app,
    broken_engine,
    client,
    engine,
    key_id,
    mail_recorder,
    personal,
    personal_with_three_keys,
    pinned,
    requires_db,
    session_client,
    team_id,
)

from agents_memory.memory import keymint

V1_ROUTES = {
    ("POST", "/am/v1/auth/session"),
    ("DELETE", "/am/v1/auth/session"),
    ("POST", "/am/v1/auth/password"),
    ("POST", "/am/v1/auth/magic-link"),
    ("POST", "/am/v1/auth/magic-link/redeem"),
    ("POST", "/am/v1/auth/password-reset"),
    ("POST", "/am/v1/auth/password-reset/confirm"),
    ("GET", "/am/v1/me"),
    ("GET", "/am/v1/keys"),
    ("POST", "/am/v1/keys"),
    ("DELETE", "/am/v1/keys/{key_id}"),
    ("POST", "/am/v1/keys/{key_id}/rotate"),
    ("GET", "/am/v1/workspaces"),
    ("GET", "/am/v1/tools"),
    ("POST", "/am/v1/tools/{mcp}"),
    ("GET", "/am/v1/workspaces/{workspace_id}/datasets"),
    ("POST", "/am/v1/workspaces/{workspace_id}/datasets"),
    ("PATCH", "/am/v1/workspaces/{workspace_id}/datasets/{dataset_id}"),
    ("DELETE", "/am/v1/workspaces/{workspace_id}/datasets/{dataset_id}"),
}
TEAM_ROUTES = {
    ("POST", "/am/v1/teams"),
    ("GET", "/am/v1/teams"),
    ("GET", "/am/v1/teams/{team_id}"),
    ("DELETE", "/am/v1/teams/{team_id}"),
    ("GET", "/am/v1/teams/{team_id}/members"),
    ("POST", "/am/v1/teams/{team_id}/members"),
    ("PATCH", "/am/v1/teams/{team_id}/members/{user_id}"),
    ("DELETE", "/am/v1/teams/{team_id}/members/me"),
    ("DELETE", "/am/v1/teams/{team_id}/members/{user_id}"),
    ("POST", "/am/v1/teams/{team_id}/transfer"),
    ("POST", "/am/v1/teams/{team_id}/invites"),
    ("GET", "/am/v1/teams/{team_id}/invites"),
    ("GET", "/am/v1/invites"),
    ("DELETE", "/am/v1/teams/{team_id}/invites/{invite_id}"),
    ("POST", "/am/v1/invites/{invite_id}/accept"),
    ("POST", "/am/v1/invites/{invite_id}/decline"),
    ("GET", "/am/v1/teams/{team_id}/retention"),
    ("PUT", "/am/v1/teams/{team_id}/retention"),
    ("POST", "/am/v1/teams/{team_id}/retention/runs"),
}
AGENT_ROUTES = {
    ("POST", "/am/v1/agent/messages"),
    ("GET", "/am/v1/a2a/peers"),
    ("GET", "/am/v1/a2a/peers/{peer_id}/skills"),
    ("POST", "/am/v1/a2a/peers/{peer_id}/calls"),
}


def _routes(app) -> set[tuple[str, str]]:
    return {
        (method.upper(), path) for path, item in app.openapi()["paths"].items() for method in item
    }


def _v1_components(spec: dict) -> dict:
    v1 = {p: item for p, item in spec["paths"].items() if p.startswith("/am/v1")}
    names = set(re.findall(r"#/components/schemas/([\w.-]+)", json.dumps(v1)))
    return {n: spec["components"]["schemas"][n] for n in names}


def test_routes_table_contains_core(app):
    assert V1_ROUTES <= _routes(app)


def test_routes_table_contains_agent_and_a2a(app):
    assert AGENT_ROUTES <= _routes(app)


def test_routes_table_contains_team_admin(app):
    assert TEAM_ROUTES <= _routes(app)
    paths = list(app.openapi()["paths"])
    assert paths.index("/am/v1/teams/{team_id}/members/me") < paths.index(
        "/am/v1/teams/{team_id}/members/{user_id}"
    )


@requires_db
def test_create_key_201_location_and_pin(session_client, team_id):
    r = session_client.post(
        "/am/v1/keys", json={"label": "ci", "workspace_id": team_id, "password": PW}
    )
    assert r.status_code == 201 and r.headers["location"] == f"/am/v1/keys/{r.json()['key_id']}"
    assert r.json()["pinned_workspace_id"] == team_id and r.json()["api_key"].startswith("sk_am_")


@requires_db
def test_create_key_for_foreign_workspace_is_closed(session_client):
    r = session_client.post(
        "/am/v1/keys", json={"workspace_id": f"team_{uuid.uuid4().hex}", "password": PW}
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@requires_db
def test_delete_204_and_rotate_marks_reason(personal, session_client, key_id):
    new = session_client.post(f"/am/v1/keys/{key_id}/rotate", json={"password": PW})
    assert new.status_code == 201 and new.json()["replaces"] == key_id
    assert new.headers["location"] == f"/am/v1/keys/{new.json()['key_id']}"
    rows = personal.get("/am/v1/keys", params={"include_revoked": True}).json()["keys"]
    assert {k["key_id"]: k["revoked_reason"] for k in rows}[key_id] == "rotated"
    assert personal.delete(f"/am/v1/keys/{new.json()['key_id']}").status_code == 204
    assert (
        personal.delete(f"/am/v1/keys/{new.json()['key_id']}").json()["error"]["code"]
        == "NOT_FOUND"
    )


@requires_db
def test_malformed_key_id_is_not_found(personal, session_client):
    for r in (
        personal.delete("/am/v1/keys/not-a-uuid"),
        session_client.post("/am/v1/keys/not-a-uuid/rotate", json={"password": PW}),
    ):
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@requires_db
def test_a_key_cannot_mint_or_rotate_keys(personal, key_id):  # MSEC-07
    for r in (
        personal.post("/am/v1/keys", json={"password": PW}),
        personal.post(f"/am/v1/keys/{key_id}/rotate", json={"password": PW}),
    ):
        assert r.status_code == 403 and r.json()["error"]["code"] == "SESSION_REQUIRED"
        assert (
            "www-authenticate" not in r.headers
        )  # the gateway keeps a session that lent this key (F13)


@requires_db
def test_key_expiry_ends_the_key(app, session_client, engine):
    made = session_client.post(
        "/am/v1/keys", json={"label": "short", "expires_days": 30, "password": PW}
    ).json()
    assert made["expires_at"]
    assert _as(app, made["api_key"]).get("/am/v1/me").status_code == 200
    with engine.begin() as c:
        c.execute(
            sa.text(
                "UPDATE agents_memory.api_keys SET expires_at = now() - interval '1 second' WHERE id = :i"
            ),
            {"i": made["key_id"]},
        )
    r = _as(app, made["api_key"]).get("/am/v1/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"
    assert made["key_id"] not in {
        k["key_id"] for k in session_client.get("/am/v1/keys").json()["keys"]
    }
    listed = session_client.get("/am/v1/keys", params={"include_revoked": True}).json()["keys"]
    assert {k["key_id"]: k["status"] for k in listed}[made["key_id"]] == "expired"
    r = session_client.post(f"/am/v1/keys/{made['key_id']}/rotate", json={"password": PW})
    assert r.status_code == 404


@requires_db
def test_pinned_key_on_keys_is_403(pinned):
    r = pinned.get("/am/v1/keys")
    assert r.status_code == 403 and r.json()["error"]["code"] == "PINNED_KEY_NOT_ALLOWED"


@requires_db
def test_me_reports_key_kind(personal, pinned, account, team_id):
    me = personal.get("/am/v1/me").json()
    assert me == {
        "user_id": account.user_id,
        "email": account.email,
        "auth_method": "key",
        "key_kind": "personal",
        "pinned_workspace_id": None,
        "language": None,
    }
    me = pinned.get("/am/v1/me").json()
    assert me["key_kind"] == "pinned" and me["pinned_workspace_id"] == team_id


def test_401_has_www_authenticate(client):
    r = client.get("/am/v1/me")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


@requires_db
def test_store_outage_is_503_retry_after(personal, broken_engine):
    r = personal.get("/am/v1/keys")
    assert (
        r.status_code == 503
        and r.json()["error"]["code"] == "STORE_UNAVAILABLE"
        and r.headers["retry-after"] == "30"
    )


def test_openapi_bearer_and_no_legacy_fields(app):
    spec = app.openapi()
    assert spec["components"]["securitySchemes"]["bearerAuth"] == {
        "type": "http",
        "scheme": "bearer",
    }
    ops = [
        op
        for path, item in spec["paths"].items()
        if path.startswith("/am/v1")
        for op in item.values()
    ]
    assert ops and all(
        op.get("x-am-credentials") in (["personal"], ["personal", "pinned"], []) for op in ops
    )
    assert not re.search(r'"(tenant|tenant_id|sub|invitee_sub)"', json.dumps(_v1_components(spec)))


@requires_db
def test_workspaces_and_tool_catalog(personal, team_id):
    ids = {w["workspace_id"] for w in personal.get("/am/v1/workspaces").json()["workspaces"]}
    assert team_id in ids
    tools = personal.get("/am/v1/tools").json()["tools"]
    assert len(tools) == 26 and set(tools[0]) == {"name", "description", "input_schema"}
    r = personal.post("/am/v1/tools/no_such_tool", json={})
    assert r.status_code == 404 and r.json()["error"]["code"] == "UNKNOWN_TOOL"


@requires_db
def test_keys_pagination(personal_with_three_keys):
    p1 = personal_with_three_keys.get("/am/v1/keys", params={"limit": 2}).json()
    p2 = personal_with_three_keys.get(
        "/am/v1/keys", params={"limit": 2, "cursor": p1["next_cursor"]}
    ).json()
    assert len(p1["keys"]) == 2 and len(p2["keys"]) == 1 and p2["next_cursor"] is None
    assert not {k["key_id"] for k in p1["keys"]} & {k["key_id"] for k in p2["keys"]}


KEY_ROW_FIELDS = {  # GET /am/v1/keys, one key (I-055: the last three)
    "key_id",
    "label",
    "host",
    "status",
    "created_at",
    "revoked_at",
    "revoked_reason",
    "expires_at",
    "pinned_workspace_id",
    "key_prefix",
    "key_last4",
    "last_used_at",
}


def _named(spec: dict, ref: str) -> dict:
    return spec["components"]["schemas"][ref.rsplit("/", 1)[1]]


def test_openapi_documents_a_keys_shape_and_last_use(app):
    """The key list answers a model, so a client's generated types carry the three fields."""
    spec = app.openapi()
    operation = spec["paths"]["/am/v1/keys"]["get"]
    page = _named(
        spec, operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    )
    row = _named(spec, page["properties"]["keys"]["items"]["$ref"])
    assert set(row["properties"]) == KEY_ROW_FIELDS
    # Each of the three is null for a key minted before 0025, so none is required.
    assert not {"key_prefix", "key_last4", "last_used_at"} & set(row.get("required", []))
    assert operation["x-am-credentials"] == ["personal"]


@requires_db
def test_keys_list_their_shape_and_their_last_use(app, session_client, engine, monkeypatch):
    """One use of a key writes its last use; its shape is written when it is minted (I-055)."""
    made = session_client.post("/am/v1/keys", json={"label": "shaped", "password": PW}).json()
    key, made_id = made["api_key"], made["key_id"]

    def listed():
        return {k["key_id"]: k for k in session_client.get("/am/v1/keys").json()["keys"]}[made_id]

    fresh = listed()
    assert (fresh["key_prefix"], fresh["key_last4"], fresh["last_used_at"]) == (
        key[:10],
        key[-4:],
        None,
    )
    assert _as(app, key).get("/am/v1/me").status_code == 200
    used = listed()
    assert used["last_used_at"]
    assert (used["key_prefix"], used["key_last4"]) == (key[:10], key[-4:])
    # The listing never carries enough to use the key: not its middle, not the whole.
    every = session_client.get("/am/v1/keys", params={"include_revoked": True}).text
    assert key[10:-4] not in every and key not in every

    # A key minted before 0025 has no shape; a use writes only its last use. (This process
    # tried the key a moment ago and tries again only after an interval: start it over.)
    monkeypatch.setattr(keymint, "_use", keymint.KeyUseThrottle())
    with engine.begin() as c:
        c.execute(
            sa.text(
                "UPDATE agents_memory.api_keys SET key_prefix = NULL, key_last4 = NULL,"
                " last_used_at = NULL WHERE id = :i"
            ),
            {"i": made_id},
        )
    older = listed()
    assert (older["key_prefix"], older["key_last4"], older["last_used_at"]) == (None, None, None)
    assert _as(app, key).get("/am/v1/me").status_code == 200
    after = listed()
    assert after["last_used_at"]
    assert (after["key_prefix"], after["key_last4"]) == (None, None)


def test_bad_cursor_is_400(client):
    from agents_memory.platform.app import Page, page_params

    assert page_params(limit=2, cursor=None) == Page(limit=2, offset=0)
    assert Page(limit=2, offset=0).wrap([{"a": 1}, {"a": 2}, {"a": 3}], "items")["items"] == [
        {"a": 1},
        {"a": 2},
    ]
    nxt = Page(limit=2, offset=0).wrap([{}, {}, {}], "items")["next_cursor"]
    assert page_params(limit=2, cursor=nxt) == Page(limit=2, offset=2)
    with pytest.raises(Exception) as exc:
        page_params(limit=2, cursor="!!")
    assert getattr(exc.value, "code", None).value == "VALIDATION_ERROR"
