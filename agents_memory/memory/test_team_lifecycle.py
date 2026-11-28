"""Team lifecycle: removing a member revokes their team keys (P0-9, IX-DOMA-02),
migration 0011 backfills keys orphaned by pre-0.1.1 removals, and leave,
transfer, invite expiry and key revoke reasons (P3-6, IX-DOMA-03).

Runs against the real QA Postgres on a rolled-back connection.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from _repo_test_support import owner_seed, requires_db
from sqlalchemy import text

from agents_memory.memory import accounts, keymint, rls, team_lifecycle, teams
from agents_memory.memory.errors import ValidationError

MIGRATIONS = Path(teams.__file__).parent / "migrations"


def _mint(conn: sa.Connection, *, sub: str, tenant: str, **kwargs) -> tuple[str, str]:
    """Mint in the holder's context, as the key routes do."""
    with rls.context(conn, tenant=tenant, user=sub):
        return keymint.mint_key(conn, sub=sub, tenant=tenant, user=sub, **kwargs)


@owner_seed
def _row(conn: sa.Connection, key_id: str):
    return conn.execute(
        text("SELECT status, revoked_at FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).one()


def _status(conn: sa.Connection, key_id: str) -> str:
    return _row(conn, key_id).status


def _revoked_at(conn: sa.Connection, key_id: str):
    return _row(conn, key_id).revoked_at


def _subs(prefix: str) -> tuple[str, str, str]:
    tag = uuid.uuid4().hex[:12]
    return (f"sub-{prefix}-owner-{tag}", f"sub-{prefix}-alice-{tag}", f"sub-{prefix}-bob-{tag}")


def _accounts(conn: sa.Connection, *subs: str) -> None:
    """Members need an account (0014); pre-0014 users are backfilled as pending."""
    for sub in subs:
        accounts.ensure_pending(conn, sub)


@requires_db
def test_remove_member_revokes_only_that_members_team_keys(conn: sa.Connection) -> None:
    owner, alice, bob = _subs("rk")
    _accounts(conn, alice, bob)
    team = teams.create_team(conn, display_name="rk", created_by=owner)["tenant"]
    teams.add_member(conn, team=team, user_id=alice, created_by=owner)
    teams.add_member(conn, team=team, user_id=bob, created_by=owner)
    _, alice_team = _mint(conn, sub=alice, tenant=team, tenant_origin="team")
    _, alice_personal = _mint(conn, sub=alice, tenant=alice)
    _, bob_team = _mint(conn, sub=bob, tenant=team, tenant_origin="team")

    teams.remove_member(conn, team=team, user_id=alice, actor=owner)

    assert _status(conn, alice_team) == "revoked" and _revoked_at(conn, alice_team) is not None
    assert _status(conn, alice_personal) == "active" and _status(conn, bob_team) == "active"


@requires_db
def test_backfill_revokes_orphans_and_is_idempotent(conn: sa.Connection) -> None:
    owner, alice, bob = _subs("bf")
    _accounts(conn, alice, bob)
    team = teams.create_team(conn, display_name="bf", created_by=owner)["tenant"]
    teams.add_member(conn, team=team, user_id=alice, created_by=owner)
    teams.add_member(conn, team=team, user_id=bob, created_by=owner)
    _, orphan = _mint(conn, sub=alice, tenant=team, tenant_origin="team")
    _, other_member_key = _mint(conn, sub=bob, tenant=team, tenant_origin="team")
    # Pre-0.1.1 removal: the memberships row is deleted, the key is left active.
    conn.execute(
        text("DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"),
        {"t": team, "u": alice},
    )

    sql = (MIGRATIONS / "0011_revoke_removed_member_keys.sql").read_text()
    assert conn.execute(text(sql)).rowcount >= 1 and _status(conn, orphan) == "revoked"
    assert _status(conn, other_member_key) == "active"
    assert conn.execute(text(sql)).rowcount == 0


@owner_seed
def _key(conn: sa.Connection, key_id: str) -> tuple[str, str | None]:
    row = conn.execute(
        text("SELECT status, revoked_reason FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).one()
    return (row.status, row.revoked_reason)


def _roles(conn: sa.Connection, team: str) -> dict[str, str]:
    rows = conn.execute(
        text("SELECT user_id, role FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
    ).all()
    return {r.user_id: r.role for r in rows}


@pytest.fixture
def crew(conn: sa.Connection) -> tuple[str, str, str]:
    """(team, owner, bob): a fresh team with one owner and one member."""
    owner, _, bob = _subs("lc")
    _accounts(conn, bob)
    team = teams.create_team(conn, display_name="lc", created_by=owner)["tenant"]
    teams.add_member(conn, team=team, user_id=bob, created_by=owner)
    return team, owner, bob


@requires_db
def test_remove_member_reports_keys_and_reason(conn: sa.Connection, crew) -> None:
    team, owner, bob = crew
    _, k = _mint(conn, sub=bob, tenant=team, tenant_origin="team")
    assert teams.remove_member(conn, team=team, user_id=bob, actor=owner) == {
        "removed": True,
        "keys_revoked": 1,
    }
    assert _key(conn, k) == ("revoked", "membership_removed")


@requires_db
def test_member_can_leave_and_team_keys_are_revoked(conn: sa.Connection, crew) -> None:
    team, _, bob = crew
    _, k = _mint(conn, sub=bob, tenant=team, tenant_origin="team")
    assert team_lifecycle.leave_team(conn, team=team, user_id=bob) == {
        "team_id": team,
        "user_id": bob,
        "keys_revoked": 1,
    }
    assert _key(conn, k) == ("revoked", "membership_removed")


@requires_db
def test_last_owner_cannot_leave(conn: sa.Connection, crew) -> None:
    team, owner, _ = crew
    with pytest.raises(teams.LastOwnerError):
        team_lifecycle.leave_team(conn, team=team, user_id=owner)


@requires_db
def test_non_member_leave_is_closed(conn: sa.Connection, crew) -> None:
    team, _, _ = crew
    with pytest.raises(teams.TeamNotFoundError):
        team_lifecycle.leave_team(conn, team=team, user_id="sub-x")
    with pytest.raises(teams.TeamNotFoundError):
        team_lifecycle.leave_team(conn, team="team_" + "0" * 32, user_id="sub-x")


@requires_db
def test_transfer_atomic(conn: sa.Connection, crew) -> None:
    team, owner, bob = crew
    out = team_lifecycle.transfer_ownership(conn, team=team, from_user=owner, to_user=bob)
    assert out == {"team_id": team, "owner": bob, "previous_owner": owner}
    assert _roles(conn, team) == {owner: "member", bob: "owner"}


@requires_db
def test_transfer_guards(conn: sa.Connection, crew) -> None:
    team, owner, bob = crew
    with pytest.raises(teams.OwnerRequiredError):
        team_lifecycle.transfer_ownership(conn, team=team, from_user=bob, to_user=owner)
    with pytest.raises(teams.TeamNotFoundError):
        team_lifecycle.transfer_ownership(conn, team=team, from_user="sub-x", to_user=bob)
    with pytest.raises(teams.MembershipNotFoundError):
        team_lifecycle.transfer_ownership(conn, team=team, from_user=owner, to_user="sub-x")
    with pytest.raises(ValidationError):
        team_lifecycle.transfer_ownership(conn, team=team, from_user=owner, to_user=owner)
    assert _roles(conn, team) == {owner: "owner", bob: "member"}


@requires_db
def test_expired_invite_is_not_found_and_can_be_reissued(conn: sa.Connection, crew) -> None:
    team, owner, _ = crew
    invitee = f"sub-c-{uuid.uuid4().hex[:12]}"
    # am_app may not UPDATE expires_at (0018 column grants), so the invite is written already expired.
    inv = {
        "invite_id": str(
            conn.execute(
                text(
                    "INSERT INTO agents_memory.team_invites (tenant, invitee_sub, role, invited_by, expires_at)"
                    " VALUES (:t, :s, 'member', :by, now() - interval '1 second') RETURNING id"
                ),
                {"t": team, "s": invitee, "by": owner},
            ).scalar_one()
        )
    }
    with pytest.raises(teams.InviteNotFoundError):
        teams.respond_invite(conn, invite_id=inv["invite_id"], responder_sub=invitee, accept=True)
    with pytest.raises(teams.InviteNotFoundError):
        teams.revoke_invite(conn, invite_id=inv["invite_id"], actor_sub=owner, team=team)
    again = teams.create_invite(
        conn, team=team, invitee_sub=invitee, role="member", invited_by=owner
    )
    assert again["invite_id"] != inv["invite_id"]
    old = conn.execute(
        text("SELECT status FROM agents_memory.team_invites WHERE id = :i"), {"i": inv["invite_id"]}
    ).scalar_one()
    assert old == "revoked"


@requires_db
def test_user_revoke_records_reason(conn: sa.Connection) -> None:
    sub = f"sub-rv-{uuid.uuid4().hex[:12]}"
    with rls.context(conn, tenant=sub, user=sub):
        _, k = _mint(conn, sub=sub, tenant=sub)
        assert keymint.revoke_key(conn, k, sub)
        assert _key(conn, k) == ("revoked", "user")
        listed = keymint.list_keys(conn, sub, include_revoked=True)
        assert [x["revoked_reason"] for x in listed] == ["user"]


def test_teams_module_under_500_lines() -> None:
    assert len(Path(teams.__file__).read_text().splitlines()) <= 500


@requires_db
def test_add_member_requires_an_account(conn: sa.Connection) -> None:
    owner, known, _ = _subs("acct")
    team = teams.create_team(conn, display_name="acct", created_by=owner)["tenant"]
    with pytest.raises(teams.UserNotFoundError):
        teams.add_member(
            conn, team=team, user_id=f"nobody-{uuid.uuid4().hex[:8]}", created_by=owner
        )
    _mint(conn, sub=known, tenant=known)  # mint_key ensures a pending account
    assert teams.add_member(conn, team=team, user_id=known, created_by=owner)["role"] == "member"
    disabled = accounts.create_account(conn, email=f"{uuid.uuid4().hex[:10]}@example.com")[
        "user_id"
    ]
    accounts.disable(conn, disabled)
    with pytest.raises(teams.UserNotFoundError):
        teams.add_member(conn, team=team, user_id=disabled, created_by=owner)


# -- P3-8: team delete archives now; the next retention run purges -----------


def _archived_at(conn: sa.Connection, team: str):
    return conn.execute(
        text("SELECT archived_at FROM agents_memory.teams WHERE tenant = :t"), {"t": team}
    ).scalar_one()


def _membership_events(conn: sa.Connection, team: str, *, action: str, actor: str) -> int:
    return conn.execute(
        text(
            "SELECT count(*) FROM agents_memory.membership_events"
            " WHERE tenant = :t AND action = :a AND actor_sub = :actor"
        ),
        {"t": team, "a": action, "actor": actor},
    ).scalar_one()


@pytest.fixture
def acme(conn: sa.Connection) -> tuple[str, str, str]:
    """(team, owner, bob): team "Acme Pilot" with one owner and one member."""
    owner, _, bob = _subs("ar")
    _accounts(conn, bob)
    team = teams.create_team(conn, display_name="Acme Pilot", created_by=owner)["tenant"]
    teams.add_member(conn, team=team, user_id=bob, created_by=owner)
    return team, owner, bob


@requires_db
def test_archive_revokes_access_and_schedules_purge(conn: sa.Connection, acme) -> None:
    team, owner, bob = acme
    _, bob_key = _mint(conn, sub=bob, tenant=team, tenant_origin="team")
    teams.create_invite(
        conn,
        team=team,
        invitee_sub=f"sub-carol-{uuid.uuid4().hex[:8]}",
        role="member",
        invited_by=owner,
    )
    out = team_lifecycle.archive_team(conn, team_id=team, confirm_name=" Acme Pilot　", by=owner)
    keys = (
        "archived",
        "revoked_keys",
        "revoked_invites",
        "removed_members",
        "retention_days",
        "document_retention_days",
    )
    assert {k: out[k] for k in keys} == {
        "archived": True,
        "revoked_keys": 1,
        "revoked_invites": 1,
        "removed_members": 2,
        "retention_days": 1,
        "document_retention_days": 1,
    }
    assert out["team_id"] == team and out["archived_at"]
    assert (
        _key(conn, bob_key) == ("revoked", "team_deleted")
        and teams.list_teams_for_user(conn, bob) == []
    )
    assert team not in {t["tenant"] for t in teams.list_teams(conn)}
    assert _membership_events(conn, team, action="revoke", actor=owner) == 2
    _accounts(conn, "sub-d-archive")
    with pytest.raises(teams.TeamNotFoundError):
        teams.add_member(conn, team=team, user_id="sub-d-archive", created_by=owner)
    with pytest.raises(teams.TeamNotFoundError):  # an archived team is gone for every verb
        team_lifecycle.archive_team(conn, team_id=team, confirm_name="Acme Pilot", by=owner)


@requires_db
def test_confirm_name_nfd_input_matches(conn: sa.Connection) -> None:
    owner, _, _ = _subs("nfd")
    team = teams.create_team(conn, display_name="Café", created_by=owner)["tenant"]
    out = team_lifecycle.archive_team(conn, team_id=team, confirm_name="Café", by=owner)
    assert out["archived"] is True and _archived_at(conn, team) is not None
    assert team_lifecycle.normalize_confirm_name("\tCafé　\n") == "Café"


@requires_db
def test_wrong_confirm_name_changes_nothing(conn: sa.Connection, acme) -> None:
    team, owner, _ = acme
    with pytest.raises(ValidationError) as exc:
        team_lifecycle.archive_team(conn, team_id=team, confirm_name="acme pilot", by=owner)
    assert exc.value.detail.details == {"field": "confirm_name"}
    assert _archived_at(conn, team) is None and len(teams.list_members(conn, team)) == 2
    # The team id is an accepted confirmation too.
    assert team_lifecycle.archive_team(conn, team_id=team, confirm_name=team, by=owner)["archived"]


@requires_db
def test_member_cannot_archive(conn: sa.Connection, acme) -> None:
    team, _, bob = acme
    with pytest.raises(teams.OwnerRequiredError):
        team_lifecycle.archive_team(conn, team_id=team, confirm_name="Acme Pilot", by=bob)
    with pytest.raises(teams.TeamNotFoundError):
        team_lifecycle.archive_team(
            conn, team_id=team, confirm_name="Acme Pilot", by="sub-stranger"
        )
    assert _archived_at(conn, team) is None
