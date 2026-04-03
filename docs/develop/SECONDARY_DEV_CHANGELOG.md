# 二次开发工程日志（Secondary Development Changelog）

> **基准版本 / Upstream Base Version**: RAGFlow `v0.21.1`  
> **上游 commit SHA**: `de24e74b4c90ec154965c1bc7dc7a0fe79e669a1`  
> **上游 tag**: `infiniflow/ragflow:v0.21.1`（2025-10-23 发布）  
> **本仓库**: `frankji-groundcontrol/agents_memory`  
> **工程日志建立日期**: 2026-04-03  
> **用途**: 记录与上游 RAGFlow v0.21.1 的全部差异，供后续版本同步（升级到新 RAGFlow release）时使用

---

## 目录

1. [新增模块（纯二次开发，上游无此内容）](#1-新增模块)
2. [修改的上游文件](#2-修改的上游文件)
3. [删除的上游文件](#3-删除的上游文件)
4. [新增文档体系](#4-新增文档体系)
5. [同步升级指南](#5-同步升级指南)

---

## 1. 新增模块

以下模块/目录在上游 RAGFlow v0.21.1 中**不存在**，全部是本项目自研添加。

### 1.1 `langchain_agent/` — LangChain/LangGraph 多智能体服务

**目的**: 在 RAGFlow MCP 之上构建完整的多智能体编排系统，带 Supabase 持久化记忆。

**主要文件**:

| 文件 | 说明 |
|------|------|
| `agent_graph.py` | 基础 LangGraph 图定义 |
| `enhanced_agent_graph.py` | 扩展图（带缓存、多阶段节点） |
| `enhanced_agent_runner.py` | Agent 运行入口（含重试、缓存） |
| `agent_nodes.py` | 图节点实现 |
| `agent_state.py` | 共享 State schema |
| `agent_tools.py` | 工具定义（含 RAGFlow MCP 调用） |
| `ragflow_mcp.py` | 对 RAGFlow MCP server 的客户端封装 |
| `supabase_memory.py` | Supabase RLS 记忆后端（长期记忆） |
| `supabase_chat_history.py` | Supabase 聊天历史持久化 |
| `checkpointer.py` | LangGraph Postgres checkpointer（短期记忆） |
| `cache_nodes.py` / `cache_sync.py` | 向量缓存节点与同步逻辑 |
| `vector_cache.py` / `vector_cache_v2.py` | 向量缓存实现（v1/v2） |
| `optimization_team.py` | 多智能体优化团队编排 |
| `plan_review_system.py` | 计划-审阅协作系统 |
| `config.py` | 配置管理（Pydantic settings） |
| `api.py` | FastAPI 服务入口 |
| `__main__.py` | CLI 入口 |
| `agents/` | 角色专属 agent（agent_engineer, backend_engineer, frontend_engineer, qa_engineer）的 context/guidelines/skills |
| `docs/` | Phase 完成报告 |
| `benchmarks/` | 性能基准测试 |
| `tests/` | 单元与集成测试 |

**依赖**: LangChain, LangGraph, Supabase, OpenRouter  
**环境**: `langchain_agent/.env`（见 `.env.example`）

**升级注意**: 这是完全独立的模块，不与 RAGFlow 内部代码耦合（通过 MCP HTTP 接口调用 RAGFlow）。升级 RAGFlow 时无需修改本模块。

---

### 1.2 `knowledge/frontend-vue/` — Vue 3 知识库前端

**目的**: 用 Vue 3 + Vite 重写原 RAGFlow 的 Next.js 知识库前端，支持多知识库对话、文档管理。

**主要文件**:

| 文件/目录 | 说明 |
|-----------|------|
| `src/App.vue` | 根组件 |
| `src/components/ChatSidebar.vue` | 对话侧栏（知识库选择、历史） |
| `src/components/DocumentViewer.vue` | 文档预览组件 |
| `src/views/` | 页面视图（Login, KBList, Chat 等） |
| `src/lib/api/` | API 层（对接 RAGFlow `/v1/*` 接口） |
| `src/router/index.ts` | Vue Router 路由（含 auth guard） |
| `vite.config.ts` | Vite 配置（含 `/v1/*` 代理） |
| `package.json` | pnpm 依赖 |

**运行**: `cd knowledge/frontend-vue && pnpm install && pnpm dev`（端口 3001）

**升级注意**: 前端直接调用 RAGFlow `/v1/*` REST API。若上游 API 接口路径或参数变化，需同步更新 `src/lib/api/` 下对应文件。

---

### 1.3 `mcp_test/` — MCP 集成测试产物

**目的**: 记录 MCP 工具矩阵与集成测试结果（含工具列表、参数、成功率等）。

**内容**: 各日期的 JSON + Markdown 测试报告，以及指向最新报告的符号链接。

**升级注意**: 每次升级 RAGFlow MCP server 后需重新运行工具矩阵测试，更新此目录。

---

### 1.4 `mcp/client/integration_test.py` 和 `mcp/client/tool_matrix_test.py`

**目的**: 在上游 `mcp/client/` 下新增了 MCP 工具矩阵测试脚本和集成测试脚本。

**位置**: `mcp/client/` (放在上游 mcp 目录下，但文件本身为二次开发新增)

---

### 1.5 `supabase-project/` — Supabase 自托管配置

**目的**: 提供完整的 Supabase 自托管 Docker Compose 配置，用于本项目的持久化记忆后端。

**主要文件**:

| 文件 | 说明 |
|------|------|
| `docker-compose.yml` | 标准 Supabase 栈 |
| `docker-compose.s3.yml` | S3 存储变体 |
| `dev/docker-compose.dev.yml` | 开发环境配置 |
| `dev/data.sql` | 初始化数据脚本 |
| `reset.sh` | 环境重置脚本 |
| `versions.md` / `CHANGELOG.md` | 版本记录 |
| `.env.example` | 环境变量模板 |

---

### 1.6 `test/` — 自研测试套件

**目的**: 补充超时行为测试、GPU/CPU 诊断等上游测试中不涵盖的内容。

**主要目录**:

- `test/archive/` — 历史诊断报告与调试脚本
- 其余文件为运行时行为对比测试

---

### 1.7 `infra/` — 基础设施工具层

**目的**: 将分散在 `api/utils/` 中的工具函数提取为独立模块，供多个顶层包复用（解决循环依赖）。

| 文件 | 原来位置 | 说明 |
|------|---------|------|
| `infra/paths.py` | `api/utils/file_utils.py` | `get_project_base_directory()` 等路径工具 |
| `infra/hashes.py` | `api/utils/__init__.py` | `hash_str2int()` |
| `infra/ids.py` | `api/utils/__init__.py` | `get_uuid()` |
| `infra/timing.py` | `api/utils/api_utils.py` | `timeout` 上下文管理器 |
| `infra/__init__.py` | — | 包初始化 |
| `infra/import-linter.cfg` | — | import-linter 配置（备用） |

**升级注意**: 上游 `api/utils/` 若有同名函数修改，需同步更新 `infra/` 对应实现，并检查所有引用这些函数的上游文件（已在 `agent/`, `rag/`, `api/` 中做了 import 替换，见第 2 节）。

---

### 1.8 `common/` — 公共工具

| 文件 | 说明 |
|------|------|
| `common/float_utils.py` | 浮点数工具函数 |
| `common/string_utils.py` | 字符串工具函数 |
| `common/time_utils.py` | 时间工具函数 |

---

### 1.9 `core/` — 核心枚举

| 文件 | 说明 |
|------|------|
| `core/enums.py` | 全局枚举定义 |

---

### 1.10 `agentic_reasoning/` — 深度推理工具

| 文件 | 说明 |
|------|------|
| `agentic_reasoning/deep_research.py` | 深度研究流程实现 |
| `agentic_reasoning/prompts.py` | 深度研究提示词 |

---

### 1.11 `plugin/` — 插件系统

| 文件 | 说明 |
|------|------|
| `plugin/plugin_manager.py` | 插件管理器 |
| `plugin/llm_tool_plugin.py` | LLM 工具插件 |
| `plugin/embedded_plugins/` | 内置插件集合 |
| `plugin/common.py` | 插件公共接口 |

---

### 1.12 `chat_demo/` — 聊天演示页

| 文件 | 说明 |
|------|------|
| `chat_demo/index.html` | 嵌入式聊天 widget 演示 |
| `chat_demo/widget_demo.html` | Intercom 风格 widget 演示 |

---

### 1.13 `admin/` 扩展

上游 `admin/` 仅包含 CLI client，本项目在此基础上修改了：
- `admin/client/admin_client.py` — 扩展了管理员 API 客户端（新增批量操作等）
- `admin/server/auth.py` — 扩展了认证逻辑

---

### 1.14 `integrations/` — 第三方集成

上游不包含此目录。本项目新增：

| 集成 | 路径 | 说明 |
|------|------|------|
| Chrome 扩展 | `integrations/extension_chrome/` | RAGFlow Chrome 浏览器插件 |
| 微信机器人 | `integrations/chatgpt-on-wechat/` | 基于 chatgpt-on-wechat 的 RAGFlow 对接 |
| Firecrawl | `integrations/firecrawl/` | Firecrawl 网页抓取集成 |

---

### 1.15 `scripts/` — 运维与调试脚本

上游不包含此目录（本项目新增）：

| 脚本 | 说明 |
|------|------|
| `scripts/configure_timeout.sh` | 设置 RAGFlow LLM 超时的说明脚本 |
| `scripts/restart_ragflow.sh` | 重启 RAGFlow 后端服务 |
| `scripts/run_mvp_test.sh` | 运行 langchain_agent MVP 测试套件 |
| `scripts/run_mvp_test.env.example` | MVP 测试环境变量模板 |
| `scripts/show_env.sh` | 显示当前系统环境信息 |
| `scripts/debug_agent.py` | 调试 langchain_agent 执行（基础版） |
| `scripts/debug_agent_detailed.py` | 调试 langchain_agent 执行（详细版） |
| `scripts/check_dependencies.sh` | 检查 Python 依赖（import-linter 验证） |
| `scripts/sync_tenant_models_from_service_conf.py` | 从 service_conf 同步租户模型配置 |

---

## 2. 修改的上游文件

以下文件在上游 RAGFlow v0.21.1 中存在，本项目对其进行了修改。

> **⚠️ 升级风险**: 当 RAGFlow 发布新版本时，这些文件最可能产生合并冲突，需要逐一 review。

### 2.1 核心配置类

#### `pyproject.toml`

**变更类型**: 依赖更新 + 新增依赖  
**主要变更**:
- `datrie` 从 `==0.8.2` 升至 `>=0.8.3,<0.9.0`
- `aspose-slides` 从 `>=24.9.0,<25.0.0` 升至 `>=25.10.0,<26.0.0`
- `tencentcloud-sdk-python` 从 `3.0.1215` 升至 `3.0.1478`
- **新增依赖**: `pip>=25.2`, `fastapi>=0.128.0`, `langchain>=0.3.27`
- 移除了 `[project.optional-dependencies] full` 节（嵌入模型依赖）
- 新增了 `[tool.importlinter]` import 依赖方向配置

**升级建议**: 合并时以上游版本为基础，保留本地新增的 `fastapi` 和 `langchain` 依赖。

---

#### `.gitignore`

**变更类型**: 新增规则  
**主要变更**:
- 新增敏感配置文件忽略规则: `conf/service_conf.yaml`, `docker/.env`, `web/.env`, `supabase-project/.env`, `langchain_agent/.env`, `**/*.key`, `**/secrets.yaml`, `**/credentials.json`
- 新增 `.env.old` 忽略规则

**升级建议**: 合并时保留本地新增的忽略规则，不影响上游。

---

### 2.2 `rag/` — 检索增强生成核心

#### `rag/llm/chat_model.py` ⭐ 重要改动

**变更类型**: LLM 超时行为修改  
**主要变更**:
- `OpenAI` 客户端: 将默认 600 秒超时改为**可选超时**（若未设置 `LM_TIMEOUT_SECONDS` 环境变量，则不传 timeout 参数，使用 OpenAI 默认值即无限等待）
- `LiteLLM` 客户端: 同上，`self.timeout = None` 时不传 timeout 到 `litellm.completion()`
- 适用于所有 `_chat()` / `_stream()` / `_async_chat()` 调用

**业务原因**: 避免在高负载或大文档场景下 LLM 调用被 600s 强制截断。

**升级建议**: 这是核心行为变更，上游升级时需仔细对比 `chat_model.py`，确保超时逻辑合并正确。可以用 `LM_TIMEOUT_SECONDS` 环境变量控制。

---

#### `rag/settings.py`

**变更类型**: 初始化逻辑扩展  
**主要变更**:
- `get_project_base_directory` 改从 `infra.paths` 导入（不再从 `api.utils.file_utils`）
- 新增 `pip_install_torch()` 调用（确保 torch 自动安装）
- 新增 `DEVICE` 默认值设为 `"gpu"`
- Redis 初始化加了 try/except 保护

---

#### `rag/svr/task_executor.py`

**变更类型**: 工具函数 import 替换 + debug 增强  
**主要变更**:
- `timeout` 从 `api.utils.api_utils` 改为从 `infra.timing` 导入
- 启动时调用 `show_configs()` 打印配置
- 修复 numpy concat 问题（`vts` → `vts[0]`）

---

#### `rag/prompts/generator.py`

**变更类型**: import 替换 + bug 修复  
**主要变更**:
- `hash_str2int` 从 `api.utils` 改为从 `infra.hashes` 导入
- 修复 `max_lvl = sorted([t.get("level","0") for t in toc_with_levels if isinstance(t, dict)])[-1]`（增加 `isinstance` 检查，防止非 dict 项导致崩溃）

---

#### `rag/` 其他文件（import 路径统一替换）

以下文件的改动基本都是将 `api.utils` 中的工具函数替换为从 `infra.*` 导入：

| 文件 | 主要变更 |
|------|---------|
| `rag/app/manual.py` | import 路径替换 |
| `rag/app/naive.py` | import 路径替换 |
| `rag/app/picture.py` | import 路径替换 |
| `rag/app/qa.py` | import 路径替换 |
| `rag/app/resume.py` | import 路径替换 |
| `rag/app/table.py` | import 路径替换 |
| `rag/benchmark.py` | import 路径替换 |
| `rag/flow/base.py` | import 路径替换 |
| `rag/flow/hierarchical_merger/hierarchical_merger.py` | import 路径替换 |
| `rag/flow/parser/parser.py` | import 路径替换 |
| `rag/flow/splitter/splitter.py` | import 路径替换 |
| `rag/flow/tokenizer/tokenizer.py` | import 路径替换 |
| `rag/nlp/rag_tokenizer.py` | import 路径替换 |
| `rag/nlp/search.py` | import 路径替换 |
| `rag/nlp/synonym.py` | import 路径替换 |
| `rag/nlp/term_weight.py` | import 路径替换 |
| `rag/raptor.py` | import 路径替换 |
| `rag/utils/*.py` | import 路径替换 |

**升级建议**: 若上游在 `api/utils/` 中新增工具函数，检查是否有同名函数在 `infra/` 中需要更新。

---

### 2.3 `api/` — HTTP API 层

#### `api/apps/__init__.py` ⭐ 重要改动

**变更类型**: CORS 配置扩展 + Vue 前端注册  
**主要变更**:
- 将 `CustomJSONEncoder` 的导入路径从 `api.utils.json` 改为 `api.utils.json_encode`
- 新增 `from api.frontend import register_vue_frontend`（注册 Vue 静态资源路由）
- CORS 配置详细注释化，支持开发环境直连前端（localhost:3001）

---

#### `api/apps/conversation_app.py` ⭐ 重要改动

**变更类型**: KB scope 支持 + doc_ids 归一化  
**主要变更**:
- 新增 `_normalize_doc_ids(doc_ids)` — 将 CSV 字符串或 list 类型的 `doc_ids` 统一归一化为 `list[str]`
- 新增 `_parse_kb_scopes(req, user_id)` — 解析知识库范围过滤参数
- 对话 ask 接口支持 `kb_scopes` / `doc_ids` 参数（用于限定检索范围）
- 新增 `DocumentService` 导入

**升级建议**: 这是 API 行为扩展，上游升级时需检查 `conversation_app.py` 的合并，确保 `_normalize_doc_ids` 和 `_parse_kb_scopes` 保留。

---

#### `api/utils/api_utils.py`

**变更类型**: 错误处理改进 + multipart 修复  
**主要变更**:
- 新增 `werkzeug.exceptions.HTTPException` 处理（返回正确 HTTP 状态码的 JSON 错误）
- 修复 multipart/form-data 请求中 `flask_request.json` 触发 `ClientDisconnected` 的问题（根据 MIME 类型分支解析）

---

#### `api/utils/__init__.py`

**变更类型**: 函数迁移  
**主要变更**:
- 移除了 `current_timestamp()`、`timestamp_to_date()`、`date_string_to_timestamp()` 等函数（移至 `common/time_utils.py`）

---

#### `api/utils/file_utils.py`

**变更类型**: 兼容性包装  
**主要变更**:
- `get_project_base_directory` 实现改为从 `infra.paths` 代理（保持向后兼容）

---

#### `api/utils/json.py` → `api/utils/json_encode.py`

**变更类型**: 文件重命名  
**注意**: 上游文件 `api/utils/json.py` 被重命名为 `api/utils/json_encode.py`，所有引用已更新。

---

#### `api/utils/common.py`

**变更类型**: 新增工具函数  
**主要变更**:
- 新增 `pip_install_torch()` — 按需安装 torch（避免在无 GPU 机器上因 torch 缺失崩溃）
- 新增 `show_configs()` — 打印当前运行配置摘要

---

#### `api/apps/` 其他文件

| 文件 | 主要变更 |
|------|---------|
| `api/apps/api_app.py` | import 路径替换，API 注册优化 |
| `api/apps/chunk_app.py` | import 路径替换 |
| `api/apps/document_app.py` | import 路径替换 |
| `api/apps/llm_app.py` | import 路径替换，新增 LLM factory |
| `api/apps/system_app.py` | import 路径替换 |
| `api/apps/sdk/*.py` | import 路径替换 |
| `api/db/services/*.py` | import 路径替换 |
| `api/ragflow_server.py` | 新增 `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT` 环境变量，避免 .NET ICU 崩溃 |

---

### 2.4 `agent/` — 画布工作流引擎

#### `agent/canvas.py`

**变更类型**: import 替换  
**主要变更**:
- `get_uuid`, `hash_str2int` 从 `api.utils` 改为从 `infra.ids` / `infra.hashes` 导入

---

#### `agent/component/invoke.py` 和其他 component 文件

**变更类型**: import 替换  
**主要变更**:
- `timeout` 从 `api.utils.api_utils` 改为从 `infra.timing` 导入
- 其余 component 文件（`base.py`, `categorize.py`, `llm.py`, `message.py`, `string_transform.py`, `switch.py`）均为 import 路径替换或小修复

---

#### `agent/tools/*.py`

**变更类型**: import 路径替换（各工具文件）  
全部 tool 文件（arxiv, base, code_exec, duckduckgo, email, exesql, github, google, googlescholar, pubmed, retrieval, searxng, tavily, wencai, wikipedia, yahoofinance）均进行了 import 路径替换，无功能变更。

---

### 2.5 `deepdoc/` — 文档深度解析

#### `deepdoc/parser/docling_parser.py` ⭐ 新增解析器

**变更类型**: 全新文件（新增解析能力）  
**说明**: 新增基于 Docling 的 PDF/文档解析器。上游没有此文件。

---

#### `deepdoc/parser/tcadp_parser.py` ⭐ 新增解析器

**变更类型**: 全新文件  
**说明**: 新增腾讯云文档理解（TCADP）解析器，对接腾讯云 API。

---

#### `deepdoc/parser/excel_parser.py`, `figure_parser.py`, `pdf_parser.py`

**变更类型**: 功能扩展 + import 路径替换  
- `pdf_parser.py`: 增加超时控制、import 路径替换
- `excel_parser.py`: XLS (Excel 97-2003) 兼容性修复
- `figure_parser.py`: 视觉 LLM 图像增强支持

---

#### `deepdoc/vision/` — 视觉识别

| 文件 | 主要变更 |
|------|---------|
| `layout_recognizer.py` | import 路径替换 |
| `ocr.py` | import 路径替换 |
| `recognizer.py` | import 路径替换 |
| `table_structure_recognizer.py` | import 路径替换 |

---

### 2.6 `mcp/` — MCP 服务

#### `mcp/server/server.py` ⭐ 重要改动（大量扩展）

**变更类型**: MCP 工具集大幅扩展  
**主要变更**:
- 新增 `ALLOW_DESTRUCTIVE_TOOLS = False` 配置（控制破坏性操作开关）
- 新增 `_put()` 和 `_delete()` HTTP 方法支持
- 新增 `_raise_for_ragflow_code()` 统一错误处理
- `_post()` 支持 `data=` 参数（form-data 上传）
- **大量新增 MCP tools**（文件操作、chunk 管理、知识库增删改、文档注释等）

**升级建议**: 上游 MCP server 改动时此文件最容易冲突，需手工对比合并。本地扩展的工具应保留在合并后版本中。

---

#### `mcp/client/client.py`, `mcp/client/streamable_http_client.py`

**变更类型**: 客户端扩展  
**主要变更**: 新增 streamable HTTP 客户端实现，支持更多 MCP 协议特性。

---

### 2.7 `graphrag/` — 图谱检索

| 文件 | 主要变更 |
|------|---------|
| `graphrag/general/community_reports_extractor.py` | import 路径替换 |
| `graphrag/general/extractor.py` | import 路径替换 |
| `graphrag/general/index.py` | import 路径替换 |
| `graphrag/search.py` | import 路径替换 |
| `graphrag/utils.py` | import 路径替换 |

---

### 2.8 `docker/` — Docker 配置

#### `docker/service_conf.yaml.template` ⭐ 重要改动

**变更类型**: 默认配置更改 + 新增配置节  
**主要变更**:
- MinIO 新增 `secure` 和 `skip_cert_verify` 配置
- 新增 `user_default_llm` 节，默认使用 OpenRouter（`openai/gpt-4o` + `openai/text-embedding-3-large`）
- 注释了 `tcadp_config` 模板（腾讯云文档解析配置）

**升级建议**: 上游若修改 `service_conf.yaml.template`，注意保留 `user_default_llm` 和 `tcadp_config` 模板节。

---

#### `docker/launch_backend_service.sh` ⭐ 重要改动

**变更类型**: 本地开发增强  
**主要变更**:
- 新增分步骤日志输出（STEP 1~N）
- 新增服务主机名自动配置（若未设置 `MYSQL_HOST` 等环境变量，自动 fallback 到 `localhost`）
- 新增端口默认值（如 `MYSQL_PORT=5455`）
- 移除了硬编码 `RAGFLOW_SECRET_KEY` 默认值（安全修复）

---

#### `Dockerfile`

**变更类型**: 中国镜像源 + 精简  
**主要变更**:
- pip 镜像源从 `mirrors.aliyun.com` 改为 `pypi.tuna.tsinghua.edu.cn`
- 移除了 `LIGHTEN` ARG（内嵌模型不再可选下载）

---

#### `docker/docker-compose-base.yml`, `docker-compose.yml` 等

**变更类型**: 端口/配置小调整，服务依赖更新

---

#### `docker/nginx/ragflow.conf`, `docker/nginx/ragflow.https.conf`

**变更类型**: Vue 前端代理支持  
- 新增对 Vue dev server（`:3001`）的反向代理配置

---

### 2.9 `web/` — React 前端

**变更概要**: 270 个文件，13541 行新增，8152 行删除。

主要扩展方向：

| 变更类别 | 说明 |
|---------|------|
| **Admin 服务** | `web/src/services/admin-service.ts` (379 行新增) — 完整管理员 API 客户端 |
| **路由系统** | `web/src/routes.ts` 重构（62 行变更），新增 next-* 路由页面 |
| **Auth Admin** | `web/src/wrappers/authAdmin.tsx` — 管理员鉴权包装器 |
| **API 工具** | `web/src/utils/api.ts` — API 请求工具扩展 |
| **新 UI 页面** | `web/src/pages/` 下多个新的 next-* 页面（数据集、聊天、搜索、Agent 等） |
| **组件扩展** | `web/src/components/` 新增或修改了多个组件 |
| **国际化** | `web/src/locales/` 中文/英文翻译更新 |
| **Home 图标** | 新增 `web/src/assets/svg/home-icon/` 下一套图标 |

**升级建议**: web 目录改动量最大，建议上游升级时先跑 web 的 diff 工具确认页面逻辑冲突点，重点关注 `routes.ts` 和 `admin-service.ts`。

---

### 2.10 `conf/` — 配置

#### `conf/llm_factories.json`

**变更类型**: 新增 LLM factory  
**主要变更**: 新增 OpenRouter、Tencent Cloud 等 LLM 工厂配置

#### `conf/mapping.json`, `conf/os_mapping.json`

**变更类型**: 映射表更新

---

### 2.11 `.github/workflows/`

#### `.github/workflows/tests.yml`

**变更类型**: CI 配置修改  
**主要变更**: 调整测试矩阵，新增/修改测试步骤

#### `.github/workflows/release.yml`

**变更类型**: 发布流程修改

#### `.github/workflows/boundary-check.yml` (新增)

**变更类型**: 全新文件  
**说明**: 新增 import-linter 边界检查 CI 流程（目前为 report-only 模式，不阻断构建）

---

### 2.12 `admin/client/admin_client.py`, `admin/server/auth.py`

**变更类型**: 功能扩展  
- `admin_client.py`: 新增批量 tenant 管理、模型配置同步等
- `auth.py`: 扩展认证逻辑

---

### 2.13 `sdk/python/`

| 文件 | 主要变更 |
|------|---------|
| `sdk/python/ragflow_sdk/modules/session.py` | Session 模块扩展 |
| `sdk/python/test/conftest.py` | 测试配置更新 |
| `sdk/python/test/test_http_api/test_dataset_mangement/` | 数据集管理测试更新 |
| `sdk/python/uv.lock` | 依赖锁文件更新 |

---

### 2.14 `api/frontend.py` (新增)

**变更类型**: 全新文件  
**说明**: Flask 路由，将 Vue 3 build 产物（`knowledge/frontend-vue/dist`）作为静态资源托管，实现 SPA history fallback。通过环境变量 `RAGFLOW_SERVE_FRONTEND=1` 启用。

---

## 3. 删除的上游文件

以下上游文件在本仓库中已被删除（不再需要或被替代）：

| 文件 | 原始位置 | 删除原因 |
|------|---------|---------|
| `conf/service_conf.yaml` | conf/ | 敏感配置，已加入 `.gitignore`，不提交到仓库 |
| `docker/.env` | docker/ | 敏感配置，已加入 `.gitignore` |
| `web/.env` | web/ | 敏感配置，已加入 `.gitignore` |
| `docker/docker-compose-gpu.yml` | docker/ | GPU 版本合并到主 compose 文件 |
| `docker/docker-compose-gpu-CN-oc9.yml` | docker/ | 同上 |
| `rag/svr/jina_server.py` | rag/svr/ | Jina embedding server 已不再单独维护 |
| `web/src/pages/agent/canvas/node/generate-node.tsx` | web/ | 已被新版实现替代 |
| `web/src/pages/data-flow/canvas/**` | web/ | 数据流 Canvas 模块已重构（共 78 个文件） |
| `web/.umirc.ts` 部分配置 | web/ | 路由配置重构 |

> **注**: `web/src/pages/data-flow/canvas/` 下共删除了约 78 个文件，这些组件已被重构后的新实现取代。

---

## 4. 新增文档体系

上游 RAGFlow v0.21.1 的 `docs/` 目录不包含以下内容，均为本项目新增：

| 路径 | 说明 |
|------|------|
| `docs/README.md` | 文档索引页 |
| `docs/MIGRATION.md` | 迁移说明 |
| `docs/adr/000-template.md` | ADR 模板 |
| `docs/runbooks/_template.md` | Runbook 模板 |
| `docs/modules/README.md` | 模块文档索引 |
| `docs/operations/README.md` | 运维文档索引 |
| `docs/plans/2026-03-27-repo-reorganization-and-documentation-plan.md` | 仓库重组计划 |
| `docs/reports/dependency-baseline.md` | 依赖基准报告 |
| `docs/fix_code.md` | 代码修复记录 |
| `docs/develop/api-internals/API.md` | API 内部设计 |
| `docs/develop/api-internals/document_app_explaination.md` | 文档 App 说明 |
| `docs/develop/knowledge-subsystem/` | 知识子系统设计文档 |
| `docs/guides/how_to_start.md` | 本地启动指南 |
| `docs/guides/memory.md` | Memory 系统对比文档 |
| `docs/todo.md` | 项目 Todo 列表 |
| `docs/proposals/RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md` | LangChain Agent 优化提案 |
| `docs/guides/LEGACY_NEXT.md` | 已迁移的 Next.js 前端说明 |
| `docs/guides/MIGRATION_VUE.md` | Vue 前端迁移进度 |
| `docs/guides/TIMEOUT_CONFIG_CHANGES.md` | 超时配置修改说明 |
| `docs/assets/screenshots/` | 截图资产目录（预留）|
| `AGENTS.md` | 各模块 AGENTS.md（AI agent 编写规范）|
| `extensions/README.md` | 二次开发模块索引 |

---

## 5. 同步升级指南

### 5.1 升级步骤

当 RAGFlow 发布新版本（如 `v0.22.0`）时，按以下步骤同步：

```bash
# 1. 获取上游新版本
git remote add upstream https://github.com/infiniflow/ragflow.git  # 若未添加
git fetch upstream refs/tags/v0.22.0 --depth=1

# 2. 查看上游新增/修改了哪些文件
git diff v0.21.1-upstream..FETCH_HEAD --name-status | head -60

# 3. 针对"修改的上游文件"（见第2节）逐一 diff
git diff v0.21.1-upstream FETCH_HEAD -- rag/llm/chat_model.py
git diff v0.21.1-upstream FETCH_HEAD -- mcp/server/server.py
# ...

# 4. 创建升级分支并合并
git checkout -b upgrade/ragflow-v0.22.0
git merge FETCH_HEAD --allow-unrelated-histories

# 5. 解决冲突（优先关注第2节中标注 ⭐ 的文件）
# 6. 运行测试验证
bash scripts/check_dependencies.sh
pytest test/testcases/ --level=p1 --client-type=http
```

---

### 5.2 高风险合并文件

以下文件在升级时最容易出现冲突，**必须逐行 review**：

| 文件 | 风险原因 |
|------|---------|
| `rag/llm/chat_model.py` | 超时行为修改，上游可能也改超时逻辑 |
| `mcp/server/server.py` | 大量工具扩展（2700+ 行变更），上游 MCP 工具也在持续迭代 |
| `api/apps/conversation_app.py` | 新增了 `_normalize_doc_ids` / `_parse_kb_scopes`，上游对话接口也常更新 |
| `api/apps/__init__.py` | CORS 配置 + Vue 前端注册，上游 Flask 初始化可能变化 |
| `docker/service_conf.yaml.template` | 新增了 `user_default_llm` 节，上游可能增加新配置 |
| `docker/launch_backend_service.sh` | 本地开发增强，上游启动脚本也常更新 |
| `pyproject.toml` | 依赖版本，上游每个版本都会更新 |
| `web/src/routes.ts` | 路由重构，上游页面也在迭代 |

---

### 5.3 低风险文件（import 路径替换类）

以下改动仅为 import 路径替换（从 `api.utils.*` → `infra.*`），与上游逻辑无关，升级时可**批量处理**：

```bash
# 检查是否有新的 api.utils 引用需要替换
grep -r "from api.utils import\|from api.utils.file_utils import\|from api.utils.api_utils import timeout" \
     agent/ rag/ graphrag/ deepdoc/ --include="*.py" | grep -v "__pycache__"
```

若上游新增了使用 `api.utils.file_utils.get_project_base_directory` 等函数的文件，需要同步替换为 `infra.paths.get_project_base_directory`。

---

### 5.4 完全独立的模块（升级不影响）

以下模块完全独立，升级 RAGFlow 时**无需修改**：

- `langchain_agent/` — 通过 MCP HTTP 接口与 RAGFlow 通信
- `supabase-project/` — 独立的 Supabase 配置
- `infra/` — 纯工具函数，不依赖 RAGFlow 内部
- `common/`, `core/`, `agentic_reasoning/`, `plugin/`, `chat_demo/`, `integrations/`
- `scripts/`, `mcp_test/`

唯一需要验证的是 **MCP 接口兼容性**：若上游 MCP server 的工具定义或接口变化，`langchain_agent/ragflow_mcp.py` 中的工具调用可能需要更新。

---

*本文档由 GitHub Copilot Coding Agent 自动生成，基于 `git diff infiniflow/ragflow:v0.21.1 frankji-groundcontrol/agents_memory:HEAD` 分析结果。*  
*更新时请同步更新"基准版本"和对应 commit SHA。*
