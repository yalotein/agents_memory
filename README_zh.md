<div align="center">

<img src="ragflow/web/public/logo.svg" alt="agents_memory" width="180"/>

# agents_memory

**记得住调查的智能体。给团队的自托管 RAG + 记忆平台。**

[![License: MPL-2.0](https://img.shields.io/badge/License-MPL--2.0-blue.svg)](LICENSE)
[![Self-hosted](https://img.shields.io/badge/Deployment-Self--hosted-4c1)](docs/architecture/overview.md)
[![Powered by RAGFlow](https://img.shields.io/badge/Engine-RAGFlow%20v0.27.2-1a73e8)](https://github.com/infiniflow/ragflow)

[快速开始](#-快速开始) · [功能总览](#-功能总览) · [工作原理](#-工作原理) · [文档](docs/architecture/README.md) · [报告问题](https://github.com/yalotein/agents_memory/issues)

[English](README.md)

> ℹ️ [工作空间演示视频](docs/assets/demo-video/README.md)展示 agents-memory 登录与空间选择、
> 团队共享文档、上传和解析、检索、带引用聊天、Search，以及原生 RAGFlow Agent 检索。
> 视频还展示了通过 MCP/CLI 操作调查记忆的独立示例。详情见[演示手册](docs/usage/demo-media-runbook.md)
> 和[实现状态](docs/architecture/component-status.md)。

</div>

---

## 🤔 agents_memory 是什么？

**agents_memory** 是一个开箱即用的 **自托管 RAG + 智能体记忆平台**。
知识库检索、文档解析、聊天助手、Agent 工作流 —— 全部来自内置的 RAGFlow 引擎；
在此之上，它补上了 RAG 类产品最缺的那块拼图：**持久记忆与可追溯结论**。

一句话版本：

> 普通的 RAG 应用读过就忘。agents_memory 的智能体**记得每一次调查** ——
> 记住你查过什么、排除了什么、每个结论的证据链在哪，跨会话也不会丢。

你可以把它当作：

- 🗂️ **团队知识库** —— 拖入 PDF / Word / PPT / 网页，秒级解析成可检索知识
- 💬 **有记忆的聊天助手** —— 每个回答都带引用溯源，可点击核查
- 🕵️ **调查** —— 通过 MCP、`am` 命令行或 Skill 记录发现、排除项、结论依据，下次打开接着查
- 🔌 **MCP 服务器** —— 在 Claude Code / Cursor 里直接调用记忆与检索工具
- 🕸️ **多智能体底座** —— A2A 协议让智能体互相协作，权限与租户隔离内建

演示截图与演示视频为手动录制 —— 操作手册见
[`docs/usage/demo-media-runbook.md`](docs/usage/demo-media-runbook.md)。
可观看[中文端到端视频](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace.zh.mp4)或
[英文端到端视频](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace.en.mp4)；字幕、截图和
[覆盖范围说明](docs/assets/demo-video/README.md)均已提供。

## ✨ 为什么选 agents_memory？

市面上的"智能体记忆"产品各有所长，但它们大多只解决**对话记忆**（记住用户偏好、
事实、聊天历史）。agents_memory 解决的是另一件事：**调查级的工作记忆** ——
把"查了什么、排除了什么、结论的证据链在哪"作为一等公民持久化，并且与一个完整的
RAG 引擎（[RAGFlow](https://github.com/infiniflow/ragflow)）开箱即用地装在一起。

| 功能 | [Mem0](https://github.com/mem0ai/mem0) | [Zep](https://github.com/getzep/graphiti) | [Letta](https://github.com/letta-ai/letta) | [LangMem](https://github.com/langchain-ai/langmem) | **agents_memory** |
|---|:---:|:---:|:---:|:---:|:---:|
| 对话记忆 / 用户偏好 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 调查级记忆（发现 / 排除项 / 结论） | ❌ | 🟡 时序图谱可近似 | ❌ | ❌ | ✅ 原生记忆动词 |
| 结论证据链（provenance，可回放审计） | ❌ | 🟡 部分支持 | ❌ | ❌ | ✅ `provenance_for` |
| 压缩召回（要点 / 已决定 / 仍开放） | ❌ | 🟡 | ❌ | ❌ | ✅ `recall_investigation` |
| 内建知识库（解析 / 切块 / 检索 / 聊天 UI） | ❌ 需自配 | ❌ 需自配 | 🟡 基础 | ❌ 需自配 | ✅ RAGFlow v0.27.2 |
| Agent 工作流画布（48 个算子 / 模板） | ❌ | ❌ | ✅ | 🟡 LangGraph | ✅ 内置 RAGFlow |
| 开箱即用 Web UI | ❌ | 🟡 付费云 | ✅ | ❌ | ✅ |
| 多租户 + API Key 隔离 | ✅ 云版 | ✅ | 🟡 | ❌ | 🟡 记忆按空间隔离；RAGFlow 为单一共享租户，由网关白名单限制 |
| 事件溯源审计日志 | ❌ | 🟡 | ❌ | ❌ | ✅ |
| 部署形态 | OSS + 云 | OSS(Graphiti) + 云 | OSS + 云 | SDK | ✅ 纯自托管 |

> 🟡 = 部分支持 / 需要额外开发。Mem0、Zep、Letta、LangMem 都是优秀的记忆层产品，
> 它们与 agents_memory 的定位差异在于：**它们给智能体"记对话"，agents_memory
> 给分析者"记调查"** —— 并且自带完整的 RAG 引擎与 UI，开箱即用。

## 🎁 功能总览

### 1. 知识库（Datasets）
- **15 种文档切分模板**：General、Q&A、Resume、Manual、Table、Paper、Book、Laws、Presentation、Picture、One、Audio、Email、Tag、Knowledge Graph
- 深度文档理解（DeepDoc）：版面分析、OCR、表格结构识别
- **检索测试页**：上传后立刻测试召回效果，调参不用盲猜
- **知识图谱**：自动抽取实体关系，可视化浏览
- 文件管理器：文件夹、批量上传、文档在线预览

### 2. 聊天助手（Chats）
- 基于知识库的对话，**每个回答附引用块**，点击直达原文
- 可调温度、top_p、上下文窗口、开场白
- 一键生成**嵌入代码**，把助手挂到任意网站（Widget / iframe / API）
- 会话分享链接

### 3. Agent 工作流（Agent Canvas）
- 可视化画布编排：拖拽节点连线即成工作流
- **48+ 内置算子**：检索、分类、改写、迭代、代码执行、SQL 查询、邮件、爬虫……
- 内置搜索工具：Wikipedia、ArXiv、PubMed、Google Scholar、Tavily、SearXNG……
- Agent 模板库：从现成模板一键创建
- 运行日志与调试面板

### 4. 搜索应用（Search Apps)
- 独立的类搜索引擎界面，可指定知识库范围
- 思维导图式结果组织、文档高亮预览
- 同样支持分享与嵌入

### 5. 智能体记忆（Memory）⭐ 核心差异
- **调查级记忆动词**：`start_investigation` → `record_finding` / `record_ruled_out` / `record_claim_provenance` → `recall_investigation`
- **压缩召回**：返回"当前要点 / 已决定 / 仍开放 / 为什么"，而非原始流水
- **结论可辩护**：`provenance_for(claim)` 返回该结论的完整证据链
- 排除项追踪：`what_have_we_ruled_out` 防止重复踩坑

### 6. MCP 服务器
- 在 **Claude Code / Cursor** 等支持 MCP 的客户端中直接使用记忆工具
- API Key 认证（`sk_am_` 前缀，仅存哈希）

### 7. 平台能力
- **多租户 + 团队协作**：成员管理、权限作用域
- **工作空间入口**：选择有权访问的个人或团队空间；团队成员共享空间内的文档集文件，对话记录按账号隔离
- **模型管理**：接入 OpenAI 兼容 API / 各家模型厂商，chat / embedding / rerank / TTS 分类管理
- **提示词模板管理**：个人/团队模板可通过认证后的 `/am/v1/tools` RPC、`am prompts`、MCP 和 Memory Skill 管理。模板需要模型模式（`AGENTS_MEMORY_AGENT_MODE=llm`）：向 `POST /am/v1/agent/messages` 传入 `prompt_template_id`，即可将其用于本轮对话。该接口供智能体调用；用户与文档对话请使用 RAGFlow 的聊天（Chats）。
- **RAGFlow 管理后台**：引擎级服务和用户管理；企业扩展因部署而异
- **HTTP API + Python SDK**：agents-memory 记忆操作通过其 API/MCP/Skill 提供；内置引擎另提供 [RAGFlow Python SDK](ragflow/sdk/python/README.md)

上述工作流、搜索和聊天能力来自内置 RAGFlow 引擎。工作空间网关衔接 agents-memory 登录、空间选择与原生 RAGFlow UI。数据集操作限定在当前空间，团队成员共享文档，聊天记录按 agents-memory 账号隔离；原生 RAGFlow 操作使用服务端配置的 RAGFlow 身份。

## 🚀 快速开始

当前仓库是一个**部分快照**：部分组件仍是设计稿。因此快速开始分为四个层级 ——
三个今天即可运行，一个明确标注尚未通过发布验收。完整的"真实 vs 设计"对照见
[`docs/architecture/component-status.md`](docs/architecture/component-status.md)。

### 前置要求

- **层级 a：** Docker ≥ 24（含 compose）、Docker Compose ≥ v2.26、Python ≥ 3.13
- **层级 b：** Python ≥ 3.13 与 **Postgres 13+**
  （原生 Postgres、[Pigsty](https://pigsty.cc) 或作为普通 Postgres 使用的托管服务均可）
- **层级 c：** 以上全部，外加部分 LangGraph RAG Agent；需要配置 RAGFlow 和模型凭据，尚未通过发布验收（见 component-status.md）
- **层级 d：** Docker Compose ≥ 2.20 与 Python 3.13（主机无需 Node.js），外加一个运行中的 RAGFlow

### （a）A2A 演示舰队 —— 可完整运行

三个演示 Agent + 基础设施跑在 Docker 里，通过 HTTP 端到端驱动：

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
pip install -e .[dev]                                 # 测试依赖
./scripts/gen_secrets.sh                              # 生成 git 忽略的 secrets.env（含舰队密钥）
docker compose --env-file secrets.env -f docker-compose.test.yml up -d --build
source scripts/secrets.sh                             # 导出套件使用的 A2A 密钥
python tests/test_real_a2a.py                         # 端到端 A2A 套件
docker compose --env-file secrets.env -f docker-compose.test.yml down   # 清理
```

### （b）记忆 + 证据链功能 —— 可运行 ⭐

旗舰可用路径：基于 Postgres 的调查级记忆动词，以 MCP 服务器（Claude Code / Cursor）
或 `am` CLI 两种方式提供。

```bash
pip install -e .[dev]
./scripts/gen_secrets.sh        # 生成被 Git 忽略的 secrets.env，然后填写数据库连接配置

# 在任意 Postgres 13+ 上创建数据库、am_migrate / am_app 角色和 schema（幂等）。
# 所有者 DSN 需要 CREATEDB 和 CREATEROLE；已有角色的密码仅在 --reset-passwords 时修改。
AM_PG_OWNER_DSN=<owner dsn> AM_APP_PASSWORD=<app password> \
    AM_MIGRATE_PASSWORD=<migrate password> python scripts/provision_postgres.py

python -m extensions.memory.migrate   # 以 am_migrate 身份应用表结构迁移
set -a; . secrets.env; set +a        # 导出 AGENTS_MEMORY_DSN
am --profile local --as you keys create  # 创建个人 sk_am_ key；明文只显示一次
```

`scripts/provision_postgres.py` 负责初始化数据库、schema、角色和默认权限；迁移命令只创建表。
`am --profile local --as <name> keys create` 直接通过 Postgres 创建 key（不需要编排器），
数据库只保存 key 的哈希。将明文设置为 `AGENTS_MEMORY_API_KEY`，即可供 CLI 和 MCP 服务器使用。
`am auth login` 是另一条可选路径：用原生账户（邮箱与密码）通过 :8009 登录并经 HTTP 创建 key。

然后把 MCP 服务器接入你的 AI 客户端：

```jsonc
// mcpServers 配置 — 密钥经 secrets.env 注入，不落盘到 JSON
{
  "mcpServers": {
    "agents_memory": {
      "command": "bash",
      "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m extensions.memory mcp serve"],
      "cwd": "/absolute/path/to/agents_memory"
    }
  }
}
```

或者使用 CLI（`am investigations list` / `am investigations recall <id>`，用上面创建的密钥认证；`am --help` 列出完整的“名词 动词”命令树）。
管理可复用提示词时，先执行一次 `am auth login`，然后使用 `am prompts list`、
`am prompts create "研究" --prompt "为每个事实提供引用。"`、
`am prompts update <template-id> --name ... --prompt ...` 和
`am prompts delete <template-id>`。API 客户端可在模型模式的 `/agent` 请求中传入已保存模板的 `prompt_template_id`。
分析师完整上手手册：[`docs/RUNBOOK_ANALYST_DOGFOOD.md`](docs/RUNBOOK_ANALYST_DOGFOOD.md)。

### （c）单 Agent RAG 路径 —— 已有部分实现，尚未通过发布验收

`:8009` 的 `POST /agent` 有两条路径：默认模式召回并持久化当前会话范围内的记忆，返回确定性回答；可选的 `AGENTS_MEMORY_AGENT_MODE=llm` 会从已认证租户绑定的 RAGFlow 数据集检索片段，结合记忆和语料调用已配置的 OpenAI 兼容模型，并验证 `[M#]`/`[C#]` 引用和来源标识。配置 RAGFlow MCP 后，模型还可以调用一个只读检索工具继续搜索；平台从服务端解析租户绑定的数据集并固定结果上限，不向模型开放数据集枚举或写操作。隔离代码回归已覆盖此工具循环和跨数据集拒绝。原生 RAGFlow Agent 工作流可在工作空间 UI 中使用，并已在演示中展示。agents-memory 的 `/agent` 是另一条独立的可选编排路径。

`scripts/start_all.sh` 会先检查 RAGFlow (:9380) 与其 MCP (:9382) 已在运行，再启动
:8009 认证/编排器应用；它不会自行启动这两个服务。`bash scripts/stop_all.sh` 停止该
应用进程。Workbench 通过工作空间网关衔接 agents-memory 登录、空间选择与原生 RAGFlow UI。演示覆盖团队空间、共享文档上传与解析、检索、带引用聊天、Search 和 Agent 检索。团队成员共享空间内的文档，聊天记录按 agents-memory 账号隔离。
实现状态与缺口见：[`docs/architecture/component-status.md`](docs/architecture/component-status.md)。

### （d）浏览器中的团队空间

在 Docker Compose 中运行平台栈（API、Postgres 与 Workbench 网关），团队在 RAGFlow 中共享文档。
镜像内构建 UI，主机无需 Node.js 工具链。详见：[首位所有者与团队（英文）](docs/usage/platform-deployment.md#first-owner-and-team)。

#### 首位所有者与团队

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
./scripts/gen_secrets.sh                      # 从模板生成 git 忽略的 secrets.env
python scripts/platform_deploy.py init        # 平台密码（不打印取值）
```

编辑 `secrets.env`：设置 `RAGFLOW_API_KEY` 和 RAGFlow 网络配置。Docker 中的 RAGFlow 见
[Self-hosted RAGFlow in Docker](docs/usage/platform-deployment.md#self-hosted-ragflow-in-docker)；
无需 SMTP 注册服务用户并生成密钥，见
[RAGFlow 租户初始化](docs/usage/ragflow-live-tests.md#one-time-tenant-bootstrap-ragflow-rest-only-no-restarts)。

```bash
python scripts/platform_deploy.py check       # 预检；修复每一行 error
python scripts/platform_deploy.py up
python scripts/platform_deploy.py create-user --email owner@example.com
```

1. `create-user` 打印一次性的设置密码链接。打开它、设置密码，然后在
   `http://127.0.0.1:18081/workbench` 登录。
2. 点击“创建团队”。
3. 打开“管理团队”，按邮箱添加 `bob@example.com`；Bob 会收到邀请邮件。若 `MAIL_BACKEND=none`，
   在添加前运行 `python scripts/platform_deploy.py create-user --email bob@example.com`：
   它打印 Bob 的链接，随后的添加会找到他的账号。
4. “打开”团队空间，在其 RAGFlow 数据集中上传并解析文档，然后在 RAGFlow 聊天（Chats）中提问。
   Bob 能看到同一个空间卡片和文档。

## 🧠 工作原理

```mermaid
flowchart TB
    subgraph client["你的入口"]
        UI["浏览器界面（工作空间入口）"]
        CC["Claude Code / Cursor<br/>(MCP)"]
    end
    subgraph platform["agents_memory"]
        ORCH["LangChain 编排器 (8009)<br/>owns memory · auth · audit"]
        MEM["记忆楔 MCP (stdio)<br/>start_investigation / record_finding / recall"]
        GW["工作空间网关<br/>身份 · 成员关系 · 文档集范围"]
        RF["RAGFlow 引擎 (9380) + RAGFlow MCP (9382)<br/>解析 · 检索 · 对话 · Agent"]
        A2A["A2A 协议<br/>agent ↔ agent"]
    end
    DB[("Postgres（原生或 Pigsty）<br/>记忆 · 账户 · 租户 · 审计")]

    UI --> GW --> RF
    CC --> MEM
    ORCH --> RF
    ORCH --> DB
    MEM --> DB
    RF --> A2A
```

**Memory ≠ Artifact**：智能体记忆（会话、事实、结论、审计）归编排器所有，存
Postgres；业务产物（解析后的文档、切块、向量）归 RAGFlow 引擎所有。
两层解耦，各自独立伸缩。完整架构见
[`docs/architecture/overview.md`](docs/architecture/overview.md)。

## 🧪 测试

默认 `pytest` 按 `pyproject.toml` 中的 `testpaths` 选择 `tests/`、`extensions/testing/` 和
`extensions/custom_services/langchain_agent/`（不包含 `ragflow/`）。Memory 套件不在默认选择中，
需单独运行。历史测试数量只代表对应日期的快照，不代表当前工作树的结果。

```bash
pip install -e .[dev]
ruff check .
pytest                                                  # 单元 + 门禁测试
docker compose -f docker-compose.test.yml up -d --build # A2A 多智能体测试舰队
python tests/test_real_a2a.py                           # 端到端 A2A 套件
```

## 🗺️ 路线图

- [ ] 加强记忆混合召回，结合语义检索与结构化检索
- [ ] 简化 agents-memory 登录与工作空间进入流程，让账号会话可持续衔接到 RAGFlow、无需手动管理 key；CLI 和 MCP 继续支持 API Key 认证
- [ ] 提供可选的管理员监控面板，支持团队运营
- [ ] 简化一键部署完整技术栈的流程，并清楚说明本地数据与外部依赖

## 🌍 社区与支持

- 📖 架构与组件状态：[`docs/architecture/`](docs/architecture/README.md)
- 🧭 分析师上手手册：[`docs/RUNBOOK_ANALYST_DOGFOOD.md`](docs/RUNBOOK_ANALYST_DOGFOOD.md)
- 🔐 密钥管理：[`SECRETS.md`](SECRETS.md)
- 🐛 问题反馈：提 GitHub Issue

欢迎 PR！贡献流程见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

## ⚖️ License

本项目基于 [MPL-2.0](LICENSE) 开源。内含的 RAGFlow 引擎遵循其原许可证，
参见 [`NOTICE`](NOTICE)。

<div align="center">

**如果 agents_memory 对你有用，给个 ⭐ 让更多人看到**

</div>
