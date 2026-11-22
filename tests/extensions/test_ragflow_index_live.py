"""Live integration tests for RagflowIndex against a real RAGFlow instance.

These tests are gated by the ``ragflow`` pytest marker and SKIP unless:

1. ``RAGFLOW_API_KEY`` is set in the environment, and
2. The RAGFlow instance at ``RAGFLOW_BASE_URL`` (default ``http://localhost:9380``)
   is reachable.

Each test uses unique ``event_id`` values (UUID + timestamp) to avoid collisions
across runs.  Created datasets are cleaned up in a session-scoped fixture where
possible.
"""

from __future__ import annotations

import os
import time
import uuid

import pytest
from ragflow_qa_support import disposable_ragflow_qa_target

ragflow_index = pytest.importorskip(
    "agents_memory.memory.ragflow_index",
    reason="ragflow_index module not yet implemented",
)


# ---------------------------------------------------------------------------
# Skip helpers
# ---------------------------------------------------------------------------


def _ragflow_reachable() -> bool:
    """Return True if RAGFlow appears to be answering on the configured URL."""
    import httpx

    base = os.getenv("RAGFLOW_BASE_URL", "http://localhost:9380")
    try:
        resp = httpx.get(f"{base}/api/v1/system/health", timeout=5.0)
        return resp.status_code < 500
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Pytest marker registration
# ---------------------------------------------------------------------------


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "ragflow: live integration tests requiring a reachable RAGFlow instance"
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="function")
def live_index(monkeypatch: pytest.MonkeyPatch) -> ragflow_index.RagflowIndex:
    """Return an index bound to the explicit isolated RAGFlow QA service."""
    target = disposable_ragflow_qa_target(monkeypatch=monkeypatch, require_api=True)
    api_key = os.getenv("RAGFLOW_API_KEY")
    if not api_key:
        pytest.skip("RAGFLOW_API_KEY is not set")
    monkeypatch.setenv("RAGFLOW_BASE_URL", target["base_url"])
    if not _ragflow_reachable():
        pytest.skip("explicit isolated RAGFlow QA service is not reachable")
    if not os.getenv("AGENTS_MEMORY_DSN"):
        pytest.skip("AGENTS_MEMORY_DSN is not set (dataset bindings live in Postgres)")
    from agents_memory.memory.repo import MemoryRepo

    return ragflow_index.RagflowIndex.from_env(bindings=MemoryRepo.from_env())


@pytest.fixture(scope="function", autouse=True)
def created_datasets(live_index: ragflow_index.RagflowIndex) -> None:
    """Track dataset ids created during one isolated QA test for cleanup."""
    datasets_before = set(live_index._datasets.values())
    yield
    datasets = set(live_index._datasets.values()) - datasets_before
    # Deleting the whole disposable test dataset also removes its uploaded docs.
    if ragflow_index._httpx is not None and not live_index.is_noop:
        client = ragflow_index._httpx.Client(
            base_url=f"{live_index._base_url}/api/v1",
            headers={"Authorization": f"Bearer {live_index._api_key}"},
            timeout=30.0,
        )
        cleanup_errors = []
        for ds_id in datasets:
            try:
                response = client.request("DELETE", "/datasets", json={"ids": [ds_id]})
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict) and payload.get("code", 0) != 0:
                    raise RuntimeError(
                        f"RAGFlow rejected dataset cleanup: {payload.get('message', 'unknown error')}"
                    )
            except Exception as e:
                cleanup_errors.append(f"{ds_id}: {type(e).__name__}: {e}")
        client.close()
        if cleanup_errors:
            pytest.fail("RAGFlow QA cleanup failed: " + "; ".join(cleanup_errors))


@pytest.fixture
def unique_event_id() -> str:
    """Return a globally-unique event id for this test run."""
    return f"test-{uuid.uuid4().hex[:8]}-{int(time.time())}"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.ragflow
class TestEnsureDataset:
    """Idempotent dataset creation."""

    def test_ensure_dataset_is_idempotent(
        self, live_index: ragflow_index.RagflowIndex, unique_event_id: str
    ) -> None:
        """Calling ensure_dataset twice for the same tenant returns the same id."""
        tenant = f"tenant-idem-{unique_event_id}"
        ds_id_1 = live_index.ensure_dataset(tenant)
        assert ds_id_1 is not None, "ensure_dataset should return a dataset id"

        ds_id_2 = live_index.ensure_dataset(tenant)
        assert ds_id_2 == ds_id_1, "Second call should return the same dataset id"


