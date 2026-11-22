"""RagflowTenants (P10-5) on the real QA Postgres; RAGFlow is faked (MockTransport admin,
FakeHttpClient per tenant token)."""

from __future__ import annotations

import json
import re
import threading
import uuid
from types import SimpleNamespace

import httpx
import pytest
import sqlalchemy as sa
from _ragflow_test_fake import FakeHttpClient, FakeResponse
from _repo_test_support import requires_db
from _retention_test_support import _seed_team, _team_id
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from agents_memory.memory import ragflow_tenants_cli
from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn
from agents_memory.memory.ragflow_admin import RagflowAdmin
from agents_memory.memory.ragflow_migrate import legacy_scopes
from agents_memory.memory.ragflow_models import ModelProfile, profile_sha
from agents_memory.memory.ragflow_tenants import (
    RagflowTenants,
    scope_lock,
    status_counts,
    tenant_email,
    unavailable,
)
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.retention_documents import purge_archived_team
from agents_memory.memory.token_vault import TokenVault

# RagflowTenants runs from the CLI over the owner DSN (decision 16); the am_app member path is test_rls_paths.py.
pytestmark = [requires_db, pytest.mark.usefixtures("conn_as_owner")]
SALT = b"test-salt"
PROFILE = ModelProfile(
    embedding={
        "provider": "Tongyi-Qianwen",
        "instance": "dashscope",
        "base_url": "https://d.example",
        "api_key": "sk-e",
        "model": "embed-1",
    },
    chat=None,
)
EMAIL_P = tenant_email("team_p", SALT)
OK = FakeResponse({"code": 0, "data": True})
PEM = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .public_key()
    .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    .decode()
)
try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None


class AdminFake:
    """The admin server: users and keys in memory; ``down`` refuses connections."""

    def __init__(self, log: list) -> None:
        self.log, self.down, self.fail_mint, self.hold = log, False, False, None
        self.users: dict[str, str] = {}
        self.keys: dict[str, list[str]] = {}
        self.minted = 0

    def handler(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down", request=req)
        path = req.url.path
        self.log.append((req.method, path))
        ok = lambda data=None: httpx.Response(200, json={"code": 0, "data": data})
        if path == "/api/v1/auth/public-key":
            return ok({"public_key": PEM})
        if path == "/api/v1/admin/login":
            return httpx.Response(
                200, json={"code": 0, "data": {}}, headers={"Authorization": "jwt"}
            )
        m = re.fullmatch(
            r"/api/v1/admin/users(?:/([^/]+))?(?:/(keys|activate))?(?:/([^/]+))?", path
        )
        email, sub, token = m.groups()
        if req.method == "POST" and email is None:
            email = json.loads(req.content)["username"]
            if email in self.users:
                return httpx.Response(400, json={"code": 409, "message": "exists"})
            self.users[email] = f"rf-{len(self.users) + 1}"
            return ok({"id": self.users[email]})
        if email not in self.users:
            return httpx.Response(400, json={"code": 404, "message": "no user"})
        if sub == "keys" and req.method == "POST":
            if self.hold:
                self.hold[0].set()
                self.hold[1].wait(10)
            if self.fail_mint:
                return httpx.Response(500, json={"code": 500, "message": "boom"})
            self.minted += 1
            tok = "ragflow-tok" if self.minted == 1 else f"ragflow-tok-{self.minted}"
            self.keys.setdefault(email, []).append(tok)
            return ok({"token": tok})
        if sub == "keys" and req.method == "GET":
            return ok([{"token": t} for t in self.keys.get(email, [])])
        if sub == "keys" and req.method == "DELETE":
            self.keys[email].remove(token)
            return ok(True)
        if req.method == "GET":
            return ok([{"id": self.users[email], "email": email}])
        if req.method == "DELETE":
            del self.users[email]
        return ok(True)


def _tenant_client(log: list) -> FakeHttpClient:
    fake = FakeHttpClient()
    for method, path in (
        ("PUT", "/providers"),
        ("POST", "/providers/Tongyi-Qianwen/instances"),
        ("PATCH", "/models/default"),
    ):
        fake.script(method, path, [OK] * 20)
    fake.script("GET", "/datasets", [FakeResponse({"code": 0, "data": []})] * 5)
    fake.script("POST", "/datasets", [FakeResponse({"code": 0, "data": {"id": "ds-new"}})])
    fake.on_call("POST", "/datasets", lambda: log.append(("POST", "/datasets")))
    return fake


def _make(store) -> RagflowTenants:
    log: list = []
    fake = AdminFake(log)
    admin = RagflowAdmin(
        "http://admin.test",
        "http://api.test",
        "prov@agents-memory.invalid",
        "pw",
        transport=httpx.MockTransport(fake.handler),
    )
    t = RagflowTenants(
        store,
        admin=admin,
        vault=TokenVault({"k1": b"k" * 32}, "k1"),
        salt=SALT,
        api_url="http://api.test",
        profile=PROFILE,
    )
    clients: dict[str, FakeHttpClient] = {}
    t._client = lambda token: clients.setdefault(token, _tenant_client(log))
    t.fake, t.log, t.clients = fake, log, clients
    t.admin_up = lambda: setattr(fake, "down", False)
    return t


@pytest.fixture
def tenants(repo):
    return _make(repo)


@pytest.fixture
def tenants_admin_down(repo):
    t = _make(repo)
    t.fake.down = True
    return t


def _seed(t: RagflowTenants, conn, scope: str, status: str, *, token: bool) -> None:
    email = tenant_email(scope, SALT)
    t.fake.users[email] = f"rf-{scope}"
    t.fake.keys[email] = ["ragflow-tok"] if token else []
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, ragflow_user_id, token_sealed, status)"
            " VALUES (:s, :e, :u, :t, :st)"
        ),
        {
            "s": scope,
            "e": email,
            "u": f"rf-{scope}",
            "st": status,
            "t": t.vault.seal(scope, "ragflow-tok") if token else None,
        },
    )


