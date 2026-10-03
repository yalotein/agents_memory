# RAGFlow × MCP × Claude Code Skills × Multi-Agent Orchestrator（Todo）

> 目标：复用 ragflow 已实现的 **知识库/文档/检索能力**，通过 **MCP** 暴露为可调用 tools/resources；在 **Claude Code** 中用 **skills** 作为入口；中期引入 **LangGraph multi-agent service** 做主编排与 memory（见 `memory.md`），实现可恢复、可审计、可扩展的 multi-agent 系统。

---

## 0) 先校准你现在的想法（结论 + 调整建议）

- **你想法里正确的部分**
  - **“API -> tool”**：正确。核心是把 ragflow 能力暴露为 MCP tools，供上层（skills/orchestrator）编排调用。
  - **“memory 要分层”**：正确。按 `memory.md` 拆成 **短期（thread/checkpointer）** 与 **长期（跨 thread/store）**，并额外记录 **interaction log** 与 **artifacts**。

- **需要调整的部分（避免后期返工）**
  - **“Knowledge Base = 一个 agent”**：不建议把 KB 当成 agent 本体。更贴近 LangChain 文档的建模是：
    - **Agent = 编排器/策略（orchestrator）**
    - **KB = 资源/作用域（scope）**
    - **检索/管理 KB 的能力 = tools**
  - 你仍然可以做“**每个 KB 一个 agent 的体验**”，但推荐实现为：
    - **Agent Factory**：为每个 KB 生成一个 *配置化* agent（system prompt 注入 KB 描述、默认 dataset_id），而不是把 KB 变成 agent 的“实体对象”。
  - **“每一个现有 API 都改成 tool”**：不要 1:1 全量映射。tool 过多会让规划混乱、权限边界难控、测试量爆炸。推荐先做 **MVP 工具集**（少而强），再按需求扩展。

- **本 repo 的关键发现（能显著省工）**
  - ragflow 已有 **MCP server**：`mcp/server/server.py`（目前暴露 `ragflow_retrieval`）。
  - ragflow 已有完整的 **SDK 风格 API**：`api/apps/sdk/dataset.py`、`api/apps/sdk/doc.py`（/api/v1/datasets /documents /chunks /retrieval 等）。
  - 因此最小改动路线是：**扩展 ragflow MCP server 的 tools** → Claude Code skills 直接用（Phase 1）→ LangGraph orchestrator 复用同一套 MCP tools（Phase 2）。

---

## 1) 架构决策（必须先定死）

- **决策 1：入口形态（✅已决定：A）**
  - **A. Claude Code skills 作为入口（选定）**
    - 用户在 Claude Code 对话框输入 → skill 触发 → 调用 MCP tools（Phase 1）或调用 orchestrator（Phase 2）。

- **决策 2：能力层（✅已决定：A）**
  - **A. ragflow 作为 MCP Server（选定）**
    - ragflow MCP server 暴露 tools；Claude Code skills 直接调用（Phase 1）。
    - 结果：tool schema / 权限 / 测试尽量收敛到 MCP 层统一治理。

- **决策 3：主编排器（⏳Phase 2 引入）**
  - 引入 **LangGraph multi-agent service** 作为“主编排器”（真正的 multi-agent 在一个系统内协作）。
  - Claude Code skills 退化为“入口/遥控器”，避免两个 agent 各自规划导致重复与不稳定。

- **决策 4：Memory/History/Artifacts 分层（✅已落地为设计）**
  - 统一按 `memory.md` 的分层设计（checkpointer/store/interaction_events/artifacts）。

---

## 2) MVP：工具集设计（先做“能跑”的最小集合）

### 2.1 核心工具（第一批必须有）

- **检索类**
  - `ragflow_retrieval`（已存在）：基于 question + dataset_ids/document_ids 获取 chunks（优先保持 structured 输出）
- **知识库/数据集管理**
  - `ragflow_create_dataset`：创建 dataset（用于自动化/集成测试/快速搭建 KB）
  - `ragflow_list_datasets`：列出可访问 datasets（分页/过滤）
  - `ragflow_update_dataset`：更新 dataset（描述/权限/parser_config 等）
