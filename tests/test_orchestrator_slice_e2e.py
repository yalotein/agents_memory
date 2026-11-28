"""M6 e2e: ``POST /agent`` persists and recalls memory through the orchestrator path.

End-to-end proof that the orchestrator owns memory: an authenticated chat
request persists an interaction, and a second request on the same thread
recalls it — through the real app (``create_app()`` + ``TestClient``), the M4
principal seam, and the real :class:`~agents_memory.memory.repo.MemoryRepo` /
Postgres store. No mocks on the memory path; auth is the real app seam with
the native session lookup monkeypatched (same technique as
``agents_memory/platform/test_provision_key.py``).

Runs FOR REAL when ``AGENTS_MEMORY_DSN`` is set (the CI ``memory-gates`` job's
provisioned Postgres; locally, point it at a throwaway database — never the
live store). Without a DSN it self-skips with a clear reason.
"""

from __future__ import annotations

import json as _json
import uuid
from typing import Any

import _orchestrator_slice_support
import pytest
import sqlalchemy as _sa
from _orchestrator_slice_support import (
    ACCESS_TOKEN,
    SUB,
    live_principal,
    requires_db,
)
from _repo_test_support import _OWNER_URL
from fastapi.testclient import TestClient

from agents_memory.auth.principal import principal_from_account

pytestmark = pytest.mark.e2e

# Shared fixtures, re-bound so pytest collects them in this module.
client = _orchestrator_slice_support.client