def admin_calls(t: RagflowTenants) -> list:
    return [c for c in t.log if c[1].startswith("/api/v1/admin/users")]


def test_email_uses_salt():
    assert tenant_email("team_a", b"s1") != tenant_email("team_a", b"s2")
    assert re.fullmatch(r"am-[0-9a-f]{32}@agents-memory\.invalid", tenant_email("team_a", b"s1"))


def test_new_scope_becomes_active_with_sealed_token(tenants, repo):
    row = tenants.request_tenant("u_new")
    assert (
        row.status == "active"
        and row.token_sealed.startswith("k1:")
        and "ragflow-tok" not in row.token_sealed
    )
    assert tenants.token_for("u_new") == "ragflow-tok" and row.model_profile_sha == profile_sha(
        PROFILE
    )
    assert row.ragflow_user_id == "rf-1" and row.ragflow_email == tenant_email("u_new", SALT)
    again = tenants.request_tenant("u_new")  # idempotent: no second key
    assert again.status == "active" and tenants.fake.minted == 1


def test_legacy_bound_scope_parks_ready(tenants, repo):
    repo.bind_dataset("team_l", "ds-legacy")
    assert tenants.request_tenant("team_l").status == "ready"
    assert tenants.token_for("team_l") is None
    assert tenants.token_for("team_l", states=frozenset({"ready"})) == "ragflow-tok"


def test_admin_down_marks_failed_then_reconcile_activates(tenants_admin_down, repo):
    row = tenants_admin_down.request_tenant("u_f")
    assert (row.status, row.attempts, row.last_error) == ("failed", 1, "RagflowAdminError:0")
    assert repo.bound_dataset_id("u_f") is None  # never a service-tenant binding
    tenants_admin_down.admin_up()
    tenants_admin_down.reconcile()
    assert tenants_admin_down.status_of("u_f").status == "active"


@pytest.mark.skipif(
    _MIGRATE_URL is None, reason="cleanup of committed tenant rows needs the migrate DSN"
)
@pytest.mark.parametrize("backfill_first", [False, True])
def test_binding_race(owner_engine, backfill_first):
    store, sid = MemoryRepo(owner_engine), f"team_race_{uuid.uuid4().hex[:10]}"
    t = _make(store)

    def backfill() -> (
        None
    ):  # P10-6's legacy-name backfill: under scope_lock, only without a tenant row
        with scope_lock(store, sid) as got:
            if got and t.status_of(sid) is None:
                store.bind_dataset(sid, f"ds-{sid}")

    try:
        if backfill_first:
            backfill()
            t.request_tenant(sid)
        else:
            entered, release = threading.Event(), threading.Event()
            t.fake.hold = (entered, release)
            worker = threading.Thread(target=t.request_tenant, args=(sid,))
            worker.start()
            assert entered.wait(10)  # thread A holds scope_lock inside ensure_tenant
            backfill()
            release.set()
            worker.join(10)
        outcome = (t.status_of(sid).status, store.bound_dataset_id(sid))
        assert outcome in {("ready", f"ds-{sid}"), ("active", None)}
        assert outcome == (("ready", f"ds-{sid}") if backfill_first else ("active", None))
    finally:
        cleanup = sa.create_engine(_MIGRATE_URL)
        with cleanup.begin() as c:
            c.execute(
                sa.text("DELETE FROM agents_memory.ragflow_tenants WHERE scope_id = :s"), {"s": sid}
            )
            c.execute(
                sa.text("DELETE FROM agents_memory.scope_datasets WHERE scope_id = :s"), {"s": sid}
            )
        cleanup.dispose()