- **文档管理**
  - `ragflow_list_documents`：列出 dataset 下文档（分页、run 状态过滤）
  - `ragflow_upload_documents`：上传文件到 dataset（支持多文件）
  - `ragflow_parse_documents`：触发解析（dataset_id + document_ids）
  - `ragflow_stop_parsing_documents`：停止解析（可选）
  - `ragflow_download_document`：下载原始文档（二进制，以 MCP EmbeddedResource blob 返回）
- **chunk 管理（第二批，已实现）**
  - `ragflow_list_chunks`：按 dataset_id + document_id 列出 chunks（用于调试/引用）
  - `ragflow_add_chunk`：新增 chunk（用于人工修补/补充知识）
  - `ragflow_update_chunk`：更新 chunk（内容/关键词/可用性）
  - `ragflow_delete_chunks`：删除 chunk（需要 confirm；删全量需要显式确认）

> **高危（默认禁用）**
> - `ragflow_delete_documents` / `ragflow_delete_datasets`：删除类 tool 默认禁用；仅在 MCP server 启动时显式开启 `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true` 且传入 confirm 才允许执行。

### 2.2 Tool 粒度原则（避免“API 全搬成 tool”）

- **只把“需要 agent 决策/分步”的动作做成 tool**
  - 例如：选择哪个 dataset、是否需要上传新文档、是否需要触发 parse、是否需要再检索一次
- **将“纯 CRUD 的细枝末节”先放后**
  - 比如 rename、set_meta、annotation CRUD 等，除非你明确要 agent 自动改文档或做标注

---

## 3) ragflow MCP Server 扩展计划（把现有 API 变成 MCP tools）

> 目标：在 `mcp/server/server.py` 内增加 MCP tools（内部用现成 `/api/v1` SDK 路由），并保证：
> - 输入输出 schema 清晰
> - 认证/多租户可控
> - 返回 **structuredContent**（让上层 agent 可读 JSON，而不是仅文本）

### 3.1 认证与多租户

- **SELF_HOST mode**：服务启动时绑定 `--api-key`（单租户）。
- **HOST mode**：每次调用从请求 header 取 `Authorization: Bearer ...`（多租户）。
- **TODO**：统一错误码与错误信息脱敏（避免把内部堆栈回给模型）。

### 3.2 MCP tools 清单（实现顺序）

- **P0**
  - `ragflow_create_dataset`（POST `/api/v1/datasets`）
  - `ragflow_list_datasets`（GET `/api/v1/datasets`）
  - `ragflow_update_dataset`（PUT `/api/v1/datasets/{dataset_id}`）
  - `ragflow_list_documents`（GET `/api/v1/datasets/{dataset_id}/documents`）
  - `ragflow_upload_documents`（POST `/api/v1/datasets/{dataset_id}/documents` multipart）
  - `ragflow_parse_documents`（POST `/api/v1/datasets/{dataset_id}/chunks`）
  - `ragflow_retrieval`（现有：POST `/api/v1/retrieval`）
- **P1**
  - `ragflow_list_chunks`（GET `/api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`）
  - `ragflow_add_chunk`（POST `/api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`）
  - `ragflow_update_chunk`（PUT `/api/v1/datasets/{dataset_id}/documents/{document_id}/chunks/{chunk_id}`）
  - `ragflow_delete_chunks`（DELETE `/api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`，高危：require_confirm）
  - `ragflow_download_document`（GET `/api/v1/datasets/{dataset_id}/documents/{document_id}`，binary）
  - `ragflow_delete_documents` / `ragflow_delete_datasets`（高危：默认禁用 + require_confirm）
- **P2**
  - resources/prompts：把 dataset 说明作为 MCP resource/prompt 暴露，供 agent 注入 system prompt（可选）

### 3.3 structured 输出策略

- MCP tool 返回：
  - `content`: 人类可读摘要（给模型看）
  - `structuredContent`: 完整 JSON（给上层程序解析/审计/二次处理）