@pytest.mark.ragflow
class TestUpsertAndSearch:
    """Write a memory, then search for it — with cross-tenant isolation."""

    def test_upsert_search_isolation(
        self,
        live_index: ragflow_index.RagflowIndex,
        unique_event_id: str,
    ) -> None:
        """Tenant A's search must not return tenant B's memory."""
        tenant_a = f"tenant-a-{unique_event_id}"
        tenant_b = f"tenant-b-{unique_event_id}"
        event_a = f"evt-a-{unique_event_id}"
        event_b = f"evt-b-{unique_event_id}"

        text_a = "The quick brown fox jumps over the lazy dog."
        text_b = "A completely different memory about quantum computing."

        # Upsert for both tenants
        ok_a = live_index.upsert_memory(
            tenant=tenant_a,
            event_id=event_a,
            text=text_a,
            meta_fields={"source": "test"},
        )
        ok_b = live_index.upsert_memory(
            tenant=tenant_b,
            event_id=event_b,
            text=text_b,
            meta_fields={"source": "test"},
        )
        assert ok_a is True, "upsert for tenant A should succeed"
        assert ok_b is True, "upsert for tenant B should succeed"

        # Give RAGFlow a moment to index
        time.sleep(2.0)

        # Search tenant A — should find tenant A's memory, not B's
        results_a = live_index.search(tenant=tenant_a, question="quick brown fox", top_k=3)
        contents_a = [r.get("content", "") for r in results_a]
        assert any(text_a in c for c in contents_a), (
            f"Tenant A search should find its own memory. Got: {contents_a}"
        )
        assert not any(text_b in c for c in contents_a), (
            f"Tenant A search must NOT find tenant B's memory. Got: {contents_a}"
        )

        # Search tenant B — should find tenant B's memory, not A's
        results_b = live_index.search(tenant=tenant_b, question="quantum computing", top_k=3)
        contents_b = [r.get("content", "") for r in results_b]
        assert any(text_b in c for c in contents_b), (
            f"Tenant B search should find its own memory. Got: {contents_b}"
        )
        assert not any(text_a in c for c in contents_b), (
            f"Tenant B search must NOT find tenant A's memory. Got: {contents_b}"
        )


@pytest.mark.ragflow
class TestDeleteMemory:
    """Delete a memory and verify it disappears from search."""

    def test_delete_memory_removes_from_search(
        self,
        live_index: ragflow_index.RagflowIndex,
        unique_event_id: str,
    ) -> None:
        """After delete_memory, the memory should no longer appear in search results."""
        tenant = f"tenant-del-{unique_event_id}"
        event_id = f"evt-del-{unique_event_id}"
        text = "Unique searchable phrase for deletion test: xyzzy-plugh-abc123."

        # Upsert
        ok = live_index.upsert_memory(
            tenant=tenant,
            event_id=event_id,
            text=text,
            meta_fields={"source": "test"},
        )
        assert ok is True, "upsert should succeed"

        # Wait for indexing
        time.sleep(2.0)

        # Verify it is searchable
        results_before = live_index.search(tenant=tenant, question="xyzzy-plugh-abc123", top_k=3)
        contents_before = [r.get("content", "") for r in results_before]
        assert any(text in c for c in contents_before), (
            f"Memory should be searchable before deletion. Got: {contents_before}"
        )

        # Delete
        deleted = live_index.delete_memory(tenant=tenant, event_id=event_id)
        assert deleted is True, "delete_memory should succeed"

        # Wait for deletion to propagate
        time.sleep(2.0)

        # Verify it is gone
        results_after = live_index.search(tenant=tenant, question="xyzzy-plugh-abc123", top_k=3)
        contents_after = [r.get("content", "") for r in results_after]
        assert not any(text in c for c in contents_after), (
            f"Memory should NOT be searchable after deletion. Got: {contents_after}"
        )


# ---------------------------------------------------------------------------
# P11-2: a named dataset in a native workspace tenant (needs the admin server)
# ---------------------------------------------------------------------------


