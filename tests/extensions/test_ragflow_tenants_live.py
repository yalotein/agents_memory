"""Live: one throwaway workspace tenant through provision, purge and retire (P10-5).

Needs ``AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS=1``, ``AGENTS_MEMORY_TEST_QA_DSN`` (rows stay in a
rolled-back transaction), a loopback ``AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL``, the loopback admin server
(``RAGFLOW_ADMIN_URL``), ``RAGFLOW_PROVISIONER_EMAIL``/``RAGFLOW_PROVISIONER_PASSWORD`` and the embedding
model variables. HTTP only, like ``test_ragflow_admin_live.py``; the key ring and salt are random per run.
Tokens are never printed.
"""

from __future__ import annotations

import os
import uuid
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest
import sqlalchemy as sa
from _repo_test_support import _APP_URL

from agents_memory.memory.ragflow_admin import RagflowAdmin, RagflowAdminError
from agents_memory.memory.ragflow_models import model_profile_from_env
from agents_memory.memory.ragflow_tenants import RagflowTenants
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.token_vault import TokenVault

pytestmark = [pytest.mark.e2e, pytest.mark.ragflow]


@pytest.fixture(scope="module")
def live():
    if os.environ.get("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS") != "1":
        pytest.skip("requires explicit disposable RAGFlow QA opt-in")
    base = (os.environ.get("AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL") or "").rstrip("/")
    admin_url = (os.environ.get("RAGFLOW_ADMIN_URL") or "http://127.0.0.1:9381").rstrip("/")
    if not (base and _APP_URL):
        pytest.skip("requires AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL and AGENTS_MEMORY_TEST_QA_DSN")
    if {urlparse(base).hostname, urlparse(admin_url).hostname} - {"localhost", "127.0.0.1"}:
        pytest.fail("mutating RAGFlow tests require a loopback QA API and admin server")
    email, password = (
        os.environ.get("RAGFLOW_PROVISIONER_EMAIL"),
        os.environ.get("RAGFLOW_PROVISIONER_PASSWORD"),
    )
    profile = model_profile_from_env()
    if not (email and password and profile):
        pytest.skip("requires the provisioner and an embedding model profile")
    admin = RagflowAdmin(admin_url, base, email, password)
    engine = sa.create_engine(_APP_URL, connect_args={"options": "-csearch_path=agents_memory"})
    conn = engine.connect()
    outer = conn.begin()
    tenants = RagflowTenants(
        MemoryRepo.bound(conn),
        admin=admin,
        vault=TokenVault({"k1": os.urandom(32)}, "k1"),
        salt=os.urandom(16),
        api_url=base,
        profile=profile,
    )
    scope = f"u_live_{uuid.uuid4().hex[:10]}"
    with httpx.Client(base_url=f"{base}/api/v1", timeout=30) as api:
        yield SimpleNamespace(
            tenants=tenants, admin=admin, api=api, scope=scope, profile=profile, state={}
        )
    try:
        if tenants.status_of(scope) is not None:
            tenants.retire(scope, delete_user=True)  # no-op once retired
    finally:
        outer.rollback()
        conn.close()
        engine.dispose()


def test_provision_active_with_profile(live):
    row = live.tenants.request_tenant(live.scope)
    assert row.status == "active", row.last_error
    token = live.tenants.token_for(live.scope)
    live.state["token"], live.state["email"] = token, row.ragflow_email
    bearer = {"Authorization": f"Bearer {token}"}
    assert live.api.get("/datasets", headers=bearer).json()["code"] == 0
    models = live.api.get("/models/default", headers=bearer).json()
    assert models["code"] == 0
    embedding = [m for m in models["data"]["models"] if m["model_type"] == "embedding"]
    assert [m["model_name"] for m in embedding] == [live.profile.embedding["model"]]


def test_on_purge_revokes_the_token(live):
    token = live.state["token"]
    live.tenants.on_purge(live.scope)
    row = live.tenants.status_of(live.scope)
    assert (
        row.status == "retiring"
        and row.token_sealed is None
        and live.tenants.token_for(live.scope) is None
    )
    me = live.api.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json().get("code") != 0


def test_retire_deletes_the_user(live):
    out = live.tenants.retire(live.scope, delete_user=True)
    assert out["user_deleted"] and out["index_drop"].startswith('curl -X DELETE "$ES_URL/ragflow_')
    assert live.tenants.status_of(live.scope).status == "retired"
    with pytest.raises(RagflowAdminError) as err:
        live.admin.user_id(live.state["email"])
    assert err.value.status == 404
