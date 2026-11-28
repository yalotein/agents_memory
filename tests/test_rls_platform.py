"""Platform, CLI and gateway connection paths under row-level security (P12-4).

Real QA Postgres. RLS is switched on for the module (before 0019; after it nothing changes) and
every seed is committed through the owner engine, which bypasses the policies. The app runs as
``am_app``, so a route that opens a connection without a checked context sees nothing.
"""

from __future__ import annotations

import asyncio
import json
import uuid

import _teams_api_support
import pytest
import sqlalchemy as sa
from _repo_test_support import _OWNER_URL, requires_db, set_rls_tables
from _teams_api_support import PW, World
from fastapi.testclient import TestClient

from agents_memory.memory import keymint
from agents_memory.memory import scope_datasets as sd
from agents_memory.memory.cli import main
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.ragflow_tenants import tenant_email
from agents_memory.memory.token_vault import TokenVault
from agents_memory.platform.gateway.tenant_tokens import TenantTokens

pytestmark = requires_db
engine = _teams_api_support.engine  # am_app: what the platform itself connects as
v1_app = _teams_api_support.v1_app
VAULT = TokenVault({"k1": b"k" * 32}, "k1")
MCP_HDR = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture(scope="module")
def owner_engine():
    eng = sa.create_engine(
        _OWNER_URL, connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5}
    )
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def rls_on(
    owner_engine,
):  # before 0019 it switches RLS on for the module; after 0019 it changes nothing
    with owner_engine.begin() as c:
        already = c.execute(
            sa.text(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'agents_memory.memories'::regclass"
            )
        ).scalar()
        if not already:
            set_rls_tables(c, enabled=True)
    yield
    if not already:
        with owner_engine.begin() as c:
            set_rls_tables(c, enabled=False)


@pytest.fixture
def world(v1_app, owner_engine):
    made = World(v1_app, owner_engine)
    yield made
    with owner_engine.begin() as conn:
        for table, col in (
            ("scope_datasets", "workspace_id"),
            ("ragflow_tenants", "scope_id"),
            ("memories", "tenant"),
            ("investigation_events", "tenant"),
        ):
            conn.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE {col} = ANY(:w)"),
                {"w": made.teams + made.users},
            )
    made.cleanup()


def _key(world, acct, tenant=None) -> str:
    with world.engine.begin() as conn:
        key, _ = keymint.mint_key(
            conn,
            sub=acct.user_id,
            tenant=tenant or acct.user_id,
            user=acct.user_id,
            tenant_origin="team" if tenant else "provisioned",
        )
    return key


@pytest.fixture
def personas(world):
    """A owns T (with a default dataset), B is unrelated, C is a member of T with a pinned key."""
    a, b, c = world.account("rls-a"), world.account("rls-b"), world.account("rls-c")
    team = world.team(a, name="RLS Team", members=(c,))
    with world.engine.begin() as conn:
        sd.bind_dataset(conn, team, f"ds-rls-{uuid.uuid4().hex[:12]}")

    def client(acct, tenant=None):
        return TestClient(
            world.app, headers={"Authorization": f"Bearer {_key(world, acct, tenant)}"}
        )

    return a, b, c, team, client


def _call(client, tool: str, **args):
    return client.post(f"/am/v1/tools/{tool}", json=args)


def test_personal_routes(rls_on, personas, world):
    a, _b, _c, team, client = personas
    ca = client(a)
    assert ca.get("/ready").status_code in (200, 503)  # 503 only for the RAGFlow tenancy half
    assert (
        ca.get("/ready").json().get("error", {}).get("details", {}).get("reason")
        != "schema_not_ready"
    )
    assert ca.get("/am/v1/me").json()["email"] == a.email
    assert len(ca.get("/am/v1/keys").json()["keys"]) == 1
    assert team in {t["team_id"] for t in ca.get("/am/v1/teams").json()["teams"]}
    made = ca.post("/am/v1/teams", json={"name": "RLS Made"})
    assert made.status_code == 201, made.text
    world.teams.append(made.json()["team_id"])
    assert ca.get(f"/am/v1/teams/{world.teams[-1]}").status_code == 200
    assert (
        ca.request(
            "DELETE", f"/am/v1/teams/{world.teams[-1]}", json={"confirm_name": "RLS Made"}
        ).status_code
        == 204
    )


def test_ready_has_a_memory_only_mode(rls_on, world, monkeypatch):
    client = TestClient(world.app)
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    monkeypatch.delenv("AM_RAGFLOW_TOKEN_KEYS", raising=False)
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["mode"] == "memory_only"
    monkeypatch.setenv(
        "RAGFLOW_API_KEY", "ragflow-test-key"
    )  # documents on: tenancy is required again
    r = client.get("/ready")
    assert (
        r.status_code == 503 and r.json()["error"]["details"]["reason"] == "tenancy_not_configured"
    )