@pytest.fixture
def live_repo():
    """A ``MemoryRepo`` on the QA database inside one rolled-back transaction, as the owner.

    The throwaway team id has no membership rows, so am_app is refused under RLS (0019);
    the member path under RLS is covered by test_rls_paths.py (same recipe as test_ragflow_migrate_live.py).
    """
    import sqlalchemy as sa
    from _repo_test_support import _OWNER_URL

    from agents_memory.memory.repo import MemoryRepo

    if not _OWNER_URL:
        pytest.skip("requires AGENTS_MEMORY_MIGRATE_DSN")
    engine = sa.create_engine(_OWNER_URL, connect_args={"options": "-csearch_path=agents_memory"})
    conn = engine.connect()
    outer = conn.begin()
    try:
        yield MemoryRepo.bound(conn)
    finally:
        outer.rollback()
        conn.close()
        engine.dispose()


@pytest.fixture
def live_tenant_index(live_repo):
    """``for_scope`` view of a throwaway, provisioned workspace tenant; retired with its user after."""
    from urllib.parse import urlparse

    from agents_memory.memory.ragflow_admin import RagflowAdmin
    from agents_memory.memory.ragflow_models import model_profile_from_env
    from agents_memory.memory.ragflow_tenants import RagflowTenants
    from agents_memory.memory.token_vault import TokenVault

    if os.environ.get("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS") != "1":
        pytest.skip("requires explicit disposable RAGFlow QA opt-in")
    base = (os.environ.get("AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL") or "").rstrip("/")
    admin_url = (os.environ.get("RAGFLOW_ADMIN_URL") or "http://127.0.0.1:9381").rstrip("/")
    email, password = (
        os.environ.get("RAGFLOW_PROVISIONER_EMAIL"),
        os.environ.get("RAGFLOW_PROVISIONER_PASSWORD"),
    )
    profile = model_profile_from_env()
    if not (base and email and password and profile):
        pytest.skip("requires the test RAGFlow URL, the provisioner and an embedding model profile")
    if {urlparse(base).hostname, urlparse(admin_url).hostname} - {"localhost", "127.0.0.1"}:
        pytest.fail("mutating RAGFlow tests require a loopback QA API and admin server")
    tenants = RagflowTenants(
        live_repo,
        admin=RagflowAdmin(admin_url, base, email, password),
        vault=TokenVault({"k1": os.urandom(32)}, "k1"),
        salt=os.urandom(16),
        api_url=base,
        profile=profile,
    )
    scope = f"team_{uuid.uuid4().hex}"
    index = ragflow_index.RagflowIndex("unused-service-key", base)
    index._bindings = live_repo
    index.attach_tenants(tenants)
    try:
        assert tenants.request_tenant(scope).status == "active"
        yield index.for_scope(scope, write=True), scope
    finally:
        if tenants.status_of(scope) is not None:
            tenants.retire(scope, delete_user=True)  # deletes the tenant's datasets with its user


@pytest.mark.e2e
@pytest.mark.ragflow
class TestSecondDataset:
    @pytest.fixture(autouse=True)
    def created_datasets(self):
        """Overrides the module cleanup: this case retires its whole tenant."""
        yield

    def test_second_dataset_create_search_delete(self, live_tenant_index, live_repo) -> None:
        import secrets

        from agents_memory.memory import scope_datasets as sd

        idx, scope = live_tenant_index
        default = idx.ensure_dataset(scope)
        key = secrets.token_hex(6)
        named = idx.create_documents_dataset(scope, key)
        assert default and named and named != default

        def get(ds_id: str) -> dict:
            return idx._client.get("/datasets", params={"id": ds_id}).json()

        assert get(named)["data"][0]["chunk_method"] == get(default)["data"][0]["chunk_method"]
        with live_repo._begin(tenant=None, user=None) as conn:
            assert sd.insert_workspace_dataset(
                conn,
                workspace_id=scope,
                key=key,
                dataset_id=named,
                name="O2",
                created_by="live-test",
            )
        doc = idx.upload_document(
            named, "o2.txt", b"Orbital sample O2 contains periwinkle zirconium crystals."
        )
        assert doc is not None
        assert (idx.parse_document(named, doc["document_id"], timeout_s=120.0) or {}).get(
            "run"
        ) == "DONE"
        out = idx.search_corpus(
            scope, "periwinkle zirconium crystals", dataset_ids=[default, named]
        )
        assert out["degraded"] is False, out
        assert any(hit["dataset_id"] == named for hit in out["results"])
        assert idx.delete_named_dataset(scope, named) is True
        assert get(named)["code"] != 0
