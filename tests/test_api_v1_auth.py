"""HTTP ``/am/v1`` sign-in: sessions, re-auth throttling, magic links and password reset."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from _api_v1_support import (  # noqa: F401 (fixtures)
    PW,
    account,
    app,
    client,
    engine,
    key_id,
    mail_recorder,
    requires_db,
    session_client,
)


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
def test_rpc_accepts_session_token_as_personal(
    session_client,
):  # account created, POST /am/v1/auth/session, ams_ token
    assert (
        session_client.post("/am/v1/tools/list_workspaces", json={}).json()["workspaces"][0]["kind"]
        == "personal"
    )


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
