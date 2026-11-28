"""Tests for the self-serve team HTTP API + invites (M2).

Routes under test (all bound by ``require_personal_identity`` — personal keys/JWT
only; a shared-scope team key gets the existing clean **403**):

  * ``POST /teams`` — create a team (caller becomes owner);
  * ``POST /teams/{tenant}/invites`` — owner-only invite creation;
  * ``POST /invites/{invite_id}/accept`` / ``/decline`` — invitee-only;
  * ``POST /teams/{tenant}/members/{sub}/role`` — owner-only role change;
  * ``DELETE /teams/{tenant}/members/{sub}`` — owner-only removal.

Closed-envelope contract (design §4.3, T2): every team existence failure
collapses to the closed 404 ``WORKSPACE_NOT_AVAILABLE`` and every invite failure
to 404 ``NOT_FOUND`` ``{object: invite}`` (P4-2);
a role conflict on the last owner is a distinguishable 409. Every audit row
written through the API carries the HTTP caller's sub as ``actor_sub`` (the
teams.py GUC stamping), and an unaccepted invite grants nothing — the invitee
cannot mint a team key via ``/provision-key`` until they accept (0005 trigger
backstop), and can afterwards.
"""

from __future__ import annotations

import uuid
from typing import Any

import _teams_api_support
from _teams_api_support import (
    _TEAM_ID_RE,
    SUB_A,
    SUB_B,
    TEAM_KEY,
    TOKEN_A,
    TOKEN_B,
    _headers,
    _seed_team,
    _unique_team,
    _unseed_team,
    requires_db,
)
from fastapi.testclient import TestClient

# Shared fixtures, re-bound so pytest collects them in this module.
app = _teams_api_support.app
client = _teams_api_support.client
team_key_client = _teams_api_support.team_key_client
engine = _teams_api_support.engine
owner_engine = _teams_api_support.owner_engine


# --------------------------------------------------------------------------- #
# Auth matrix — team keys stay 403 at every new route                          #
# --------------------------------------------------------------------------- #


def test_team_key_rejected_with_403_at_every_team_route(
    team_key_client: TestClient,
) -> None:
    headers = {"Authorization": "Bearer sk_am_team_key"}
    invite_id = str(uuid.uuid4())
    responses = [
        team_key_client.post("/am/v1/teams", json={"name": "n"}, headers=headers),
        team_key_client.post(
            f"/am/v1/teams/{TEAM_KEY}/invites",
            json={"user_id": SUB_B, "role": "member"},
            headers=headers,
        ),
        team_key_client.post(f"/am/v1/invites/{invite_id}/accept", headers=headers),
        team_key_client.post(f"/am/v1/invites/{invite_id}/decline", headers=headers),
        team_key_client.patch(
            f"/am/v1/teams/{TEAM_KEY}/members/{SUB_B}",
            json={"role": "member"},
            headers=headers,
        ),
        team_key_client.delete(f"/am/v1/teams/{TEAM_KEY}/members/{SUB_B}", headers=headers),
    ]
    for resp in responses:
        assert resp.status_code == 403

    assert (
        team_key_client.get(f"/am/v1/teams/{TEAM_KEY}/members", headers=headers).status_code == 403
    )
    assert (
        team_key_client.get(f"/am/v1/teams/{TEAM_KEY}/retention", headers=headers).status_code
        == 403
    )
    assert (
        team_key_client.put(
            f"/am/v1/teams/{TEAM_KEY}/retention", json={"retention_days": 30}, headers=headers
        ).status_code
        == 403
    )


def test_team_routes_require_auth(client: TestClient) -> None:
    assert client.post("/am/v1/teams", json={"name": "n"}).status_code == 401
    assert (
        client.post(f"/am/v1/teams/{TEAM_KEY}/invites", json={"user_id": SUB_B}).status_code == 401
    )
    assert client.post(f"/am/v1/invites/{uuid.uuid4()}/accept").status_code == 401
    assert client.post(f"/am/v1/invites/{uuid.uuid4()}/decline").status_code == 401
    assert (
        client.patch(
            f"/am/v1/teams/{TEAM_KEY}/members/{SUB_B}", json={"role": "member"}
        ).status_code
        == 401
    )
    assert client.delete(f"/am/v1/teams/{TEAM_KEY}/members/{SUB_B}").status_code == 401
    assert client.get(f"/am/v1/teams/{TEAM_KEY}/members").status_code == 401
    assert client.get(f"/am/v1/teams/{TEAM_KEY}/retention").status_code == 401
    assert (
        client.put(f"/am/v1/teams/{TEAM_KEY}/retention", json={"retention_days": 30}).status_code
        == 401
    )


def test_invalid_retention_window_rejected_before_db(client: TestClient):
    assert (
        client.put(
            f"/am/v1/teams/{TEAM_KEY}/retention",
            json={"retention_days": 0},
            headers=_headers(TOKEN_A),
        ).status_code
        == 400
    )


