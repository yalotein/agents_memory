"""O5-F1, O5-F14: search_documents bounds its input before any RAGFlow call,
and RAGFlow failures surface as a warning that echoes no transport or RAGFlow text."""

import asyncio

import pytest
import sqlalchemy as sa
from _ragflow_test_fake import FakeHttpClient, FakeResponse
from _repo_test_support import owner_seed, requires_db

from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.ragflow_tenants import RagflowTenants, tenant_email
from agents_memory.memory.server import build_server
from agents_memory.memory.server_auth import KeyResolver, acting_as
from agents_memory.memory.token_vault import TokenVault
from agents_memory.memory.verbs import tool_result

VAULT = TokenVault({"k1": b"k" * 32}, "k1")


def _call(repo, api_key, index, **args):
    server = build_server(repo=repo, index=index)
    with acting_as(KeyResolver(repo).resolve(api_key)):
        return tool_result(asyncio.run(server.call_tool("search_documents", args)))


def _index(repo, base="http://rf", client=None):
    idx = RagflowIndex("ragflow-test-key", base)
    idx.attach_bindings(repo)
    if client is not None:
        idx._client = client
        idx._client_for_token = lambda token: client
    return idx


@owner_seed
def _active(conn, idx, scope):
    """P10-12: documents are served only from the workspace's own ``active`` tenant."""
    idx.attach_tenants(
        RagflowTenants(
            idx._bindings, admin=None, vault=VAULT, salt=b"s", api_url=idx._base_url, profile=None
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, token_sealed, status)"
            " VALUES (:s, :e, :t, 'active')"
        ),
        {"s": scope, "e": tenant_email(scope, b"s"), "t": VAULT.seal(scope, "tok")},
    )
    return idx


@requires_db
@pytest.mark.parametrize(
    "args,field",
    [
        ({"query": "x", "top_k": 0}, "top_k"),
        ({"query": "x", "top_k": 21}, "top_k"),
        ({"query": "q" * 2001}, "query"),
        ({"query": "   "}, "query"),
    ],
)
def test_bounds_rejected_before_any_call(repo, api_key, personal_tenant, args, field):
    repo.bind_dataset(personal_tenant, "ds-1")
    fake = FakeHttpClient()
    out = _call(repo, api_key, _index(repo, client=fake), **args)
    assert out["error"]["code"] == "VALIDATION_ERROR"
    assert out["error"]["details"]["fields"] == [{"field": field, "reason": "out_of_range"}]
    assert fake.calls == []


@requires_db
def test_unreachable_ragflow_is_warning_without_text(
    repo, conn, api_key, personal_tenant, free_port
):
    repo.bind_dataset(personal_tenant, "ds-1")
    idx = _active(conn, _index(repo, base=f"http://127.0.0.1:{free_port}"), personal_tenant)
    out = _call(repo, api_key, idx, query="x")
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    assert str(free_port) not in str(out) and "ConnectError" not in str(out)


@requires_db
def test_ragflow_code_nonzero_is_warning_without_message(repo, conn, api_key, personal_tenant):
    repo.bind_dataset(personal_tenant, "ds-1")
    fake = FakeHttpClient().script(
        "POST",
        "/retrieval",
        [FakeResponse({"code": 102, "message": "You don't own the dataset ds-1."})],
    )
    out = _call(repo, api_key, _active(conn, _index(repo, client=fake), personal_tenant), query="x")
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    assert "own the dataset" not in str(out)
