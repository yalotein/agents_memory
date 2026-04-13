"""
标题: 将 RAGFlow MCP tools 动态注册为 LangChain Tools（skills）

Input:
 - ragflow (RagflowMcpClient)
 - allow_destructive_tools (bool)

Output:
 - build_ragflow_langchain_tools() -> list[BaseTool]

Why:
 - 真 Agent 需要让 LLM 看到全部 tool 的 name/description/schema，并在 loop 中自主调用。

References:
 - LangChain tools - https://python.langchain.com/docs/concepts/tools/
 - Pydantic create_model - https://docs.pydantic.dev/latest/concepts/models/#dynamic-model-creation

Calls:
 - RagflowMcpClient.list_tools / call_tool
"""

from __future__ import annotations

import json
from typing import Any, Optional, Type

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, create_model

from langchain_agent.ragflow_mcp import RagflowMcpClient, RagflowMcpToolError


_DESTRUCTIVE_PREFIXES = ("ragflow_delete_", "ragflow_web_rm_", "ragflow_web_delete_")


def _is_destructive_tool(name: str) -> bool:
    n = (name or "").strip()
    return any(n.startswith(p) for p in _DESTRUCTIVE_PREFIXES)


def _py_type_from_jsonschema(prop: dict[str, Any]) -> Any:
    t = prop.get("type")
    if t == "string":
        return str
    if t == "integer":
        return int
    if t == "number":
        return float
    if t == "boolean":
        return bool
    if t == "array":
        return list[Any]
    if t == "object":
        return dict[str, Any]
    return Any


def _args_schema_from_input_schema(tool_name: str, input_schema: dict[str, Any]) -> Type[BaseModel]:
    props = input_schema.get("properties") or {}
    required = set(input_schema.get("required") or [])

    fields: dict[str, tuple[Any, Any]] = {}
    for k, v in props.items():
        if not isinstance(v, dict):
            v = {}
        py_t = _py_type_from_jsonschema(v)
        desc = v.get("description") if isinstance(v.get("description"), str) else None
        default = v.get("default", None)

        if k in required:
            fields[k] = (py_t, Field(..., description=desc))
        else:
            ann = Optional[py_t]  # type: ignore[valid-type]
            fields[k] = (ann, Field(default=default, description=desc))

    if not fields:
        return create_model(f"{tool_name}_Args", arguments=(dict[str, Any], Field(default_factory=dict)))  # type: ignore[call-arg]
    return create_model(f"{tool_name}_Args", **fields)  # type: ignore[arg-type]


async def build_ragflow_langchain_tools(*, ragflow: RagflowMcpClient, allow_destructive_tools: bool) -> list[BaseTool]:
    tool_defs = await ragflow.list_tools()
    out: list[BaseTool] = []

    for td in tool_defs:
        name = str(td.get("name") or "").strip()
        if not name:
            continue
        desc = str(td.get("description") or "").strip()
        input_schema = td.get("inputSchema") if isinstance(td.get("inputSchema"), dict) else {"type": "object", "properties": {}}
        args_schema = _args_schema_from_input_schema(name, input_schema)

        async def _bound_call(_tool_name: str, **kwargs: Any) -> str:
            if _is_destructive_tool(_tool_name) and not allow_destructive_tools:
                raise RagflowMcpToolError(
                    f"Destructive tool {_tool_name} is disabled. Set LANGCHAIN_AGENT_ALLOW_DESTRUCTIVE_TOOLS=true to enable."
                )
            payload = await ragflow.call_tool(name=_tool_name, arguments=kwargs)
            return json.dumps(payload, ensure_ascii=False)

        async def coro(*, _tool_name: str = name, **kwargs: Any) -> str:
            return await _bound_call(_tool_name, **kwargs)

        tool = StructuredTool.from_function(
            coroutine=coro,
            name=name,
            description=desc or f"RAGFlow MCP tool: {name}",
            args_schema=args_schema,
        )
        out.append(tool)

    return out