- 若继续用当前 `types.TextContent`：至少把 JSON 串保持为可解析（并在 tool 描述里声明 schema）。

---

## 4) Claude Code skills 与 Orchestrator 设计（入口与主编排）

### 4.1 Skills（Phase 1：直接用 MCP tools）

- **ragflow-kb-qa（skill）**
  - 输入：用户问题 +（可选）dataset 范围
  - 行为：调用 `ragflow_list_datasets`/`ragflow_retrieval`，输出带引用回答
- **ragflow-doc-ingest（skill）**
  - 输入：文件（本地/内容）+ dataset_id
  - 行为：`ragflow_upload_documents` → `ragflow_parse_documents` → 等待 DONE → 返回可检索状态
- **ragflow-doc-download（skill）**
  - 输入：dataset_id + document_id
  - 行为：`ragflow_download_document` 返回文件（embedded blob）或保存到产物库（Phase 2）

### 4.2 Orchestrator（Phase 2：LangGraph multi-agent service，统一 memory）

- **最小 multi-agent 图（建议先做）**
  - Router → Ingestion → Retrieval → Writer → Verifier
  - 统一接入 `memory.md` 的 checkpointer/store/event log/artifacts
  - 统一复用 ragflow MCP tools（不在 orchestrator 内重复封装 REST）

### 4.3 Memory/History/Artifacts（按 `memory.md`）

- **短期（thread-level）**
  - checkpointer：本地 InMemorySaver（开发）→ PostgresSaver（生产）
  - thread_id：从 ragflow 会话/对话 id 映射，保证可恢复
- **长期（跨 thread）**
  - store：namespace=(tenant_id,user_id,agent_id)；key 使用稳定主键（preferences、facts、recent_files…）
  - 由 tool 或 middleware 读写（ToolRuntime / interceptors）

---

## 5) 接口/调用链映射（从 ragflow 现有实现出发）

### 5.1 ragflow 已有关键接口（用于 MCP tools 的后端调用）

- **Datasets**
  - `GET /api/v1/datasets`（`api/apps/sdk/dataset.py`）
  - `POST /api/v1/datasets` / `PUT /api/v1/datasets/{id}` / `DELETE /api/v1/datasets`
- **Documents**
  - `GET /api/v1/datasets/{dataset_id}/documents`
  - `POST /api/v1/datasets/{dataset_id}/documents`（上传）
  - `DELETE /api/v1/datasets/{dataset_id}/documents`
- **Chunks**
  - `POST /api/v1/datasets/{dataset_id}/chunks`（触发 parse）
  - `GET /api/v1/datasets/{dataset_id}/documents/{document_id}/chunks`
- **Retrieval**
  - `POST /api/v1/retrieval`（`api/apps/sdk/doc.py#retrieval_test`）

> 注：ragflow 还有另一套 UI/兼容接口（如 `/v1/document/run`、`/v1/conversation/ask`），但 MCP server 当前对接的是 `/api/v1/*` 这套 SDK 接口；建议优先统一到这一套，减少歧义。

---

## 6) 安全、审计与可测试性（别等上线再补）

- **权限边界**
  - 所有 MCP tools 必须基于 tenant/token 做访问控制（当前 SDK 路由已 `@token_required`）。
  - 高危 tool（delete/export）默认关闭；启用需 allowlist + 二次确认参数（`confirm: "DELETE_DATASET"`）。
- **审计**
  - 记录：thread_id、user_id、调用的 tool 名、参数摘要、响应摘要、耗时、错误与重试次数。
  - 建议：MCP server 侧统一日志格式；orchestrator 侧再用 trace（可选 LangSmith）。
- **测试**
  - MCP server：对每个 tool 做最小“成功/失败/权限不足”用例。
  - Agent：做 3 个端到端场景：
    - 只问答（仅 retrieval）
    - 先 list_datasets → 选库 → retrieval
    - upload → parse → 等待完成（轮询 doc 状态）→ retrieval → 回答

---

## 7) 分阶段落地计划（建议按周/迭代）

