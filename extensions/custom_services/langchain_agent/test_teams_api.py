"""Tests for the self-serve team HTTP API + invites (M2).

Routes under test (all bound by ``require_personal_identity`` — personal keys/JWT
only; a shared-scope team key gets the existing clean **403**):

  * ``POST /teams`` — create a team (caller becomes owner);
  * ``POST /teams/{tenant}/invites`` — owner-only invite creation;
  * ``POST /invites/{invite_id}/accept`` / ``/decline`` — invitee-only;
  * ``POST /teams/{tenant}/members/{sub}/role`` — owner-only role change;
  * ``DELETE /teams/{tenant}/members/{sub}`` — owner-only removal.

Closed-envelope contract (design §4.3, T2): every invite/team existence
failure collapses to the byte-identical 404 ``{"detail": "team not found"}``;
a role conflict on the last owner is a distinguishable 409. Every audit row
written through the API carries the HTTP caller's sub as ``actor_sub`` (the
teams.py GUC stamping), and an unaccepted invite grants nothing — the invitee
cannot mint a team key via ``/provision-key`` until they accept (0005 trigger
backstop), and can afterwards.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from extensions.auth.apikey import Identity
from extensions.auth.principal import principal_from_identity
from extensions.custom_services.langchain_agent.app import create_app
from extensions.custom_services.langchain_agent.auth import jwt_verify, live_principal
from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

SUB_A = "sub-teams-api-a"
SUB_B = "sub-teams-api-b"
SUB_C = "sub-teams-api-c"
SUB_D = "sub-teams-api-d"
TOKEN_A = "valid-token-a"
TOKEN_B = "valid-token-b"
TOKEN_C = "valid-token-c"
TOKEN_D = "valid-token-d"
TEAM_KEY = "team_" + "e" * 32  # well-formed team id, never seeded → unknown team

_TEAM_ID_RE = re.compile(r"^team_[0-9a-f]{32}$")
_NOT_FOUND_BODY = {"detail": "team not found"}

_TOKENS = {
    TOKEN_A: SUB_A,
    TOKEN_B: SUB_B,
    TOKEN_C: SUB_C,
    TOKEN_D: SUB_D,
}


def _verify(token: str) -> dict[str, Any]:
    if token not in _TOKENS:
        raise AuthError("invalid token")
    return {"sub": _TOKENS[token], "aud": "authenticated", "role": "authenticated"}


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    """App with the JWT plane patched so tests never call Supabase."""
    monkeypatch.setattr(jwt_verify, "verify_token", _verify)
    # Reset the lazy engine cache so test order doesn't matter.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def team_key_client(app: Any, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Client whose sk_am_ verification resolves ANY key to a shared-scope
    (team) identity — simulates a member presenting a real team key."""
    app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        principal_from_identity(Identity(tenant=TEAM_KEY, user=SUB_A)),
        {"sub": SUB_A, "am_api_key": True},
    )
    return TestClient(app)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- #
# Auth matrix — team keys stay 403 at every new route                          #
# --------------------------------------------------------------------------- #


def test_team_key_rejected_with_403_at_every_team_route(
    team_key_client: TestClient,
) -> None:
    headers = {"Authorization": "Bearer sk_am_team_key"}
    invite_id = str(uuid.uuid4())
    responses = [
        team_key_client.post("/teams", json={}, headers=headers),
        team_key_client.post(
            f"/teams/{TEAM_KEY}/invites",
            json={"invitee_sub": SUB_B, "role": "member"},
            headers=headers,
        ),
        team_key_client.post(f"/invites/{invite_id}/accept", headers=headers),
        team_key_client.post(f"/invites/{invite_id}/decline", headers=headers),
        team_key_client.post(
            f"/teams/{TEAM_KEY}/members/{SUB_B}/role",
            json={"role": "member"},
            headers=headers,
        ),
        team_key_client.delete(f"/teams/{TEAM_KEY}/members/{SUB_B}", headers=headers),
    ]
    for resp in responses:
        assert resp.status_code == 403

    assert team_key_client.get(f"/teams/{TEAM_KEY}/members", headers=headers).status_code == 403
    assert team_key_client.get(f"/teams/{TEAM_KEY}/retention", headers=headers).status_code == 403
    assert team_key_client.post(f"/teams/{TEAM_KEY}/retention", json={"days": 30}, headers=headers).status_code == 403