@requires_db
def test_full_team_lifecycle_over_http(client: TestClient, owner_engine: Any) -> None:
    """create → invite → accept → role change → remove, asserting the shape
    of every success response."""
    team: str | None = None
    try:
        resp = client.post("/am/v1/teams", json={"name": "M2 Crew"}, headers=_headers(TOKEN_A))
        assert resp.status_code == 201
        body = resp.json()
        assert _TEAM_ID_RE.match(body["team_id"])
        assert body["name"] == "M2 Crew"
        assert body["created_by"] == SUB_A
        team = body["team_id"]

        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 201
        invite = resp.json()
        assert invite["team_id"] == team
        assert invite["user_id"] == SUB_B
        assert invite["role"] == "member"
        invite_id = invite["invite_id"]

        resp = client.post(f"/am/v1/invites/{invite_id}/accept", headers=_headers(TOKEN_B))
        assert resp.status_code == 200
        assert resp.json()["status"] == "accepted"

        resp = client.patch(
            f"/am/v1/teams/{team}/members/{SUB_B}",
            json={"role": "owner"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 200
        assert resp.json() == {"user_id": SUB_B, "role": "owner"}

        resp = client.delete(f"/am/v1/teams/{team}/members/{SUB_B}", headers=_headers(TOKEN_A))
        assert resp.status_code == 204
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_decline_over_http_writes_no_membership(client: TestClient, owner_engine: Any) -> None:
    team: str | None = None
    import sqlalchemy as sa

    try:
        team = _unique_team()
        _seed_team(owner_engine, team, [(SUB_A, "owner")])
        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_id = resp.json()["invite_id"]

        resp = client.post(f"/am/v1/invites/{invite_id}/decline", headers=_headers(TOKEN_B))
        assert resp.status_code == 200
        assert resp.json()["status"] == "declined"

        with owner_engine.connect() as conn:
            membership = conn.execute(
                sa.text(
                    "SELECT 1 FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"
                ),
                {"t": team, "u": SUB_B},
            ).first()
        assert membership is None
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_audit_rows_carry_http_actor_subs(client: TestClient, owner_engine: Any) -> None:
    """grant records the accepting invitee as actor; role_change and revoke
    record the acting owner — the GUC stamping lands through HTTP."""
    import sqlalchemy as sa

    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(owner_engine, team, [(SUB_A, "owner")])
        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_id = resp.json()["invite_id"]
        client.post(f"/am/v1/invites/{invite_id}/accept", headers=_headers(TOKEN_B))

        def events(action: str) -> list[Any]:
            with owner_engine.connect() as conn:
                return conn.execute(
                    sa.text(
                        "SELECT actor_sub, role, old_role "
                        "FROM agents_memory.membership_events "
                        "WHERE tenant = :t AND subject_sub = :s AND action = :a"
                    ),
                    {"t": team, "s": SUB_B, "a": action},
                ).all()

        grants = events("grant")
        assert len(grants) == 1
        assert grants[0].actor_sub == SUB_B  # the performer accepted
        assert grants[0].role == "member"
        assert grants[0].old_role is None

        # The membership itself names the inviter as its creator.
        with owner_engine.connect() as conn:
            membership = conn.execute(
                sa.text(
                    "SELECT created_by FROM agents_memory.memberships "
                    "WHERE tenant = :t AND user_id = :u"
                ),
                {"t": team, "u": SUB_B},
            ).one()
        assert membership.created_by == SUB_A

        client.patch(
            f"/am/v1/teams/{team}/members/{SUB_B}",
            json={"role": "owner"},
            headers=_headers(TOKEN_A),
        )
        changes = events("role_change")
        assert len(changes) == 1
        assert changes[0].actor_sub == SUB_A
        assert changes[0].role == "owner"
        assert changes[0].old_role == "member"

        client.delete(f"/am/v1/teams/{team}/members/{SUB_B}", headers=_headers(TOKEN_A))
        revokes = events("revoke")
        assert len(revokes) == 1
        assert revokes[0].actor_sub == SUB_A
        assert revokes[0].role == "owner"
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


# --------------------------------------------------------------------------- #
# /am/v1/teams (P4-6): create, Idempotency-Key and list                       #
# --------------------------------------------------------------------------- #

v1_app = _teams_api_support.v1_app
world = _teams_api_support.world


@requires_db
def test_create_team_201_and_idempotency_key(world) -> None:
    personal = world.client("create")
    a = personal.post("/am/v1/teams", json={"name": "QA"}, headers={"Idempotency-Key": "k-1"})
    b = personal.post("/am/v1/teams", json={"name": "QA"}, headers={"Idempotency-Key": "k-1"})
    world.teams.append(a.json()["team_id"])
    assert (a.status_code, b.status_code) == (201, 200) and a.json() == b.json()
    assert a.json() == {
        "team_id": a.json()["team_id"],
        "name": "QA",
        "role": "owner",
        "created_by": personal.user_id,
    }
    assert a.headers["location"] == f"/am/v1/teams/{a.json()['team_id']}"
    other = world.client("create-other").post(
        "/am/v1/teams", json={"name": "QA"}, headers={"Idempotency-Key": "k-1"}
    )
    world.teams.append(other.json()["team_id"])
    assert other.status_code == 201 and other.json()["team_id"] != a.json()["team_id"]
    listed = personal.get("/am/v1/teams").json()
    assert listed == {
        "teams": [{"team_id": a.json()["team_id"], "name": "QA", "role": "owner"}],
        "next_cursor": None,
    }
