"""Tenant-bound RAGFlow MCP adapter contracts; all transport stays in memory."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from extensions.custom_services.langchain_agent import ragflow_mcp
from extensions.memory.repo import MemoryRepo


def test_call_retrieval_pins_dataset_and_bounds_work(monkeypatch):
    captured = {}

    @asynccontextmanager
    async def fake_transport(url, *, headers, timeout):
        captured["transport"] = (url, headers, timeout)
        yield object(), object(), None

    class Session:
        def __init__(self, read_stream, write_stream):
            self.streams = (read_stream, write_stream)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def initialize(self):
            captured["initialized"] = True

        async def call_tool(self, name, arguments):
            captured["tool_call"] = (name, arguments)
            payload = {
                "chunks": [
                    {"document_id": "doc-1", "dataset_id": "tenant-dataset", "content": "evidence"}
                ]
            }
            return SimpleNamespace(
                isError=False,
                content=[SimpleNamespace(type="text", text=json.dumps(payload))],
            )

    monkeypatch.setattr(ragflow_mcp, "streamablehttp_client", fake_transport)
    monkeypatch.setattr(ragflow_mcp, "ClientSession", Session)

    result = asyncio.run(
        ragflow_mcp._call_retrieval(
            "http://mcp.invalid/mcp/", "service-key", "tenant-dataset", "Find policy"
        )
    )

    assert result["chunks"][0]["document_id"] == "doc-1"
    assert captured["transport"] == (
        "http://mcp.invalid/mcp/",
        {"Authorization": "Bearer service-key"},
        35,
    )
    name, arguments = captured["tool_call"]
    assert name == "ragflow_retrieval"
    assert arguments["dataset_ids"] == ["tenant-dataset"]
    assert arguments["page_size"] == 5
    assert arguments["top_k"] == 32
    assert arguments["question"] == "Find policy"
    assert captured["initialized"] is True


def test_retrieve_for_dataset_rejects_bad_question_before_connecting(monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_RAGFLOW_MCP_URL", "http://mcp.invalid/mcp/")
    monkeypatch.setenv("RAGFLOW_API_KEY", "service-key")
    calls = []
    monkeypatch.setattr(
        ragflow_mcp,
        "_call_retrieval",
        lambda *args: calls.append(args),
    )

    try:
        ragflow_mcp.retrieve_for_dataset("tenant-dataset", " " * 1)
    except ragflow_mcp.RagflowMCPError as exc:
        assert "1 to 1000" in str(exc)
    else:
        raise AssertionError("empty retrieval question should be rejected")
    assert calls == []


def test_memory_repo_resolves_dataset_only_from_the_index_binding():
    class Index:
        is_noop = False

        def __init__(self):
            self.tenants = []

        def ensure_dataset(self, tenant):
            self.tenants.append(tenant)
            return f"bound::{tenant}"

    index = Index()
    repo = MemoryRepo(sa.create_engine("sqlite://"), index=index)
    try:
        assert repo.corpus_dataset_id("team-7") == "bound::team-7"
        assert index.tenants == ["team-7"]
        with pytest.raises(ValueError, match="tenant is required"):
            repo.corpus_dataset_id("")
    finally:
        repo.dispose()


def test_memory_repo_does_not_resolve_dataset_from_noop_index():
    class NoopIndex:
        is_noop = True

        def ensure_dataset(self, tenant):
            raise AssertionError("no-op index must not resolve a dataset")

    repo = MemoryRepo(sa.create_engine("sqlite://"), index=NoopIndex())
    try:
        assert repo.corpus_dataset_id("tenant") is None
    finally:
        repo.dispose()