### Phase 0：对齐需求（半天）
- [x] 已决定：入口为 Claude Code skills（决策 1A）
- [x] 已决定：能力层为 ragflow MCP server（决策 2A）
- [x] 已决定：MVP 场景选择 **MVP-1 只读问答**（仅 retrieval + 带引用回答；不做 upload/parse/delete）
- [x] 已决定：MCP server 使用 **self-host（单租户）** 模式（启动时固定 ragflow API key）
- [x] 已决定：LLM 网关使用 **OpenRouter**（你已有 API Key）
- [x] 已决定：**先不做对外交互/Agent 主体**（不做 CLI/HTTP API/Web UI），优先把 ragflow MCP tools 包装完成并可自测
- [x] 已落地：memory 分层设计采用 `memory.md`
- [ ] 待确认：产物（processed PDF/report）统一存 ragflow 还是独立 artifact store（默认先存 ragflow）

### Phase 1：扩展 MCP tools（1–2 天）
- [x] 在 `mcp/server/server.py` 新增 `ragflow_list_datasets`
- [x] 新增 `ragflow_list_documents`
- [x] 新增 `ragflow_upload_documents`
- [x] 新增 `ragflow_parse_documents` / `ragflow_stop_parsing_documents`
- [x] 新增 `ragflow_create_dataset` / `ragflow_update_dataset`
- [x] 新增 `ragflow_list_chunks` / `ragflow_add_chunk` / `ragflow_update_chunk` / `ragflow_delete_chunks`
- [x] 新增 `ragflow_download_document`（以 MCP EmbeddedResource blob 返回二进制）
- [x] 新增 `ragflow_delete_documents` / `ragflow_delete_datasets`（默认禁用 + confirm + 环境开关）
- [x] 所有 tools 输出补齐 structuredContent（MVP：统一返回可解析 JSON 文本）
- [x] 增加基础错误信息（MVP：返回 code!=0 时抛出 message；后续可再细化错误码映射与脱敏）
- [x] 加一套最小自测方式（不属于“对外交互”）：
  - [x] 更新 `mcp/client/streamable_http_client.py` / `mcp/client/client.py`：list_tools → list_datasets → retrieval（避免 hardcode dataset_id）
  - [x] （可选）增加一个仅用于开发的脚本/命令：`mcp/client/smoke_test.py`（打印 tool schema + 打一条 retrieval 请求）
  - [x] 增加 `mcp/client/integration_test.py`：覆盖 create→upload→parse→poll→chunks→retrieval→download 的端到端回归
- [ ] 跑通 integration test（需要 ragflow parsing/embedding 正常）
- [x] 新增测试记录目录：`ragflow/mcp_test/`
- [x] 记录已跑测试结果：`ragflow/mcp_test/2026-01-28_integration_test.md`
- [x] 增加“逐个 tool 回归矩阵”测试：
  - `ragflow/mcp/client/tool_matrix_test.py`
  - `ragflow/mcp_test/2026-01-28_tool_matrix.md`
  - `ragflow/mcp_test/2026-01-28_tool_matrix.json`

#### Phase 1 当前 blocker（必须先解决才能“测试全绿”）

- [x] **Parsing FAIL（embedding）— RESOLVED 2026-09-27**：上传后的解析任务失败，task_executor 报：
  - `Fail to bind embedding model: 'NoneType' object is not iterable`（2026-01 记录；
    当前 vendored v0.27.2 树上同站点报 `No default embedding model is set.`）
  - 根因：tenant model registry 为空（`user_default_llm.default_models` 在本版本不再
    注入 tenant 默认值，见 `ragflow/UPSTREAM.md` 本地修改一节）。修复：通过 RAGFlow
    REST 注册 DashScope provider/instance/embedding 并设置 tenant 默认
    `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`，未改 vendored 代码、未重启进程。
  - 证据（2026-09-27 实测，green run）：upload → parse（task done ~4.8s）→ chunk(1) →
    retrieval similarity 0.417；`tests/extensions/test_ragflow_index_live.py` 3/3 通过
    （live、unskipped）；`search_corpus` 返回真实 `ragflow_corpus` 结果。
    详见 `docs/issues/2026-09-27-embedding-blocker-verification.md`（已关闭）与
    `docs/changelogs/2026-09-27-embedding-blocker-fix.md`。
  - 影响：`ragflow_list_chunks` / `ragflow_retrieval` 无法端到端验证 → 现已可验证
  - 详情与复现命令：见 `ragflow/mcp_test/2026-01-28_integration_test.md`

