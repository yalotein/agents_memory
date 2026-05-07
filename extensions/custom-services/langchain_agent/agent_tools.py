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
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Type

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, create_model

from langchain_agent.ragflow_mcp import RagflowMcpClient, RagflowMcpToolError


# =============================================================================
# Document Writing Tools Configuration
# =============================================================================

DOCS_PATH = Path("/home/xiaozhou/Projects/agents_memory/docs")
PLANS_PATH = DOCS_PATH / "plans"
LEARNING_PATH = DOCS_PATH / "learning"

# Ensure directories exist
PLANS_PATH.mkdir(parents=True, exist_ok=True)
LEARNING_PATH.mkdir(parents=True, exist_ok=True)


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


# =============================================================================
# Document Writing Tools (Natural Language Agent Invocation)
# =============================================================================

class WritePlanArgs(BaseModel):
    """Arguments for the write_plan tool"""
    title: str = Field(description="Plan title")
    content: str = Field(description="Plan content, supports Markdown format")
    tags: str = Field(default="", description="Comma-separated tags, e.g.: deployment,urgent,phase1")


class WriteLearningArgs(BaseModel):
    """Arguments for the write_learning tool"""
    topic: str = Field(description="Learning topic, will be used as filename")
    content: str = Field(description="Learning content, supports Markdown format")
    source: str = Field(default="agent_discovery", description="Knowledge source, e.g.: langgraph_documentation")


async def write_plan_impl(title: str, content: str, tags: str = "") -> str:
    """
    Write plan to docs/plans/ folder

    This tool allows the Agent to save formulated plans as Markdown files.
    Filename format: plan-YYYY-MM-DD-{number}.md

    Args:
        title: Plan title
        content: Plan content (Markdown format)
        tags: Comma-separated tags

    Returns:
        Written file path
    """
    # Generate filename: plan-YYYY-MM-DD-{number}.md
    date_str = datetime.now().strftime("%Y-%m-%d")
    existing = list(PLANS_PATH.glob(f"plan-{date_str}-*.md"))
    next_num = len(existing) + 1
    filename = f"plan-{date_str}-{next_num:03d}.md"

    file_path = PLANS_PATH / filename

    # Parse tags
    tag_list = [t.strip() for t in tags.split(",") if tags.strip()]

    # Write content
    markdown = f"""# {title}

**Created**: {datetime.now().isoformat()}
**Agent**: RAGFlow Agent
**Tags**: {", ".join(tag_list) if tag_list else "none"}

---

{content}
"""

    file_path.write_text(markdown, encoding="utf-8")

    return f"Plan written: {filename}"


async def write_learning_impl(topic: str, content: str, source: str = "agent_discovery") -> str:
    """
    Write learned knowledge to docs/learning/ folder

    This tool allows the Agent to save learned knowledge as Markdown files.
    If the file already exists, new learning content will be appended at the end.

    Args:
        topic: Learning topic (will be used as filename)
        content: Learning content (Markdown format)
        source: Knowledge source

    Returns:
        Written file path and status
    """
    # Generate safe filename
    safe_topic = topic.lower().replace(" ", "-")
    safe_topic = "".join(c for c in safe_topic if c.isalnum() or c in "-_")
    filename = f"{safe_topic}.md"

    file_path = LEARNING_PATH / filename

    # If file exists, append content
    if file_path.exists():
        existing_content = file_path.read_text(encoding="utf-8")
        separator = "\n\n---\n\n"
        new_section = f"""## Update: {datetime.now().isoformat()}

**Source**: {source}

{content}
"""
        updated_content = existing_content + separator + new_section
        file_path.write_text(updated_content, encoding="utf-8")
        return f"Knowledge appended to: {filename}"
    else:
        # Create new file
        markdown = f"""# {topic}

**First recorded**: {datetime.now().isoformat()}
**Source**: {source}

---

{content}
"""
        file_path.write_text(markdown, encoding="utf-8")
        return f"Knowledge written to: {filename} (new file)"


def build_document_tools() -> list[StructuredTool]:
    """
    Build document writing tools list

    Returns tools that can be directly invoked by the Agent.
    The Agent can trigger these tools through natural language, such as:
    - "Record this plan"
    - "Save this knowledge"
    - "Write to documentation"
    """
    return [
        StructuredTool.from_function(
            coroutine=write_plan_impl,
            name="write_plan",
            description=(
                "Write plan to docs/plans/ folder. "
                "Use this tool when you have formulated a plan, proposal, or roadmap. "
                "Parameters: title(plan title), content(plan content, supports Markdown), tags(optional, comma-separated tags)"
            ),
            args_schema=WritePlanArgs,
        ),
        StructuredTool.from_function(
            coroutine=write_learning_impl,
            name="write_learning",
            description=(
                "Write learned knowledge to docs/learning/ folder. "
                "Use this tool when you learn new knowledge, summarize experience, or discover important information. "
                "Parameters: topic(learning topic), content(learning content, supports Markdown), source(optional, knowledge source)"
            ),
            args_schema=WriteLearningArgs,
        ),
    ]


