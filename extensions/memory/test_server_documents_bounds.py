"""O5-F1, O5-F14: search_documents bounds its input before any RAGFlow call,
and RAGFlow failures surface as a warning that echoes no transport or RAGFlow text."""

import asyncio

import pytest

from extensions.memory._ragflow_test_fake import FakeHttpClient, FakeResponse
from extensions.memory._repo_test_support import requires_db
from extensions.memory.ragflow_index import RagflowIndex
from extensions.memory.server import build_server
from extensions.memory.server_auth import KeyResolver, acting_as
from extensions.memory.verbs import tool_result


def _call(repo, api_key, index, **args):
    server = build_server(repo=repo, index=index)
    with acting_as(KeyResolver(repo).resolve(api_key)):
        return tool_result(asyncio.run(server.call_tool("search_documents", args)))


def _index(repo, base="http://rf", client=None):
    idx = RagflowIndex("ragflow-test-key", base)
    idx.attach_bindings(repo)
    if client is not None:
        idx._client = client
    return idx


@requires_db
@pytest.mark.parametrize("args,field", [
    ({"query": "x", "top_k": 0}, "top_k"),
    ({"query": "x", "top_k": 21}, "top_k"),
    ({"query": "q" * 2001}, "query"),
    ({"query": "   "}, "query"),
])
def test_bounds_rejected_before_any_call(repo, api_key, personal_tenant, args, field):
    repo.bind_dataset(personal_tenant, "ds-1")
    fake = FakeHttpClient()
    out = _call(repo, api_key, _index(repo, client=fake), **args)
    assert out["error"]["code"] == "VALIDATION_ERROR"
    assert out["error"]["details"]["fields"] == [{"field": field, "reason": "out_of_range"}]
    assert fake.calls == []


@requires_db
def test_unreachable_ragflow_is_warning_without_text(repo, api_key, personal_tenant, free_port):
    repo.bind_dataset(personal_tenant, "ds-1")
    out = _call(repo, api_key, _index(repo, base=f"http://127.0.0.1:{free_port}"), query="x")
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    assert str(free_port) not in str(out) and "ConnectError" not in str(out)


@requires_db
def test_ragflow_code_nonzero_is_warning_without_message(repo, api_key, personal_tenant):
    repo.bind_dataset(personal_tenant, "ds-1")
    fake = FakeHttpClient().script(
        "POST", "/retrieval", [FakeResponse({"code": 102, "message": "You don't own the dataset ds-1."})]
    )
    out = _call(repo, api_key, _index(repo, client=fake), query="x")
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    assert "own the dataset" not in str(out)
