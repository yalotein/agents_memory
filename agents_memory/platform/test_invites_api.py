"""``/am/v1`` invites and add-by-email (P4-6): mail, idempotent responses, pending accounts."""

from __future__ import annotations

import _teams_api_support
import pytest
import sqlalchemy as sa
from _teams_api_support import requires_db

from agents_memory.memory import accounts

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world
mail_recorder = _teams_api_support.mail_recorder


@pytest.fixture
def owner(world):
    return world.client("inv-owner")


@pytest.fixture
def bob(world):
    return world.client("inv-bob")


@pytest.fixture
def team_id(world, owner):
    return world.team(owner)


@requires_db
def test_invitee_lists_and_accept_is_idempotent(owner, bob, team_id):
    r = owner.post(f"/am/v1/teams/{team_id}/invites", json={"user_id": bob.user_id})
    iid = r.json()["invite_id"]
    assert r.status_code == 201 and r.headers["location"] == f"/am/v1/invites/{iid}"
    assert (
        r.json()["user_id"] == bob.user_id
        and r.json()["mail_sent"] is False
        and r.json()["expires_at"]
    )
    assert [
        i["invite_id"] for i in owner.get(f"/am/v1/teams/{team_id}/invites").json()["invites"]
    ] == [iid]
    mine = bob.get("/am/v1/invites").json()["invites"]
    assert [(i["invite_id"], i["team_name"]) for i in mine] == [(iid, "Acme Pilot")]
    first = bob.post(f"/am/v1/invites/{iid}/accept")
    again = bob.post(f"/am/v1/invites/{iid}/accept")
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert first.json() == {"invite_id": iid, "team_id": team_id, "status": "accepted"}
    r = bob.post(f"/am/v1/invites/{iid}/decline")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"
    assert owner.post(f"/am/v1/invites/{iid}/accept").json()["error"]["code"] == "NOT_FOUND"


@requires_db
def test_owner_revokes_invite(owner, bob, team_id):
    iid = owner.post(f"/am/v1/teams/{team_id}/invites", json={"user_id": bob.user_id}).json()[
        "invite_id"
    ]
    assert owner.delete(f"/am/v1/teams/{team_id}/invites/{iid}").status_code == 204
    assert bob.get("/am/v1/invites").json()["invites"] == []
    assert bob.post(f"/am/v1/invites/{iid}/accept").status_code == 404


@requires_db
def test_invite_sends_mail_when_configured(owner, team_id, world, mail_recorder, monkeypatch):
    pending = world.email("pending-invitee")
    r = owner.post(f"/am/v1/teams/{team_id}/invites", json={"email": pending})
    assert r.status_code == 201 and r.json()["mail_sent"] is True
    sent = mail_recorder.messages()
    assert [m.to for m in sent] == [pending] and "#/auth/invite?token=" in sent[0].body
    mail_recorder.raw.clear()
    monkeypatch.setenv("MAIL_BACKEND", "none")
    r = owner.post(f"/am/v1/teams/{team_id}/invites", json={"email": world.email("second-invitee")})
    assert r.status_code == 201 and r.json()["mail_sent"] is False and mail_recorder.raw == []


@requires_db
def test_rate_limited_invite_is_not_created(owner, team_id, world, engine, mail_recorder):
    email = world.email("limited")
    with engine.begin() as conn:
        for _ in range(5):
            conn.execute(
                sa.text(
                    "INSERT INTO agents_memory.auth_mail_log (email_norm, purpose)"
                    " VALUES (:e, 'invite')"
                ),
                {"e": email},
            )
    r = owner.post(f"/am/v1/teams/{team_id}/invites", json={"email": email})
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert owner.get(f"/am/v1/teams/{team_id}/invites").json()["invites"] == []


@requires_db
def test_invite_needs_exactly_one_of_email_and_user_id(owner, bob, team_id):
    for body in ({}, {"email": "a@example.com", "user_id": bob.user_id}):
        r = owner.post(f"/am/v1/teams/{team_id}/invites", json=body)
        assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


@requires_db
def test_add_member_by_email_existing_and_new(owner, team_id, world, engine, mail_recorder):
    carol = world.account("carol")
    disabled = world.account("disabled", status="disabled")
    # An existing account is only invited (MSEC-08): 202, no membership until it accepts.
    r = owner.post(f"/am/v1/teams/{team_id}/members", json={"email": carol.email.upper()})
    assert (
        r.status_code == 202
        and r.json()["user_id"] == carol.user_id
        and "account_status" not in r.json()
    )
    assert r.headers["location"] == f"/am/v1/invites/{r.json()['invite_id']}"
    newcomer = world.email("newcomer")
    r = owner.post(f"/am/v1/teams/{team_id}/members", json={"email": newcomer})
    assert r.status_code == 201 and r.json()["account_status"] == "pending"
    with engine.connect() as conn:
        assert accounts.find_by_email(conn, newcomer)["status"] == "pending"
    assert [m.to for m in mail_recorder.messages()] == [carol.email, newcomer]
    r = owner.post(f"/am/v1/teams/{team_id}/members", json={"user_id": disabled.user_id})
    assert r.status_code == 404 and r.json()["error"]["code"] == "USER_NOT_FOUND"
    roster = {
        m["user_id"]: m["status"]
        for m in owner.get(f"/am/v1/teams/{team_id}/members").json()["members"]
    }
    assert carol.user_id not in roster and roster[accounts_id(engine, newcomer)] == "pending"


def accounts_id(engine, email: str) -> str:
    with engine.connect() as conn:
        return accounts.find_by_email(conn, email)["user_id"]