def test_advisory_lock_released_on_error(tenants, conn, engine):
    tenants.fake.fail_mint = True
    row = tenants.request_tenant("u_lock")
    assert (row.status, row.last_error) == ("failed", "RagflowAdminError:500")
    held = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
        )
    ).scalar_one()
    assert held == 0
    with scope_lock(MemoryRepo(engine), "u_lock") as got:  # another session takes it at once
        assert got


@pytest.mark.parametrize("status", ["pending", "ready", "migrating", "failed", "active"])
def test_purge_from_any_status(tenants, conn, status):
    _seed(tenants, conn, "team_p", status, token=True)
    tenants.on_purge("team_p")
    row = tenants.status_of("team_p")
    assert row.status == "retiring" and row.token_sealed is None
    assert ("DELETE", f"/api/v1/admin/users/{EMAIL_P}/keys/ragflow-tok") in admin_calls(tenants)


def test_retire_creates_dataset_then_deletes_user(tenants, conn):
    _seed(tenants, conn, "team_p", "active", token=True)
    out = tenants.retire("team_p", delete_user=True)
    order = [
        c
        for c in tenants.log
        if c in {("POST", "/datasets"), ("DELETE", f"/api/v1/admin/users/{EMAIL_P}")}
    ]
    assert order == [("POST", "/datasets"), ("DELETE", f"/api/v1/admin/users/{EMAIL_P}")]
    assert out["user_deleted"] and out["keys_deleted"] >= 1 and EMAIL_P not in tenants.fake.users
    assert out["index_drop"] == 'curl -X DELETE "$ES_URL/ragflow_rf-team_p"'
    assert tenants.status_of("team_p").status == "retired"
    assert tenants.retire("team_p", delete_user=True)[
        "user_deleted"
    ]  # re-run: the user is already gone


def test_retire_drops_the_index_before_retired(tenants, conn, monkeypatch):
    """With AM_RAGFLOW_ES_URL the tenant's chunk index goes too; a failed drop keeps it retiring (MTO-10)."""
    _seed(tenants, conn, "team_p", "active", token=True)
    tenants.es_url = "http://es.test"
    calls, answers = [], [503, 200]
    monkeypatch.setattr(
        "agents_memory.memory.ragflow_tenants.httpx.delete",
        lambda url, **kw: calls.append(url) or SimpleNamespace(status_code=answers.pop(0)),
    )
    with pytest.raises(Exception, match="index drop"):
        tenants.retire("team_p", delete_user=True)
    row = tenants.status_of("team_p")
    assert (row.status, row.last_error) == ("retiring", "RagflowAdminError:503")
    out = tenants.retire("team_p", delete_user=True)  # reconcile's retry: the user is already gone
    assert out["index_drop"] == "dropped" and tenants.status_of("team_p").status == "retired"
    assert calls == ["http://es.test/ragflow_rf-team_p"] * 2


def test_status_not_cached(tenants, conn):
    tenants.request_tenant("u_c")
    assert tenants.token_for("u_c") == "ragflow-tok"
    conn.execute(
        sa.text(
            "UPDATE agents_memory.ragflow_tenants SET status = 'migrating' WHERE scope_id = 'u_c'"
        )
    )
    assert tenants.token_for("u_c") is None


def test_rotate_and_rekey(tenants, conn):
    tenants.request_tenant("u_r")
    tenants.rotate_token("u_r", grace_s=0)
    assert tenants.token_for("u_r") == "ragflow-tok-2"
    assert tenants.fake.keys[tenant_email("u_r", SALT)] == ["ragflow-tok-2"]
    tenants.vault = TokenVault({"k2": b"n" * 32, "k1": b"k" * 32}, "k2")
    # Committed tenants of a live QA database are sealed under another ring; hide them in this rolled-back transaction.
    conn.execute(
        sa.text(
            "UPDATE agents_memory.ragflow_tenants SET token_sealed = NULL WHERE scope_id <> 'u_r'"
        )
    )
    assert tenants.rekey() >= 1
    assert (
        tenants.status_of("u_r").token_sealed.startswith("k2:")
        and tenants.token_for("u_r") == "ragflow-tok-2"
    )


def test_purge_archived_team_calls_on_purge(tenants, conn):
    _seed(tenants, conn, "team_pp", "active", token=True)
    index = SimpleNamespace(tenants=tenants, delete_dataset=lambda dataset_id: True)
    purge_archived_team(
        conn, index, team="team_pp", complete_listing=True, failures=0, dry_run=False
    )
    assert tenants.status_of("team_pp").status == "retiring"


