"""Vendored RAGFlow MCP server: static descriptions, trimmed retrieval schema, plain-text errors."""

import asyncio
import importlib.util
import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_by_path(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load_by_path(ROOT / "ragflow/mcp/server/server.py", "ragflow_mcp_server")


class _NoFetch:
    async def list_datasets(self, **_):
        raise AssertionError("list_tools must not fetch datasets")

    async def list_chats(self, **_):
        raise AssertionError("list_tools must not fetch chats")


class _RecordingConnector:
    async def retrieval(self, **kwargs):
        # Record the effective call, connector defaults included.
        bound = inspect.signature(mod.RAGFlowConnector.retrieval).bind(self, **kwargs)
        bound.apply_defaults()
        self.kwargs = dict(bound.arguments)
        return []


class _NoDatasets(mod.RAGFlowConnector):
    def __init__(self):
        super().__init__(base_url="http://ragflow.invalid")

    async def resolve_dataset_ids(self, *, api_key):
        return []


def test_descriptions_carry_no_dataset_list():
    tools = asyncio.run(inspect.unwrap(mod.list_tools)(connector=_NoFetch(), api_key="k"))
    assert [t.name for t in tools] == [
        "ragflow_retrieval",
        "ragflow_list_datasets",
        "ragflow_list_chats",
    ]


def test_retrieval_schema_is_trimmed():
    tools = asyncio.run(inspect.unwrap(mod.list_tools)(connector=_NoFetch(), api_key="k"))
    schema = tools[0].inputSchema
    assert set(schema["properties"]) == {
        "question",
        "dataset_ids",
        "document_ids",
        "top_k",
        "similarity_threshold",
    }
    assert schema["required"] == ["question"] and schema["properties"]["top_k"]["default"] == 5


def test_top_k_maps_to_result_count():
    rec = _RecordingConnector()
    asyncio.run(
        inspect.unwrap(mod.call_tool)(
            "ragflow_retrieval", {"question": "q", "top_k": 5}, connector=rec, api_key="k"
        )
    )
    assert (rec.kwargs["page_size"], rec.kwargs["top_k"]) == (5, 1024)


def test_errors_are_plain_text():
    with pytest.raises(Exception) as e:
        asyncio.run(
            inspect.unwrap(mod.call_tool)(
                "ragflow_retrieval", {"question": "q"}, connector=_NoDatasets(), api_key="k"
            )
        )
    assert str(e.value) == "No accessible datasets found."


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
