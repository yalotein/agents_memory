"""P10-6: the platform routes corpus calls through the workspace's own RAGFlow tenant.

Real QA Postgres (rolled back); RAGFlow is faked by one service ``FakeHttpClient`` and one
per workspace token, so every call shows which credential it used.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
import sqlalchemy as sa
from _ragflow_test_fake import FakeHttpClient, FakeResponse
from _repo_test_support import as_owner, requires_db
from _server_test_support import (
    USER,
    _new_team_tenant,
    _seed_membership,
    _seed_team,
    _tool_fns,
)
from starlette.requests import Request

from agents_memory.memory.error_catalog import CATALOG, WARNINGS
from agents_memory.memory.move_projections import move_projections
from agents_memory.memory.ragflow_admin import RagflowAdmin
from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.ragflow_tenants import RagflowTenants, tenant_email
from agents_memory.memory.retention_documents import purge_archived_team
from agents_memory.memory.server import build_server
from agents_memory.memory.token_vault import TokenVault
from agents_memory.memory.web_api import _response

SALT = b"test-salt"
DOC = {"filename": "a.txt", "content": "hello"}
OK = FakeResponse({"code": 0, "data": True})


def _down(req: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("down", request=req)


class Srv:
    def __init__(self, repo, conn, api_key: str, admin: RagflowAdmin | None) -> None:
        self.repo, self.conn, self.key = repo, conn, api_key
        self.service_fake = FakeHttpClient(token="svc-key")
        self.index = RagflowIndex("svc-key", "http://rf")
        self.index._client = self.service_fake
        self.index.attach_bindings(repo)
        self.tenants = RagflowTenants(
            repo,
            admin=admin,
            vault=TokenVault({"k1": b"k" * 32}, "k1"),
            salt=SALT,
            api_url="http://rf",
            profile=None,
        )
        self.index.attach_tenants(self.tenants)
        self.fakes: dict[str, FakeHttpClient] = {}
        self.index._client_for_token = self.tenant_fake
        self.tools = _tool_fns(build_server(repo=repo, index=self.index))

    def tenant_fake(self, token: str) -> FakeHttpClient:
        return self.fakes.setdefault(token, FakeHttpClient(token=token))

    def team(self) -> str:
        team = _new_team_tenant()
        _seed_team(self.conn, team)
        _seed_membership(self.conn, team, USER, role="owner")
        return team

    def seed_tenant(self, scope: str, status: str, token: str | None = None) -> None:
        with as_owner(self.conn):
            self.conn.execute(
                sa.text(
                    "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, token_sealed, status)"
                    " VALUES (:s, :e, :t, :st)"
                ),
                {
                    "s": scope,
                    "e": tenant_email(scope, SALT),
                    "st": status,
                    "t": self.tenants.vault.seal(scope, token) if token else None,
                },
            )

    def call(self, name: str, **kwargs) -> dict:
        return self.tools[name](api_key=self.key, **kwargs)

    def call_error(self, name: str, **kwargs) -> dict:
        return self.call(name, **kwargs)["error"]


def _script_native(fake: FakeHttpClient, ds: str) -> None:
    fake.script("GET", "/datasets", [FakeResponse({"code": 0, "data": []})])
    fake.script("POST", "/datasets", [FakeResponse({"code": 0, "data": {"id": ds}})])
    fake.script(
        "POST",
        f"/datasets/{ds}/documents",
        [FakeResponse({"code": 0, "data": [{"id": "doc-1", "name": "a.txt"}]})] * 3,
    )


@pytest.fixture
def srv(repo, conn, api_key):
    return Srv(repo, conn, api_key, admin=None)


@pytest.fixture
def srv_admin_down(repo, conn, api_key):
    admin = RagflowAdmin(
        "http://admin.test",
        "http://api.test",
        "prov@agents-memory.invalid",
        "pw",
        transport=httpx.MockTransport(_down),
    )
    return Srv(repo, conn, api_key, admin=admin)


@requires_db
def test_active_scope_uses_workspace_token(srv):
    team = srv.team()
    srv.seed_tenant(team, "active", token="tok-a")
    _script_native(srv.tenant_fake("tok-a"), "ds-a")
    out = srv.call("upload_document", workspace_id=team, **DOC)
    assert out["dataset_id"] == "ds-a" and out["document"]["document_id"] == "doc-1"
    assert srv.tenant_fake("tok-a").calls and srv.tenant_fake("tok-a").token == "tok-a"
    assert srv.service_fake.calls == [] and srv.repo.bound_dataset_id(team, user=USER) == "ds-a"


@requires_db
def test_memory_purpose_stays_on_service_key(srv):
    team = srv.team()
    srv.seed_tenant(team, "active", token="tok-a")
    f = srv.service_fake
    f.script("POST", "/datasets", [FakeResponse({"code": 0, "data": {"id": "ds-mem"}})])
    f.script(
        "GET",
        "/datasets/ds-mem/documents",
        [
            FakeResponse({"code": 0, "data": {"docs": []}}),
            FakeResponse({"code": 0, "data": {"docs": [{"run": "DONE"}]}}),
        ],
    )
    f.script(
        "POST", "/datasets/ds-mem/documents", [FakeResponse({"code": 0, "data": [{"id": "m1"}]})]
    )
    f.script("PUT", "/datasets/ds-mem/documents/m1", [OK])
    f.script("POST", "/datasets/ds-mem/documents/parse", [OK])
    assert srv.index.as_user(USER).upsert_memory(team, str(uuid.uuid4()), "x") is True
    assert any(p.startswith("/datasets") for _, p, _ in f.calls) and srv.fakes == {}
    assert srv.repo.bound_dataset_id(team, "memory", user=USER) == "ds-mem"


@requires_db
def test_migrating_reads_and_writes_preparing(srv):
    team = srv.team()
    srv.repo.bind_dataset(team, "ds-legacy", user=USER)
    srv.seed_tenant(team, "migrating", token="tok-m")
    assert (
        srv.call("list_documents", workspace_id=team)["warnings"][0]["code"]
        == "WORKSPACE_PREPARING"
    )
    assert (
        srv.call_error("upload_document", workspace_id=team, **DOC)["code"] == "WORKSPACE_PREPARING"
    )
    assert srv.fakes == {} and srv.service_fake.calls == []


@requires_db
def test_unbound_inactive_scope_never_uses_service_key(srv_admin_down):
    team = srv_admin_down.team()
    out = srv_admin_down.call("search_documents", workspace_id=team, query="q")
    assert out["results"] == [] and out["warnings"][0]["code"] == "WORKSPACE_PREPARING"
    assert srv_admin_down.service_fake.calls == []
    assert srv_admin_down.tenants.status_of(team, user=USER).status == "failed"
    err = srv_admin_down.call_error("upload_document", workspace_id=team, **DOC)
    assert err["code"] == "WORKSPACE_PREPARING" and srv_admin_down.service_fake.calls == []


@requires_db
def test_status_not_cached(srv, conn):
    team = srv.team()
    srv.seed_tenant(team, "active", token="tok-s")
    _script_native(srv.tenant_fake("tok-s"), "ds-s")
    assert srv.call("upload_document", workspace_id=team, **DOC)["dataset_id"] == "ds-s"
    with as_owner(conn):
        conn.execute(
            sa.text(
                "UPDATE agents_memory.ragflow_tenants SET status = 'migrating' WHERE scope_id = :s"
            ),
            {"s": team},
        )
    assert (
        srv.call_error("upload_document", workspace_id=team, **DOC)["code"] == "WORKSPACE_PREPARING"
    )


@requires_db
def test_native_default_dataset_keeps_legacy_name(srv):
    team = srv.team()
    srv.seed_tenant(team, "active", token="tok-n")
    fake = srv.tenant_fake("tok-n")
    _script_native(fake, "ds-n")
    srv.call("upload_document", workspace_id=team, **DOC)
    posts = [kw["json"] for m, p, kw in fake.calls if (m, p) == ("POST", "/datasets")]
    assert posts == [{"name": f"agent-memory::{team}", "chunk_method": "one", "permission": "me"}]


@requires_db
def test_list_workspaces_reports_ragflow_status(srv):
    active, legacy, migrating, retired = (srv.team() for _ in range(4))
    srv.seed_tenant(active, "active", token="tok-l")
    srv.repo.bind_dataset(active, "ds-native", user=USER)
    srv.repo.bind_dataset(legacy, "ds-legacy", user=USER)
    srv.repo.bind_dataset(migrating, "ds-mig", user=USER)
    srv.seed_tenant(migrating, "migrating", token="tok-m")
    srv.seed_tenant(retired, "retired")
    rows = {w["workspace_id"]: w for w in srv.call("list_workspaces")["workspaces"]}
    assert {
        ws: rows[ws]["ragflow_status"] for ws in (active, legacy, migrating, retired, USER)
    } == {
        active: "ready",
        legacy: "preparing",
        migrating: "preparing",
        retired: "unavailable",
        USER: "preparing",
    }
    assert (
        rows[active]["dataset_id"] == "ds-native" and rows[legacy]["dataset_id"] is None
    )  # never the service key
    assert srv.fakes == {} and srv.service_fake.calls == []


@requires_db
def test_retention_purge_uses_workspace_token(srv, conn):
    team = srv.team()
    srv.seed_tenant(team, "active", token="tok-t")
    srv.repo.bind_dataset(team, "ds-doc", user=USER)
    srv.repo.bind_dataset(team, "ds-mem", "memory", user=USER)
    srv.service_fake.script("DELETE", "/datasets", [OK])
    srv.tenant_fake("tok-t").script("DELETE", "/datasets", [OK])
    out = purge_archived_team(
        conn,
        srv.index.as_user(USER),
        team=team,
        complete_listing=True,
        failures=0,
        dry_run=False,
        actor=USER,
    )
    assert out["datasets_deleted"] == 2
    assert [kw["json"]["ids"] for _, _, kw in srv.tenant_fake("tok-t").calls] == [["ds-doc"]]
    assert [kw["json"]["ids"] for _, _, kw in srv.service_fake.calls] == [["ds-mem"]]
    assert srv.tenants.status_of(team, user=USER).status == "retiring"


@requires_db
def test_move_projections_skips_active_scopes(srv, conn):
    team = srv.team()
    srv.seed_tenant(team, "active", token="tok-p")
    srv.repo.bind_dataset(team, "ds-p", user=USER)
    with as_owner(conn):  # the maintenance job runs over the owner DSN
        summary = move_projections(conn, srv.index, apply=False)
    assert summary["skipped_active"] >= 1  # other committed QA scopes may be active too
    assert not any(team in str(call) or "ds-p" in str(call) for call in srv.service_fake.calls)
    assert srv.fakes == {}


def test_catalog_rows():
    assert CATALOG["WORKSPACE_PREPARING"]["http"] == 503 and "WORKSPACE_PREPARING" in WARNINGS


def test_http_preparing_has_retry_after():
    request = Request({"type": "http", "method": "POST", "path": "/", "headers": []})
    resp = _response({"error": {"code": "WORKSPACE_PREPARING", "details": {}}}, request)
    assert resp.status_code == 503 and resp.headers["Retry-After"] == "5"


@requires_db
def test_legacy_scope_no_longer_served(srv):
    team = srv.team()
    srv.repo.bind_dataset(team, "ds-legacy", user=USER)
    srv.seed_tenant(team, "ready", token="tok-r")
    out = srv.call("list_documents", workspace_id=team)
    assert out["warnings"][0]["code"] == "WORKSPACE_PREPARING"
    assert (
        srv.call_error("upload_document", workspace_id=team, **DOC)["code"] == "WORKSPACE_PREPARING"
    )
    assert srv.service_fake.calls == [] and srv.fakes == {}


@requires_db
def test_no_tenancy_never_serves_documents(repo, conn, api_key):
    s = Srv(repo, conn, api_key, admin=None)
    s.index.attach_tenants(None)  # AM_RAGFLOW_TOKEN_KEYS or the salt missing
    team = s.team()
    assert (
        s.call_error("upload_document", workspace_id=team, **DOC)["code"] == "WORKSPACE_PREPARING"
    )
    assert s.service_fake.calls == []