- [x] **Retrieval/Chunk write FAIL（embedding）— RESOLVED 2026-09-27**：在 tool matrix 中：
  - `ragflow_add_chunk` FAIL（embedding encode 报 `'NoneType' object is not iterable`）
    → 根因同上，随 tenant registry 修复一并恢复（embedding encode 依赖同一
    `resolve_model_config` 解析链）。
  - `ragflow_retrieval` 已在 MCP 层做 fail-fast：当 `chunk_count=0` 时返回可操作提示（不再透出 TypeError）
  - 另修复两个 platform seam bug（`extensions/memory/ragflow_index.py`）：httpx upsert
    未触发 parse（文档永远 UNSTART）；retrieval metadata condition 误用 legacy `eq`
    操作符（本树不归一化，静默过滤全部结果）。
  - 详情：见 `ragflow/mcp_test/2026-01-29_tool_matrix.md`

### Phase 1.5：Claude Code Skills（基于 PiperRules 的 SKILL.md 规范）（0.5–1.5 天）

> 目标：把 ragflow MCP tools “编排成可复用的技能”，让你在 Claude Code 里一句话触发。
>
> 位置选择：将 skill 源码放在 `PiperRules/claude/.claude/skills/` 下，便于 Claude Code 直接加载/打包。

#### 1.5.1 Skill 目录结构（建议）

在 `$PROJECTS_DIR/PiperRules/claude/.claude/skills/` 新增：

- [ ] `ragflow-kb-qa/`
  - [ ] `SKILL.md`
  - [ ] （可选）`references/`：ragflow MCP tool 列表/错误码/最佳实践
- [ ] `ragflow-doc-ingest/`
  - [ ] `SKILL.md`
  - [ ] （可选）`scripts/`：本地文件→base64、批量上传、轮询 parse 状态等确定性脚本
- [ ] `ragflow-doc-download/`
  - [ ] `SKILL.md`
  - [ ] （可选）`scripts/`：从 embedded blob 落盘、输出到指定目录等

#### 1.5.2 每个 skill 的调用链（Calls）必须明确

按你项目规则（Input/Output/Why/References/Calls/Example），每个 skill 至少登记：

- `ragflow-kb-qa`
  - Calls:
    - `ragflow_list_datasets`（可选：当用户没指定 dataset）
    - `ragflow_retrieval`
- `ragflow-doc-ingest`
  - Calls:
    - `ragflow_upload_documents`
    - `ragflow_parse_documents`
    - `ragflow_list_documents`（轮询直到 DONE/FAIL）
- `ragflow-doc-download`
  - Calls:
    - `ragflow_download_document`

#### 1.5.3 Skill 生成/打包命令（PiperRules 提供脚本）

初始化 skill 目录（示例）：

```bash
cd $PROJECTS_DIR/PiperRules/claude/.claude/skills/skill-creator
python scripts/init_skill.py ragflow-kb-qa --path $PROJECTS_DIR/PiperRules/claude/.claude/skills
python scripts/init_skill.py ragflow-doc-ingest --path $PROJECTS_DIR/PiperRules/claude/.claude/skills
python scripts/init_skill.py ragflow-doc-download --path $PROJECTS_DIR/PiperRules/claude/.claude/skills
```

快速校验（可选但推荐）：

```bash
python scripts/quick_validate.py $PROJECTS_DIR/PiperRules/claude/.claude/skills/ragflow-kb-qa
```

打包成 `.skill`：

```bash
python scripts/package_skill.py $PROJECTS_DIR/PiperRules/claude/.claude/skills/ragflow-kb-qa
python scripts/package_skill.py $PROJECTS_DIR/PiperRules/claude/.claude/skills/ragflow-doc-ingest
python scripts/package_skill.py $PROJECTS_DIR/PiperRules/claude/.claude/skills/ragflow-doc-download
```