def test_ready_fails_closed_when_rls_does_not_bind(
    rls_on, world, owner_engine, monkeypatch
):  # MSEC-05
    from agents_memory.platform import app as app_module

    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    monkeypatch.delenv("AM_RLS_OPTIONAL", raising=False)
    client = TestClient(world.app)
    assert client.get("/ready").status_code == 200
    monkeypatch.setitem(
        vars(app_module._db_engine), "_engine", owner_engine
    )  # the owner bypasses RLS
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "rls_inactive"
    monkeypatch.setenv("AM_RLS_OPTIONAL", "1")
    assert client.get("/ready").status_code == 200


def test_personal_remember_and_recall(rls_on, personas):
    a, b, _c, _team, client = personas
    ca, cb = client(a), client(b)
    thread = f"t-{uuid.uuid4().hex[:8]}"
    assert _call(ca, "remember", text="rls note", thread_id=thread).status_code == 200
    got = _call(ca, "recall_memory", thread_id=thread).json()
    assert [m["content"] for m in got["memories"]] == ["rls note"]
    assert _call(cb, "recall_memory", thread_id=thread).json()["memories"] == []


def test_owner_team_routes(rls_on, personas):
    a, b, _c, team, client = personas
    ca, cb = client(a), client(b)
    assert ca.get(f"/am/v1/teams/{team}").status_code == 200
    assert len(ca.get(f"/am/v1/teams/{team}/members").json()["members"]) == 2
    put = ca.put(f"/am/v1/teams/{team}/retention", json={"retention_days": 30})
    assert put.status_code == 200, put.text
    assert ca.get(f"/am/v1/teams/{team}/retention").json()["retention_days"] == 30
    invite = ca.post(f"/am/v1/teams/{team}/invites", json={"user_id": b.user_id})
    assert invite.status_code == 201, invite.text
    listed = ca.get(f"/am/v1/teams/{team}/invites").json()["invites"]
    assert len(listed) == 1 and listed[0]["email"] == b.email  # I-048 b, under RLS
    mine = cb.get("/am/v1/invites").json()["invites"]
    assert [i["team_id"] for i in mine] == [team]
    assert [i["invited_by_email"] for i in mine] == [a.email]  # I-048 b, under RLS
    accepted = cb.post(f"/am/v1/invites/{invite.json()['invite_id']}/accept")
    assert accepted.status_code == 200, accepted.text
    assert team in {t["team_id"] for t in cb.get("/am/v1/teams").json()["teams"]}
    datasets = ca.get(f"/am/v1/workspaces/{team}/datasets")
    assert datasets.status_code == 200 and [
        d["is_default"] for d in datasets.json()["datasets"]
    ] == [True]
    session = cb.post("/am/v1/auth/session", json={"email": b.email, "password": PW}).json()[
        "access_token"
    ]
    sb = TestClient(
        cb.app, headers={"Authorization": f"Bearer {session}"}
    )  # minting needs a session (MSEC-07)
    pinned = sb.post("/am/v1/keys", json={"workspace_id": team, "password": PW})
    assert pinned.status_code == 201, pinned.text


def test_non_member_path_team_404(rls_on, personas):
    _a, b, _c, team, client = personas
    r = client(b).get(f"/am/v1/teams/{team}/members")
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


def test_removed_member_pinned_key_404(rls_on, personas, owner_engine):
    _a, _b, c, team, client = personas
    cc = client(c, team)
    with owner_engine.begin() as conn:
        conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"),
            {"t": team, "u": c.user_id},
        )
    r = cc.post("/am/v1/agent/messages", json={"message": "hi"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "list_workspaces", "arguments": {}},
    }
    r = cc.post("/am/v1/mcp/", json=call, headers=MCP_HDR)
    assert r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@pytest.fixture
def two_teams(world):
    a = world.account("rls-cli")
    return a, [world.team(a, name=f"RLS CLI {n}") for n in (1, 2)]


def test_cli_admin_teams_list_uses_owner(rls_on, two_teams, capsys, monkeypatch):
    monkeypatch.setenv("AM_PROFILE", "local")
    capsys.readouterr()
    assert main(["--json", "admin", "teams", "list"]) == 0, capsys.readouterr().err
    listed = {t["team_id"] for t in json.loads(capsys.readouterr().out)["teams"]}
    assert set(two_teams[1]) <= listed