@requires_db
def test_agent_persists_then_recalls_memory(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    thread_id = str(uuid.uuid4())
    marker = f"editor-preference-Vim-{uuid.uuid4().hex[:8]}"

    # 1. Persist: this interaction must land in the memory store.
    first = client.post(
        "/am/v1/agent/messages",
        headers=headers,
        json={"message": f"My favorite editor is {marker}", "thread_id": thread_id},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["workspace_id"] == SUB
    assert first_body["thread_id"] == thread_id
    assert first_body["memory_id"]
    assert first_body["recalled"] == []

    # 2. Recall: the second request on the SAME thread must surface the marker.
    second = client.post(
        "/am/v1/agent/messages",
        headers=headers,
        json={"message": "What editor do I prefer?", "thread_id": thread_id},
    )
    assert second.status_code == 200
    second_body = second.json()
    assert marker in second_body["reply"]
    assert any(marker in m["content"] for m in second_body["recalled"])


@requires_db
def test_llm_agent_http_path_retrieves_corpus_validates_citations_and_persists(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise real auth/HTTP/PG path with only the provider network seams replaced."""
    from agents_memory.memory.ragflow_index import RagflowIndex
    from agents_memory.memory.recall_llm import LLMConfig
    from agents_memory.platform import agent_graph

    tenant = f"sub-agent-rag-{uuid.uuid4().hex[:10]}"
    thread_id = str(uuid.uuid4())
    index_calls: list[tuple[str, str, int]] = []
    model_requests: list[dict[str, Any]] = []

    class FakeIndex:
        is_noop = False

        def search_corpus(self, resolved_tenant, question, *, top_k):
            index_calls.append((resolved_tenant, question, top_k))
            if question == "find maintenance details":  # the model's tool call
                return {
                    "results": [
                        {
                            "source_ref": "maintenance-details.md",
                            "document_id": "doc-qa-2",
                            "dataset_id": f"tenant-dataset-{resolved_tenant}",
                            "content": "Detailed maintenance notes confirm the 02:00 UTC window.",
                        }
                    ]
                }
            return {
                "degraded": False,
                "results": [
                    {
                        "source_ref": "qa-handbook.md",
                        "document_id": "doc-qa-1",
                        "dataset_id": f"tenant-dataset-{resolved_tenant}",
                        "content": "The maintenance window begins at 02:00 UTC.",
                        "score": 0.94,
                    }
                ],
            }

        def upsert_memory(self, *args, **kwargs):
            return True

    fake_index = FakeIndex()
    monkeypatch.setattr(RagflowIndex, "from_env", classmethod(lambda cls: fake_index))

    class ModelResponse:
        def __init__(self, message):
            self.message = message

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": self.message}]}

    class FakeModelClient:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def post(self, _url, *, headers, json):
            assert headers["Authorization"] == "Bearer model-test-key"
            model_requests.append(json)
            messages = json["messages"]
            if messages[-1].get("role") == "tool":
                return ModelResponse(
                    {"role": "assistant", "content": "The handbook confirms 02:00 UTC [C2]"}
                )
            request = _json.loads(messages[-1]["content"])
            if request["prior_memory"]:
                return ModelResponse(
                    {
                        "role": "assistant",
                        "content": "Earlier request [M1]; handbook schedule [C1]",
                    }
                )
            schema = json["tools"][0]["function"]["parameters"]
            assert list(schema["properties"]) == ["question"]
            return ModelResponse(
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "call-tenant-retrieval",
                            "type": "function",
                            "function": {
                                "name": "ragflow_retrieval",
                                "arguments": '{"question":"find maintenance details"}',
                            },
                        }
                    ],
                }
            )

    monkeypatch.setattr(
        agent_graph,
        "load_llm_config",
        lambda: LLMConfig(
            base_url="https://model.invalid/v1", api_key="model-test-key", model="test-model"
        ),
    )
    monkeypatch.setattr(agent_graph.httpx, "Client", lambda **_kwargs: FakeModelClient())

    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "llm")
    monkeypatch.setattr(
        live_principal,
        "_resolve_session",
        lambda token: (
            principal_from_account(tenant),
            {"sub": tenant, "email": "qa@example.com", "am_session": True},
        ),
    )
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}

    first = client.post(
        "/am/v1/agent/messages",
        headers=headers,
        json={"message": "When does the maintenance window begin?", "thread_id": thread_id},
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["engine"] == "langgraph"
    assert first_body["reply"].endswith("[C2]")
    assert first_body["citations"] == [
        {
            "reference": "C2",
            "source_ref": "maintenance-details.md",
            "document_id": "doc-qa-2",
            "dataset_id": f"tenant-dataset-{tenant}",
            "content": "Detailed maintenance notes confirm the 02:00 UTC window.",
            "score": 0.0,
        }
    ]
    assert first_body["memory_id"]

    second = client.post(
        "/am/v1/agent/messages",
        headers=headers,
        json={
            "message": "Repeat the schedule and remember my earlier question.",
            "thread_id": thread_id,
        },
    )
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert [citation["reference"] for citation in second_body["citations"]] == ["M1", "C1"]
    assert "When does the maintenance window begin?" in second_body["citations"][0]["content"]
    assert all(call[0] == tenant for call in index_calls)
    assert all(call[2] == 5 for call in index_calls)
    assert [call[1] for call in index_calls].count("find maintenance details") == 1
    assert len(model_requests) == 3


@requires_db
@pytest.mark.parametrize(
    ("failure", "expected_detail"),
    [
        ("provider", "provider is down"),
        ("empty", "Agent returned an empty answer"),
        ("citation", "Agent cited a corpus passage outside the retrieved evidence"),
    ],
)
def test_llm_agent_failures_return_503_without_persisting_false_success(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    expected_detail: str,
) -> None:
    """W29: provider/empty/citation failures stay errors and write no episode."""
    from agents_memory.memory.ragflow_index import RagflowIndex
    from agents_memory.platform import agent_graph

    tenant = f"sub-agent-failure-{uuid.uuid4().hex[:10]}"
    thread_id = str(uuid.uuid4())
    marker = f"must-not-persist-{uuid.uuid4().hex}"

    class FakeIndex:
        is_noop = False

        def search_corpus(self, resolved_tenant, question, *, top_k):
            assert resolved_tenant == tenant
            assert question == marker
            assert top_k == 5
            return {
                "degraded": False,
                "results": [],
            }

        def upsert_memory(self, *args, **kwargs):
            raise AssertionError("a failed response must not reach index persistence")

    def controlled_reply(*_args, **_kwargs):
        if failure == "provider":
            raise agent_graph.AgentUnavailable("provider is down")
        if failure == "empty":
            return " "
        return "unsupported answer [C2]"

    monkeypatch.setattr(RagflowIndex, "from_env", classmethod(lambda cls: FakeIndex()))
    monkeypatch.setattr(agent_graph, "_reply", controlled_reply)
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "llm")
    monkeypatch.setattr(
        live_principal,
        "_resolve_session",
        lambda token: (
            principal_from_account(tenant),
            {"sub": tenant, "email": "failure-qa@example.com", "am_session": True},
        ),
    )

    response = client.post(
        "/am/v1/agent/messages",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
        json={"message": marker, "thread_id": thread_id},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MODEL_UNAVAILABLE"
    assert expected_detail not in response.text  # provider text stays server-side
    assert "memory_id" not in response.json()

    engine = _sa.create_engine(  # owner: reads committed rows past RLS
        _OWNER_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    try:
        with engine.connect() as conn:
            persisted = conn.execute(
                _sa.text(
                    "SELECT count(*) FROM agents_memory.memories "
                    "WHERE tenant = :tenant AND thread_id = :thread AND content LIKE :marker"
                ),
                {"tenant": tenant, "thread": thread_id, "marker": f"%{marker}%"},
            ).scalar_one()
        assert persisted == 0
    finally:
        engine.dispose()


@requires_db
def test_agent_recall_is_scoped_to_thread(client: TestClient) -> None:
    """A different thread must NOT see this thread's memory (scope isolation)."""
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    marker = f"thread-secret-{uuid.uuid4().hex[:8]}"

    first = client.post(
        "/am/v1/agent/messages",
        headers=headers,
        json={"message": f"remember {marker}", "thread_id": str(uuid.uuid4())},
    )
    assert first.status_code == 200

    other = client.post(
        "/am/v1/agent/messages",
        headers=headers,
        json={"message": "what do you remember?", "thread_id": str(uuid.uuid4())},
    )
    assert other.status_code == 200
    assert marker not in other.json()["reply"]


@requires_db
def test_agent_requires_auth_even_with_dsn(client: TestClient) -> None:
    resp = client.post(
        "/am/v1/agent/messages", json={"message": "hi", "thread_id": str(uuid.uuid4())}
    )
    assert resp.status_code == 401


@requires_db
def test_agent_missing_scope_is_fail_closed(client: TestClient) -> None:
    resp = client.post(
        "/am/v1/agent/messages",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
        json={"message": "no scope"},
    )
    assert resp.status_code == 400


# --- P10-7: agent retrieval goes through the workspace index (no RAGFlow MCP adapter) ---

CHUNK = {
    "source_ref": "notes.md",
    "document_id": "doc-ws-2",
    "dataset_id": "ds-team_a",
    "content": "The release moved to Friday.",
    "score": 0.8,
}


class StubRepo:
    def __init__(self, search_corpus):
        self.search_corpus = lambda t, q, top_k=5, dataset_ids=None, user=None: search_corpus(
            t, q, top_k
        )
        self.writes: list[dict[str, Any]] = []

    def visible_dataset_ids(self, _tenant, *, user=None):
        return []

    def recall_memories(self, scope, **_kwargs):
        return []

    def record_memory(self, scope, **kwargs):
        self.writes.append(kwargs)
        return {"memory_id": "m-new"}


def _principal(tenant: str):
    from types import SimpleNamespace

    return SimpleNamespace(tenant_id=tenant, user_id="member-1")


@pytest.fixture()
def llm_tool_call_once(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """A fake model: one ``ragflow_retrieval`` call, then an answer citing the new passage."""
    from agents_memory.memory.recall_llm import LLMConfig
    from agents_memory.platform import agent_graph

    requests: list[dict[str, Any]] = []

    class Response:
        def __init__(self, message):
            self.message = message

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": self.message}]}

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def post(self, _url, *, headers, json):
            requests.append(json)
            if "tools" not in json:
                return Response({"role": "assistant", "content": "Memory-only answer."})
            if json["messages"][-1].get("role") == "tool":
                return Response({"role": "assistant", "content": "It moved to Friday [C1]"})
            call = {
                "id": "call-1",
                "type": "function",
                "function": {
                    "name": "ragflow_retrieval",
                    "arguments": '{"question": "<model question>"}',
                },
            }
            return Response({"role": "assistant", "tool_calls": [call]})

    monkeypatch.setattr(
        agent_graph,
        "load_llm_config",
        lambda: LLMConfig(
            base_url="https://model.invalid/v1", api_key="model-test-key", model="test-model"
        ),
    )
    monkeypatch.setattr(agent_graph.httpx, "Client", lambda **_kwargs: Client())
    return requests


def test_tool_retrieval_uses_workspace_search(llm_tool_call_once) -> None:
    from agents_memory.platform.agent_graph import run_graph_step

    calls: list[tuple[str, str, int]] = []
    repo = StubRepo(
        lambda t, q, top_k=5: (
            calls.append((t, q, top_k))
            or ({"results": [CHUNK]} if q == "<model question>" else {"results": []})
        )
    )
    out = run_graph_step(_principal("team_a"), "th1", "what changed?", repo)
    assert calls[-1] == ("team_a", "<model question>", 5)
    assert out["citations"] == [{"reference": "C1", **CHUNK}]
    assert out["warnings"] == [] and len(repo.writes) == 1


def test_degraded_retrieval_is_a_warning_not_a_failure(llm_tool_call_once) -> None:
    from agents_memory.platform.agent_graph import run_graph_step

    repo = StubRepo(
        lambda t, q, top_k=5: {
            "degraded": True,
            "reason": "ragflow_corpus_retrieval_failed",
            "results": [],
        }
    )
    out = run_graph_step(_principal("team_a"), "th1", "what changed?", repo)
    assert out["response"] == "Memory-only answer."
    assert [w["code"] for w in out["warnings"]] == ["RAGFLOW_UNAVAILABLE"]
    assert all("tools" not in body for body in llm_tool_call_once)  # no tool mode after an outage


def test_ragflow_mcp_module_is_gone() -> None:
    import importlib.util
    from pathlib import Path

    from agents_memory.platform import error_handlers

    assert importlib.util.find_spec("agents_memory.platform.ragflow_mcp") is None
    assert "ragflow_mcp" not in Path(error_handlers.__file__).read_text()
