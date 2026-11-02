"""Tenant-bound, read-only retrieval calls to the RAGFlow MCP service."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


class RagflowMCPError(RuntimeError):
    """The RAGFlow MCP service did not return a usable retrieval result."""


async def _call_retrieval(url: str, api_key: str, dataset_id: str, question: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
    async with (
        streamablehttp_client(url, headers=headers, timeout=35) as (
            read_stream,
            write_stream,
            _,
        ),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        result = await session.call_tool(
            "ragflow_retrieval",
            {
                # Never accept a dataset id from the model. This id is
                # resolved by the authenticated tenant's memory index.
                "dataset_ids": [dataset_id],
                "document_ids": [],
                "question": question,
                "page": 1,
                "page_size": 5,
                "similarity_threshold": 0.0,
                "vector_similarity_weight": 0.3,
                "keyword": False,
                "top_k": 32,
                "force_refresh": False,
            },
        )
    if result.isError:
        raise RagflowMCPError("RAGFlow MCP retrieval returned an error")
    for item in result.content:
        if getattr(item, "type", None) != "text":
            continue
        try:
            payload = json.loads(item.text)
        except (TypeError, ValueError):
            continue
        chunks = payload.get("chunks") if isinstance(payload, dict) else None
        if isinstance(chunks, list):
            return {"chunks": chunks[:5]}
    raise RagflowMCPError("RAGFlow MCP retrieval returned no structured chunks")


def retrieve_for_dataset(dataset_id: str, question: str) -> dict[str, Any]:
    """Retrieve at most five chunks from the server-resolved tenant dataset."""
    url = os.environ.get("AGENTS_MEMORY_RAGFLOW_MCP_URL", "http://127.0.0.1:9382/mcp").strip()
    api_key = os.environ.get("RAGFLOW_API_KEY", "").strip()
    if not url:
        raise RagflowMCPError("RAGFlow MCP URL is not configured")
    if not api_key:
        raise RagflowMCPError("RAGFlow MCP API key is not configured")
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        raise RagflowMCPError("Tenant corpus dataset is unavailable")
    dataset_id = dataset_id.strip()
    if not isinstance(question, str):
        raise RagflowMCPError("Retrieval question must contain 1 to 1000 characters")
    question = question.strip()
    if not question or len(question) > 1000:
        raise RagflowMCPError("Retrieval question must contain 1 to 1000 characters")
    try:
        return asyncio.run(_call_retrieval(url, api_key, dataset_id, question))
    except RagflowMCPError:
        raise
    except Exception as exc:
        raise RagflowMCPError("RAGFlow MCP retrieval failed") from exc
