#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

import base64
import json
import logging
import os
import random
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path

import click
import requests
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from strenum import StrEnum

import mcp.types as types
from mcp.server.lowlevel import Server


class LaunchMode(StrEnum):
    SELF_HOST = "self-host"
    HOST = "host"


class Transport(StrEnum):
    SSE = "sse"
    STEAMABLE_HTTP = "streamable-http"


BASE_URL = "http://127.0.0.1:9380"
HOST = "127.0.0.1"
PORT = "9382"
HOST_API_KEY = ""
MODE = ""
TRANSPORT_SSE_ENABLED = True
TRANSPORT_STREAMABLE_HTTP_ENABLED = True
JSON_RESPONSE = True
ALLOW_DESTRUCTIVE_TOOLS = False


def _env_bool(key: str, default: bool = False) -> bool:
    """Parse a boolean environment flag (1/true/yes/on -> True)."""
    val = os.environ.get(key)
    if val is None:
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def _http_timeout() -> float:
    """Default per-request HTTP timeout (seconds), overridable via env."""
    try:
        return float(os.environ.get("RAGFLOW_MCP_HTTP_TIMEOUT", "30"))
    except (TypeError, ValueError):
        return 30.0


# --- Local file-read path confinement (mcp-paths-confine) -----------------
#
# Reading local files (e.g. for upload tools) is OPT-IN and confined to an
# allowlisted base directory. Both conditions must hold:
#   * RAGFLOW_MCP_ENABLE_FILE_READ is truthy, AND
#   * RAGFLOW_MCP_FILE_ROOT names an existing directory the path resolves under.
# Disabled entirely in host (multi-tenant) mode. The resolved (symlink-followed)
# path is asserted to live within the resolved root, so attempts to read
# /etc/passwd or escape via `..`/symlinks are rejected.


def _confine_file_path(path: str) -> Path:
    """Resolve ``path`` and assert it is inside the configured allowlist root.

    Raises ValueError if local file reads are disabled, no root is configured,
    or the resolved path escapes the root. Returns the resolved Path on success.
    """
    if MODE == LaunchMode.HOST:
        raise ValueError("Local file reads are disabled in host mode.")
    if not _env_bool("RAGFLOW_MCP_ENABLE_FILE_READ", False):
        raise ValueError("Local file reads are disabled. Set RAGFLOW_MCP_ENABLE_FILE_READ=true to enable.")
    root = os.environ.get("RAGFLOW_MCP_FILE_ROOT", "").strip()
    if not root:
        raise ValueError("Local file reads require RAGFLOW_MCP_FILE_ROOT to name an allowlisted base directory.")
    root_resolved = Path(root).expanduser().resolve()
    if not root_resolved.is_dir():
        raise ValueError(f"RAGFLOW_MCP_FILE_ROOT is not an existing directory: {root_resolved}")
    candidate = Path(str(path)).expanduser().resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValueError(f"Refusing to read path outside allowlisted root {root_resolved}: {candidate}")
    return candidate


# --- Destructive tool gate (mcp-destructive-gate-uniform) ------------------
#
# Every destructive MCP tool must be guarded by BOTH:
#   * the ALLOW_DESTRUCTIVE_TOOLS env flag (RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS), AND
#   * a per-tool confirm token supplied in the `confirm` argument.
# DESTRUCTIVE_TOOLS maps tool name -> required confirm token. The scanner
# (scripts/security/scan_destructive_mcp_tools.py) statically asserts each of
# these names is gated in call_tool().

DESTRUCTIVE_TOOLS: dict[str, str] = {
    "ragflow_delete_chunks": "DELETE_CHUNKS",
    "ragflow_delete_chat_assistants": "DELETE_CHATS",
    "ragflow_delete_sessions_with_chat_assistant": "DELETE_SESSIONS",
    "ragflow_delete_documents": "DELETE_DOCUMENTS",
    "ragflow_delete_datasets": "DELETE_DATASETS",
    "ragflow_web_rm_kb": "RM_KB",
    "ragflow_web_rm_documents": "RM_DOCUMENTS",
    "ragflow_web_delete_chunks": "DELETE_CHUNKS",
    "ragflow_web_rm_dialog": "RM_DIALOG",
    "ragflow_web_delete_annotation": "DELETE_ANNOTATION",
}


def _require_destructive(name: str, arguments: dict) -> None:
    """Enforce the allow-flag + confirm-token gate for a destructive tool.

    Raises ValueError unless ALLOW_DESTRUCTIVE_TOOLS is set and the caller
    supplied the exact confirm token registered for ``name``.
    """
    if not ALLOW_DESTRUCTIVE_TOOLS:
        raise ValueError(f"{name} is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.")
    expected = DESTRUCTIVE_TOOLS.get(name)
    if expected is None:
        return
    confirm = str((arguments or {}).get("confirm", "")).strip()
    if confirm != expected:
        raise ValueError(f"{name} is destructive; requires confirm='{expected}'.")


