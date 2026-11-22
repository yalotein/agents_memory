"""Split from ``test_teams_api.py`` (500-line limit); shared helpers and fixtures in ``_teams_api_support``."""

from __future__ import annotations

import uuid
from typing import Any

import _teams_api_support
import pytest
import sqlalchemy as sa
from _provision_key_support import PASSWORD, trust_password
from _teams_api_support import (
    _NOT_FOUND_BODY,
    SUB_A,
    SUB_B,
    SUB_C,
    SUB_D,
    TOKEN_A,
    TOKEN_B,
    TOKEN_C,
    TOKEN_D,
    _closed,
    _headers,
    _seed_team,
    _unique_team,
    _unseed_team,
    _verify,
    requires_db,
)
from fastapi.testclient import TestClient

from agents_memory.platform.app import create_app
from agents_memory.platform.auth import live_principal

# Shared fixtures, re-bound so pytest collects them in this module.
app = _teams_api_support.app
client = _teams_api_support.client
team_key_client = _teams_api_support.team_key_client
engine = _teams_api_support.engine
owner_engine = _teams_api_support.owner_engine


@requires_db
def test_invite_failures_share_one_404_envelope(client: TestClient, owner_engine: Any) -> None:
    """Unknown team, non-member caller, non-invitee accept,
    unknown invite id — each group is one
    byte-identical envelope (T2: no existence oracle): the team-level refusals are the
    closed WORKSPACE_NOT_AVAILABLE, the invite-level ones NOT_FOUND ``{object: invite}``."""
    import sqlalchemy as sa

    team: str | None = None
    failures: list[Any] = []
    try:
        team = _unique_team()
        _seed_team(owner_engine, team, [(SUB_A, "member")])  # A is a NON-owner member

        # Invite creation against an unknown team / as a non-owner / as a non-member.
        failures.append(
            client.post(
                f"/am/v1/teams/{_unique_team()}/invites",
                json={"user_id": SUB_C, "role": "member"},
                headers=_headers(TOKEN_A),
            )
        )
        # A member (not owner) is told so: 403 OWNER_REQUIRED (P4-6), not the closed 404.
        denied = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_C, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "OWNER_REQUIRED"
        failures.append(
            client.post(
                f"/am/v1/teams/{team}/invites",
                json={"user_id": SUB_C, "role": "member"},
                headers=_headers(TOKEN_B),
            )
        )

        # Promote A to owner so invites can actually be created.
        with owner_engine.begin() as conn:
            conn.execute(
                sa.text(
                    "UPDATE agents_memory.memberships SET role = 'owner' "
                    "WHERE tenant = :t AND user_id = :u"
                ),
                {"t": team, "u": SUB_A},
            )

        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_C, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 201
        invite_c = resp.json()["invite_id"]

        # Accept by a non-invitee, and of an unknown invite.
        failures.append(client.post(f"/am/v1/invites/{invite_c}/accept", headers=_headers(TOKEN_B)))
        failures.append(
            client.post(f"/am/v1/invites/{uuid.uuid4()}/accept", headers=_headers(TOKEN_C))
        )
        failures.append(
            client.post(f"/am/v1/invites/{invite_c}/decline", headers=_headers(TOKEN_B))
        )

        # Accept-after-decline: D declines, then tries to accept — the invitee's own conflict (P4-6).
        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_D, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_d = resp.json()["invite_id"]
        assert (
            client.post(f"/am/v1/invites/{invite_d}/decline", headers=_headers(TOKEN_D)).status_code
            == 200
        )
        conflicts = [client.post(f"/am/v1/invites/{invite_d}/accept", headers=_headers(TOKEN_D))]

        # Double-accept is idempotent (P3-9) with the same body; decline-after-accept conflicts.
        first = client.post(f"/am/v1/invites/{invite_c}/accept", headers=_headers(TOKEN_C))
        again = client.post(f"/am/v1/invites/{invite_c}/accept", headers=_headers(TOKEN_C))
        assert first.status_code == again.status_code == 200 and first.json() == again.json()
        conflicts.append(
            client.post(f"/am/v1/invites/{invite_c}/decline", headers=_headers(TOKEN_C))
        )
        assert [(r.status_code, r.json()["error"]["code"]) for r in conflicts] == [
            (409, "CONFLICT")
        ] * 2

        assert all(resp.status_code == 404 for resp in failures)
        assert [_closed(resp) for resp in failures[:2]] == [_NOT_FOUND_BODY] * 2
        assert {str(_closed(resp)) for resp in failures[2:]} == {
            str(
                {
                    "code": "NOT_FOUND",
                    "message": "Not found.",
                    "message_zh": "未找到。",
                    "details": {"object": "invite"},
                }
            )
        }
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_inviting_an_existing_member_is_a_409(client: TestClient, owner_engine: Any) -> None:
    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(owner_engine, team, [(SUB_A, "owner"), (SUB_B, "member")])

        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 409
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_last_owner_guards_over_http(client: TestClient, owner_engine: Any) -> None:
    """A sole owner cannot demote or remove themselves — 409, distinguishable
    from the 404 existence envelope."""
    team: str | None = None
    try:
        resp = client.post("/am/v1/teams", json={"name": "QA"}, headers=_headers(TOKEN_A))
        assert resp.status_code == 201
        team = resp.json()["team_id"]

        resp = client.patch(
            f"/am/v1/teams/{team}/members/{SUB_A}",
            json={"role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "LAST_OWNER"

        resp = client.delete(f"/am/v1/teams/{team}/members/{SUB_A}", headers=_headers(TOKEN_A))
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "LAST_OWNER"
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_non_member_target_gets_member_not_found(client: TestClient, owner_engine: Any) -> None:
    """The caller IS an owner, so the team-existence envelope doesn't apply;
    the missing target membership is a plain member-not-found 404."""
    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(owner_engine, team, [(SUB_A, "owner")])

        resp = client.patch(
            f"/am/v1/teams/{team}/members/{SUB_B}",
            json={"role": "owner"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 404
        assert _closed(resp)["details"] == {"object": "member"}

        resp = client.delete(f"/am/v1/teams/{team}/members/{SUB_B}", headers=_headers(TOKEN_A))
        assert resp.status_code == 404
        assert _closed(resp)["details"] == {"object": "member"}
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_bad_role_value_returns_400(client: TestClient, owner_engine: Any) -> None:
    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(owner_engine, team, [(SUB_A, "owner")])

        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_B, "role": "admin"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 400

        resp = client.patch(
            f"/am/v1/teams/{team}/members/{SUB_A}",
            json={"role": "admin"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 400
    finally:
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_unaccepted_invite_grants_no_team_key(
    monkeypatch: pytest.MonkeyPatch, owner_engine: Any
) -> None:
    """The 0005 mint-time backstop end-to-end: before accept the invitee's
    POST /am/v1/keys pinned to the team is the same 404 as an unknown team; after accept it
    mints a resolvable team key."""
    # Restore the real keymint/app seam for this integration test.
    monkeypatch.undo()
    monkeypatch.setattr(live_principal, "_resolve_session", _verify)
    trust_password(monkeypatch)

    client = TestClient(create_app())
    team: str | None = None
    key_id: str | None = None
    try:
        resp = client.post("/am/v1/teams", json={"name": "QA"}, headers=_headers(TOKEN_A))
        assert resp.status_code == 201
        team = resp.json()["team_id"]

        resp = client.post(
            f"/am/v1/teams/{team}/invites",
            json={"user_id": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_id = resp.json()["invite_id"]

        # Not a member yet: the mint refusal is the closed team-not-found 404.
        resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": team, "password": PASSWORD},
            headers=_headers(TOKEN_B),
        )
        assert resp.status_code == 404
        assert _closed(resp) == _NOT_FOUND_BODY

        resp = client.post(f"/am/v1/invites/{invite_id}/accept", headers=_headers(TOKEN_B))
        assert resp.status_code == 200

        # After accept the membership exists and the team key mints.
        resp = client.post(
            "/am/v1/keys",
            json={"workspace_id": team, "password": PASSWORD},
            headers=_headers(TOKEN_B),
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["pinned_workspace_id"] == team
        key_id = body["key_id"]
    finally:
        if key_id is not None:
            import sqlalchemy as sa

            with owner_engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM agents_memory.api_keys WHERE id = :id"),
                    {"id": key_id},
                )
        if team is not None:
            _unseed_team(owner_engine, team)


@requires_db
def test_web_roster_and_retention_preserve_membership_and_owner_boundaries(client, owner_engine):
    team = _unique_team()
    _seed_team(owner_engine, team, [(SUB_A, "owner"), (SUB_B, "member")])
    try:
        owner = _headers(TOKEN_A)
        member = _headers(TOKEN_B)
        outsider = _headers(TOKEN_C)
        roster = client.get(f"/am/v1/teams/{team}/members", headers=member)
        assert roster.status_code == 200
        assert {row["user_id"] for row in roster.json()["members"]} == {SUB_A, SUB_B}
        assert client.get(f"/am/v1/teams/{team}/members", headers=outsider).status_code == 404
        assert client.get(f"/am/v1/teams/{team}/retention", headers=outsider).status_code == 404
        assert (
            client.put(
                f"/am/v1/teams/{team}/retention", headers=member, json={"retention_days": 30}
            ).status_code
            == 403
        )
        changed = client.put(
            f"/am/v1/teams/{team}/retention",
            headers=owner,
            json={"retention_days": 30, "actor": SUB_C},
        )
        assert changed.status_code == 200
        with owner_engine.connect() as conn:  # a body "actor" is ignored: the caller is recorded
            set_by = conn.execute(
                sa.text("SELECT set_by FROM agents_memory.team_policies WHERE tenant = :t"),
                {"t": team},
            ).scalar_one()
        assert set_by == SUB_A
        policy = client.get(f"/am/v1/teams/{team}/retention", headers=member)
        assert policy.status_code == 200
        assert policy.json()["retention_days"] == 30
    finally:
        _unseed_team(owner_engine, team)