def test_team_routes_require_auth(client: TestClient) -> None:
    assert client.post("/teams", json={}).status_code == 401
    assert client.post(f"/teams/{TEAM_KEY}/invites", json={}).status_code == 401
    assert client.post(f"/invites/{uuid.uuid4()}/accept").status_code == 401
    assert client.post(f"/invites/{uuid.uuid4()}/decline").status_code == 401
    assert client.post(f"/teams/{TEAM_KEY}/members/{SUB_B}/role", json={}).status_code == 401
    assert client.delete(f"/teams/{TEAM_KEY}/members/{SUB_B}").status_code == 401
    assert client.get(f"/teams/{TEAM_KEY}/members").status_code == 401
    assert client.get(f"/teams/{TEAM_KEY}/retention").status_code == 401
    assert client.post(f"/teams/{TEAM_KEY}/retention", json={"days": 30}).status_code == 401


def test_invalid_retention_window_rejected_before_db(client: TestClient):
    assert client.post(f"/teams/{TEAM_KEY}/retention", json={"days": 0},
                      headers=_headers(TOKEN_A)).status_code == 422


# --------------------------------------------------------------------------- #
# DB-backed tests — seed/cleanup mirrors test_provision_key.py                 #
# --------------------------------------------------------------------------- #

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


@pytest.fixture(scope="module")
def engine() -> Any:
    assert _APP_URL is not None
    import sqlalchemy as sa

    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


def _unique_team() -> str:
    return f"team_{uuid.uuid4().hex}"


def _seed_team(engine: Any, team: str, members: list[tuple[str, str]]) -> None:
    """Commit a team row plus memberships as (sub, role) pairs."""
    import sqlalchemy as sa

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by) "
                "VALUES (:t, 'teams-api test team', :c)"
            ),
            {"t": team, "c": members[0][0] if members else "nobody"},
        )
        for sub, role in members:
            conn.execute(
                sa.text(
                    "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) "
                    "VALUES (:t, :u, :r, :c)"
                ),
                {"t": team, "u": sub, "r": role, "c": members[0][0]},
            )


def _unseed_team(engine: Any, team: str) -> None:
    """Remove a committed test fixture: the full projection set by tenant in
    FK-safe order, then keys/invites/memberships (the memberships DELETE fires
    the 0006 trigger, so membership_events is swept AFTER memberships), then
    the team row. team_policies is swept existence-guarded — 0008 may not be
    applied on every DSN (invites is unguarded: this file's tests require
    0007)."""
    import sqlalchemy as sa

    with engine.begin() as conn:
        # FK-safe projection order (mirrors scripts/ci/smoke_live_stdio.py):
        # every projection references investigation_events(id);
        # claim_provenance also references sources(id) and claim_content(id);
        # memories references claim_content(id). Projections first, the
        # event log last.
        content_ids = [
            row[0]
            for row in conn.execute(
                sa.text(
                    "SELECT content_id FROM agents_memory.memories "
                    "WHERE tenant = :t AND content_id IS NOT NULL "
                    "UNION "
                    "SELECT content_id FROM agents_memory.claim_provenance "
                    "WHERE tenant = :t AND content_id IS NOT NULL"
                ),
                {"t": team},
            )
        ]
        for table in (
            "claim_provenance",
            "sources",
            "findings",
            "ruled_out",
            "memories",
            "investigation_events",
        ):
            conn.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                {"t": team},
            )
        if content_ids:
            # Orphans only: never touch a claim_content row that any
            # surviving claim_provenance or memories row still references.
            conn.execute(
                sa.text(
                    "DELETE FROM agents_memory.claim_content c "
                    "WHERE c.id = ANY(:ids) "
                    "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
                    "                WHERE p.content_id = c.id) "
                    "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
                    "                WHERE m.content_id = c.id)"
                ),
                {"ids": content_ids},
            )
        conn.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.team_invites WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
            {"t": team},
        )
        if conn.execute(
            sa.text("SELECT to_regclass('agents_memory.team_policies')")
        ).scalar() is not None:
            conn.execute(
                sa.text("DELETE FROM agents_memory.team_policies WHERE tenant = :t"),
                {"t": team},
            )
        conn.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team}
        )


