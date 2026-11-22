"""Live: a seeded legacy team migrates into its own RAGFlow tenant, rolls back and migrates again (P10-9).

Needs ``AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS=1``, ``AGENTS_MEMORY_MIGRATE_DSN`` (the owner; rows stay in a
rolled-back transaction), a loopback ``AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL``, the service key
``RAGFLOW_API_KEY``, the loopback admin server (``RAGFLOW_ADMIN_URL``), the provisioner and the
embedding model variables. HTTP only, like ``test_ragflow_tenants_live.py``; the key ring and salt
are random per run. Tokens are never printed.
"""

from __future__ import annotations

import os
import uuid
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
import sqlalchemy as sa
from _repo_test_support import _OWNER_URL

from agents_memory.auth.apikey import Identity
from agents_memory.memory.annotations import create_annotation, list_annotations
from agents_memory.memory.ragflow_admin import RagflowAdmin
from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.ragflow_migrate import MigrateCtx, migrate_scope, rollback_scope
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
    service_key = os.environ.get("RAGFLOW_API_KEY")
    if not (base and _OWNER_URL and service_key):
        pytest.skip(
            "requires AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL, AGENTS_MEMORY_MIGRATE_DSN and RAGFLOW_API_KEY"
        )
    if {urlparse(base).hostname, urlparse(admin_url).hostname} - {"localhost", "127.0.0.1"}:
        pytest.fail("mutating RAGFlow tests require a loopback QA API and admin server")
    email, password = (
        os.environ.get("RAGFLOW_PROVISIONER_EMAIL"),
        os.environ.get("RAGFLOW_PROVISIONER_PASSWORD"),
    )
    profile = model_profile_from_env()
    if not (email and password and profile):
        pytest.skip("requires the provisioner and an embedding model profile")
    # The migration runs over the owner DSN (decision 16); the seeded team id has no membership rows.
    engine = sa.create_engine(_OWNER_URL, connect_args={"options": "-csearch_path=agents_memory"})
    conn = engine.connect()
    outer = conn.begin()
    repo = MemoryRepo.bound(conn)
    tenants = RagflowTenants(
        repo,
        admin=RagflowAdmin(admin_url, base, email, password),
        vault=TokenVault({"k1": os.urandom(32)}, "k1"),
        salt=os.urandom(16),
        api_url=base,
        profile=profile,
    )
    index = RagflowIndex(service_key, base)
    index.attach_bindings(repo)
    index.attach_tenants(tenants)
    scope = f"team_live_{uuid.uuid4().hex[:10]}"
    svc = index._client
    legacy = svc.post(
        "/datasets",
        json={"name": index._dataset_name(scope), "chunk_method": "naive", "permission": "me"},
    ).json()["data"]["id"]
    try:
        docs = {}
        for name in ("alpha.txt", "beta.txt", f"{uuid.uuid4()}.txt"):
            up = index.upload_document(legacy, name, f"{name} migration probe text".encode())
            assert index.parse_document(legacy, up["document_id"], timeout_s=180)["run"] == "DONE"
            docs[name] = up["document_id"]
        repo.bind_dataset(scope, legacy)
        ident = Identity(tenant=scope, user="u_live")
        note = create_annotation(
            conn,
            ident,
            dataset_id=legacy,
            document_id=docs["beta.txt"],
            quote="beta",
            visibility="team",
        )
        ctx = MigrateCtx(repo, index, tenants, parse_timeout_s=300)
        yield SimpleNamespace(
            ctx=ctx,
            repo=repo,
            conn=conn,
            index=index,
            scope=scope,
            legacy=legacy,
            docs=docs,
            ident=ident,
            note=note["annotation_id"],
            tenants=tenants,
        )
    finally:
        try:
            index.delete_dataset(legacy)
            if tenants.status_of(scope) is not None:
                tenants.retire(scope, delete_user=True)
        finally:
            outer.rollback()
            conn.close()
            engine.dispose()


def _native_docs(live) -> list[dict]:
    view = live.index.for_scope(live.scope, write=False)
    ds = live.repo.bound_dataset_id(live.scope)
    return view.list_documents(ds, page_size=100)["documents"]


def test_migrate_with_a_deletion_between_passes(live):
    live.ctx.sleep = lambda s: live.index.delete_corpus_document(
        live.legacy, live.docs["alpha.txt"]
    )
    out = migrate_scope(live.ctx, live.scope, apply=True, settle_s=0)
    assert out["status"] == "active", out
    assert out["plan"]["documents"] == 2 and out["plan"]["projections_skipped"] == 1
    assert out["pass1"]["copied"] == 2 and out["pass2"]["deleted"] == 1
    native = _native_docs(live)
    assert [d["name"] for d in native] == ["beta.txt"] and native[0]["run"] == "DONE"
    rows = list_annotations(live.conn, live.ident)["annotations"]
    assert [(a["dataset_id"], a["document_id"]) for a in rows] == [
        (out["dataset_id"], native[0]["document_id"])
    ]


def test_rollback_then_migrate_again(live):
    native_ds = live.repo.bound_dataset_id(live.scope)
    out = rollback_scope(live.ctx, live.scope, apply=True, settle_s=0)
    assert out["status"] == "ready" and out["copied_back"] == 0, out
    assert live.repo.bound_dataset_id(live.scope) == live.legacy
    rows = list_annotations(live.conn, live.ident)["annotations"]
    assert [(a["dataset_id"], a["document_id"]) for a in rows] == [
        (live.legacy, live.docs["beta.txt"])
    ]
    out = migrate_scope(live.ctx, live.scope, apply=True, settle_s=0)
    assert out["status"] == "active" and out["dataset_id"] == native_ds, out
    assert [d["name"] for d in _native_docs(live)] == ["beta.txt"]
