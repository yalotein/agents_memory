"""HTTP ``/am/v1`` core (P4-5): identity, keys, workspaces, tools RPC and root aliases.

Real QA Postgres (``AGENTS_MEMORY_TEST_QA_DSN``); accounts come from ``accounts.create_account``
and mail goes to a recording backend.
"""

from __future__ import annotations

import json
import re
import uuid
from types import SimpleNamespace

import _repo_test_support as _support
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from agents_memory.memory import accounts, keymint, mail, teams
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.platform import app as app_module
from agents_memory.platform.app import create_app

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(_APP_URL is None, reason="requires explicit loopback QA database")
PW = "pw-0123456789"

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


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delattr(app_module._db_engine, "_engine", raising=False)
    monkeypatch.delattr(app_module._memory_repo, "_repo", raising=False)
    application = create_app()
    with TestClient(application):  # runs the lifespan, which disposes the engine at exit
        yield application


@pytest.fixture
def client(app):
    return TestClient(app)


def _as(app, credential: str) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {credential}"})


@pytest.fixture
def engine():
    """Seeds and cleanup run as the owner (row-level security); the app under test uses am_app."""
    eng = sa.create_engine(_support._OWNER_URL, connect_args={"connect_timeout": 5})
    made = SimpleNamespace(users=[], teams=[], emails=[])
    eng.made = made  # type: ignore[attr-defined]
    yield eng
    with eng.begin() as c:
        for table in (
            "investigation_events",
            "team_policies",
            "api_keys",
            "memberships",
            "membership_events",
        ):
            c.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = ANY(:t)"),
                {"t": made.teams},
            )
        c.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = ANY(:t)"), {"t": made.teams}
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE sub = ANY(:u)"), {"u": made.users}
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u)"), {"u": made.users}
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.auth_mail_log WHERE email_norm = ANY(:e)"),
            {"e": made.emails},
        )
    eng.dispose()


@pytest.fixture
def account(engine):
    email = f"v1-{uuid.uuid4().hex[:10]}@example.com"
    with engine.begin() as c:
        user = accounts.create_account(c, email=email, password=PW)
    engine.made.users.append(user["user_id"])
    engine.made.emails += [email, "nobody@example.com"]
    return SimpleNamespace(email=email, password=PW, user_id=user["user_id"])


def _mint(engine, user_id: str, team: str | None = None) -> tuple[str, str]:
    with engine.begin() as c:
        if team:
            return keymint.mint_key(c, sub=user_id, tenant=team, user=user_id, tenant_origin="team")
        return keymint.mint_key(c, sub=user_id, tenant=user_id, user=user_id)


@pytest.fixture
def personal(app, engine, account):
    return _as(app, _mint(engine, account.user_id)[0])


@pytest.fixture
def key_id(engine, account):
    return _mint(engine, account.user_id)[1]


@pytest.fixture
def team_id(engine, account):
    with engine.begin() as c:
        team = teams.create_team(c, display_name="v1-team", created_by=account.user_id)["tenant"]
    engine.made.teams.append(team)
    return team


@pytest.fixture
def pinned(app, engine, account, team_id):
    return _as(app, _mint(engine, account.user_id, team=team_id)[0])


@pytest.fixture
def session_client(app, client, account):
    r = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": account.password}
    )
    assert r.status_code == 200 and r.json()["access_token"].startswith("ams_")
    return _as(app, r.json()["access_token"])


@pytest.fixture
def personal_with_three_keys(personal, engine, account):
    _mint(engine, account.user_id)
    _mint(engine, account.user_id)
    return personal


@pytest.fixture
def broken_engine(app, monkeypatch):
    dead = sa.create_engine(
        sa.engine.make_url(_APP_URL).set(port=1), connect_args={"connect_timeout": 2}
    )
    monkeypatch.setitem(vars(app_module._db_engine), "_engine", dead)
    yield dead
    dead.dispose()


@pytest.fixture
def mail_recorder(monkeypatch):
    sent: list = []
    monkeypatch.setitem(mail.BACKENDS, "record", sent.append)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no-reply@example.com>")

    return _Recorder(sent)