class RAGFlowConnector:
    _MAX_DATASET_CACHE = 32
    _MAX_DOCUMENT_CACHE = 128
    _CACHE_TTL = 300

    _dataset_metadata_cache: OrderedDict[str, tuple[dict, float | int]] = OrderedDict()  # "dataset_id" -> (metadata, expiry_ts)
    _document_metadata_cache: OrderedDict[str, tuple[list[tuple[str, dict]], float | int]] = OrderedDict()  # "dataset_id" -> ([(document_id, doc_metadata)], expiry_ts)

    def __init__(self, base_url: str, version="v1"):
        self.base_url = base_url
        self.version = version
        self.api_url = f"{self.base_url}/api/{self.version}"

    def bind_api_key(self, api_key: str):
        self.api_key = api_key
        self.authorization_header = {"Authorization": "{} {}".format("Bearer", self.api_key)}

    def _post(self, path, json=None, stream=False, files=None, data=None):
        if not self.api_key:
            return None
        res = requests.post(
            url=self.api_url + path,
            json=json,
            data=data,
            headers=self.authorization_header,
            stream=stream,
            files=files,
            timeout=_http_timeout(),
        )
        return res

    def _get(self, path, params=None, json=None):
        res = requests.get(url=self.api_url + path, params=params, headers=self.authorization_header, json=json, timeout=_http_timeout())
        return res

    def _put(self, path, json=None):
        if not self.api_key:
            return None
        return requests.put(url=self.api_url + path, json=json, headers=self.authorization_header, timeout=_http_timeout())

    def _delete(self, path, json=None, params=None):
        if not self.api_key:
            return None
        return requests.delete(url=self.api_url + path, json=json, params=params, headers=self.authorization_header, timeout=_http_timeout())

    def _raise_for_ragflow_code(self, data: dict, *, action: str) -> None:
        """
        标题: 统一处理 ragflow REST 返回的 code/message

        Input:
          - 参数:
              - data (dict, required): ragflow 返回的 JSON
              - action (str, required): 当前动作名称（用于拼接错误信息）
          - 上下文:
              - ragflow API 约定: code==0 表示成功，code!=0 表示失败

        Output:
          - 返回: None
          - 副作用: 无
          - 错误:
              - RuntimeError: 当 data.code != 0 或 data 非法时抛出

        Why:
          - MCP tool 需要稳定、可预期的错误语义；不要把内部堆栈或不一致结构直接透出。

        References:
          - Model Context Protocol (MCP) - `https://modelcontextprotocol.io/`

        Calls:
          - 无

        Example:
          - 输入: {"code":1,"message":"No authorization"} -> 抛出 RuntimeError("ragflow <action> failed: ...")
        """
        if not isinstance(data, dict):
            raise RuntimeError(f"ragflow {action} failed: non-dict response")
        if data.get("code") != 0:
            msg = data.get("message") or "Unknown error"
            raise RuntimeError(f"ragflow {action} failed: {msg}")

    def _is_cache_valid(self, ts):
        return time.time() < ts

    def _get_expiry_timestamp(self):
        offset = random.randint(-30, 30)
        return time.time() + self._CACHE_TTL + offset

    def _get_cached_dataset_metadata(self, dataset_id):
        entry = self._dataset_metadata_cache.get(dataset_id)
        if entry:
            data, ts = entry
            if self._is_cache_valid(ts):
                self._dataset_metadata_cache.move_to_end(dataset_id)
                return data
        return None

    def _set_cached_dataset_metadata(self, dataset_id, metadata):
        self._dataset_metadata_cache[dataset_id] = (metadata, self._get_expiry_timestamp())
        self._dataset_metadata_cache.move_to_end(dataset_id)
        if len(self._dataset_metadata_cache) > self._MAX_DATASET_CACHE:
            self._dataset_metadata_cache.popitem(last=False)

    def _get_cached_document_metadata_by_dataset(self, dataset_id):
        entry = self._document_metadata_cache.get(dataset_id)
        if entry:
            data_list, ts = entry
            if self._is_cache_valid(ts):
                self._document_metadata_cache.move_to_end(dataset_id)
                return {doc_id: doc_meta for doc_id, doc_meta in data_list}
        return None

    def _set_cached_document_metadata_by_dataset(self, dataset_id, doc_id_meta_list):
        self._document_metadata_cache[dataset_id] = (doc_id_meta_list, self._get_expiry_timestamp())
        self._document_metadata_cache.move_to_end(dataset_id)
        if len(self._document_metadata_cache) > self._MAX_DOCUMENT_CACHE:
            self._document_metadata_cache.popitem(last=False)

    def list_datasets(self, page: int = 1, page_size: int = 1000, orderby: str = "create_time", desc: bool = True, id: str | None = None, name: str | None = None):
        res = self._get("/datasets", {"page": page, "page_size": page_size, "orderby": orderby, "desc": desc, "id": id, "name": name})
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        if not res.ok:
            raise RuntimeError(f"ragflow list_datasets failed: status={res.status_code}")

        res = res.json()
        if res.get("code") == 0:
            result_list = []
            for data in res["data"]:
                d = {"description": data["description"], "id": data["id"]}
                result_list.append(json.dumps(d, ensure_ascii=False))
            return "\n".join(result_list)
        return ""

    def list_datasets_json(
        self,
        *,
        page: int = 1,
        page_size: int = 1000,
        orderby: str = "create_time",
        desc: bool = True,
        id: str | None = None,
        name: str | None = None,
    ) -> dict:
        """
        标题: 列出可访问的数据集（Datasets）

        Input:
          - 参数:
              - page (int, optional, default=1): 页码，最小 1
              - page_size (int, optional, default=1000): 每页数量
              - orderby (str, optional, default="create_time"): 排序字段
              - desc (bool, optional, default=true): 是否降序
              - id (str|None, optional): 按 dataset_id 过滤
              - name (str|None, optional): 按 dataset name 过滤
          - 上下文:
              - self.api_url / self.authorization_header
          - 依赖:
              - ragflow backend: `GET /api/v1/datasets`

        Output:
          - 返回:
              - dict: 原样返回 ragflow `/api/v1/datasets` 的 JSON（至少包含 code/data/total/message）
          - 副作用:
              - 网络请求: HTTP GET ragflow
          - 错误:
              - Exception: 当 HTTP 或业务 code != 0

        Why:
          - MCP tool 需要可机器解析的结构化数据（JSON），不应依赖 description 里拼接长文本。

        References:
          - LangChain MCP tools: `PiperInsight/docs/external/langchain/langchain/mcp.md`

        Calls:
          - requests.get (stdlib/requests): 调用 ragflow `/api/v1/datasets`

        Example:
          - 输入: page=1,page_size=30 -> 输出: {"code":0,"data":[...],"total":N}
        """
        if page < 1:
            page = 1
        params = {"page": page, "page_size": page_size, "orderby": orderby, "desc": desc}
        if id:
            params["id"] = id
        if name:
            params["name"] = name

        res = self._get("/datasets", params=params)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="list_datasets")
        return data

    def get_dataset_summary_by_id(self, *, dataset_id: str) -> dict | None:
        """
        标题: 获取单个数据集的关键摘要字段（用于 MCP 预检）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
          - 依赖:
              - ragflow backend: `GET /api/v1/datasets?id=<dataset_id>`

        Output:
          - 返回:
              - dict|None: 若存在则返回 data[0]（ragflow 原始字段），否则 None
          - 副作用:
              - 网络请求: HTTP GET
          - 错误:
              - RuntimeError: 当 ragflow 返回 code != 0

        Why:
          - 解决后端在“无 chunk/embedding 异常”场景下返回不友好异常（如 TypeError）的问题；
            MCP 层应 fail-fast 给出可操作的提示。

        References:
          - RAGFlow SDK API: `GET /api/v1/datasets`

        Calls:
          - list_datasets_json: 复用 list 接口的 id filter

        Example:
          - 输入: dataset_id="xxx" -> 输出: {"id":"xxx","chunk_count":12,...} 或 None
        """
        did = str(dataset_id or "").strip()
        if not did:
            return None
        data = self.list_datasets_json(page=1, page_size=1, id=did)
        items = data.get("data") if isinstance(data, dict) else None
        if isinstance(items, list) and items and isinstance(items[0], dict):
            return items[0]
        return None

    def create_dataset_json(self, *, name: str, description: str | None = None, permission: str | None = None, chunk_method: str | None = None, embedding_model: str | None = None, parser_config: dict | None = None, avatar_base64: str | None = None) -> dict:
        """
        标题: 创建数据集（Datasets create）

        Input:
          - 参数:
              - name (str, required, len>0): 数据集名称
              - description (str|None, optional): 描述
              - permission (str|None, optional, one of {"me","team"}): 权限
              - chunk_method (str|None, optional): chunk/解析方法（ragflow parser_id）
              - embedding_model (str|None, optional): embedding model 名称（ragflow embedding_model/embd_id）
              - parser_config (dict|None, optional): 解析配置
              - avatar_base64 (str|None, optional): 头像 base64
          - 上下文:
              - self.api_url / self.authorization_header
          - 依赖:
              - ragflow backend: `POST /api/v1/datasets`

        Output:
          - 返回:
              - dict: ragflow 原始 JSON（至少包含 code/data/message）
          - 副作用:
              - 网络请求: HTTP POST
          - 错误:
              - RuntimeError: 参数不合法 / 后端返回 code != 0

        Why:
          - 为 MCP 的“端到端可测”与自动化 ingestion 提供必要的最小写链路。

        References:
          - RAGFlow API (Datasets) - `ragflow/explaination/API.md`（仓库内）

        Calls:
          - requests.post: 调用 ragflow `/api/v1/datasets`

        Example:
          - 输入: name="mcp-test" -> 输出: {"code":0,"data":{"id":"..."}}
        """
        n = str(name or "").strip()
        if not n:
            raise RuntimeError("`name` is required")
        payload: dict = {"name": n}
        if description is not None:
            payload["description"] = str(description)
        if permission is not None:
            payload["permission"] = str(permission)
        if chunk_method is not None:
            payload["chunk_method"] = str(chunk_method)
        # NOTE:
        # - `/api/v1/datasets` validates `embedding_model` when provided (must be <model>@<provider>,
        #   and also must be authorized for the current tenant).
        # - When omitted, ragflow uses the tenant default embedding model; this is the recommended
        #   default behavior for MCP because it respects backend config (e.g. `service_conf.yaml`).
        if embedding_model is not None:
            payload["embedding_model"] = str(embedding_model)
        if parser_config is not None:
            payload["parser_config"] = parser_config
        if avatar_base64 is not None:
            payload["avatar"] = str(avatar_base64)

        res = self._post("/datasets", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="create_dataset")
        return data

    def update_dataset_json(self, *, dataset_id: str, patch: dict) -> dict:
        """
        标题: 更新数据集（Datasets update）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - patch (dict, required, non-empty): 允许更新的字段集合（ragflow dataset update body）
          - 依赖:
              - ragflow backend: `PUT /api/v1/datasets/{dataset_id}`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 网络请求
          - 错误: RuntimeError（code != 0 / 参数不合法）

        Why:
          - skills 中经常需要“改描述/改权限/改 parser_config”，但不应直接暴露数据库层。
        """
        did = str(dataset_id or "").strip()
        if not did:
            raise RuntimeError("`dataset_id` is required")
        if not isinstance(patch, dict) or not patch:
            raise RuntimeError("`patch` must be a non-empty object")
        res = self._put(f"/datasets/{did}", json=patch)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="update_dataset")
        return data

    def delete_datasets_json(self, *, dataset_ids: list[str]) -> dict:
        """
        标题: 删除数据集（Datasets delete, destructive）

        Input:
          - 参数:
              - dataset_ids (list[str], required, len>0): 要删除的数据集 ID 列表（禁止 None=全删）
          - 依赖:
              - ragflow backend: `DELETE /api/v1/datasets`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 删除数据集及其文档/索引（不可逆）
          - 错误: RuntimeError（code != 0）

        Why:
          - 清理测试数据需要，但必须由 MCP 层加“默认禁用 + 二次确认”。
        """
        ids = [str(i).strip() for i in (dataset_ids or []) if str(i).strip()]
        if not ids:
            raise RuntimeError("`dataset_ids` must be a non-empty list")
        res = self._delete("/datasets", json={"ids": ids})
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="delete_datasets")
        return data

    def list_documents_json(
        self,
        *,
        dataset_id: str,
        page: int = 1,
        page_size: int = 30,
        orderby: str = "create_time",
        desc: bool = True,
        keywords: str = "",
        document_id: str | None = None,
        name: str | None = None,
        run: list[str] | None = None,
        suffix: list[str] | None = None,
    ) -> dict:
        """
        标题: 列出数据集下的文档（Documents）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - page (int, optional, default=1): 页码，最小 1
              - page_size (int, optional, default=30): 每页数量
              - orderby (str, optional, default="create_time"): 排序字段
              - desc (bool, optional, default=true): 是否降序
              - keywords (str, optional, default=""): 关键词过滤
              - document_id (str|None, optional): 按 document id 过滤（query: id）
              - name (str|None, optional): 按文档名过滤（query: name）
              - run (list[str]|None, optional): 运行状态过滤（UNSTART/RUNNING/CANCEL/DONE/FAIL 或数字字符串）
              - suffix (list[str]|None, optional): 后缀过滤（如 ["pdf","txt"]）
          - 上下文:
              - self.api_url / self.authorization_header
          - 依赖:
              - ragflow backend: `GET /api/v1/datasets/{dataset_id}/documents`

        Output:
          - 返回:
              - dict: 原样返回 ragflow `/api/v1/datasets/{dataset_id}/documents` 的 JSON（至少包含 code/data/message）
          - 副作用:
              - 网络请求: HTTP GET ragflow
          - 错误:
              - Exception: 当 HTTP 或业务 code != 0

        Why:
          - agent 做“选库/选文件/只读检索”时，必须能拿到 dataset 下的文档列表与状态。

        References:
          - LangChain tools schema: `PiperInsight/docs/external/langchain/langchain/tools.md`

        Calls:
          - requests.get: 调用 ragflow `/api/v1/datasets/{dataset_id}/documents`

        Example:
          - 输入: dataset_id="xxx", run=["DONE"] -> 输出: {"code":0,"data":{"total":...,"docs":[...]}}
        """
        if not dataset_id:
            raise Exception([types.TextContent(type="text", text="`dataset_id` is required")])
        if page < 1:
            page = 1
        params: dict = {
            "page": page,
            "page_size": page_size,
            "orderby": orderby,
            "desc": desc,
            "keywords": keywords or "",
        }
        if document_id:
            params["id"] = document_id
        if name:
            params["name"] = name
        if run:
            params["run"] = run
        if suffix:
            params["suffix"] = suffix

        res = self._get(f"/datasets/{dataset_id}/documents", params=params)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="list_documents")
        return data

    def update_document_json(self, *, dataset_id: str, document_id: str, patch: dict) -> dict:
        """
        标题: 更新数据集内文档（Documents update）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - document_id (str, required): 文档 ID
              - patch (dict, required, non-empty): 文档可更新字段（如 name/chunk_method/parser_config/enabled/meta_fields 等）
          - 依赖:
              - ragflow backend: `PUT /api/v1/datasets/{dataset_id}/documents/{document_id}`

        Output:
          - 返回:
              - dict: ragflow 原始 JSON（至少包含 code/message/data）
          - 副作用:
              - 网络请求: HTTP PUT
          - 错误:
              - RuntimeError: 参数不合法或 ragflow 返回 code != 0

        Why:
          - `ragflow/test` 的 http_api/sdk_api 测试包含 `update_document`，MCP 需覆盖以实现“测试逻辑等价”。

        References:
          - RAGFlow SDK API: `api/apps/sdk/doc.py#update_doc`

        Calls:
          - requests.put: 调用 ragflow `/api/v1/datasets/{dataset_id}/documents/{document_id}`

        Example:
          - 输入: dataset_id="d", document_id="x", patch={"name":"new"} -> 输出: {"code":0,...}
        """
        ds = str(dataset_id or "").strip()
        doc = str(document_id or "").strip()
        if not ds:
            raise RuntimeError("`dataset_id` is required")
        if not doc:
            raise RuntimeError("`document_id` is required")
        if not isinstance(patch, dict) or not patch:
            raise RuntimeError("`patch` must be a non-empty object")
        res = self._put(f"/datasets/{ds}/documents/{doc}", json=patch)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="update_document")
        return data

    def create_chat_assistant_json(self, *, payload: dict) -> dict:
        """
        标题: 创建 Chat Assistant（/api/v1/chats）

        Input:
          - 参数:
              - payload (dict, required): 创建 chat assistant 的请求体（至少包含 name；可选 dataset_ids/avatar/llm/prompt 等）
          - 依赖:
              - ragflow backend: `POST /api/v1/chats`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 写入 DB（assistant/dialog）
          - 错误: RuntimeError（code != 0 / 参数不合法）

        Why:
          - `ragflow/test` 的 http_api/sdk_api 测试覆盖 Chat Assistant 管理（create/list/update/delete）。

        References:
          - RAGFlow SDK API: `api/apps/sdk/chat.py#create`

        Calls:
          - requests.post: 调用 ragflow `/api/v1/chats`

        Example:
          - 输入: {"name":"assistant","dataset_ids":[]} -> 输出: {"code":0,"data":{...}}
        """
        if not isinstance(payload, dict) or not payload:
            raise RuntimeError("`payload` must be a non-empty object")
        res = self._post("/chats", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="create_chat_assistant")
        return data

    def list_chat_assistants_json(
        self,
        *,
        page: int = 1,
        page_size: int = 30,
        orderby: str = "create_time",
        desc: bool = True,
        id: str | None = None,
        name: str | None = None,
    ) -> dict:
        """
        标题: 列出 Chat Assistants（/api/v1/chats）

        Input:
          - 参数:
              - page/page_size/orderby/desc: 分页与排序
              - id/name: 可选过滤
          - 依赖:
              - ragflow backend: `GET /api/v1/chats`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 网络请求
          - 错误: RuntimeError（code != 0）

        Why:
          - 覆盖 `ragflow/test` 中 `list_chat_assistants` 场景。
        """
        if page < 1:
            page = 1
        params: dict = {"page": page, "page_size": page_size, "orderby": orderby, "desc": desc}
        if id:
            params["id"] = str(id).strip()
        if name:
            params["name"] = str(name).strip()
        res = self._get("/chats", params=params)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="list_chat_assistants")
        return data

    def update_chat_assistant_json(self, *, chat_id: str, patch: dict) -> dict:
        """
        标题: 更新 Chat Assistant（/api/v1/chats/{chat_id}）

        Input:
          - 参数:
              - chat_id (str, required): chat assistant id
              - patch (dict, required, non-empty): 更新字段（name/dataset_ids/avatar/llm/prompt 等）
          - 依赖:
              - ragflow backend: `PUT /api/v1/chats/{chat_id}`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 更新 DB
          - 错误: RuntimeError（code != 0）

        References:
          - RAGFlow SDK API: `api/apps/sdk/chat.py#update`
        """
        cid = str(chat_id or "").strip()
        if not cid:
            raise RuntimeError("`chat_id` is required")
        if not isinstance(patch, dict) or not patch:
            raise RuntimeError("`patch` must be a non-empty object")
        res = self._put(f"/chats/{cid}", json=patch)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="update_chat_assistant")
        return data

    def delete_chat_assistants_json(self, *, chat_ids: list[str] | None) -> dict:
        """
        标题: 删除 Chat Assistants（/api/v1/chats, destructive）

        Input:
          - 参数:
              - chat_ids (list[str]|None, optional): 要删除的 assistant id 列表；None/空表示“删除全部”（高危）
          - 依赖:
              - ragflow backend: `DELETE /api/v1/chats`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 删除 assistant（不可逆）
          - 错误: RuntimeError（code != 0）

        Why:
          - 对齐 `ragflow/test` 的 delete_chats 用例，但 MCP 层会加 confirm/开关保护（见 tool 层）。
        """
        payload = {"ids": None}
        if chat_ids is not None:
            payload["ids"] = [str(i).strip() for i in chat_ids if str(i).strip()]
        res = self._delete("/chats", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="delete_chat_assistants")
        return data

    def create_session_with_chat_assistant_json(self, *, chat_id: str, payload: dict | None) -> dict:
        """
        标题: 创建 Session（/api/v1/chats/{chat_id}/sessions）

        Input:
          - 参数:
              - chat_id (str, required): chat assistant id
              - payload (dict|None, optional): {"name": str, "user_id": str} 等
          - 依赖:
              - ragflow backend: `POST /api/v1/chats/{chat_id}/sessions`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 写入会话记录
          - 错误: RuntimeError（code != 0）
        """
        cid = str(chat_id or "").strip()
        if not cid:
            raise RuntimeError("`chat_id` is required")
        body = payload if isinstance(payload, dict) else {}
        res = self._post(f"/chats/{cid}/sessions", json=body)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="create_session_with_chat_assistant")
        return data

    def list_sessions_with_chat_assistant_json(
        self,
        *,
        chat_id: str,
        page: int = 1,
        page_size: int = 30,
        orderby: str = "create_time",
        desc: bool = True,
        id: str | None = None,
        name: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        """
        标题: 列出 Sessions（/api/v1/chats/{chat_id}/sessions）

        Input:
          - 参数:
              - chat_id (str, required)
              - page/page_size/orderby/desc: 分页与排序
              - id/name/user_id: 可选过滤
          - 依赖:
              - ragflow backend: `GET /api/v1/chats/{chat_id}/sessions`

        Output:
          - 返回: dict
          - 错误: RuntimeError（code != 0）
        """
        cid = str(chat_id or "").strip()
        if not cid:
            raise RuntimeError("`chat_id` is required")
        if page < 1:
            page = 1
        params: dict = {"page": page, "page_size": page_size, "orderby": orderby, "desc": desc}
        if id:
            params["id"] = str(id).strip()
        if name:
            params["name"] = str(name).strip()
        if user_id:
            params["user_id"] = str(user_id).strip()
        res = self._get(f"/chats/{cid}/sessions", params=params)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="list_sessions_with_chat_assistant")
        return data

    def update_session_with_chat_assistant_json(self, *, chat_id: str, session_id: str, patch: dict) -> dict:
        """
        标题: 更新 Session（/api/v1/chats/{chat_id}/sessions/{session_id}）

        Input:
          - 参数:
              - chat_id (str, required)
              - session_id (str, required)
              - patch (dict, required, non-empty): 允许更新字段（如 name/user_id）
          - 依赖:
              - ragflow backend: `PUT /api/v1/chats/{chat_id}/sessions/{session_id}`

        Output:
          - 返回: dict
          - 错误: RuntimeError（code != 0）
        """
        cid = str(chat_id or "").strip()
        sid = str(session_id or "").strip()
        if not cid:
            raise RuntimeError("`chat_id` is required")
        if not sid:
            raise RuntimeError("`session_id` is required")
        if not isinstance(patch, dict) or not patch:
            raise RuntimeError("`patch` must be a non-empty object")
        res = self._put(f"/chats/{cid}/sessions/{sid}", json=patch)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="update_session_with_chat_assistant")
        return data

    def delete_sessions_with_chat_assistant_json(self, *, chat_id: str, session_ids: list[str] | None) -> dict:
        """
        标题: 删除 Sessions（/api/v1/chats/{chat_id}/sessions, destructive）

        Input:
          - 参数:
              - chat_id (str, required)
              - session_ids (list[str]|None, optional): 要删除的 session id 列表；None/空表示删除该 chat 下全部 sessions（高危）
          - 依赖:
              - ragflow backend: `DELETE /api/v1/chats/{chat_id}/sessions`

        Output:
          - 返回: dict
          - 错误: RuntimeError（code != 0）
        """
        cid = str(chat_id or "").strip()
        if not cid:
            raise RuntimeError("`chat_id` is required")
        payload = {"ids": None}
        if session_ids is not None:
            payload["ids"] = [str(i).strip() for i in session_ids if str(i).strip()]
        res = self._delete(f"/chats/{cid}/sessions", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="delete_sessions_with_chat_assistant")
        return data

    def sessions_ask_json(self, *, question: str, dataset_ids: list[str]) -> dict:
        """
        标题: Sessions Ask（/api/v1/sessions/ask）- 对数据集提问并返回答案（SSE 聚合）

        Input:
          - 参数:
              - question (str, required, len>0): 用户问题（例如 "summarize the file"）
              - dataset_ids (list[str], required, len>0): 数据集 ID 列表
          - 上下文:
              - 依赖 ragflow backend: `POST /api/v1/sessions/ask`
              - 后端响应为 `text/event-stream`（SSE），本方法会在 MCP 侧做聚合为单个 JSON 返回

        Output:
          - 返回:
              - dict: {"code":0,"data":{"answer":str,"reference":list,"events":list}}
          - 副作用:
              - 网络请求: HTTP POST (stream=True)
          - 错误:
              - RuntimeError: 参数不合法或 ragflow 返回错误/解析 SSE 失败

        Why:
          - `integration_test.py` 需要覆盖“上传→embedding+chunking→提问总结”完整链路。
          - `/sessions/ask` 是 ragflow 内置的 KB QA（SSE 流式输出），最贴近实际“chat/问答”体验。

        References:
          - RAGFlow backend: `api/apps/sdk/session.py#ask_about`
          - SSE (Server-Sent Events) 规范

        Calls:
          - requests.post (stream=True): 调用 ragflow `/api/v1/sessions/ask`

        Example:
          - 输入: question="summarize the file", dataset_ids=["..."]
          - 输出: {"code":0,"data":{"answer":"...","reference":[...],"events":[...]}}
        """
        q = str(question or "").strip()
        if not q:
            raise RuntimeError("`question` is required")
        if not isinstance(dataset_ids, list) or not dataset_ids:
            raise RuntimeError("`dataset_ids` must be a non-empty list")
        ds_ids = [str(x).strip() for x in dataset_ids if str(x).strip()]
        if not ds_ids:
            raise RuntimeError("`dataset_ids` must contain at least one non-empty id")

        res = self._post("/sessions/ask", json={"question": q, "dataset_ids": ds_ids}, stream=True)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")

        # Backend returns SSE: lines like `data:{...}\n\n` and ends with `data: true` marker.
        events: list[dict] = []
        answer_parts: list[str] = []
        merged_reference: list = []

        try:
            for raw_line in res.iter_lines(decode_unicode=True):
                line = (raw_line or "").strip()
                if not line:
                    continue
                if not line.startswith("data:"):
                    continue
                payload_text = line.removeprefix("data:").strip()
                if not payload_text:
                    continue
                try:
                    payload = json.loads(payload_text)
                except Exception:
                    continue

                # end marker: {"code":0,"data":true}
                if isinstance(payload, dict) and payload.get("data") is True:
                    break

                events.append(payload if isinstance(payload, dict) else {"data": payload})

                if isinstance(payload, dict):
                    data = payload.get("data")
                    # Most implementations return dict like {"answer": "...", "reference": [...]}
                    if isinstance(data, dict):
                        if isinstance(data.get("answer"), str) and data["answer"]:
                            answer_parts.append(data["answer"])
                        ref = data.get("reference")
                        if isinstance(ref, list) and ref:
                            merged_reference = ref
        finally:
            try:
                res.close()
            except Exception:
                pass

        return {
            "code": 0,
            "data": {
                "answer": "".join(answer_parts).strip(),
                "reference": merged_reference,
                "events": events,
            },
        }

    # -------------------------
    # Web API (/v1/*) helpers
    # -------------------------
    def _web_headers(self, authorization: str) -> dict[str, str]:
        """
        标题: 组装 Web API 的 Authorization header

        Input:
          - 参数:
              - authorization (str, required): 来自 `/v1/user/login` 响应头的 Authorization 值（原样传入）
        Output:
          - 返回: dict[str,str]（包含 Authorization）
          - 副作用: 无
          - 错误: RuntimeError（authorization 为空）

        Why:
          - `ragflow/test/testcases/test_web_api` 使用 Web API（`/v1/*`）并通过 `Authorization` 头鉴权，
            且其 token 形态不保证是 `Bearer ...`，因此必须“原样透传”。
        """
        auth = str(authorization or "").strip()
        if not auth:
            raise RuntimeError("`authorization` is required for web_api tools")
        return {"Authorization": auth, "Content-Type": "application/json"}

    def _raise_for_web_code(self, data: dict, *, action: str) -> None:
        """
        标题: 统一处理 Web API (/v1) 返回 code/message

        Input:
          - data (dict, required): web api 返回 JSON
          - action (str, required): 动作名
        Output:
          - return: None
          - errors: RuntimeError when code != 0
        """
        if not isinstance(data, dict):
            raise RuntimeError(f"ragflow web {action} failed: non-dict response")
        if data.get("code") not in (0, "0", None):
            # Some web endpoints return HTTP-style code in JSON for errors.
            msg = data.get("message") or "Unknown error"
            raise RuntimeError(f"ragflow web {action} failed: {msg}")

    def web_create_kb_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 创建知识库（POST /v1/kb/create）

        Input:
          - authorization (str, required): web auth header value
          - payload (dict, required): {"name": ...}
        Output:
          - dict: web api json
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/kb/create", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="create_kb")
        return data

    def web_list_kbs_json(self, *, authorization: str, params: dict | None, payload: dict | None) -> dict:
        """
        标题: Web API 列出知识库（POST /v1/kb/list）

        Input:
          - authorization (str, required)
          - params (dict|None, optional): query params，如 {"page_size":1000}
          - payload (dict|None, optional): body，默认 {}
        Output:
          - dict
        """
        body = payload if isinstance(payload, dict) else {}
        res = requests.post(f"{self.base_url}/v1/kb/list", headers=self._web_headers(authorization), params=(params or None), json=body, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="list_kbs")
        return data

    def web_update_kb_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 更新知识库（POST /v1/kb/update）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/kb/update", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="update_kb")
        return data

    def web_rm_kb_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 删除知识库（POST /v1/kb/rm, destructive）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/kb/rm", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="rm_kb")
        return data

    def web_detail_kb_json(self, *, authorization: str, params: dict) -> dict:
        """
        标题: Web API 获取知识库详情（GET /v1/kb/detail）
        """
        res = requests.get(f"{self.base_url}/v1/kb/detail", headers=self._web_headers(authorization), params=params, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="detail_kb")
        return data

    def web_upload_documents_json(self, *, authorization: str, payload: dict, paths: list[str] | None) -> dict:
        """
        标题: Web API 上传文档（POST /v1/document/upload）

        Input:
          - authorization (str, required)
          - payload (dict, required): 至少包含 kb_id
          - paths (list[str]|None, optional): 本地文件路径列表
        Output:
          - dict
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        if not paths:
            raise RuntimeError("`paths` must be a non-empty list")
        files = []
        opened = []
        try:
            for fp in paths:
                p = _confine_file_path(fp)
                f = p.open("rb")
                opened.append(f)
                files.append(("file", (p.name, f)))
            res = requests.post(
                f"{self.base_url}/v1/document/upload",
                headers={"Authorization": str(authorization or "").strip()},
                data={k: str(v) for k, v in payload.items()},
                files=files,
                timeout=_http_timeout(),
            )
            data = res.json()
            self._raise_for_web_code(data, action="upload_documents")
            return data
        finally:
            for f in opened:
                try:
                    f.close()
                except Exception:
                    pass

    def web_list_documents_json(self, *, authorization: str, params: dict | None, payload: dict | None) -> dict:
        """
        标题: Web API 列出文档（POST /v1/document/list）
        """
        body = payload if isinstance(payload, dict) else {}
        res = requests.post(f"{self.base_url}/v1/document/list", headers=self._web_headers(authorization), params=(params or None), json=body, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="list_documents")
        return data

    def web_rm_documents_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 删除文档（POST /v1/document/rm, destructive）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/document/rm", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="rm_documents")
        return data

    def web_parse_documents_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 触发解析（POST /v1/document/run）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/document/run", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="parse_documents")
        return data

    def web_add_chunk_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 新增 chunk（POST /v1/chunk/create）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/chunk/create", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="add_chunk")
        return data

    def web_list_chunks_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 列出 chunks（POST /v1/chunk/list）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/chunk/list", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="list_chunks")
        return data

    def web_update_chunk_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 更新 chunk（POST /v1/chunk/set）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/chunk/set", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="update_chunk")
        return data

    def web_delete_chunks_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 删除 chunks（POST /v1/chunk/rm, destructive）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/chunk/rm", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="delete_chunks")
        return data

    def web_retrieval_test_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 检索测试（POST /v1/chunk/retrieval_test）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/chunk/retrieval_test", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="retrieval_test")
        return data

    def web_set_dialog_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 创建/更新 dialog（POST /v1/dialog/set）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/dialog/set", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="set_dialog")
        return data

    def web_list_dialogs_json(self, *, authorization: str) -> dict:
        """
        标题: Web API 列出 dialogs（GET /v1/dialog/list）
        """
        res = requests.get(f"{self.base_url}/v1/dialog/list", headers=self._web_headers(authorization), timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="list_dialogs")
        return data

    def web_get_dialog_json(self, *, authorization: str, params: dict) -> dict:
        """
        标题: Web API 获取 dialog（GET /v1/dialog/get）
        """
        res = requests.get(f"{self.base_url}/v1/dialog/get", headers=self._web_headers(authorization), params=params, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="get_dialog")
        return data

    def web_rm_dialog_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 删除 dialog（POST /v1/dialog/rm, destructive）
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/dialog/rm", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="rm_dialog")
        return data

    def web_create_annotation_json(self, *, authorization: str, payload: dict) -> dict:
        """
        标题: Web API 创建 Annotation（POST /v1/document/annotations）

        Input:
          - 参数:
              - authorization (str, required): Web API Authorization 头原始值（来自 /v1/user/login）
              - payload (dict, required):
                  - doc_id (str, required): 文档 ID
                  - type (str, required): "highlight" | "comment"
                  - color (str, optional): highlight 颜色
                  - text (str, optional): 高亮文本
                  - content (str, optional): 评论内容
                  - page (int, optional): 页码
                  - positions (list, optional): 坐标/范围（支持 list[list[int]] 或 list[dict]）
        Output:
          - 返回: dict（web api 原始 JSON）
          - 副作用: 写 docStore（annotation 索引）
          - 错误: RuntimeError（参数不合法 / web code != 0）

        Why:
          - MCP 需要覆盖前端标注能力（highlight/comment），以便 Claude Code skills 能对文档做审阅标注。

        References:
          - Backend: `api/apps/document_app.py#create_annotation`
        """
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.post(f"{self.base_url}/v1/document/annotations", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="create_annotation")
        return data

    def web_list_annotations_json(self, *, authorization: str, params: dict) -> dict:
        """
        标题: Web API 列出 Annotations（GET /v1/document/annotations）

        Input:
          - authorization (str, required)
          - params (dict, required): 至少包含 doc_id；可选 page/page_size
        Output:
          - dict
        """
        if not isinstance(params, dict):
            raise RuntimeError("`params` must be an object")
        res = requests.get(f"{self.base_url}/v1/document/annotations", headers=self._web_headers(authorization), params=params, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="list_annotations")
        return data

    def web_update_annotation_json(self, *, authorization: str, annotation_id: str, payload: dict) -> dict:
        """
        标题: Web API 更新 Annotation（PUT /v1/document/annotations/{annotation_id}）

        Input:
          - authorization (str, required)
          - annotation_id (str, required)
          - payload (dict, required): 至少包含 doc_id；其他字段同 create
        Output:
          - dict
        """
        aid = str(annotation_id or "").strip()
        if not aid:
            raise RuntimeError("`annotation_id` is required")
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.put(f"{self.base_url}/v1/document/annotations/{aid}", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="update_annotation")
        return data

    def web_delete_annotation_json(self, *, authorization: str, annotation_id: str, payload: dict) -> dict:
        """
        标题: Web API 删除 Annotation（DELETE /v1/document/annotations/{annotation_id}）

        Input:
          - authorization (str, required)
          - annotation_id (str, required)
          - payload (dict, required): 至少包含 doc_id
        Output:
          - dict
        """
        aid = str(annotation_id or "").strip()
        if not aid:
            raise RuntimeError("`annotation_id` is required")
        if not isinstance(payload, dict):
            raise RuntimeError("`payload` must be an object")
        res = requests.delete(f"{self.base_url}/v1/document/annotations/{aid}", headers=self._web_headers(authorization), json=payload, timeout=_http_timeout())
        data = res.json()
        self._raise_for_web_code(data, action="delete_annotation")
        return data

    def delete_documents_json(self, *, dataset_id: str, document_ids: list[str] | None) -> dict:
        """
        标题: 删除文档（Documents delete, destructive）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - document_ids (list[str]|None, optional): 文档 ID 列表；若为 None 或空则删除 dataset 下所有文档（高危）
          - 依赖:
              - ragflow backend: `DELETE /api/v1/datasets/{dataset_id}/documents`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 删除文档与存储对象/索引（不可逆）
          - 错误: RuntimeError（code != 0）

        Why:
          - 清理测试与数据治理需要；MCP 层必须加开关与确认，避免模型误删。
        """
        did = str(dataset_id or "").strip()
        if not did:
            raise RuntimeError("`dataset_id` is required")
        payload = None
        if document_ids is not None:
            ids = [str(i).strip() for i in document_ids if str(i).strip()]
            payload = {"ids": ids} if ids else {}
        res = self._delete(f"/datasets/{did}/documents", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="delete_documents")
        return data

    def download_document_blob(self, *, dataset_id: str, document_id: str) -> tuple[bytes, str]:
        """
        标题: 下载文档二进制内容（Documents download）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - document_id (str, required): 文档 ID
          - 依赖:
              - ragflow backend: `GET /api/v1/datasets/{dataset_id}/documents/{document_id}`

        Output:
          - 返回:
              - (bytes, str): (文件二进制内容, 文件名)
          - 副作用:
              - 网络请求: HTTP GET
          - 错误:
              - RuntimeError: 下载失败 / 非 200 / 空内容

        Why:
          - Claude Code 里经常需要把原文档拉下来做本地处理；MCP 需要能传输二进制。

        References:
          - MCP EmbeddedResource / BlobResourceContents - `https://modelcontextprotocol.io/`
        """
        ds = str(dataset_id or "").strip()
        doc = str(document_id or "").strip()
        if not ds:
            raise RuntimeError("`dataset_id` is required")
        if not doc:
            raise RuntimeError("`document_id` is required")
        res = self._get(f"/datasets/{ds}/documents/{doc}", params=None)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        if getattr(res, "status_code", None) != 200:
            # best-effort parse json error
            try:
                data = res.json()
                msg = data.get("message") or str(data)
            except Exception:
                msg = f"status={getattr(res, 'status_code', None)}"
            raise RuntimeError(f"ragflow download_document failed: {msg}")
        content = res.content or b""
        if not content:
            raise RuntimeError("Downloaded file is empty")
        filename = "document.bin"
        cd = res.headers.get("content-disposition", "") if hasattr(res, "headers") else ""
        if "filename=" in cd:
            filename = cd.split("filename=", 1)[1].strip().strip('"').strip("'")
        return content, filename

    def upload_documents_json(
        self,
        *,
        dataset_id: str,
        paths: list[str] | None = None,
        files_base64: list[dict] | None = None,
        run: str | None = None,
    ) -> dict:
        """
        标题: 上传文档到数据集（Documents upload）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - paths (list[str]|None, optional): 服务器本地文件路径列表（仅适用于 self-host 且可信环境）
              - files_base64 (list[dict]|None, optional): 以内联 base64 传文件
                  - item.filename (str, required): 文件名
                  - item.content_base64 (str, required): 文件内容 base64（不带 data: 前缀）
              - run (str|None, optional): "RUNNING" 表示上传后触发解析；其他/空表示仅上传
          - 上下文:
              - self.api_url / self.authorization_header
          - 依赖:
              - ragflow backend: `POST /api/v1/datasets/{dataset_id}/documents` (multipart)

        Output:
          - 返回:
              - dict: ragflow 上传接口原始 JSON（至少包含 code/data/message）
          - 副作用:
              - 网络请求: HTTP multipart 上传
          - 错误:
              - Exception: 参数不合法 / 文件不可读 / 后端返回 code != 0

        Why:
          - Phase1 的 MCP tools 需要覆盖基础写入链路（upload/parse），便于后续 agent 接管 ingestion。

        References:
          - RAGFlow SDK API: `api/apps/sdk/doc.py`
          - LangChain MCP: `PiperInsight/docs/external/langchain/langchain/mcp.md`

        Calls:
          - requests.post: 调用 ragflow `/api/v1/datasets/{dataset_id}/documents`

        Example:
          - 输入: dataset_id="xxx", paths=["/tmp/a.pdf"] -> 输出: {"code":0,"data":[...]}
        """
        if not dataset_id:
            raise Exception([types.TextContent(type="text", text="`dataset_id` is required")])

        has_paths = bool(paths)
        has_base64 = bool(files_base64)
        if not has_paths and not has_base64:
            raise Exception([types.TextContent(type="text", text="Either `paths` or `files_base64` must be provided")])

        files: list[tuple] = []

        # Local paths (opt-in, confined to RAGFLOW_MCP_FILE_ROOT; see _confine_file_path)
        if paths:
            for p in paths:
                fp = _confine_file_path(str(p))
                if not fp.exists() or not fp.is_file():
                    raise Exception([types.TextContent(type="text", text=f"File not found: {fp}")])
                content = fp.read_bytes()
                files.append(("file", (fp.name, content)))

        # Inline base64 payloads
        if files_base64:
            for item in files_base64:
                if not isinstance(item, dict):
                    continue
                filename = str(item.get("filename") or "").strip()
                content_b64 = str(item.get("content_base64") or "").strip()
                if not filename or not content_b64:
                    raise Exception([types.TextContent(type="text", text="files_base64 items require `filename` and `content_base64`")])
                try:
                    content = base64.b64decode(content_b64, validate=False)
                except Exception as e:
                    raise Exception([types.TextContent(type="text", text=f"Invalid base64 for {filename}: {e}")])
                files.append(("file", (filename, content)))

        if not files:
            raise Exception([types.TextContent(type="text", text="No files to upload after parsing inputs")])

        # Ragflow expects multipart; `run` is a form field.
        #
        # IMPORTANT:
        # - ragflow backend defaults to auto-run parsing when `run` is missing.
        # - For MCP safety + deterministic testing, we default to NOT auto-run (run="0").
        data_form: dict = {}
        run_flag = (str(run).strip() if run is not None else "")
        # Accept both numeric and text forms for ergonomics.
        run_map = {"UNSTART": "0", "RUNNING": "1", "CANCEL": "2", "DONE": "3", "FAIL": "4"}
        if run_flag:
            data_form["run"] = run_map.get(run_flag.upper(), run_flag)
        else:
            data_form["run"] = "0"

        res = self._post(f"/datasets/{dataset_id}/documents", json=None, files=files, data=data_form)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        try:
            data = res.json()
        except Exception:
            raise RuntimeError(f"Upload documents failed: non-JSON response, status={getattr(res, 'status_code', None)}")
        self._raise_for_ragflow_code(data, action="upload_documents")
        return data

    def parse_documents_json(self, *, dataset_id: str, document_ids: list[str]) -> dict:
        """
        标题: 触发数据集中文档解析（Chunks parse / start）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - document_ids (list[str], required, len>0): 文档 ID 列表
          - 依赖:
              - ragflow backend: `POST /api/v1/datasets/{dataset_id}/chunks`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 触发后台解析任务
          - 错误: Exception（code != 0）

        Why:
          - MCP tool 需要能触发 ingestion 的第二步：把文档切分/入索引。

        References:
          - RAGFlow SDK API: `api/apps/sdk/doc.py#parse`

        Calls:
          - requests.post: 调用 ragflow `/api/v1/datasets/{dataset_id}/chunks`

        Example:
          - 输入: dataset_id="xxx", document_ids=["doc1"] -> 输出: {"code":0,...}
        """
        if not dataset_id:
            raise Exception([types.TextContent(type="text", text="`dataset_id` is required")])
        if not document_ids or not isinstance(document_ids, list):
            raise Exception([types.TextContent(type="text", text="`document_ids` must be a non-empty list")])
        payload = {"document_ids": [str(d).strip() for d in document_ids if str(d).strip()]}
        if not payload["document_ids"]:
            raise Exception([types.TextContent(type="text", text="`document_ids` must contain at least one id")])
        res = self._post(f"/datasets/{dataset_id}/chunks", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="parse_documents")
        return data

    def stop_parsing_documents_json(self, *, dataset_id: str, document_ids: list[str]) -> dict:
        """
        标题: 停止数据集中文档解析（Chunks parse / stop）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - document_ids (list[str], required, len>0): 文档 ID 列表
          - 依赖:
              - ragflow backend: `DELETE /api/v1/datasets/{dataset_id}/chunks`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 停止后台解析任务
          - 错误: Exception（code != 0）

        Why:
          - 解析是长任务，MCP tool 需要具备“停止/取消”的能力以便 agent 控制成本与失败恢复。

        References:
          - RAGFlow SDK API: `api/apps/sdk/doc.py#stop_parsing`

        Calls:
          - requests.delete: 调用 ragflow `/api/v1/datasets/{dataset_id}/chunks`
        """
        if not dataset_id:
            raise Exception([types.TextContent(type="text", text="`dataset_id` is required")])
        if not document_ids or not isinstance(document_ids, list):
            raise Exception([types.TextContent(type="text", text="`document_ids` must be a non-empty list")])
        payload = {"document_ids": [str(d).strip() for d in document_ids if str(d).strip()]}
        if not payload["document_ids"]:
            raise Exception([types.TextContent(type="text", text="`document_ids` must contain at least one id")])
        res = self._delete(f"/datasets/{dataset_id}/chunks", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="stop_parsing_documents")
        return data

    def list_chunks_json(self, *, dataset_id: str, document_id: str, page: int = 1, page_size: int = 30, chunk_id: str | None = None, keywords: str | None = None) -> dict:
        """
        标题: 列出文档 chunks（Chunks list）

        Input:
          - 参数:
              - dataset_id (str, required): 数据集 ID
              - document_id (str, required): 文档 ID
              - page (int, optional, default=1): 页码
              - page_size (int, optional, default=30): 每页数量
              - chunk_id (str|None, optional): 若提供则精确取该 chunk（query: id）
              - keywords (str|None, optional): 关键词过滤（query: keywords）
          - 依赖:
              - ragflow backend: `GET /api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`

        Output:
          - 返回: dict（ragflow 原始 JSON，data.total/data.chunks/data.doc）
          - 副作用: 网络请求
          - 错误: RuntimeError（code != 0）

        Why:
          - Claude Code 常需要定位引用 chunk、或做“chunk 级编辑/校验”。
        """
        ds = str(dataset_id or "").strip()
        doc = str(document_id or "").strip()
        if not ds:
            raise RuntimeError("`dataset_id` is required")
        if not doc:
            raise RuntimeError("`document_id` is required")
        if page < 1:
            page = 1
        params: dict = {"page": int(page), "page_size": int(page_size)}
        if chunk_id:
            params["id"] = str(chunk_id).strip()
        if keywords:
            params["keywords"] = str(keywords)
        res = self._get(f"/datasets/{ds}/documents/{doc}/chunks", params=params)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="list_chunks")
        return data

    def add_chunk_json(self, *, dataset_id: str, document_id: str, content: str, important_keywords: list[str] | None = None, questions: list[str] | None = None) -> dict:
        """
        标题: 新增 chunk（Chunks add）

        Input:
          - 参数:
              - dataset_id (str, required)
              - document_id (str, required)
              - content (str, required, len>0)
              - important_keywords (list[str]|None, optional)
              - questions (list[str]|None, optional)
          - 依赖:
              - ragflow backend: `POST /api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 写入索引/更新 chunk 数
          - 错误: RuntimeError（code != 0）
        """
        ds = str(dataset_id or "").strip()
        doc = str(document_id or "").strip()
        text = str(content or "").strip()
        if not ds:
            raise RuntimeError("`dataset_id` is required")
        if not doc:
            raise RuntimeError("`document_id` is required")
        if not text:
            raise RuntimeError("`content` is required")
        payload: dict = {"content": text}
        if important_keywords is not None:
            payload["important_keywords"] = [str(x) for x in important_keywords if str(x).strip()]
        if questions is not None:
            payload["questions"] = [str(x) for x in questions if str(x).strip()]
        res = self._post(f"/datasets/{ds}/documents/{doc}/chunks", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="add_chunk")
        return data

    def update_chunk_json(self, *, dataset_id: str, document_id: str, chunk_id: str, patch: dict) -> dict:
        """
        标题: 更新 chunk（Chunks update）

        Input:
          - 参数:
              - dataset_id (str, required)
              - document_id (str, required)
              - chunk_id (str, required)
              - patch (dict, required): 支持 content/important_keywords/questions/available
          - 依赖:
              - ragflow backend: `PUT /api/v1/datasets/{dataset_id}/documents/{document_id}/chunks/{chunk_id}`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 写入索引
          - 错误: RuntimeError（code != 0）
        """
        ds = str(dataset_id or "").strip()
        doc = str(document_id or "").strip()
        cid = str(chunk_id or "").strip()
        if not ds:
            raise RuntimeError("`dataset_id` is required")
        if not doc:
            raise RuntimeError("`document_id` is required")
        if not cid:
            raise RuntimeError("`chunk_id` is required")
        if not isinstance(patch, dict) or not patch:
            raise RuntimeError("`patch` must be a non-empty object")
        res = self._put(f"/datasets/{ds}/documents/{doc}/chunks/{cid}", json=patch)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="update_chunk")
        return data

    def delete_chunks_json(self, *, dataset_id: str, document_id: str, chunk_ids: list[str] | None) -> dict:
        """
        标题: 删除 chunks（Chunks delete）

        Input:
          - 参数:
              - dataset_id (str, required)
              - document_id (str, required)
              - chunk_ids (list[str]|None, optional): 若为空/None 则删除该文档全部 chunks（高危）
          - 依赖:
              - ragflow backend: `DELETE /api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`

        Output:
          - 返回: dict（ragflow 原始 JSON）
          - 副作用: 删除索引内容
          - 错误: RuntimeError（code != 0）

        Why:
          - chunk 级清理/修复需要，但同样应通过确认参数降低误操作风险。
        """
        ds = str(dataset_id or "").strip()
        doc = str(document_id or "").strip()
        if not ds:
            raise RuntimeError("`dataset_id` is required")
        if not doc:
            raise RuntimeError("`document_id` is required")
        payload = {}
        if chunk_ids:
            payload["chunk_ids"] = [str(i).strip() for i in chunk_ids if str(i).strip()]
        res = self._delete(f"/datasets/{ds}/documents/{doc}/chunks", json=payload)
        if res is None:
            raise RuntimeError("Cannot process this operation: missing api_key.")
        data = res.json()
        self._raise_for_ragflow_code(data, action="delete_chunks")
        return data

    def retrieval(
        self,
        dataset_ids,
        document_ids=None,
        question="",
        page=1,
        page_size=30,
        similarity_threshold=0.2,
        vector_similarity_weight=0.3,
        top_k=1024,
        rerank_id: str | None = None,
        keyword: bool = False,
        force_refresh: bool = False,
    ):
        if document_ids is None:
            document_ids = []
        
        # If no dataset_ids provided or empty list, get all available dataset IDs
        if not dataset_ids:
            dataset_ids = []
            try:
                datasets_json = self.list_datasets_json(page=1, page_size=1000)
                for item in datasets_json.get("data", []) or []:
                    if isinstance(item, dict) and item.get("id"):
                        dataset_ids.append(item["id"])
            except Exception:
                dataset_ids = []
        
        data_json = {
            "page": page,
            "page_size": page_size,
            "similarity_threshold": similarity_threshold,
            "vector_similarity_weight": vector_similarity_weight,
            "top_k": top_k,
            "rerank_id": rerank_id,
            "keyword": keyword,
            "question": question,
            "dataset_ids": dataset_ids,
            "document_ids": document_ids,
        }
        # Send a POST request to the backend service (using requests library as an example, actual implementation may vary)
        res = self._post("/retrieval", json=data_json)
        if not res:
            raise Exception([types.TextContent(type="text", text=res.get("Cannot process this operation."))])

        res = res.json()
        if res.get("code") == 0:
            data = res["data"]
            chunks = []

            # Cache document metadata and dataset information
            document_cache, dataset_cache = self._get_document_metadata_cache(dataset_ids, force_refresh=force_refresh)

            # Process chunks with enhanced field mapping including per-chunk metadata
            for chunk_data in data.get("chunks", []):
                enhanced_chunk = self._map_chunk_fields(chunk_data, dataset_cache, document_cache)
                chunks.append(enhanced_chunk)

            # Build structured response (no longer need response-level document_metadata)
            response = {
                "chunks": chunks,
                "pagination": {
                    "page": data.get("page", page),
                    "page_size": data.get("page_size", page_size),
                    "total_chunks": data.get("total", len(chunks)),
                    "total_pages": (data.get("total", len(chunks)) + page_size - 1) // page_size,
                },
                "query_info": {
                    "question": question,
                    "similarity_threshold": similarity_threshold,
                    "vector_weight": vector_similarity_weight,
                    "keyword_search": keyword,
                    "dataset_count": len(dataset_ids),
                },
            }

            return [types.TextContent(type="text", text=json.dumps(response, ensure_ascii=False))]

        raise Exception([types.TextContent(type="text", text=res.get("message"))])

    def _get_document_metadata_cache(self, dataset_ids, force_refresh=False):
        """Cache document metadata for all documents in the specified datasets"""
        document_cache = {}
        dataset_cache = {}

        try:
            for dataset_id in dataset_ids:
                dataset_meta = None if force_refresh else self._get_cached_dataset_metadata(dataset_id)
                if not dataset_meta:
                    # First get dataset info for name
                    dataset_res = self._get("/datasets", {"id": dataset_id, "page_size": 1})
                    if dataset_res and dataset_res.status_code == 200:
                        dataset_data = dataset_res.json()
                        if dataset_data.get("code") == 0 and dataset_data.get("data"):
                            dataset_info = dataset_data["data"][0]
                            dataset_meta = {"name": dataset_info.get("name", "Unknown"), "description": dataset_info.get("description", "")}
                            self._set_cached_dataset_metadata(dataset_id, dataset_meta)
                if dataset_meta:
                    dataset_cache[dataset_id] = dataset_meta

                docs = None if force_refresh else self._get_cached_document_metadata_by_dataset(dataset_id)
                if docs is None:
                    docs_res = self._get(f"/datasets/{dataset_id}/documents")
                    docs_data = docs_res.json()
                    if docs_data.get("code") == 0 and docs_data.get("data", {}).get("docs"):
                        doc_id_meta_list = []
                        docs = {}
                        for doc in docs_data["data"]["docs"]:
                            doc_id = doc.get("id")
                            if not doc_id:
                                continue
                            doc_meta = {
                                "document_id": doc_id,
                                "name": doc.get("name", ""),
                                "location": doc.get("location", ""),
                                "type": doc.get("type", ""),
                                "size": doc.get("size"),
                                "chunk_count": doc.get("chunk_count"),
                                # "chunk_method": doc.get("chunk_method", ""),
                                "create_date": doc.get("create_date", ""),
                                "update_date": doc.get("update_date", ""),
                                # "process_begin_at": doc.get("process_begin_at", ""),
                                # "process_duration": doc.get("process_duration"),
                                # "progress": doc.get("progress"),
                                # "progress_msg": doc.get("progress_msg", ""),
                                # "status": doc.get("status", ""),
                                # "run": doc.get("run", ""),
                                "token_count": doc.get("token_count"),
                                # "source_type": doc.get("source_type", ""),
                                "thumbnail": doc.get("thumbnail", ""),
                                "dataset_id": doc.get("dataset_id", dataset_id),
                                "meta_fields": doc.get("meta_fields", {}),
                                # "parser_config": doc.get("parser_config", {})
                            }
                            doc_id_meta_list.append((doc_id, doc_meta))
                            docs[doc_id] = doc_meta
                        self._set_cached_document_metadata_by_dataset(dataset_id, doc_id_meta_list)
                if docs:
                    document_cache.update(docs)

        except Exception:
            # Gracefully handle metadata cache failures
            pass

        return document_cache, dataset_cache

    def _map_chunk_fields(self, chunk_data, dataset_cache, document_cache):
        """Preserve all original API fields and add per-chunk document metadata"""
        # Start with ALL raw data from API (preserve everything like original version)
        mapped = dict(chunk_data)

        # Add dataset name enhancement
        dataset_id = chunk_data.get("dataset_id") or chunk_data.get("kb_id")
        if dataset_id and dataset_id in dataset_cache:
            mapped["dataset_name"] = dataset_cache[dataset_id]["name"]
        else:
            mapped["dataset_name"] = "Unknown"

        # Add document name convenience field
        mapped["document_name"] = chunk_data.get("document_keyword", "")

        # Add per-chunk document metadata
        document_id = chunk_data.get("document_id")
        if document_id and document_id in document_cache:
            mapped["document_metadata"] = document_cache[document_id]

        return mapped


class RAGFlowCtx:
    def __init__(self, connector: RAGFlowConnector):
        self.conn = connector


@asynccontextmanager
async def sse_lifespan(server: Server) -> AsyncIterator[dict]:
    ctx = RAGFlowCtx(RAGFlowConnector(base_url=BASE_URL))

    logging.info("Legacy SSE application started with StreamableHTTP session manager!")
    try:
        yield {"ragflow_ctx": ctx}
    finally:
        logging.info("Legacy SSE application shutting down...")


app = Server("ragflow-mcp-server", lifespan=sse_lifespan)


def with_api_key(required=True):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            ctx = app.request_context
            ragflow_ctx = ctx.lifespan_context.get("ragflow_ctx")
            if not ragflow_ctx:
                raise ValueError("Get RAGFlow Context failed")

            connector = ragflow_ctx.conn

            if MODE == LaunchMode.HOST:
                experimental = getattr(ctx.session._init_options.capabilities, "experimental", None)
                headers = experimental.get("headers", {}) if experimental else {}
                token = None

                # lower case here, because of Starlette conversion
                auth = headers.get("authorization", "")
                if auth.startswith("Bearer "):
                    token = auth.removeprefix("Bearer ").strip()
                elif "api_key" in headers:
                    token = headers["api_key"]

                if required and not token:
                    raise ValueError("RAGFlow API key or Bearer token is required.")

                connector.bind_api_key(token)
            else:
                connector.bind_api_key(HOST_API_KEY)

            return await func(*args, connector=connector, **kwargs)

        return wrapper

    return decorator


@app.list_tools()
@with_api_key(required=True)
async def list_tools(*, connector) -> list[types.Tool]:
    return [
        types.Tool(
            name="ragflow_create_dataset",
            description=(
                "Create a dataset (knowledge base). Returns a JSON string of the original RAGFlow response. "
                "Useful for automation and integration tests."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Dataset name (required)"},
                    "description": {"type": "string", "description": "Optional dataset description"},
                    "permission": {"type": "string", "description": "Optional permission: 'me' or 'team'"},
                    "chunk_method": {"type": "string", "description": "Optional chunk method (ragflow parser_id)"},
                    "embedding_model": {"type": "string", "description": "Optional embedding model name"},
                    "parser_config": {"type": "object", "description": "Optional parser config object"},
                    "avatar_base64": {"type": "string", "description": "Optional avatar (base64 string)"},
                },
                "required": ["name"],
            },
        ),
        types.Tool(
            name="ragflow_list_datasets",
            description=(
                "List datasets (knowledge bases) accessible by the current RAGFlow API key. "
                "Returns a JSON string of the original RAGFlow response (code/data/total/message)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {"type": "integer", "default": 1, "minimum": 1},
                    "page_size": {"type": "integer", "default": 30, "minimum": 1, "maximum": 1000},
                    "orderby": {"type": "string", "default": "create_time"},
                    "desc": {"type": "boolean", "default": True},
                    "id": {"type": "string", "description": "Optional dataset_id filter"},
                    "name": {"type": "string", "description": "Optional dataset name filter"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="ragflow_update_dataset",
            description="Update dataset properties. Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "patch": {"type": "object", "description": "Patch object to send to ragflow dataset update API (required)"},
                },
                "required": ["dataset_id", "patch"],
            },
        ),
        types.Tool(
            name="ragflow_list_documents",
            description=(
                "List documents within a dataset. Returns a JSON string of the original RAGFlow response "
                "(code/data/message). Use this to inspect available documents and their run status."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "page": {"type": "integer", "default": 1, "minimum": 1},
                    "page_size": {"type": "integer", "default": 30, "minimum": 1, "maximum": 1000},
                    "orderby": {"type": "string", "default": "create_time"},
                    "desc": {"type": "boolean", "default": True},
                    "keywords": {"type": "string", "default": ""},
                    "document_id": {"type": "string", "description": "Optional document id filter (maps to query arg 'id')"},
                    "name": {"type": "string", "description": "Optional document name filter"},
                    "run": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional run status filter, e.g. ['DONE'] or ['3']",
                    },
                    "suffix": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional file suffix filter, e.g. ['pdf','txt']",
                    },
                },
                "required": ["dataset_id"],
            },
        ),
        types.Tool(
            name="ragflow_update_document",
            description="Update a document within a dataset. Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_id": {"type": "string", "description": "Document ID (required)"},
                    "patch": {"type": "object", "description": "Patch object to send to ragflow document update API (required)"},
                },
                "required": ["dataset_id", "document_id", "patch"],
            },
        ),
        types.Tool(
            name="ragflow_upload_documents",
            description=(
                "Upload documents into a dataset (multipart). "
                "This tool is intended for trusted/self-host usage. "
                "Returns a JSON string of the original RAGFlow response."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional local file paths on the MCP server host (trusted environments only).",
                    },
                    "files_base64": {
                        "type": "array",
                        "description": "Optional inline base64 files (each item: {filename, content_base64}).",
                        "items": {
                            "type": "object",
                            "properties": {
                                "filename": {"type": "string"},
                                "content_base64": {"type": "string"},
                            },
                            "required": ["filename", "content_base64"],
                        },
                    },
                    "run": {
                        "type": "string",
                        "description": (
                            "Optional parse behavior. Accepted: '0'/'UNSTART' (default, do NOT auto-parse), "
                            "'1'/'RUNNING' (auto-start parsing), or other ragflow TaskStatus codes."
                        ),
                    },
                },
                "required": ["dataset_id"],
            },
        ),
        types.Tool(
            name="ragflow_parse_documents",
            description="Trigger parsing (chunking/indexing) for documents in a dataset. Returns JSON string.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Document IDs to parse (required, non-empty).",
                    },
                },
                "required": ["dataset_id", "document_ids"],
            },
        ),
        types.Tool(
            name="ragflow_stop_parsing_documents",
            description="Stop parsing for documents in a dataset. Returns JSON string.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Document IDs to stop parsing (required, non-empty).",
                    },
                },
                "required": ["dataset_id", "document_ids"],
            },
        ),
        types.Tool(
            name="ragflow_list_chunks",
            description="List chunks for a document. Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_id": {"type": "string", "description": "Document ID (required)"},
                    "page": {"type": "integer", "default": 1, "minimum": 1},
                    "page_size": {"type": "integer", "default": 30, "minimum": 1, "maximum": 1000},
                    "chunk_id": {"type": "string", "description": "Optional chunk id filter (maps to query arg 'id')"},
                    "keywords": {"type": "string", "description": "Optional keyword query (maps to 'keywords')"},
                },
                "required": ["dataset_id", "document_id"],
            },
        ),
        types.Tool(
            name="ragflow_add_chunk",
            description="Add a chunk to a document. Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_id": {"type": "string", "description": "Document ID (required)"},
                    "content": {"type": "string", "description": "Chunk content (required)"},
                    "important_keywords": {"type": "array", "items": {"type": "string"}},
                    "questions": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["dataset_id", "document_id", "content"],
            },
        ),
        types.Tool(
            name="ragflow_update_chunk",
            description="Update a chunk. Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_id": {"type": "string", "description": "Document ID (required)"},
                    "chunk_id": {"type": "string", "description": "Chunk ID (required)"},
                    "patch": {"type": "object", "description": "Patch object (supports content/important_keywords/questions/available)"},
                },
                "required": ["dataset_id", "document_id", "chunk_id", "patch"],
            },
        ),
        types.Tool(
            name="ragflow_delete_chunks",
            description=(
                "Delete chunks from a document. Destructive. "
                "Requires confirm='DELETE_CHUNKS' when deleting all chunks. Returns JSON string."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_id": {"type": "string", "description": "Document ID (required)"},
                    "chunk_ids": {"type": "array", "items": {"type": "string"}, "description": "Optional chunk IDs to delete"},
                    "confirm": {"type": "string", "description": "Required when chunk_ids is empty (delete all): must be 'DELETE_CHUNKS'"},
                },
                "required": ["dataset_id", "document_id"],
            },
        ),
        types.Tool(
            name="ragflow_download_document",
            description="Download a document as an embedded resource (base64 blob). Returns both a text summary and a resource block.",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_id": {"type": "string", "description": "Document ID (required)"},
                },
                "required": ["dataset_id", "document_id"],
            },
        ),
        types.Tool(
            name="ragflow_create_chat_assistant",
            description="Create a chat assistant (/api/v1/chats). Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "payload": {"type": "object", "description": "Chat assistant create payload (required). At minimum: {name: string}. Optional: dataset_ids, avatar, llm, prompt, ..."},
                },
                "required": ["payload"],
            },
        ),
        types.Tool(
            name="ragflow_list_chat_assistants",
            description="List chat assistants (/api/v1/chats). Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {"type": "integer", "default": 1, "minimum": 1},
                    "page_size": {"type": "integer", "default": 30, "minimum": 1, "maximum": 1000},
                    "orderby": {"type": "string", "default": "create_time"},
                    "desc": {"type": "boolean", "default": True},
                    "id": {"type": "string", "description": "Optional chat_id filter"},
                    "name": {"type": "string", "description": "Optional chat name filter"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="ragflow_update_chat_assistant",
            description="Update a chat assistant (/api/v1/chats/{chat_id}). Returns a JSON string of the original RAGFlow response.",
            inputSchema={
                "type": "object",
                "properties": {
                    "chat_id": {"type": "string", "description": "Chat assistant id (required)"},
                    "patch": {"type": "object", "description": "Patch object (required)"},
                },
                "required": ["chat_id", "patch"],
            },
        ),
        types.Tool(
            name="ragflow_delete_chat_assistants",
            description="Delete chat assistants (/api/v1/chats). Destructive; requires allow flag + confirm.",
            inputSchema={
                "type": "object",
                "properties": {
                    "chat_ids": {"type": "array", "items": {"type": "string"}, "description": "Chat assistant ids to delete (non-empty)."},
                    "confirm": {"type": "string", "description": "Must be 'DELETE_CHATS'."},
                },
                "required": ["chat_ids", "confirm"],
            },
        ),
        types.Tool(
            name="ragflow_create_session_with_chat_assistant",
            description="Create a session under a chat assistant (/api/v1/chats/{chat_id}/sessions). Returns JSON.",
            inputSchema={
                "type": "object",
                "properties": {
                    "chat_id": {"type": "string", "description": "Chat assistant id (required)"},
                    "payload": {"type": "object", "description": "Optional payload, e.g. {name, user_id}"},
                },
                "required": ["chat_id"],
            },
        ),
        types.Tool(
            name="ragflow_list_sessions_with_chat_assistant",
            description="List sessions under a chat assistant (/api/v1/chats/{chat_id}/sessions). Returns JSON.",
            inputSchema={
                "type": "object",
                "properties": {
                    "chat_id": {"type": "string", "description": "Chat assistant id (required)"},
                    "page": {"type": "integer", "default": 1, "minimum": 1},
                    "page_size": {"type": "integer", "default": 30, "minimum": 1, "maximum": 1000},
                    "orderby": {"type": "string", "default": "create_time"},
                    "desc": {"type": "boolean", "default": True},
                    "id": {"type": "string", "description": "Optional session id filter"},
                    "name": {"type": "string", "description": "Optional session name filter"},
                    "user_id": {"type": "string", "description": "Optional user_id filter"},
                },
                "required": ["chat_id"],
            },
        ),
        types.Tool(
            name="ragflow_update_session_with_chat_assistant",
            description="Update a session (/api/v1/chats/{chat_id}/sessions/{session_id}). Returns JSON.",
            inputSchema={
                "type": "object",
                "properties": {
                    "chat_id": {"type": "string", "description": "Chat assistant id (required)"},
                    "session_id": {"type": "string", "description": "Session id (required)"},
                    "patch": {"type": "object", "description": "Patch object (required)"},
                },
                "required": ["chat_id", "session_id", "patch"],
            },
        ),
        types.Tool(
            name="ragflow_delete_sessions_with_chat_assistant",
            description="Delete sessions under a chat assistant. Destructive; requires allow flag + confirm.",
            inputSchema={
                "type": "object",
                "properties": {
                    "chat_id": {"type": "string", "description": "Chat assistant id (required)"},
                    "session_ids": {"type": "array", "items": {"type": "string"}, "description": "Session ids to delete (non-empty)."},
                    "confirm": {"type": "string", "description": "Must be 'DELETE_SESSIONS'."},
                },
                "required": ["chat_id", "session_ids", "confirm"],
            },
        ),
        types.Tool(
            name="ragflow_sessions_ask",
            description=(
                "Ask a question over one or more datasets via /api/v1/sessions/ask (SSE). "
                "This tool aggregates SSE events and returns a single JSON response with the final answer."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "Question to ask (required), e.g. 'summarize the file'"},
                    "dataset_ids": {"type": "array", "items": {"type": "string"}, "description": "Dataset IDs (required, non-empty)"},
                },
                "required": ["question", "dataset_ids"],
            },
        ),
        # --- Web API (/v1/*) tools for ragflow/test/testcases/test_web_api ---
        types.Tool(
            name="ragflow_web_create_kb",
            description="Web API: POST /v1/kb/create. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "payload": {"type": "object", "description": "Body JSON (required), e.g. {name: string}"},
                },
                "required": ["authorization", "payload"],
            },
        ),
        types.Tool(
            name="ragflow_web_list_kbs",
            description="Web API: POST /v1/kb/list. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string"},
                    "params": {"type": "object", "description": "Optional query params, e.g. {page_size: 1000}"},
                    "payload": {"type": "object", "description": "Optional body JSON, default {}"},
                },
                "required": ["authorization"],
            },
        ),
        types.Tool(
            name="ragflow_web_update_kb",
            description="Web API: POST /v1/kb/update. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string"},
                    "payload": {"type": "object", "description": "Body JSON (required)"},
                },
                "required": ["authorization", "payload"],
            },
        ),
        types.Tool(
            name="ragflow_web_rm_kb",
            description="Web API: POST /v1/kb/rm (destructive). Requires allow flag + confirm. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string"},
                    "payload": {"type": "object", "description": "Body JSON (required), e.g. {kb_id: string}"},
                    "confirm": {"type": "string", "description": "Must be 'RM_KB'."},
                },
                "required": ["authorization", "payload", "confirm"],
            },
        ),
        types.Tool(
            name="ragflow_web_detail_kb",
            description="Web API: GET /v1/kb/detail. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string"},
                    "params": {"type": "object", "description": "Query params (required), e.g. {kb_id: string}"},
                },
                "required": ["authorization", "params"],
            },
        ),
        types.Tool(
            name="ragflow_web_upload_documents",
            description="Web API: POST /v1/document/upload (multipart). Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string"},
                    "payload": {"type": "object", "description": "Form fields (required), e.g. {kb_id: string}"},
                    "paths": {"type": "array", "items": {"type": "string"}, "description": "Local file paths (required)"},
                },
                "required": ["authorization", "payload", "paths"],
            },
        ),
        types.Tool(
            name="ragflow_web_list_documents",
            description="Web API: POST /v1/document/list. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {"authorization": {"type": "string"}, "params": {"type": "object"}, "payload": {"type": "object"}},
                "required": ["authorization"],
            },
        ),
        types.Tool(
            name="ragflow_web_rm_documents",
            description="Web API: POST /v1/document/rm (destructive). Requires allow flag + confirm. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}, "confirm": {"type": "string", "description": "Must be 'RM_DOCUMENTS'."}},
                "required": ["authorization", "payload", "confirm"],
            },
        ),
        types.Tool(
            name="ragflow_web_parse_documents",
            description="Web API: POST /v1/document/run. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}},
                "required": ["authorization", "payload"],
            },
        ),
        types.Tool(
            name="ragflow_web_add_chunk",
            description="Web API: POST /v1/chunk/create. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}}, "required": ["authorization", "payload"]},
        ),
        types.Tool(
            name="ragflow_web_list_chunks",
            description="Web API: POST /v1/chunk/list. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}}, "required": ["authorization", "payload"]},
        ),
        types.Tool(
            name="ragflow_web_update_chunk",
            description="Web API: POST /v1/chunk/set. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}}, "required": ["authorization", "payload"]},
        ),
        types.Tool(
            name="ragflow_web_delete_chunks",
            description="Web API: POST /v1/chunk/rm (destructive). Requires allow flag + confirm. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}, "confirm": {"type": "string", "description": "Must be 'DELETE_CHUNKS'."}}, "required": ["authorization", "payload", "confirm"]},
        ),
        types.Tool(
            name="ragflow_web_retrieval_test",
            description="Web API: POST /v1/chunk/retrieval_test. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}}, "required": ["authorization", "payload"]},
        ),
        types.Tool(
            name="ragflow_web_set_dialog",
            description="Web API: POST /v1/dialog/set. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}}, "required": ["authorization", "payload"]},
        ),
        types.Tool(
            name="ragflow_web_list_dialogs",
            description="Web API: GET /v1/dialog/list. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}}, "required": ["authorization"]},
        ),
        types.Tool(
            name="ragflow_web_get_dialog",
            description="Web API: GET /v1/dialog/get. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "params": {"type": "object"}}, "required": ["authorization", "params"]},
        ),
        types.Tool(
            name="ragflow_web_rm_dialog",
            description="Web API: POST /v1/dialog/rm (destructive). Requires allow flag + confirm. Requires raw Authorization header value.",
            inputSchema={"type": "object", "properties": {"authorization": {"type": "string"}, "payload": {"type": "object"}, "confirm": {"type": "string", "description": "Must be 'RM_DIALOG'."}}, "required": ["authorization", "payload", "confirm"]},
        ),
        types.Tool(
            name="ragflow_web_create_annotation",
            description="Web API: POST /v1/document/annotations. Create an annotation (type=highlight|comment). Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "payload": {
                        "type": "object",
                        "description": (
                            "Body JSON (required). Must include doc_id + type. "
                            "Example highlight: {doc_id, type:'highlight', text, color?, page?, positions?}. "
                            "Example comment: {doc_id, type:'comment', content, page?, positions?}."
                        ),
                    },
                },
                "required": ["authorization", "payload"],
            },
        ),
        types.Tool(
            name="ragflow_web_list_annotations",
            description="Web API: GET /v1/document/annotations. List annotations under a document. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "params": {"type": "object", "description": "Query params (required), at least {doc_id: string}. Optional {page, page_size}."},
                },
                "required": ["authorization", "params"],
            },
        ),
        types.Tool(
            name="ragflow_web_update_annotation",
            description="Web API: PUT /v1/document/annotations/{annotation_id}. Update an annotation. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "annotation_id": {"type": "string", "description": "Annotation id (required)"},
                    "payload": {"type": "object", "description": "Body JSON (required). Must include doc_id; other fields same as create."},
                },
                "required": ["authorization", "annotation_id", "payload"],
            },
        ),
        types.Tool(
            name="ragflow_web_delete_annotation",
            description="Web API: DELETE /v1/document/annotations/{annotation_id} (destructive). Requires allow flag + confirm. Delete an annotation. Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "annotation_id": {"type": "string", "description": "Annotation id (required)"},
                    "payload": {"type": "object", "description": "Body JSON (required). Must include doc_id."},
                    "confirm": {"type": "string", "description": "Must be 'DELETE_ANNOTATION'."},
                },
                "required": ["authorization", "annotation_id", "payload", "confirm"],
            },
        ),
        # Convenience tools (stronger contract for LLM calls)
        types.Tool(
            name="ragflow_web_create_highlight_annotation",
            description="Web API: POST /v1/document/annotations (type=highlight). Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "doc_id": {"type": "string", "description": "Document id (required)"},
                    "text": {"type": "string", "description": "Highlighted text (required)"},
                    "color": {"type": "string", "description": "Optional highlight color"},
                    "page": {"type": "integer", "description": "Optional page number"},
                    "positions": {
                        "type": "array",
                        "description": "Optional positions/ranges. Backend accepts list[list[int]] or list[object].",
                        "items": {},
                    },
                },
                "required": ["authorization", "doc_id", "text"],
            },
        ),
        types.Tool(
            name="ragflow_web_create_comment_annotation",
            description="Web API: POST /v1/document/annotations (type=comment). Requires raw Authorization header value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "authorization": {"type": "string", "description": "Authorization header value from /v1/user/login (required)"},
                    "doc_id": {"type": "string", "description": "Document id (required)"},
                    "content": {"type": "string", "description": "Comment content (required)"},
                    "page": {"type": "integer", "description": "Optional page number"},
                    "positions": {
                        "type": "array",
                        "description": "Optional positions/ranges. Backend accepts list[list[int]] or list[object].",
                        "items": {},
                    },
                },
                "required": ["authorization", "doc_id", "content"],
            },
        ),
        types.Tool(
            name="ragflow_delete_documents",
            description=(
                "Delete documents from a dataset. Destructive and disabled by default. "
                "Requires confirm='DELETE_DOCUMENTS' and server env RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "string", "description": "Dataset ID (required)"},
                    "document_ids": {"type": "array", "items": {"type": "string"}, "description": "Optional document IDs. If omitted/empty, deletes all docs in dataset (very dangerous)."},
                    "confirm": {"type": "string", "description": "Must be 'DELETE_DOCUMENTS'"},
                },
                "required": ["dataset_id", "confirm"],
            },
        ),
        types.Tool(
            name="ragflow_delete_datasets",
            description=(
                "Delete datasets. Destructive and disabled by default. "
                "Requires confirm='DELETE_DATASETS' and server env RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_ids": {"type": "array", "items": {"type": "string"}, "description": "Dataset IDs to delete (required, non-empty)"},
                    "confirm": {"type": "string", "description": "Must be 'DELETE_DATASETS'"},
                },
                "required": ["dataset_ids", "confirm"],
            },
        ),
        types.Tool(
            name="ragflow_retrieval",
            description=(
                "Retrieve relevant chunks from the RAGFlow retrieval API based on the question. "
                "You can optionally specify dataset_ids to search specific datasets, or omit dataset_ids to search ALL accessible datasets. "
                "Use `ragflow_list_datasets` to discover dataset IDs."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional array of dataset IDs to search. If not provided or empty, all datasets will be searched."
                    },
                    "document_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional array of document IDs to search within."
                    },
                    "question": {
                        "type": "string",
                        "description": "The question or query to search for."
                    },
                    "page": {
                        "type": "integer",
                        "description": "Page number for pagination",
                        "default": 1,
                        "minimum": 1,
                    },
                    "page_size": {
                        "type": "integer",
                        "description": "Number of results to return per page (default: 10, max recommended: 50 to avoid token limits)",
                        "default": 10,
                        "minimum": 1,
                        "maximum": 100,
                    },
                    "similarity_threshold": {
                        "type": "number",
                        "description": "Minimum similarity threshold for results",
                        "default": 0.2,
                        "minimum": 0.0,
                        "maximum": 1.0,
                    },
                    "vector_similarity_weight": {
                        "type": "number",
                        "description": "Weight for vector similarity vs term similarity",
                        "default": 0.3,
                        "minimum": 0.0,
                        "maximum": 1.0,
                    },
                    "keyword": {
                        "type": "boolean",
                        "description": "Enable keyword-based search",
                        "default": False,
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Maximum results to consider before ranking",
                        "default": 1024,
                        "minimum": 1,
                        "maximum": 1024,
                    },
                    "rerank_id": {
                        "type": "string",
                        "description": "Optional reranking model identifier",
                    },
                    "force_refresh": {
                        "type": "boolean",
                        "description": "Set to true only if fresh dataset and document metadata is explicitly required. Otherwise, cached metadata is used (default: false).",
                        "default": False,
                    },
                },
                "required": ["question"],
            },
        ),
    ]


@app.call_tool()
@with_api_key(required=True)
async def call_tool(name: str, arguments: dict, *, connector) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    if name == "ragflow_create_dataset":
        payload = connector.create_dataset_json(
            name=str(arguments.get("name", "")).strip(),
            description=(str(arguments.get("description")) if arguments.get("description") is not None else None),
            permission=(str(arguments.get("permission")).strip() if arguments.get("permission") else None),
            chunk_method=(str(arguments.get("chunk_method")).strip() if arguments.get("chunk_method") else None),
            embedding_model=(str(arguments.get("embedding_model")).strip() if arguments.get("embedding_model") else None),
            parser_config=(arguments.get("parser_config") if isinstance(arguments.get("parser_config"), dict) else None),
            avatar_base64=(str(arguments.get("avatar_base64")).strip() if arguments.get("avatar_base64") else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_list_datasets":
        payload = connector.list_datasets_json(
            page=int(arguments.get("page", 1)),
            page_size=int(arguments.get("page_size", 30)),
            orderby=str(arguments.get("orderby", "create_time")),
            desc=bool(arguments.get("desc", True)),
            id=(str(arguments.get("id")).strip() if arguments.get("id") else None),
            name=(str(arguments.get("name")).strip() if arguments.get("name") else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_update_dataset":
        payload = connector.update_dataset_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            patch=(arguments.get("patch") if isinstance(arguments.get("patch"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_list_documents":
        payload = connector.list_documents_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            page=int(arguments.get("page", 1)),
            page_size=int(arguments.get("page_size", 30)),
            orderby=str(arguments.get("orderby", "create_time")),
            desc=bool(arguments.get("desc", True)),
            keywords=str(arguments.get("keywords", "") or ""),
            document_id=(str(arguments.get("document_id")).strip() if arguments.get("document_id") else None),
            name=(str(arguments.get("name")).strip() if arguments.get("name") else None),
            run=(arguments.get("run") if isinstance(arguments.get("run"), list) else None),
            suffix=(arguments.get("suffix") if isinstance(arguments.get("suffix"), list) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_update_document":
        payload = connector.update_document_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_id=str(arguments.get("document_id", "")).strip(),
            patch=(arguments.get("patch") if isinstance(arguments.get("patch"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_upload_documents":
        payload = connector.upload_documents_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            paths=(arguments.get("paths") if isinstance(arguments.get("paths"), list) else None),
            files_base64=(arguments.get("files_base64") if isinstance(arguments.get("files_base64"), list) else None),
            run=(str(arguments.get("run")).strip() if arguments.get("run") else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_parse_documents":
        payload = connector.parse_documents_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_ids=(arguments.get("document_ids") if isinstance(arguments.get("document_ids"), list) else []),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_stop_parsing_documents":
        payload = connector.stop_parsing_documents_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_ids=(arguments.get("document_ids") if isinstance(arguments.get("document_ids"), list) else []),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_list_chunks":
        payload = connector.list_chunks_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_id=str(arguments.get("document_id", "")).strip(),
            page=int(arguments.get("page", 1)),
            page_size=int(arguments.get("page_size", 30)),
            chunk_id=(str(arguments.get("chunk_id")).strip() if arguments.get("chunk_id") else None),
            keywords=(str(arguments.get("keywords")).strip() if arguments.get("keywords") else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_add_chunk":
        payload = connector.add_chunk_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_id=str(arguments.get("document_id", "")).strip(),
            content=str(arguments.get("content", "")).strip(),
            important_keywords=(arguments.get("important_keywords") if isinstance(arguments.get("important_keywords"), list) else None),
            questions=(arguments.get("questions") if isinstance(arguments.get("questions"), list) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_update_chunk":
        payload = connector.update_chunk_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_id=str(arguments.get("document_id", "")).strip(),
            chunk_id=str(arguments.get("chunk_id", "")).strip(),
            patch=(arguments.get("patch") if isinstance(arguments.get("patch"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_delete_chunks":
        _require_destructive(name, arguments)
        chunk_ids = arguments.get("chunk_ids")
        if chunk_ids is not None and not isinstance(chunk_ids, list):
            chunk_ids = None
        payload = connector.delete_chunks_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_id=str(arguments.get("document_id", "")).strip(),
            chunk_ids=(chunk_ids if isinstance(chunk_ids, list) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_download_document":
        blob, filename = connector.download_document_blob(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_id=str(arguments.get("document_id", "")).strip(),
        )
        b64 = base64.b64encode(blob).decode("utf-8")
        dsid = str(arguments.get("dataset_id", "")).strip()
        docid = str(arguments.get("document_id", "")).strip()
        # MCP ResourceContents requires a URI. Use a stable synthetic URI (not necessarily resolvable).
        uri = f"ragflow://dataset/{dsid}/document/{docid}"
        return [
            types.TextContent(type="text", text=json.dumps({"filename": filename, "bytes": len(blob)}, ensure_ascii=False)),
            types.EmbeddedResource(
                type="resource",
                resource=types.BlobResourceContents(uri=uri, mimeType="application/octet-stream", blob=b64),
                meta={"filename": filename},
            ),
        ]

    if name == "ragflow_create_chat_assistant":
        payload = connector.create_chat_assistant_json(
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_list_chat_assistants":
        payload = connector.list_chat_assistants_json(
            page=int(arguments.get("page", 1)),
            page_size=int(arguments.get("page_size", 30)),
            orderby=str(arguments.get("orderby", "create_time")),
            desc=bool(arguments.get("desc", True)),
            id=(str(arguments.get("id")).strip() if arguments.get("id") else None),
            name=(str(arguments.get("name")).strip() if arguments.get("name") else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_update_chat_assistant":
        payload = connector.update_chat_assistant_json(
            chat_id=str(arguments.get("chat_id", "")).strip(),
            patch=(arguments.get("patch") if isinstance(arguments.get("patch"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_delete_chat_assistants":
        _require_destructive(name, arguments)
        chat_ids = arguments.get("chat_ids")
        if chat_ids is not None and not isinstance(chat_ids, list):
            chat_ids = None
        payload = connector.delete_chat_assistants_json(chat_ids=(chat_ids if isinstance(chat_ids, list) else None))
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_create_session_with_chat_assistant":
        payload = connector.create_session_with_chat_assistant_json(
            chat_id=str(arguments.get("chat_id", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_list_sessions_with_chat_assistant":
        payload = connector.list_sessions_with_chat_assistant_json(
            chat_id=str(arguments.get("chat_id", "")).strip(),
            page=int(arguments.get("page", 1)),
            page_size=int(arguments.get("page_size", 30)),
            orderby=str(arguments.get("orderby", "create_time")),
            desc=bool(arguments.get("desc", True)),
            id=(str(arguments.get("id")).strip() if arguments.get("id") else None),
            name=(str(arguments.get("name")).strip() if arguments.get("name") else None),
            user_id=(str(arguments.get("user_id")).strip() if arguments.get("user_id") else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_update_session_with_chat_assistant":
        payload = connector.update_session_with_chat_assistant_json(
            chat_id=str(arguments.get("chat_id", "")).strip(),
            session_id=str(arguments.get("session_id", "")).strip(),
            patch=(arguments.get("patch") if isinstance(arguments.get("patch"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_delete_sessions_with_chat_assistant":
        _require_destructive(name, arguments)
        session_ids = arguments.get("session_ids")
        if session_ids is not None and not isinstance(session_ids, list):
            session_ids = None
        payload = connector.delete_sessions_with_chat_assistant_json(
            chat_id=str(arguments.get("chat_id", "")).strip(),
            session_ids=(session_ids if isinstance(session_ids, list) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_sessions_ask":
        payload = connector.sessions_ask_json(
            question=str(arguments.get("question", "")).strip(),
            dataset_ids=(arguments.get("dataset_ids") if isinstance(arguments.get("dataset_ids"), list) else []),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    # --- Web API (/v1/*) tools ---
    if name == "ragflow_web_create_kb":
        payload = connector.web_create_kb_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_list_kbs":
        payload = connector.web_list_kbs_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            params=(arguments.get("params") if isinstance(arguments.get("params"), dict) else None),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_update_kb":
        payload = connector.web_update_kb_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_rm_kb":
        _require_destructive(name, arguments)
        payload = connector.web_rm_kb_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_detail_kb":
        payload = connector.web_detail_kb_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            params=(arguments.get("params") if isinstance(arguments.get("params"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_upload_documents":
        payload = connector.web_upload_documents_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
            paths=(arguments.get("paths") if isinstance(arguments.get("paths"), list) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_list_documents":
        payload = connector.web_list_documents_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            params=(arguments.get("params") if isinstance(arguments.get("params"), dict) else None),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_rm_documents":
        _require_destructive(name, arguments)
        payload = connector.web_rm_documents_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_parse_documents":
        payload = connector.web_parse_documents_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_add_chunk":
        payload = connector.web_add_chunk_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_list_chunks":
        payload = connector.web_list_chunks_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_update_chunk":
        payload = connector.web_update_chunk_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_delete_chunks":
        _require_destructive(name, arguments)
        payload = connector.web_delete_chunks_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_retrieval_test":
        payload = connector.web_retrieval_test_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_set_dialog":
        payload = connector.web_set_dialog_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_list_dialogs":
        payload = connector.web_list_dialogs_json(
            authorization=str(arguments.get("authorization", "")).strip(),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_get_dialog":
        payload = connector.web_get_dialog_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            params=(arguments.get("params") if isinstance(arguments.get("params"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_rm_dialog":
        _require_destructive(name, arguments)
        payload = connector.web_rm_dialog_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_create_annotation":
        payload = connector.web_create_annotation_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_create_highlight_annotation":
        doc_id = str(arguments.get("doc_id", "")).strip()
        text = str(arguments.get("text", "")).strip()
        if not doc_id:
            raise ValueError("`doc_id` is required")
        if not text:
            raise ValueError("`text` is required")
        payload = {"doc_id": doc_id, "type": "highlight", "text": text}

        color = str(arguments.get("color", "")).strip()
        if color:
            payload["color"] = color

        page = arguments.get("page", None)
        if page is not None:
            payload["page"] = page

        positions = arguments.get("positions", None)
        if isinstance(positions, list):
            payload["positions"] = positions

        payload = connector.web_create_annotation_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=payload,
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_create_comment_annotation":
        doc_id = str(arguments.get("doc_id", "")).strip()
        content = str(arguments.get("content", "")).strip()
        if not doc_id:
            raise ValueError("`doc_id` is required")
        if not content:
            raise ValueError("`content` is required")
        payload = {"doc_id": doc_id, "type": "comment", "content": content}

        page = arguments.get("page", None)
        if page is not None:
            payload["page"] = page

        positions = arguments.get("positions", None)
        if isinstance(positions, list):
            payload["positions"] = positions

        payload = connector.web_create_annotation_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            payload=payload,
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_list_annotations":
        payload = connector.web_list_annotations_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            params=(arguments.get("params") if isinstance(arguments.get("params"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_update_annotation":
        payload = connector.web_update_annotation_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            annotation_id=str(arguments.get("annotation_id", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_web_delete_annotation":
        _require_destructive(name, arguments)
        payload = connector.web_delete_annotation_json(
            authorization=str(arguments.get("authorization", "")).strip(),
            annotation_id=str(arguments.get("annotation_id", "")).strip(),
            payload=(arguments.get("payload") if isinstance(arguments.get("payload"), dict) else {}),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_delete_documents":
        _require_destructive(name, arguments)
        doc_ids = arguments.get("document_ids")
        if doc_ids is not None and not isinstance(doc_ids, list):
            doc_ids = None
        payload = connector.delete_documents_json(
            dataset_id=str(arguments.get("dataset_id", "")).strip(),
            document_ids=(doc_ids if isinstance(doc_ids, list) else None),
        )
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_delete_datasets":
        _require_destructive(name, arguments)
        ds_ids = arguments.get("dataset_ids") if isinstance(arguments.get("dataset_ids"), list) else []
        payload = connector.delete_datasets_json(dataset_ids=ds_ids)
        return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]

    if name == "ragflow_retrieval":
        document_ids = arguments.get("document_ids", [])
        dataset_ids = arguments.get("dataset_ids", [])
        question = arguments.get("question", "")
        page = arguments.get("page", 1)
        page_size = arguments.get("page_size", 10)
        similarity_threshold = arguments.get("similarity_threshold", 0.2)
        vector_similarity_weight = arguments.get("vector_similarity_weight", 0.3)
        keyword = arguments.get("keyword", False)
        top_k = arguments.get("top_k", 1024)
        rerank_id = arguments.get("rerank_id")
        force_refresh = arguments.get("force_refresh", False)

        # If no dataset_ids provided or empty list, get all available dataset IDs.
        # Also perform a fail-fast readiness check: dataset must have parsed chunks (chunk_count > 0)
        # to avoid backend TypeError noise when embedding or chunk store is not ready.
        if not dataset_ids:
            dataset_ids = []
            datasets_json = connector.list_datasets_json(page=1, page_size=1000)
            for item in datasets_json.get("data", []) or []:
                if isinstance(item, dict) and item.get("id"):
                    dataset_ids.append(item["id"])

        # Readiness preflight
        ready_ids: list[str] = []
        not_ready: list[str] = []
        for dsid in [str(x).strip() for x in (dataset_ids or []) if str(x).strip()]:
            ds = connector.get_dataset_summary_by_id(dataset_id=dsid)
            chunk_count = 0
            if isinstance(ds, dict):
                try:
                    chunk_count = int(ds.get("chunk_count") or 0)
                except Exception:
                    chunk_count = 0
            if chunk_count > 0:
                ready_ids.append(dsid)
            else:
                not_ready.append(dsid)

        if not ready_ids:
            raise ValueError(
                "No dataset has parsed chunks (chunk_count=0). "
                "Run `ragflow_parse_documents` and ensure the embedding model is configured/working, "
                "then retry retrieval. "
                f"dataset_ids_checked={not_ready[:10]}"
            )
        dataset_ids = ready_ids
        
        return connector.retrieval(
            dataset_ids=dataset_ids,
            document_ids=document_ids,
            question=question,
            page=page,
            page_size=page_size,
            similarity_threshold=similarity_threshold,
            vector_similarity_weight=vector_similarity_weight,
            keyword=keyword,
            top_k=top_k,
            rerank_id=rerank_id,
            force_refresh=force_refresh,
        )
    raise ValueError(f"Tool not found: {name}")


def create_starlette_app():
    routes = []
    middleware = None
    if MODE == LaunchMode.HOST:
        from starlette.types import ASGIApp, Receive, Scope, Send

        class AuthMiddleware:
            def __init__(self, app: ASGIApp):
                self.app = app

            async def __call__(self, scope: Scope, receive: Receive, send: Send):
                if scope["type"] != "http":
                    await self.app(scope, receive, send)
                    return

                path = scope["path"]
                if path.startswith("/messages/") or path.startswith("/sse") or path.startswith("/mcp"):
                    headers = dict(scope["headers"])
                    token = None
                    auth_header = headers.get(b"authorization")
                    if auth_header and auth_header.startswith(b"Bearer "):
                        token = auth_header.removeprefix(b"Bearer ").strip()
                    elif b"api_key" in headers:
                        token = headers[b"api_key"]

                    if not token:
                        response = JSONResponse({"error": "Missing or invalid authorization header"}, status_code=401)
                        await response(scope, receive, send)
                        return

                await self.app(scope, receive, send)

        middleware = [Middleware(AuthMiddleware)]

    # Add SSE routes if enabled
    if TRANSPORT_SSE_ENABLED:
        from mcp.server.sse import SseServerTransport

        sse = SseServerTransport("/messages/")

        async def handle_sse(request):
            async with sse.connect_sse(request.scope, request.receive, request._send) as streams:
                await app.run(streams[0], streams[1], app.create_initialization_options(experimental_capabilities={"headers": dict(request.headers)}))
            return Response()

        routes.extend(
            [
                Route("/sse", endpoint=handle_sse, methods=["GET"]),
                Mount("/messages/", app=sse.handle_post_message),
            ]
        )

    # Add streamable HTTP route if enabled
    streamablehttp_lifespan = None
    if TRANSPORT_STREAMABLE_HTTP_ENABLED:
        from starlette.types import Receive, Scope, Send

        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

        session_manager = StreamableHTTPSessionManager(
            app=app,
            event_store=None,
            json_response=JSON_RESPONSE,
            stateless=True,
        )

        async def handle_streamable_http(scope: Scope, receive: Receive, send: Send) -> None:
            await session_manager.handle_request(scope, receive, send)

        @asynccontextmanager
        async def streamablehttp_lifespan(app: Starlette) -> AsyncIterator[None]:
            async with session_manager.run():
                logging.info("StreamableHTTP application started with StreamableHTTP session manager!")
                try:
                    yield
                finally:
                    logging.info("StreamableHTTP application shutting down...")

        routes.append(Mount("/mcp", app=handle_streamable_http))

    return Starlette(
        debug=_env_bool("MCP_DEBUG", False),
        routes=routes,
        middleware=middleware,
        lifespan=streamablehttp_lifespan,
    )


@click.command()
@click.option("--base-url", type=str, default="http://127.0.0.1:9380", help="API base URL for RAGFlow backend")
@click.option("--host", type=str, default="127.0.0.1", help="Host to bind the RAGFlow MCP server")
@click.option("--port", type=int, default=9382, help="Port to bind the RAGFlow MCP server")
@click.option(
    "--mode",
    type=click.Choice(["self-host", "host"]),
    default="self-host",
    help=("Launch mode:\n  self-host: run MCP for a single tenant (requires --api-key)\n  host: multi-tenant mode, users must provide Authorization headers"),
)
@click.option("--api-key", type=str, default="", help="API key to use when in self-host mode")
@click.option(
    "--transport-sse-enabled/--no-transport-sse-enabled",
    default=True,
    help="Enable or disable legacy SSE transport mode (default: enabled)",
)
@click.option(
    "--transport-streamable-http-enabled/--no-transport-streamable-http-enabled",
    default=True,
    help="Enable or disable streamable-http transport mode (default: enabled)",
)
@click.option(
    "--json-response/--no-json-response",
    default=True,
    help="Enable or disable JSON response mode for streamable-http (default: enabled)",
)
def main(base_url, host, port, mode, api_key, transport_sse_enabled, transport_streamable_http_enabled, json_response):
    import os

    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()

    def parse_bool_flag(key: str, default: bool) -> bool:
        val = os.environ.get(key, str(default))
        return str(val).strip().lower() in ("1", "true", "yes", "on")

    global BASE_URL, HOST, PORT, MODE, HOST_API_KEY, TRANSPORT_SSE_ENABLED, TRANSPORT_STREAMABLE_HTTP_ENABLED, JSON_RESPONSE, ALLOW_DESTRUCTIVE_TOOLS
    BASE_URL = os.environ.get("RAGFLOW_MCP_BASE_URL", base_url)
    HOST = os.environ.get("RAGFLOW_MCP_HOST", host)
    PORT = os.environ.get("RAGFLOW_MCP_PORT", str(port))
    MODE = os.environ.get("RAGFLOW_MCP_LAUNCH_MODE", mode)
    HOST_API_KEY = os.environ.get("RAGFLOW_MCP_HOST_API_KEY", api_key)
    TRANSPORT_SSE_ENABLED = parse_bool_flag("RAGFLOW_MCP_TRANSPORT_SSE_ENABLED", transport_sse_enabled)
    TRANSPORT_STREAMABLE_HTTP_ENABLED = parse_bool_flag("RAGFLOW_MCP_TRANSPORT_STREAMABLE_ENABLED", transport_streamable_http_enabled)
    JSON_RESPONSE = parse_bool_flag("RAGFLOW_MCP_JSON_RESPONSE", json_response)
    ALLOW_DESTRUCTIVE_TOOLS = parse_bool_flag("RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS", False)

    if MODE == LaunchMode.SELF_HOST and not HOST_API_KEY:
        raise click.UsageError("--api-key is required when --mode is 'self-host'")

    if TRANSPORT_STREAMABLE_HTTP_ENABLED and MODE == LaunchMode.HOST:
        raise click.UsageError("The --host mode is not supported with streamable-http transport yet.")

    if not TRANSPORT_STREAMABLE_HTTP_ENABLED and JSON_RESPONSE:
        JSON_RESPONSE = False

    print(
        r"""
__  __  ____ ____       ____  _____ ______     _______ ____
|  \/  |/ ___|  _ \     / ___|| ____|  _ \ \   / / ____|  _ \
| |\/| | |   | |_) |    \___ \|  _| | |_) \ \ / /|  _| | |_) |
| |  | | |___|  __/      ___) | |___|  _ < \ V / | |___|  _ <
|_|  |_|\____|_|        |____/|_____|_| \_\ \_/  |_____|_| \_\
        """,
        flush=True,
    )
    print(f"MCP launch mode: {MODE}", flush=True)
    print(f"MCP host: {HOST}", flush=True)
    print(f"MCP port: {PORT}", flush=True)
    print(f"MCP base_url: {BASE_URL}", flush=True)
    print(f"MCP destructive tools enabled: {'yes' if ALLOW_DESTRUCTIVE_TOOLS else 'no'}", flush=True)

    if not any([TRANSPORT_SSE_ENABLED, TRANSPORT_STREAMABLE_HTTP_ENABLED]):
        print("At least one transport should be enabled, enable streamable-http automatically", flush=True)
        TRANSPORT_STREAMABLE_HTTP_ENABLED = True

    if TRANSPORT_SSE_ENABLED:
        print("SSE transport enabled: yes", flush=True)
        print("SSE endpoint available at /sse", flush=True)
    else:
        print("SSE transport enabled: no", flush=True)

    if TRANSPORT_STREAMABLE_HTTP_ENABLED:
        print("Streamable HTTP transport enabled: yes", flush=True)
        print("Streamable HTTP endpoint available at /mcp", flush=True)
        if JSON_RESPONSE:
            print("Streamable HTTP mode: JSON response enabled", flush=True)
        else:
            print("Streamable HTTP mode: SSE over HTTP enabled", flush=True)
    else:
        print("Streamable HTTP transport enabled: no", flush=True)
        if JSON_RESPONSE:
            print("Warning: --json-response ignored because streamable transport is disabled.", flush=True)

    uvicorn.run(
        create_starlette_app(),
        host=HOST,
        port=int(PORT),
    )


if __name__ == "__main__":
    """
    Launch examples:

    1. Self-host mode with both SSE and Streamable HTTP (in JSON response mode) enabled (default):
        uv run mcp/server/server.py --host=127.0.0.1 --port=9382 \
            --base-url=http://127.0.0.1:9380 \
            --mode=self-host --api-key=ragflow-xxxxx

    2. Host mode (multi-tenant, self-host only, clients must provide Authorization headers):
        uv run mcp/server/server.py --host=127.0.0.1 --port=9382 \
            --base-url=http://127.0.0.1:9380 \
            --mode=host

    3. Disable legacy SSE (only streamable HTTP will be active):
        uv run mcp/server/server.py --no-transport-sse-enabled \
            --mode=self-host --api-key=ragflow-xxxxx

    4. Disable streamable HTTP (only legacy SSE will be active):
        uv run mcp/server/server.py --no-transport-streamable-http-enabled \
            --mode=self-host --api-key=ragflow-xxxxx

    5. Use streamable HTTP with SSE-style events (disable JSON response):
        uv run mcp/server/server.py --transport-streamable-http-enabled --no-json-response \
            --mode=self-host --api-key=ragflow-xxxxx

    6. Disable both transports (for testing):
        uv run mcp/server/server.py --no-transport-sse-enabled --no-transport-streamable-http-enabled \
            --mode=self-host --api-key=ragflow-xxxxx
    """
    main()
