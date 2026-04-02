"""
标题: 读取 LangChain Agent 服务配置（env -> Settings）

Input:
 - 参数: 无（从环境变量读取）
 - 上下文:
   - 依赖环境变量:
     - SUPABASE_URL (required)
     - SUPABASE_ANON_KEY (required)
     - RAGFLOW_MCP_URL (optional, default="http://127.0.0.1:9382/mcp/")
     - RAGFLOW_DATASET_IDS (required, non-empty)
     - OPENROUTER_API_KEY (required for /agent)
     - OPENROUTER_BASE_URL (optional, default="https://openrouter.ai/api/v1")
     - OPENROUTER_MODEL (optional, default="qwen/qwen3-30b-a3b-thinking-2507")
     - LANGCHAIN_AGENT_MODE (optional, default="tool_calling"): tool_calling|react
     - LANGCHAIN_AGENT_ALLOW_DESTRUCTIVE_TOOLS (optional, default=false)
     - LANGCHAIN_AGENT_HOST (optional, default=127.0.0.1)
     - LANGCHAIN_AGENT_PORT (optional, default=8008)

Output:
 - return (Settings): 配置对象
 - errors:
   - ValueError: 必填项缺失或格式非法

Why:
 - 配置集中化、fail-fast，便于审计与部署。

References:
 - Twelve-Factor App: Config - https://12factor.net/config

Calls:
 - os.environ.get

Example:
 - export SUPABASE_URL=...
 - settings = get_settings()
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_anon_key: str
    ragflow_mcp_url: str
    ragflow_dataset_ids: list[str]

    openrouter_api_key: str
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "qwen/qwen3-30b-a3b-thinking-2507"

    agent_mode: str = "tool_calling"
    allow_destructive_tools: bool = False

    host: str = "127.0.0.1"
    port: int = 8008


def _parse_dataset_ids(raw: str) -> list[str]:
    raw = (raw or "").strip()
    if not raw:
        return []
    if raw.startswith("["):
        v = json.loads(raw)
        if not isinstance(v, list):
            raise ValueError("RAGFLOW_DATASET_IDS must be a JSON array or comma-separated string")
        return [str(x).strip() for x in v if str(x).strip()]
    return [s.strip() for s in raw.split(",") if s.strip()]


_SETTINGS: Settings | None = None


def get_settings() -> Settings:
    global _SETTINGS
    if _SETTINGS is not None:
        return _SETTINGS

    supabase_url = (os.environ.get("SUPABASE_URL", "") or "").strip()
    supabase_anon_key = (os.environ.get("SUPABASE_ANON_KEY", "") or "").strip()
    ragflow_mcp_url = (os.environ.get("RAGFLOW_MCP_URL", "") or "http://127.0.0.1:9382/mcp/").strip()
    dataset_ids_raw = (os.environ.get("RAGFLOW_DATASET_IDS", "") or "").strip()

    openrouter_api_key = (os.environ.get("OPENROUTER_API_KEY", "") or "").strip()
    openrouter_base_url = (os.environ.get("OPENROUTER_BASE_URL", "") or "https://openrouter.ai/api/v1").strip()
    openrouter_model = (os.environ.get("OPENROUTER_MODEL", "") or "qwen/qwen3-30b-a3b-thinking-2507").strip()

    agent_mode = (os.environ.get("LANGCHAIN_AGENT_MODE", "") or "tool_calling").strip().lower()
    allow_destructive_tools = (os.environ.get("LANGCHAIN_AGENT_ALLOW_DESTRUCTIVE_TOOLS", "") or "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )

    host = (os.environ.get("LANGCHAIN_AGENT_HOST", "") or "127.0.0.1").strip()
    port_raw = (os.environ.get("LANGCHAIN_AGENT_PORT", "") or "8008").strip()

    if not supabase_url:
        raise ValueError("SUPABASE_URL is required")
    if not supabase_anon_key:
        raise ValueError("SUPABASE_ANON_KEY is required")

    dataset_ids = _parse_dataset_ids(dataset_ids_raw)
    if not dataset_ids:
        raise ValueError("RAGFLOW_DATASET_IDS is required (non-empty)")

    if agent_mode not in ("tool_calling", "react"):
        raise ValueError("LANGCHAIN_AGENT_MODE must be 'tool_calling' or 'react'")

    try:
        port = int(port_raw)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"LANGCHAIN_AGENT_PORT must be int, got {port_raw!r}") from e

    _SETTINGS = Settings(
        supabase_url=supabase_url,
        supabase_anon_key=supabase_anon_key,
        ragflow_mcp_url=ragflow_mcp_url,
        ragflow_dataset_ids=dataset_ids,
        openrouter_api_key=openrouter_api_key,
        openrouter_base_url=openrouter_base_url,
        openrouter_model=openrouter_model,
        agent_mode=agent_mode,
        allow_destructive_tools=allow_destructive_tools,
        host=host,
        port=port,
    )
    return _SETTINGS