class _Recorder:
    """The recording mail backend's messages; ``token`` reads the newest link of a purpose."""

    def __init__(self, raw: list):
        self.raw = raw

    @property
    def sent(self) -> list:
        return [SimpleNamespace(to=m["To"]) for m in self.raw]

    def token(self, purpose: str) -> str:
        bodies = "\n".join(m.get_content() for m in self.raw)
        return re.findall(rf"#/auth/{purpose}\?token=(\S+)", bodies)[-1]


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
def test_minting_asks_the_password_every_time(session_client):  # ruling F1
    r = session_client.post("/am/v1/keys", json={"label": "no-pw"})
    assert r.status_code == 400 and r.json()["error"]["details"]["fields"][0]["field"] == "password"
    r = session_client.post("/am/v1/keys", json={"label": "bad-pw", "password": "not-the-password"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert session_client.post("/am/v1/keys", json={"password": PW}).status_code == 201
    assert (
        session_client.post("/am/v1/keys", json={"password": "not-the-password"}).status_code == 401
    )


@requires_db
def test_wrong_reauth_passwords_are_throttled_and_end_the_session(client, session_client, account):
    # A stolen session is no oracle: the miss that trips the throttle also revokes the session (NEW-023).
    for _ in range(9):
        assert (
            session_client.post("/am/v1/keys", json={"password": "not-the-password"}).status_code
            == 401
        )
    r = session_client.post(
        f"/am/v1/keys/{uuid.uuid4()}/rotate", json={"password": "not-the-password"}
    )
    assert (
        r.status_code == 429
        and r.json()["error"]["code"] == "RATE_LIMITED"
        and r.headers["retry-after"]
    )
    assert session_client.get("/am/v1/me").status_code == 401
    good = {"email": account.email, "password": account.password}
    assert (
        client.post("/am/v1/auth/session", json=good).status_code == 429
    )  # until the window passes


@requires_db
def test_sign_in_misses_alone_do_not_end_a_session(client, session_client, account):
    # Anyone who knows the email can fill the throttle; that refuses re-auth but keeps the session.
    wrong = {"email": account.email, "password": "not-the-password"}
    for _ in range(10):
        assert client.post("/am/v1/auth/session", json=wrong).status_code == 401
    r = session_client.post("/am/v1/keys", json={"password": PW})
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert session_client.get("/am/v1/me").status_code == 200


@requires_db
def test_reauth_and_sign_in_share_one_failure_count(client, session_client, account):  # NEW-012
    for _ in range(5):
        assert (
            session_client.post("/am/v1/keys", json={"password": "not-the-password"}).status_code
            == 401
        )
    wrong = {"email": account.email, "password": "not-the-password"}
    for _ in range(5):
        assert client.post("/am/v1/auth/session", json=wrong).status_code == 401
    good = {"email": account.email, "password": account.password}
    assert client.post("/am/v1/auth/session", json=good).status_code == 429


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
def test_password_reset_revokes_keys(client, account, key_id, engine, mail_recorder):
    client.post("/am/v1/auth/password-reset", json={"email": account.email})
    r = client.post(
        "/am/v1/auth/password-reset/confirm",
        json={"token": mail_recorder.token(purpose="reset"), "password": "new-password-123"},
    )
    assert r.status_code == 200
    with engine.connect() as c:
        row = c.execute(
            sa.text("SELECT status, revoked_reason FROM agents_memory.api_keys WHERE id = :i"),
            {"i": key_id},
        ).one()
    assert tuple(row) == ("revoked", "password_reset")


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
def test_rpc_accepts_session_token_as_personal(
    session_client,
):  # account created, POST /am/v1/auth/session, ams_ token
    assert (
        session_client.post("/am/v1/tools/list_workspaces", json={}).json()["workspaces"][0]["kind"]
        == "personal"
    )


@requires_db
def test_workspaces_and_tool_catalog(personal, team_id):
    ids = {w["workspace_id"] for w in personal.get("/am/v1/workspaces").json()["workspaces"]}
    assert team_id in ids
    tools = personal.get("/am/v1/tools").json()["tools"]
    assert len(tools) == 26 and set(tools[0]) == {"name", "description", "input_schema"}
    r = personal.post("/am/v1/tools/no_such_tool", json={})
    assert r.status_code == 404 and r.json()["error"]["code"] == "UNKNOWN_TOOL"


@requires_db
def test_logout_revokes_the_session_token(session_client):
    assert session_client.delete("/am/v1/auth/session").status_code == 204
    assert session_client.get("/am/v1/me").status_code == 401


@requires_db
def test_magic_link_unknown_and_known_both_202(
    client, account, mail_recorder
):  # mail_recorder: the recording mail backend
    for email in (account.email, "nobody@example.com"):
        assert client.post("/am/v1/auth/magic-link", json={"email": email}).status_code == 202
    assert [m.to for m in mail_recorder.sent] == [account.email]


def test_magic_link_unconfigured_503(client, monkeypatch):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    r = client.post("/am/v1/auth/magic-link", json={"email": "a@example.com"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "MAIL_NOT_CONFIGURED"


@requires_db
def test_magic_link_sixth_request_429_retry_after(client, account, mail_recorder):
    codes = [client.post("/am/v1/auth/magic-link", json={"email": account.email}) for _ in range(6)]
    assert codes[-1].status_code == 429 and int(codes[-1].headers["retry-after"]) > 0


@requires_db
def test_redeem_twice_second_is_link_invalid(client, account, mail_recorder):
    client.post("/am/v1/auth/magic-link", json={"email": account.email})
    token = mail_recorder.token(purpose="magic")
    assert (
        client.post("/am/v1/auth/magic-link/redeem", json={"token": token}).json()["user_id"]
        == account.user_id
    )
    assert (
        client.post("/am/v1/auth/magic-link/redeem", json={"token": token}).json()["error"]["code"]
        == "LINK_INVALID"
    )


@requires_db
def test_reset_confirm_sets_password_then_session_login_works(client, account, mail_recorder):
    client.post("/am/v1/auth/password-reset", json={"email": account.email})
    r = client.post(
        "/am/v1/auth/password-reset/confirm",
        json={"token": mail_recorder.token(purpose="reset"), "password": "new-password-123"},
    )
    assert r.status_code == 200 and r.json()["access_token"].startswith("ams_")
    assert (
        client.post(
            "/am/v1/auth/session", json={"email": account.email, "password": "new-password-123"}
        ).status_code
        == 200
    )


@requires_db
def test_keys_pagination(personal_with_three_keys):
    p1 = personal_with_three_keys.get("/am/v1/keys", params={"limit": 2}).json()
    p2 = personal_with_three_keys.get(
        "/am/v1/keys", params={"limit": 2, "cursor": p1["next_cursor"]}
    ).json()
    assert len(p1["keys"]) == 2 and len(p2["keys"]) == 1 and p2["next_cursor"] is None
    assert not {k["key_id"] for k in p1["keys"]} & {k["key_id"] for k in p2["keys"]}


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