@requires_db
def test_full_team_lifecycle_over_http(client: TestClient, engine: Any) -> None:
    """create → invite → accept → role change → remove, asserting the shape
    of every success response."""
    team: str | None = None
    try:
        resp = client.post(
            "/teams", json={"display_name": "M2 Crew"}, headers=_headers(TOKEN_A)
        )
        assert resp.status_code == 200
        body = resp.json()
        assert _TEAM_ID_RE.match(body["team"])
        assert body["display_name"] == "M2 Crew"
        assert body["created_by"] == SUB_A
        team = body["team"]

        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 200
        invite = resp.json()
        assert invite["team"] == team
        assert invite["invitee_sub"] == SUB_B
        assert invite["role"] == "member"
        assert invite["invited_by"] == SUB_A
        invite_id = invite["invite_id"]

        resp = client.post(f"/invites/{invite_id}/accept", headers=_headers(TOKEN_B))
        assert resp.status_code == 200
        assert resp.json()["status"] == "accepted"

        resp = client.post(
            f"/teams/{team}/members/{SUB_B}/role",
            json={"role": "owner"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 200
        assert resp.json() == {"team": team, "user_id": SUB_B, "role": "owner"}

        resp = client.delete(f"/teams/{team}/members/{SUB_B}", headers=_headers(TOKEN_A))
        assert resp.status_code == 200
        assert resp.json() == {"removed": True}
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_decline_over_http_writes_no_membership(
    client: TestClient, engine: Any
) -> None:
    team: str | None = None
    import sqlalchemy as sa

    try:
        team = _unique_team()
        _seed_team(engine, team, [(SUB_A, "owner")])
        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_id = resp.json()["invite_id"]

        resp = client.post(f"/invites/{invite_id}/decline", headers=_headers(TOKEN_B))
        assert resp.status_code == 200
        assert resp.json()["status"] == "declined"

        with engine.connect() as conn:
            membership = conn.execute(
                sa.text(
                    "SELECT 1 FROM agents_memory.memberships "
                    "WHERE tenant = :t AND user_id = :u"
                ),
                {"t": team, "u": SUB_B},
            ).first()
        assert membership is None
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_audit_rows_carry_http_actor_subs(client: TestClient, engine: Any) -> None:
    """grant records the accepting invitee as actor; role_change and revoke
    record the acting owner — the GUC stamping lands through HTTP."""
    import sqlalchemy as sa

    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(engine, team, [(SUB_A, "owner")])
        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_id = resp.json()["invite_id"]
        client.post(f"/invites/{invite_id}/accept", headers=_headers(TOKEN_B))

        def events(action: str) -> list[Any]:
            with engine.connect() as conn:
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
        with engine.connect() as conn:
            membership = conn.execute(
                sa.text(
                    "SELECT created_by FROM agents_memory.memberships "
                    "WHERE tenant = :t AND user_id = :u"
                ),
                {"t": team, "u": SUB_B},
            ).one()
        assert membership.created_by == SUB_A

        client.post(
            f"/teams/{team}/members/{SUB_B}/role",
            json={"role": "owner"},
            headers=_headers(TOKEN_A),
        )
        changes = events("role_change")
        assert len(changes) == 1
        assert changes[0].actor_sub == SUB_A
        assert changes[0].role == "owner"
        assert changes[0].old_role == "member"

        client.delete(f"/teams/{team}/members/{SUB_B}", headers=_headers(TOKEN_A))
        revokes = events("revoke")
        assert len(revokes) == 1
        assert revokes[0].actor_sub == SUB_A
        assert revokes[0].role == "owner"
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_invite_failures_share_one_404_envelope(client: TestClient, engine: Any) -> None:
    """Unknown team, non-member caller, non-owner caller, non-invitee accept,
    unknown invite id, decline-after-accept, accept-after-decline — every one is the
    byte-identical team-not-found envelope (T2: no existence oracle)."""
    import sqlalchemy as sa

    team: str | None = None
    failures: list[Any] = []
    try:
        team = _unique_team()
        _seed_team(engine, team, [(SUB_A, "member")])  # A is a NON-owner member

        # Invite creation against an unknown team / as a non-owner / as a non-member.
        failures.append(
            client.post(
                f"/teams/{_unique_team()}/invites",
                json={"invitee_sub": SUB_C, "role": "member"},
                headers=_headers(TOKEN_A),
            )
        )
        failures.append(
            client.post(
                f"/teams/{team}/invites",
                json={"invitee_sub": SUB_C, "role": "member"},
                headers=_headers(TOKEN_A),
            )
        )
        failures.append(
            client.post(
                f"/teams/{team}/invites",
                json={"invitee_sub": SUB_C, "role": "member"},
                headers=_headers(TOKEN_B),
            )
        )

        # Promote A to owner so invites can actually be created.
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "UPDATE agents_memory.memberships SET role = 'owner' "
                    "WHERE tenant = :t AND user_id = :u"
                ),
                {"t": team, "u": SUB_A},
            )

        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_C, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 200
        invite_c = resp.json()["invite_id"]

        # Accept by a non-invitee, and of an unknown invite.
        failures.append(client.post(f"/invites/{invite_c}/accept", headers=_headers(TOKEN_B)))
        failures.append(
            client.post(f"/invites/{uuid.uuid4()}/accept", headers=_headers(TOKEN_C))
        )
        failures.append(client.post(f"/invites/{invite_c}/decline", headers=_headers(TOKEN_B)))

        # Accept-after-decline: D declines, then tries to accept.
        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_D, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_d = resp.json()["invite_id"]
        assert client.post(f"/invites/{invite_d}/decline", headers=_headers(TOKEN_D)).status_code == 200
        failures.append(client.post(f"/invites/{invite_d}/accept", headers=_headers(TOKEN_D)))

        # Double-accept is idempotent (P3-9); decline-after-accept is closed.
        first = client.post(f"/invites/{invite_c}/accept", headers=_headers(TOKEN_C))
        assert first.status_code == 200 and first.json()["already_responded"] is False
        again = client.post(f"/invites/{invite_c}/accept", headers=_headers(TOKEN_C))
        assert again.status_code == 200 and again.json()["already_responded"] is True
        failures.append(client.post(f"/invites/{invite_c}/decline", headers=_headers(TOKEN_C)))

        for resp in failures:
            assert resp.status_code == 404
            assert resp.json() == _NOT_FOUND_BODY
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_inviting_an_existing_member_is_a_409(client: TestClient, engine: Any) -> None:
    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(engine, team, [(SUB_A, "owner"), (SUB_B, "member")])

        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 409
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_last_owner_guards_over_http(client: TestClient, engine: Any) -> None:
    """A sole owner cannot demote or remove themselves — 409, distinguishable
    from the 404 existence envelope."""
    team: str | None = None
    try:
        resp = client.post("/teams", json={}, headers=_headers(TOKEN_A))
        assert resp.status_code == 200
        team = resp.json()["team"]

        resp = client.post(
            f"/teams/{team}/members/{SUB_A}/role",
            json={"role": "member"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 409
        assert "last owner" in resp.json()["detail"]

        resp = client.delete(f"/teams/{team}/members/{SUB_A}", headers=_headers(TOKEN_A))
        assert resp.status_code == 409
        assert "last owner" in resp.json()["detail"]
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_non_member_target_gets_member_not_found(
    client: TestClient, engine: Any
) -> None:
    """The caller IS an owner, so the team-existence envelope doesn't apply;
    the missing target membership is a plain member-not-found 404."""
    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(engine, team, [(SUB_A, "owner")])

        resp = client.post(
            f"/teams/{team}/members/{SUB_B}/role",
            json={"role": "owner"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 404
        assert resp.json() == {"detail": "member not found"}

        resp = client.delete(f"/teams/{team}/members/{SUB_B}", headers=_headers(TOKEN_A))
        assert resp.status_code == 404
        assert resp.json() == {"detail": "member not found"}
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_bad_role_value_returns_400(client: TestClient, engine: Any) -> None:
    team: str | None = None
    try:
        team = _unique_team()
        _seed_team(engine, team, [(SUB_A, "owner")])

        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_B, "role": "admin"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 400

        resp = client.post(
            f"/teams/{team}/members/{SUB_A}/role",
            json={"role": "admin"},
            headers=_headers(TOKEN_A),
        )
        assert resp.status_code == 400
    finally:
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_unaccepted_invite_grants_no_team_key(
    monkeypatch: pytest.MonkeyPatch, engine: Any
) -> None:
    """The 0005 mint-time backstop end-to-end: before accept the invitee's
    /provision-key?team= is the same 404 as an unknown team; after accept it
    mints a resolvable team key."""
    # Restore the real keymint/app seam for this integration test.
    monkeypatch.undo()
    monkeypatch.setattr(jwt_verify, "verify_token", _verify)

    client = TestClient(create_app())
    team: str | None = None
    key_id: str | None = None
    try:
        resp = client.post("/teams", json={}, headers=_headers(TOKEN_A))
        assert resp.status_code == 200
        team = resp.json()["team"]

        resp = client.post(
            f"/teams/{team}/invites",
            json={"invitee_sub": SUB_B, "role": "member"},
            headers=_headers(TOKEN_A),
        )
        invite_id = resp.json()["invite_id"]

        # Not a member yet: the mint refusal is the closed team-not-found 404.
        resp = client.post("/provision-key", json={"team": team}, headers=_headers(TOKEN_B))
        assert resp.status_code == 404
        assert resp.json() == _NOT_FOUND_BODY

        resp = client.post(f"/invites/{invite_id}/accept", headers=_headers(TOKEN_B))
        assert resp.status_code == 200

        # After accept the membership exists and the team key mints.
        resp = client.post("/provision-key", json={"team": team}, headers=_headers(TOKEN_B))
        assert resp.status_code == 200
        body = resp.json()
        assert body["tenant_id"] == team
        assert body["user_id"] == SUB_B
        key_id = body["key_id"]
    finally:
        if key_id is not None:
            import sqlalchemy as sa

            with engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM agents_memory.api_keys WHERE id = :id"),
                    {"id": key_id},
                )
        if team is not None:
            _unseed_team(engine, team)


@requires_db
def test_web_roster_and_retention_preserve_membership_and_owner_boundaries(client, engine):
    team = _unique_team()
    _seed_team(engine, team, [(SUB_A, "owner"), (SUB_B, "member")])
    try:
        owner = _headers(TOKEN_A)
        member = _headers(TOKEN_B)
        outsider = _headers(TOKEN_C)
        roster = client.get(f"/teams/{team}/members", headers=member)
        assert roster.status_code == 200
        assert {row["user_id"] for row in roster.json()["members"]} == {SUB_A, SUB_B}
        assert client.get(f"/teams/{team}/members", headers=outsider).status_code == 404
        assert client.get(f"/teams/{team}/retention", headers=outsider).status_code == 404
        assert client.post(f"/teams/{team}/retention", headers=member, json={"days": 30}).status_code == 404
        changed = client.post(f"/teams/{team}/retention", headers=owner,
                             json={"days": 30, "actor": SUB_C})
        assert changed.status_code == 200
        assert changed.json()["set_by"] == SUB_A
        policy = client.get(f"/teams/{team}/retention", headers=member)
        assert policy.status_code == 200
        assert policy.json()["retention_days"] == 30
    finally:
        _unseed_team(engine, team)
