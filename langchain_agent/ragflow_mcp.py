"""
标题: RagflowMcpClient - 通过 MCP 调用 RAGFlow 工具（list_tools / call_tool 等）

Input:
 - 参数:
   - mcp_url (str, required): MCP streamable-http endpoint（默认 http://127.0.0.1:9382/mcp/）
   - timeout_seconds (float, optional, default=120.0): MCP 调用超时（秒）

Output:
 - list_tools() -> list[dict]
 - call_tool(name, arguments) -> dict（包含 contents，可含 EmbeddedResource blob）
 - call_tool_json(name, arguments) -> dict（解析第一个 TextContent 为 JSON）

Why:
 - 真 Agent 需要“发现全部工具 + 任意调用”；同时保留 json helper 给固定链路使用。

References:
 - MCP - https://modelcontextprotocol.io/
 - ragflow mcp client example: ragflow/mcp/client/streamable_http_client.py

Calls:
 - mcp.client.streamable_http.streamablehttp_client
 - mcp.ClientSession.list_tools / call_tool

Example:
 - tools = await client.list_tools()
 - out = await client.call_tool(name="ragflow_list_datasets", arguments={"page":1,"page_size":30})
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


class RagflowMcpError(RuntimeError):
    pass


class RagflowMcpTransportError(RagflowMcpError):
    pass


class RagflowMcpToolError(RagflowMcpError):
    pass


def _first_text_content_as_json(call_result: Any) -> dict[str, Any]:
    content = getattr(call_result, "content", None)
    if not isinstance(content, list):
        raise RagflowMcpToolError(f"Unexpected MCP result content: {call_result!r}")
    for item in content:
        text = getattr(item, "text", None)
        if isinstance(text, str) and text.strip():
            try:
                v = json.loads(text.strip())
            except Exception as e:  # noqa: BLE001
                raise RagflowMcpToolError(f"Failed to parse tool JSON: {e}") from e
            if not isinstance(v, dict):
                raise RagflowMcpToolError("Tool JSON must be object")
            return v
    raise RagflowMcpToolError("No TextContent found")


def _call_result_to_payload(call_result: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"contents": []}
    content = getattr(call_result, "content", None)
    if not isinstance(content, list):
        return out

    for item in content:
        entry: dict[str, Any] = {"type": getattr(item, "type", None)}
        text = getattr(item, "text", None)
        if isinstance(text, str) and text.strip():
            t = text.strip()
            try:
                entry["text_json"] = json.loads(t)
            except Exception:
                entry["text"] = t

        resource = getattr(item, "resource", None)
        if resource is not None:
            try:
                entry["resource"] = resource.model_dump()  # type: ignore[attr-defined]
            except Exception:
                entry["resource"] = str(resource)

        meta = getattr(item, "meta", None)
        if meta is not None:
            entry["meta"] = meta

        out["contents"].append(entry)

    return out


@dataclass(frozen=True)
class RagflowMcpClient:
    mcp_url: str
    timeout_seconds: float = 120.0

    async def list_tools(self) -> list[dict[str, Any]]:
        try:
            async with streamablehttp_client(self.mcp_url) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    # anyio.fail_after returns a (sync) cancel scope context manager.
                    # Using `async with` here raises: AttributeError: __aenter__
                    with anyio.fail_after(self.timeout_seconds):
                        tools = await session.list_tools()
                        tool_list = getattr(tools, "tools", None) or []
                        out: list[dict[str, Any]] = []
                        for t in tool_list:
                            out.append(
                                {
                                    "name": getattr(t, "name", None),
                                    "description": getattr(t, "description", None),
                                    "inputSchema": getattr(t, "inputSchema", None),
                                }
                            )
                        return out
        except TimeoutError as e:
            raise RagflowMcpTransportError(f"MCP list_tools timed out after {self.timeout_seconds}s") from e
        except Exception as e:  # noqa: BLE001
            raise RagflowMcpTransportError(f"MCP transport error listing tools: {e}") from e

    async def call_tool(self, *, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool_name = (name or "").strip()
        if not tool_name:
            raise RagflowMcpToolError("tool name is required")
        if not isinstance(arguments, dict):
            raise RagflowMcpToolError("arguments must be dict")

        try:
            async with streamablehttp_client(self.mcp_url) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    with anyio.fail_after(self.timeout_seconds):
                        res = await session.call_tool(name=tool_name, arguments=arguments)
                        return _call_result_to_payload(res)
        except TimeoutError as e:
            raise RagflowMcpTransportError(f"MCP tool call timed out after {self.timeout_seconds}s: {tool_name}") from e
        except RagflowMcpError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RagflowMcpTransportError(f"MCP transport error calling {tool_name}: {e}") from e

    async def call_tool_json(self, *, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool_name = (name or "").strip()
        if not tool_name:
            raise RagflowMcpToolError("tool name is required")
        if not isinstance(arguments, dict):
            raise RagflowMcpToolError("arguments must be dict")

        try:
            async with streamablehttp_client(self.mcp_url) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    with anyio.fail_after(self.timeout_seconds):
                        res = await session.call_tool(name=tool_name, arguments=arguments)
                        return _first_text_content_as_json(res)
        except TimeoutError as e:
            raise RagflowMcpTransportError(f"MCP tool call timed out after {self.timeout_seconds}s: {tool_name}") from e
        except RagflowMcpError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RagflowMcpTransportError(f"MCP transport error calling {tool_name}: {e}") from e