def test_cli_status_json(capsys, tenants, conn, repo, monkeypatch):
    def status() -> dict:
        assert ragflow_tenants_cli.main(["status", "--json"], store=repo) == 0
        return json.loads(capsys.readouterr().out)

    monkeypatch.delenv("AM_RAGFLOW_TENANT_LIMIT", raising=False)
    monkeypatch.setattr(ragflow_tenants_cli, "read_secrets_env", lambda name: None)
    before = status()
    _seed(tenants, conn, "u_cli", "active", token=True)
    after = status()
    assert set(after) == {
        "pending",
        "ready",
        "migrating",
        "active",
        "retiring",
        "retired",
        "failed",
        "legacy",
        "items_failed",
        "stuck_migrating",
        "tenants",
        "tenant_limit",
    }
    assert after["active"] == before["active"] + 1 and after["failed"] == before["failed"]
    assert after["tenants"] == before["tenants"] + 1 and after["tenant_limit"] is None
    assert after["tenants"] == sum(
        after[s] for s in ("pending", "ready", "migrating", "active", "retiring", "failed")
    )
    monkeypatch.setenv("AM_RAGFLOW_TENANT_LIMIT", "500")
    assert ragflow_tenants_cli.main(["status"], store=repo) == 0
    assert f"tenants: {after['tenants']}/500" in capsys.readouterr().out.splitlines()
    monkeypatch.setenv(
        "AM_RAGFLOW_TENANT_LIMIT", "1,000"
    )  # display-only: a typo warns, status still answers
    assert ragflow_tenants_cli.main(["status", "--json"], store=repo) == 0
    shown = capsys.readouterr()
    assert json.loads(shown.out)["tenant_limit"] is None and "AM_RAGFLOW_TENANT_LIMIT" in shown.err
    assert ragflow_tenants_cli.main(["rotate-token"], store=repo) == 2  # usage: --scope or --all


def test_named_dataset_of_active_workspace_is_not_legacy(tenants, conn, repo):
    before = status_counts(repo)["legacy"]
    _seed(tenants, conn, "u_nd", "active", token=True)
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.scope_datasets (scope_id, purpose, dataset_id)"
            " VALUES ('u_nd', 'documents', 'ds-nd'), ('u_nd::ds::0123456789ab', 'documents', 'ds-nd2')"
        )
    )
    assert status_counts(repo)[
        "legacy"
    ] == before and "u_nd::ds::0123456789ab" not in legacy_scopes(repo)
    conn.execute(
        sa.text("UPDATE agents_memory.ragflow_tenants SET status = 'ready' WHERE scope_id = 'u_nd'")
    )
    assert status_counts(repo)["legacy"] == before + 1 and "u_nd" in legacy_scopes(
        repo
    )  # the default binding only
    for gone in (
        "retiring",
        "retired",
    ):  # its own tenant is being or was retired: not in the shared tenant
        conn.execute(
            sa.text("UPDATE agents_memory.ragflow_tenants SET status = :s WHERE scope_id = 'u_nd'"),
            {"s": gone},
        )
        assert status_counts(repo)["legacy"] == before and "u_nd" not in legacy_scopes(repo)


def test_model_profile_failure_parks_failed(tenants):
    fake = FakeHttpClient()
    fake.script("PUT", "/providers", [FakeResponse({"code": 101, "message": "rejected"})])
    tenants._client = lambda token: fake
    row = tenants.request_tenant("u_mp")
    assert (row.status, row.last_error) == ("failed", "MemoryError:provider_rejected")


def test_provider_timeout_is_retried_for_a_member_under_rls(rls_conn):
    """The real tenants module as am_app (seeded as the owner): a provider check that timed out
    once still activates a new team's tenant on its first document call (no WORKSPACE_PREPARING)."""
    owner, team = f"u_{uuid.uuid4().hex[:8]}", _team_id()
    _seed_team(rls_conn, team=team, owner=owner)
    t = _make(MemoryRepo.bound(rls_conn))
    fake = _tenant_client(t.log).script(
        "POST",
        "/providers/Tongyi-Qianwen/instances",
        [
            FakeResponse({"code": 101, "message": "\nTimeout accessing embedding model(embed-1)."}),
            OK,
        ],
    )
    t._client = lambda token: fake
    row = t.request_tenant(team, user=owner)
    assert (row.status, row.attempts, row.last_error) == ("active", 0, None)
    assert sum(m == "POST" for m, _, _ in fake.calls) == 2
    assert unavailable("MemoryError:provider_unavailable") and not unavailable(
        "MemoryError:provider_rejected"
    )
