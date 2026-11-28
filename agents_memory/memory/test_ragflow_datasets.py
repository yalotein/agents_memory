"""P11-2: named document datasets in a workspace tenant, and search across several datasets.

RAGFlow is faked by one service ``FakeHttpClient`` and one per workspace token (the P10-6 seam);
the tenant row and dataset bindings live in the real QA Postgres (rolled back).
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from _ragflow_test_fake import FakeHttpClient, FakeResponse
from _repo_test_support import requires_db

from agents_memory.memory import scope_datasets as sd
from agents_memory.memory.ragflow_index import RagflowIndex, _NoOpRagflowIndex
from agents_memory.memory.ragflow_tenants import RagflowTenants, tenant_email
from agents_memory.memory.token_vault import TokenVault

# Fake team ids have no membership rows: run as the owner like test_ragflow_dataset_binding.py;
# the member path under RLS is test_rls_paths.py.
pytestmark = [requires_db, pytest.mark.usefixtures("conn_as_owner")]

T, K = "team_" + "a" * 32, "0123456789ab"
OTHER = "team_" + "d" * 32
SALT = b"test-salt"
TOKEN = "tok-t"
NAME = f"agent-memory::{T}::ds::{K}"


@pytest.fixture
def tenant_index(repo, conn):
    """A ``for_scope(T)`` view whose workspace-token client is scripted; ``.svc`` is the service fake."""

    def make(script=None):
        idx = RagflowIndex("svc-key", "http://rf")
        make.svc = idx._client = FakeHttpClient(token="svc-key")
        idx.attach_bindings(repo)
        tenants = RagflowTenants(
            repo,
            admin=None,
            vault=TokenVault({"k1": b"k" * 32}, "k1"),
            salt=SALT,
            api_url="http://rf",
            profile=None,
        )
        idx.attach_tenants(tenants)
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, token_sealed, status)"
                " VALUES (:s, :e, :t, 'active') ON CONFLICT (scope_id) DO NOTHING"
            ),
            {"s": T, "e": tenant_email(T, SALT), "t": tenants.vault.seal(T, TOKEN)},
        )
        fake = FakeHttpClient(token=TOKEN)
        for (method, path), responses in (script or {}).items():
            fake.script(method, path, responses)
        idx._client_for_token = lambda token: (
            fake if token == TOKEN else FakeHttpClient(token=token)
        )
        return idx.for_scope(T, write=True), fake

    return make


@pytest.fixture
def bound_index(tenant_index, conn):
    sd.bind_dataset(conn, T, "ds-def")
    sd.bind_dataset(conn, OTHER, "ds-foreign")
    sd.insert_workspace_dataset(
        conn, workspace_id=T, key=K, dataset_id="ds-n", name="Named", created_by="u"
    )
    return tenant_index(
        script={
            ("DELETE", "/datasets"): [
                FakeResponse({"code": 0, "data": {"success_count": 1, "errors": ["x"]}})
            ],
            ("GET", "/datasets"): [
                FakeResponse({"code": 0, "data": [{"id": "ds-new", "name": "other"}]})
            ],
        }
    )


def _chunk(content, doc, ds, sim, **meta):
    return {
        "content": content,
        "document_id": doc,
        "dataset_id": ds,
        "similarity": sim,
        "document_metadata": meta,
    }


def _chunks(*chunks):
    return FakeResponse({"code": 0, "data": {"chunks": list(chunks)}})


def test_opaque_dataset_name(tenant_index):
    idx, _ = tenant_index()
    assert idx.opaque_dataset_name(T, K) == NAME


def test_create_posts_opaque_name_and_default_chunk_method(tenant_index):
    idx, fake = tenant_index(
        script={("POST", "/datasets"): [FakeResponse({"code": 0, "data": {"id": "ds-n"}})]}
    )
    assert idx.create_documents_dataset(T, K) == "ds-n"
    body = fake.calls[0][2]["json"]
    assert body == {"name": NAME, "chunk_method": idx._chunk_method, "permission": "me"}


def test_create_uses_workspace_token_not_service_key(tenant_index):
    idx, fake = tenant_index(
        script={("POST", "/datasets"): [FakeResponse({"code": 0, "data": {"id": "ds-n"}})]}
    )
    idx.create_documents_dataset(T, K)
    assert fake.token == TOKEN and len(fake.calls) == 1 and tenant_index.svc.calls == []


def test_create_lost_response_deletes_orphan_by_exact_name(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/datasets"): [FakeResponse({}, 504)],
            ("GET", "/datasets"): [FakeResponse({"code": 0, "data": [{"id": "ds-orphan"}]})],
            ("DELETE", "/datasets"): [FakeResponse({"code": 0, "data": {"success_count": 1}})],
        }
    )
    with pytest.raises(RuntimeError, match="dataset_create_failed"):
        idx.create_documents_dataset(T, K)
    assert fake.calls[1][2]["params"]["name"] == NAME
    assert fake.calls[2][2]["json"] == {"ids": ["ds-orphan"]}


def test_create_nonzero_code_also_cleans_up(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/datasets"): [FakeResponse({"code": 102, "message": "boom"})],
            ("GET", "/datasets"): [FakeResponse({"code": 0, "data": []})],
        }
    )
    with pytest.raises(RuntimeError, match="dataset_create_failed"):
        idx.create_documents_dataset(T, K)
    assert [c[0] for c in fake.calls] == ["POST", "GET"]


@pytest.mark.parametrize("ds", ["", ["ds-a", "ds-b"], "ds-def", "ds-foreign"])
def test_delete_refuses_empty_list_default_or_unbound(bound_index, ds):
    idx, fake = bound_index
    with pytest.raises(ValueError):
        idx.delete_named_dataset(T, ds)
    assert fake.calls == []


def test_delete_partial_success_is_done(bound_index):
    idx, fake = bound_index
    assert idx.delete_named_dataset(T, "ds-n") is True
    assert fake.calls == [("DELETE", "/datasets", {"json": {"ids": ["ds-n"]}})]


@pytest.mark.parametrize(
    "payload,want",
    [
        ({"code": 102, "message": "User 'x' lacks permission for dataset 'ds-n'"}, True),
        ({"code": 100, "message": "internal"}, False),
    ],
)
def test_delete_codes(tenant_index, conn, payload, want):
    sd.insert_workspace_dataset(
        conn, workspace_id=T, key=K, dataset_id="ds-n", name="Named", created_by="u"
    )
    idx, _ = tenant_index(script={("DELETE", "/datasets"): [FakeResponse(payload)]})
    assert idx.delete_named_dataset(T, "ds-n") is want


def test_delete_just_created_needs_matching_name(bound_index):
    idx, fake = bound_index  # GET answers name "other" for ds-new
    with pytest.raises(ValueError):
        idx.delete_named_dataset(T, "ds-new", created_key=K)
    assert [c[0] for c in fake.calls] == ["GET"] and fake.calls[0][2]["params"] == {"id": "ds-new"}


def test_delete_just_created_with_matching_name(tenant_index):
    idx, fake = tenant_index(
        script={
            ("GET", "/datasets"): [
                FakeResponse({"code": 0, "data": [{"id": "ds-new", "name": NAME}]})
            ],
            ("DELETE", "/datasets"): [FakeResponse({"code": 0, "data": {"success_count": 1}})],
        }
    )
    assert idx.delete_named_dataset(T, "ds-new", created_key=K) is True
    assert all("delete_all" not in str(c[2]) for c in fake.calls)


def test_search_one_call_when_embeddings_match(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/retrieval"): [
                _chunks(_chunk("a", "d1", "ds-def", 0.4), _chunk("b", "d2", "ds-n", 0.9))
            ]
        }
    )
    out = idx.search_corpus(T, "q", dataset_ids=["ds-def", "ds-n"])
    assert len(fake.calls) == 1 and fake.calls[0][2]["json"]["dataset_ids"] == ["ds-def", "ds-n"]
    assert out["warnings"] == [] and {h["dataset_id"] for h in out["results"]} == {"ds-def", "ds-n"}


def test_mixed_embeddings_fall_back_per_dataset(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/retrieval"): [
                FakeResponse(
                    {"code": 102, "message": "Datasets use different embedding models: ['a', 'b']"}
                ),
                _chunks(_chunk("a", "d1", "ds-def", 0.4), _chunk("c", "d3", "ds-def", 0.1)),
                _chunks(_chunk("b", "d2", "ds-n", 0.9)),
            ]
        }
    )
    out = idx.search_corpus(T, "q", top_k=2, dataset_ids=["ds-def", "ds-n"])
    assert [c[2]["json"]["dataset_ids"] for c in fake.calls[1:]] == [["ds-def"], ["ds-n"]]
    assert [h["document_id"] for h in out["results"]] == ["d2", "d1"]
    assert out["warnings"][0]["code"] == "MIXED_EMBEDDINGS" and out["warnings"][0]["details"] == {
        "datasets": 2
    }


def test_ownership_102_is_degraded_not_fallback(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/retrieval"): [
                FakeResponse({"code": 102, "message": "You don't own the dataset x."})
            ]
        }
    )
    out = idx.search_corpus(T, "q", dataset_ids=["ds-def", "x"])
    assert (
        out["degraded"] is True
        and out["reason"] == "ragflow_corpus_retrieval_failed"
        and len(fake.calls) == 1
    )


def test_no_chunk_found_counts_as_empty_in_fallback(tenant_index):
    idx, _ = tenant_index(
        script={
            ("POST", "/retrieval"): [
                FakeResponse(
                    {
                        "code": 102,
                        "message": "Cannot search across datasets where some have embedding models and others do not.",
                    }
                ),
                FakeResponse(
                    {"code": 102, "message": "No chunk found! Check the chunk status please!"}
                ),
                _chunks(_chunk("b", "d2", "ds-n", 0.9)),
            ]
        }
    )
    out = idx.search_corpus(T, "q", dataset_ids=["ds-def", "ds-n"])
    assert out["degraded"] is False and [h["document_id"] for h in out["results"]] == ["d2"]


def test_memory_chunks_filtered_across_datasets(tenant_index):
    idx, _ = tenant_index(
        script={
            ("POST", "/retrieval"): [
                _chunks(
                    _chunk("m", "dm", "ds-def", 0.99, event_id="e1"),
                    _chunk("w", "dw", "ds-n", 0.98, wedge_tenant=T),
                    _chunk("b", "d2", "ds-n", 0.5),
                )
            ]
        }
    )
    out = idx.search_corpus(T, "q", dataset_ids=["ds-def", "ds-n"])
    assert [h["document_id"] for h in out["results"]] == ["d2"]


def test_empty_selection_makes_no_call(tenant_index):
    idx, fake = tenant_index()
    assert idx.search_corpus(T, "q", dataset_ids=[]) == {
        "degraded": False,
        "results": [],
        "warnings": [],
    }
    assert fake.calls == []


def test_list_corpus_documents_by_dataset_id(tenant_index):
    idx, _ = tenant_index(
        script={
            ("GET", "/datasets/ds-n/documents"): [
                FakeResponse(
                    {"code": 0, "data": {"total": 1, "docs": [{"id": "d1", "name": "a.txt"}]}}
                )
            ]
        }
    )
    out = idx.list_corpus_documents(T, dataset_id="ds-n")
    assert (
        out["dataset_id"] == "ds-n"
        and out["complete"]
        and [d["document_id"] for d in out["documents"]] == ["d1"]
    )


def test_noop_index_has_dataset_methods():
    noop = _NoOpRagflowIndex()
    assert (
        noop.create_documents_dataset(T, K) is None
        and noop.delete_named_dataset(T, "ds-n") is False
    )
    assert noop.search_corpus(T, "q", dataset_ids=["ds-n"])["results"] == []
    assert noop.list_corpus_documents(T, dataset_id="ds-n") is None