def test_cli_teams_list_local_is_the_as_users_own(
    rls_on, world, two_teams, capsys, monkeypatch
):  # MIFC-08
    other = world.account("rls-cli-other")
    capsys.readouterr()
    assert main(["--profile", "local", "--as", other.user_id, "--json", "teams", "list"]) == 0, (
        capsys.readouterr().err
    )
    assert json.loads(capsys.readouterr().out) == {"teams": [], "next_cursor": None}
    owner, teams = two_teams
    assert main(["--profile", "local", "--as", owner.user_id, "--json", "teams", "list"]) == 0
    rows = json.loads(capsys.readouterr().out)["teams"]
    assert {r["team_id"] for r in rows} == set(teams) and all(
        set(r) == {"team_id", "name", "role"} for r in rows
    )
    assert (
        main(
            [
                "--profile",
                "local",
                "--as",
                owner.user_id,
                "--json",
                "teams",
                "members",
                "list",
                teams[0],
            ]
        )
        == 0
    )
    members = json.loads(capsys.readouterr().out)["members"]
    assert [(m["user_id"], m["email"], m["status"]) for m in members] == [
        (owner.user_id, owner.email, "active")
    ]


def test_gateway_tenant_read_refuses_non_member(rls_on, personas, engine, owner_engine):
    a, _b, _c, team, _client = personas
    with owner_engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, token_sealed,"
                " status) VALUES (:s, :e, :t, 'active')"
            ),
            {"s": team, "e": tenant_email(team, b"rls-test"), "t": VAULT.seal(team, "tok-t")},
        )
    tokens = TenantTokens(engine, VAULT)
    route = asyncio.run(tokens.route_for(team, a.user_id))
    assert route.mode == "native" and route.token == "tok-t"
    with pytest.raises(MemoryError) as refused:
        asyncio.run(tokens.route_for(team, "u_x"))
    assert refused.value.code == MemoryErrorCode.NOT_FOUND


def test_cli_disable_revokes_keys_under_rls(rls_on, personas, owner_engine, capsys, monkeypatch):
    _a, b, _c, _team, client = personas
    client(b)  # mints B's personal key
    monkeypatch.setenv("AM_PROFILE", "local")
    assert main(["admin", "users", "disable", "--email", b.email, "--yes", "--json"]) == 0, (
        capsys.readouterr().err
    )
    assert json.loads(capsys.readouterr().out)["keys_revoked"] == 1
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                sa.text(
                    "SELECT count(*) FROM agents_memory.api_keys WHERE sub = :u AND status = 'active'"
                ),
                {"u": b.user_id},
            ).scalar()
            == 0
        )


def test_cli_retention_run_local_as_operator(rls_on, world, owner_engine, capsys, monkeypatch):
    """The documented operator run (``--as ops``, not a member) covers the team over the owner DSN."""
    from _retention_test_support import _seed_memory, _seed_policy

    team = world.team(world.account("rls-ret"), name="RLS Retention")
    with owner_engine.begin() as conn:
        _seed_policy(conn, team=team, days=30)
        _seed_memory(conn, tenant=team, user_id="u_rls_ret", age_days=90)
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    capsys.readouterr()
    argv = [
        "--profile",
        "local",
        "--as",
        "ops",
        "--json",
        "teams",
        "retention",
        "run",
        team,
        "--dry-run",
    ]
    assert main(argv) == 0, capsys.readouterr().err
    assert json.loads(capsys.readouterr().out)["memories"] == 1


def test_cli_retention_run_in_the_compose_retention_service(
    rls_on, world, owner_engine, capsys, monkeypatch
):
    """The 0.2 upgrade dry run (``run --rm retention am --profile local ...``): that service carries
    only ``AGENTS_MEMORY_MAINT_DSN``, so the verb must run over it."""
    import os

    from _retention_test_support import _seed_memory, _seed_policy

    from agents_memory.memory._dsn import APP_DSN_ENV, MAINT_DSN_ENV, MIGRATE_DSN_ENV

    team = world.team(world.account("rls-ret-svc"), name="RLS Retention Service")
    with owner_engine.begin() as conn:
        _seed_policy(conn, team=team, days=30)
        _seed_memory(conn, tenant=team, user_id="u_rls_ret_svc", age_days=90)
    monkeypatch.setenv(MAINT_DSN_ENV, os.environ.get(MAINT_DSN_ENV) or os.environ[MIGRATE_DSN_ENV])
    for name in (MIGRATE_DSN_ENV, APP_DSN_ENV, "RAGFLOW_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    capsys.readouterr()
    argv = [
        "--profile",
        "local",
        "--as",
        "ops-retention",
        "--json",
        "teams",
        "retention",
        "run",
        team,
        "--dry-run",
    ]
    assert main(argv) == 0, capsys.readouterr().err
    assert json.loads(capsys.readouterr().out)["memories"] == 1