#### 1.5.4 Claude Code 使用前置（必须满足）

- [ ] Claude Code 已配置并能访问 ragflow MCP server（`ragflow/mcp/server/server.py`）
  - tool 调用需满足认证方式（self-host: 固定 api-key；host: Authorization header）
- [ ] MCP tools 端到端回归通过（至少 upload→parse→retrieval 全绿）
  - 当前被 `Parsing FAIL（embedding）` blocker 阻塞（见 Phase 1）

#### 1.5.5 Skill 验收标准（DoD）

- [ ] 在 Claude Code 里自然语言触发 `ragflow-kb-qa`，能调用 MCP retrieval 并返回引用
- [ ] `ragflow-doc-ingest` 能完成“上传→解析→DONE/FAIL 明确反馈”
- [ ] `ragflow-doc-download` 能把文档下载（embedded blob）并按约定保存/返回

#### Phase 1 验证前置条件（必须先满足）

- **启动 ragflow backend（HTTP 9380）**（源码方式，来自 `how_to_start.md`）：

```bash
cd $RAGFLOW_DIR
docker compose -f docker/docker-compose-base.yml up -d
export PYTHONPATH="$(pwd)"
bash docker/launch_backend_service.sh
python rag/svr/task_executor.py 0 &
python api/ragflow_server.py
```

- **健康检查**（后端必须可访问）：
  - `GET http://127.0.0.1:9380/v1/system/version`

- **启动 ragflow MCP server（HTTP 9382）**：

```bash
cd $RAGFLOW_DIR
export RAGFLOW_MCP_BASE_URL="http://127.0.0.1:9380"
export RAGFLOW_MCP_HOST_API_KEY="<your_ragflow_api_key>"
python mcp/server/server.py --mode=self-host --api-key "$RAGFLOW_MCP_HOST_API_KEY" --host 127.0.0.1 --port 9382
```

- **运行 MCP integration test**：

```bash
cd $RAGFLOW_DIR
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
python mcp/client/integration_test.py
```

### Phase 2：实现 LangGraph multi-agent orchestrator（2–5 天，按迭代拆）
- [ ] 定义 orchestrator 的输入输出契约（与 `memory.md` 的 thread_id/user_id 一致）
- [ ] 实现最小 multi-agent 图（Router → Ingestion → Retrieval → Writer → Verifier）
- [ ] Phase 2A（开发）：接入 InMemorySaver/InMemoryStore
- [ ] Phase 2B（生产）：接入 Supabase PostgresSaver/PostgresStore + `interaction_events` 表
- [ ] 将 ragflow token/tenant 注入 tool 调用（统一 auth & 审计）

### Phase 3：KB=agent 体验（Agent Factory）（0.5–1 天）
- [ ] `build_agent_for_dataset(dataset_id)`：system prompt 注入 dataset info
- [ ] 增加一个 router：当 dataset_id 未指定时，先 `ragflow_list_datasets` + LLM 选择

### Phase 4：生产化（持续）
- [ ] 观测：每次运行的 trace、tool latency、失败率、token 消耗
- [ ] 限流：对 upload/parse/retrieval 设置 rate limit
- [ ] 兼容 UI：如需，在 ragflow 前端加一个 “Agent Chat” 页面/入口（调用 agent service 或内嵌 API）

---

## 8) 仍需确认的问题（已收敛到 A/A 路线下）

1. **产物策略**：processed PDF/report 存 ragflow（默认）还是独立 artifact store？
2. **MVP 行为边界**：只读（retrieval）还是允许写（upload/parse/delete）？
3. **作用域选择**：用户显式选择 dataset 还是 orchestrator 自动路由选择？
4. **认证模式**：MCP server 使用 self-host（单租户固定 token）还是 host（每次请求带 Authorization）？
5. **模型与网关**：orchestrator 用哪个 provider？是否强制 structured output？
6. **Memory（Phase 2）**：是否与 ragflow conversation_id 打通 thread_id？Supabase 还是自建 Postgres？




