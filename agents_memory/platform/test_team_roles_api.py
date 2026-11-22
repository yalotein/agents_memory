"""``/am/v1`` team administration: owner gating, member reads, leave, role and transfer (P4-6).

Real QA Postgres; every caller is a native account presenting a personal key.
"""

from __future__ import annotations

from types import SimpleNamespace

import _teams_api_support
import pytest
from _teams_api_support import requires_db

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world

OWNER_ONLY = [
    ("POST", "/am/v1/teams/{t}/members", {"user_id": "sub-role-known"}),
    ("PATCH", "/am/v1/teams/{t}/members/sub-role-owner", {"role": "member"}),
    ("DELETE", "/am/v1/teams/{t}/members/sub-role-owner", None),
    ("POST", "/am/v1/teams/{t}/invites", {"user_id": "x", "role": "member"}),
    ("GET", "/am/v1/teams/{t}/invites", None),
    ("DELETE", "/am/v1/teams/{t}/invites/00000000-0000-0000-0000-000000000000", None),
    ("PUT", "/am/v1/teams/{t}/retention", {"retention_days": 30}),
    ("POST", "/am/v1/teams/{t}/retention/runs", {}),
    ("POST", "/am/v1/teams/{t}/transfer", {"user_id": "sub-role-member"}),
    ("DELETE", "/am/v1/teams/{t}", {"confirm_name": "Role Team"}),
]


@pytest.fixture
def team_with_member(world):
    owner, member, outsider = (
        world.client("role-owner"),
        world.client("role-member"),
        world.client("role-out"),
    )
    known = world.client("role-known")
    team = world.team(owner, name="Role Team", members=(member,))
    subs = {
        "{t}": team,
        "sub-role-known": known.user_id,
        "sub-role-owner": owner.user_id,
        "sub-role-member": member.user_id,
    }

    def fmt(path: str) -> str:
        for placeholder, value in subs.items():
            path = path.replace(placeholder, value)
        return path

    return SimpleNamespace(
        owner=owner, member=member, outsider=outsider, known=known, team_id=team, fmt=fmt
    )


@requires_db
@pytest.mark.parametrize("method,path,body", OWNER_ONLY)
def test_member_gets_403_owner_required(team_with_member, method, path, body):
    r = team_with_member.member.request(method, team_with_member.fmt(path), json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "OWNER_REQUIRED"


@requires_db
@pytest.mark.parametrize("method,path,body", OWNER_ONLY)
def test_outsider_gets_closed_404(team_with_member, method, path, body):
    r = team_with_member.outsider.request(method, team_with_member.fmt(path), json=body)
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@requires_db
def test_member_leaves_and_last_owner_cannot(team_with_member):
    t = team_with_member
    assert t.member.delete(t.fmt("/am/v1/teams/{t}/members/me")).status_code == 204
    r = t.owner.delete(t.fmt("/am/v1/teams/{t}/members/me"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "LAST_OWNER"


@requires_db
def test_member_reads_team_roster_and_retention(team_with_member):
    t = team_with_member
    team = t.member.get(t.fmt("/am/v1/teams/{t}")).json()
    assert team["team_id"] == t.team_id and team["name"] == "Role Team" and team["role"] == "member"
    assert {"dataset_id", "retention_days", "document_retention_days", "created_at"} <= team.keys()
    page = t.member.get(t.fmt("/am/v1/teams/{t}/members"), params={"limit": 1}).json()
    assert len(page["members"]) == 1 and page["next_cursor"]
    rest = t.member.get(
        t.fmt("/am/v1/teams/{t}/members"), params={"cursor": page["next_cursor"]}
    ).json()
    rows = {m["user_id"]: m for m in page["members"] + rest["members"]}
    assert rows[t.member.user_id] | {"added_at": None} == {
        "user_id": t.member.user_id,
        "email": t.member.email,
        "status": "active",
        "role": "member",
        "added_at": None,
    }
    assert t.member.get(t.fmt("/am/v1/teams/{t}/retention")).json() == {
        "team_id": t.team_id,
        "retention_days": None,
        "document_retention_days": None,
    }
    assert (
        t.outsider.get(t.fmt("/am/v1/teams/{t}")).json()["error"]["code"]
        == "WORKSPACE_NOT_AVAILABLE"
    )
    assert t.outsider.get(t.fmt("/am/v1/teams/{t}/members")).status_code == 404


@requires_db
def test_owner_role_transfer_remove_and_retention(team_with_member):
    t = team_with_member
    r = t.owner.post(t.fmt("/am/v1/teams/{t}/members"), json={"user_id": t.known.user_id})
    iid = r.json()["invite_id"]  # an existing account is invited and joins on accept (MSEC-08)
    assert r.status_code == 202 and r.json() == {
        "user_id": t.known.user_id,
        "role": "member",
        "invite_id": iid,
    }
    assert r.headers["location"] == f"/am/v1/invites/{iid}"
    assert t.known.post(f"/am/v1/invites/{iid}/accept").status_code == 200
    r = t.owner.patch(
        t.fmt(f"/am/v1/teams/{{t}}/members/{t.known.user_id}"), json={"role": "owner"}
    )
    assert r.status_code == 200 and r.json() == {"user_id": t.known.user_id, "role": "owner"}
    assert t.owner.delete(t.fmt(f"/am/v1/teams/{{t}}/members/{t.known.user_id}")).status_code == 204
    r = t.owner.post(t.fmt("/am/v1/teams/{t}/transfer"), json={"user_id": t.member.user_id})
    assert r.status_code == 200 and r.json() == {
        "team_id": t.team_id,
        "owner": t.member.user_id,
        "previous_owner": t.owner.user_id,
    }
    r = t.member.put(
        t.fmt("/am/v1/teams/{t}/retention"),
        json={"retention_days": 7, "document_retention_days": 3},
    )
    assert r.status_code == 200 and r.json() == {
        "team_id": t.team_id,
        "retention_days": 7,
        "document_retention_days": 3,
    }
    assert (
        t.member.put(t.fmt("/am/v1/teams/{t}/retention"), json={"retention_days": 0}).status_code
        == 400
    )
