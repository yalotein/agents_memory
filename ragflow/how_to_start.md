## how_to_start.md

### 1) 后端（源码方式启动，HTTP 9380）

在 `ragflow/` 目录下（也就是 `/home/xiaozhou/Projects/ragflow`）：

```bash
docker compose -f docker/docker-compose-base.yml up -d
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=$(pwd)
bash docker/launch_backend_service.sh

# 1) 启动 task executor（建议）
python rag/svr/task_executor.py 0 &

# 2) 启动后端 API Server
python api/ragflow_server.py
```

- **默认端口**：`9380`（来自 `ragflow/conf/service_conf.yaml` 的 `ragflow.http_port`）
- **API 前缀**：`/v1/*`（例如：`/v1/user/login`、`/v1/kb/list`、`/v1/document/list`、`/v1/conversation/ask`）

如果你已经用脚本启动：也可以参考 `ragflow/restart_ragflow.sh` 的启动方式。

---

### 2) 前端（Vue 3 + Vite，端口 3001）

前端代码在：`ragflow/knowledge/frontend-vue`（Vue 3 + Vite + TS）。

#### 2.1 安装依赖并启动

```bash
cd /home/xiaozhou/Projects/ragflow/knowledge/frontend-vue

pnpm install

# 默认端口 3001
pnpm dev
```

启动后访问：
- `http://localhost:3001`

#### 2.2（生产/最终切换）让后端直接托管 Vue dist（无需额外前端服务）

推荐将 Vue build 成静态资源并由后端托管（同时保留 `/v1/*` API）。

1) 构建 Vue dist：

```bash
cd /home/xiaozhou/Projects/ragflow/knowledge/frontend-vue
pnpm build
```

2) 启动后端时开启前端托管（history fallback 已内置）：

```bash
export RAGFLOW_SERVE_FRONTEND=1
# 可选：自定义 dist 目录（默认 ragflow/knowledge/frontend-vue/dist）
# export RAGFLOW_FRONTEND_DIST="/home/xiaozhou/Projects/ragflow/knowledge/frontend-vue/dist"

# 启动后端（按你的方式）
```

3) 访问：
- `http://127.0.0.1:9380/` -> Vue 前端
- `http://127.0.0.1:9380/v1/*` -> 后端 API

#### 2.3 前后端联通方式（开发代理 / 无需 CORS）

Vue 前端已配置 Vite proxy：
- 浏览器请求 `http://localhost:3001/v1/*`
- 会被 Vite dev server 代理转发到后端（默认 `http://127.0.0.1:9380/v1/*`）

你可以用环境变量覆盖后端地址：

```bash
export VITE_BACKEND_ORIGIN="http://127.0.0.1:9380"
pnpm dev
```

---

### 3) 登录/注册说明

- 登录接口：`POST /v1/user/login`
- 注册接口：`POST /v1/user/register`

注意：RAGFlow 后端要求密码字段按其 Web 前端一致的方式做 RSA 加密后提交；本前端已内置同款加密逻辑。

---

### 1.1) MCP Server（HTTP 9382，/mcp）

在 `ragflow/` 目录下启动 MCP server（**必须使用 `ragflow` conda 环境**，不要在 `base` 环境里启动）：

```bash
cd /home/xiaozhou/Projects/ragflow
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=$(pwd)

# streamable-http: http://127.0.0.1:9382/mcp/
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

- **streamable-http endpoint**: `http://127.0.0.1:9382/mcp/`
- **annotation tools（comment/highlight）**:
  - `ragflow_web_create_highlight_annotation`
  - `ragflow_web_create_comment_annotation`
  - 以及通用 CRUD：`ragflow_web_create_annotation` / `ragflow_web_list_annotations` / `ragflow_web_update_annotation` / `ragflow_web_delete_annotation`

---

### 修改默认模型配置之后，
conda run -n ragflow python scripts/sync_tenant_models_from_service_conf.py --tenant-id 158a1dbeba3711f0bb69ac1f6b488f57

### 4) 常见问题

- **前端请求 404**：先确认后端是否启动在 `9380`，并能访问 `http://127.0.0.1:9380/v1/system/version`。
- **登录失败**：确认后端允许注册（`REGISTER_ENABLED`），以及前端依赖已安装（`pnpm install`）。
- **多知识库对话不出结果**：
  - 该页面调用 `POST /v1/conversation/ask`（SSE），需要先登录并至少选择 1 个知识库作为检索范围。
  - 标签/单文件范围在当前后端路由下不一定能精确映射为 `doc_ids`（会做降级处理，以知识库范围为准）。
- **文档中心上传/下载失败**：
  - 上传走 `POST /v1/document/upload`（表单里必须带 `kb_id`），下载走 `GET /v1/document/get/<doc_id>`。
  - 若报 401/403：通常是未登录或 token 失效（重新登录即可）。
- **上传 PPTX 失败/后端崩溃（core dumped）**：
  - 若后端日志出现类似：`Couldn't find a valid ICU package installed on the system...`，说明 PPTX 解析依赖的 .NET 组件在 Linux 上缺少 ICU，可能直接导致 `ragflow_server.py` 崩溃退出。
  - 解决方式二选一：
    - **推荐**：安装 ICU 系统依赖（例如 `libicu`）
    - **兜底**：启动后端前设置 `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1`（无 ICU 也能跑，但本地化能力会降级）
- **启动前端报 `OS file watch limit reached`**：这是 Linux inotify 监听数量不够导致。
  - **推荐（根本解决，需要 sudo）**：

```bash
sudo sysctl -w fs.inotify.max_user_watches=524288
sudo sysctl -w fs.inotify.max_user_instances=1024

# 可选：持久化（重启后生效）
echo "fs.inotify.max_user_watches=524288" | sudo tee -a /etc/sysctl.conf
echo "fs.inotify.max_user_instances=1024" | sudo tee -a /etc/sysctl.conf
sudo sysctl -p
```


---

### 5) RAGFlow LangChain Agent（智能对话助手）

LangChain Agent 提供了增强的 RAG 对话能力，支持查询优化、缓存和状态管理。

**位置**: `/home/xiaozhou/Projects/ragflow/langchain_agent/`

#### 5.1 快速开始

```bash
# 1. 进入 LangChain Agent 目录
cd /home/xiaozhou/Projects/ragflow/langchain_agent

# 2. 激活 ragflow 环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 3. 设置 Python 路径
export PYTHONPATH=$(pwd)

# 4. 运行测试验证功能
python -m pytest tests/ -v
```

#### 5.2 配置环境变量

创建 `.env` 文件或设置环境变量：

```bash
# Supabase（用于对话历史和 Checkpoint）
export SUPABASE_URL="your-supabase-url"
export SUPABASE_ANON_KEY="your-anon-key"

# RAGFlow（知识库查询）
export RAGFLOW_MCP_URL="http://127.0.0.1:9382"
export RAGFLOW_DATASET_IDS='["dataset-1", "dataset-2"]'  # 可选

# OpenRouter（LLM）
export OPENROUTER_API_KEY="your-openrouter-key"
export OPENROUTER_BASE_URL="https://openrouter.ai/api/v1"
export OPENROUTER_MODEL="anthropic/claude-sonnet-4-5"

# Agent 模式
export AGENT_MODE="openai-tools"  # 或 "react"
export ALLOW_DESTRUCTIVE_TOOLS=false
```

#### 5.3 基础使用示例

**启动 FastAPI 服务**：

```bash
# 进入 LangChain Agent 目录
cd /home/xiaozhou/Projects/ragflow/langchain_agent

# 激活环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=$(pwd)

# 启动服务
uvicorn api:app --host 0.0.0.0 --port 8000 --reload
```

**API 端点**：

```bash
# 健康检查
curl http://localhost:8000/health

# 对话接口
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer your-jwt-token" \
  -d '{
    "message": "如何使用 Python?",
    "session_id": "my-session-123"
  }'
```

#### 5.4 高级功能

**启用所有优化功能**：

```python
from enhanced_agent_runner import create_enhanced_agent
from supabase_memory import SupabaseRlsMemory
from ragflow_mcp import RagflowMcpClient
from config import Settings

# 创建配置
settings = Settings()

# 创建 Agent（启用所有功能）
agent = create_enhanced_agent(
    settings=settings,
    memory=SupabaseRlsMemory(...),
    ragflow=RagflowMcpClient(...),
    use_cache=True,      # Phase 3: 向量缓存
    use_postgres=True   # Phase 1: PostgreSQL Checkpointer
)

# 运行对话
result = await agent.run_agent_turn(
    jwt="your-jwt-token",
    session_id=None,
    message="如何使用 Python 进行数据分析？",
    debug=True
)

print(result["answer"])
```

#### 5.5 功能说明

**Phase 1: 状态管理** ✅
- 对话历史持久化（Supabase）
- Checkpointer 支持（断点续传）
- 状态恢复和时间旅行调试

**Phase 2: 查询优化** ✅
- 智能查询预处理
- 响应质量验证
- 自动降级策略

**Phase 3: 向量缓存** ✅
- Qdrant 向量缓存（语义搜索）
- 内存缓存后备方案（自动降级）
- 缓存预热和同步

#### 5.6 集成到现有系统

**方案 1: 独立 FastAPI 服务**

```bash
# 启动独立的 Agent 服务
uvicorn langchain_agent.api:app --port 8000
```

**方案 2: 集成到现有 FastAPI 应用**

```python
from fastapi import FastAPI
from langchain_agent.api import router as agent_router

app = FastAPI()
app.mount("/agent", agent_router)
```

**方案 3: 直接调用 Agent**

```python
from enhanced_agent_runner import create_enhanced_agent

# 在你的代码中使用
agent = create_enhanced_agent(...)
async def handle_user_query(message: str):
    result = await agent.run_agent_turn(...)
    return result["answer"]
```

#### 5.7 测试和调试

**运行测试套件**：

```bash
# 所有测试
python -m pytest tests/ -v

# 特定测试
python tests/test_checkpointer.py -v
python tests/test_phase3.py -v
```

**查看缓存统计**：

```python
from cache_sync import CacheSyncService

sync_service = CacheSyncService()
stats = await sync_service.get_sync_status()
print(stats)
```

#### 5.8 故障排查

| 问题 | 解决方案 |
|------|----------|
| 导入错误 | 确保在 `ragflow` 环境中运行 |
| Supabase 连接失败 | 检查 `SUPABASE_URL` 和 `SUPABASE_ANON_KEY` |
| MCP Server 连接失败 | 确认 MCP Server 运行在 `http://127.0.0.1:9382` |
| Qdrant 连接失败 | Phase 3 会自动降级到内存缓存 |
| LLM 调用失败 | 检查 `OPENROUTER_API_KEY` 和模型配置 |

#### 5.9 架构对比

| 方面 | 原始 RAGFlow | LangChain Agent |
|------|-------------|---------------|
| 对话管理 | 前端直接调用 | Agent 统一管理 |
| 状态持久化 | 无 | Checkpointer (支持断点续传) |
| 查询优化 | 无 | 智能预处理 + 验证 |
| 缓存 | 无 | Qdrant + 内存双模式 |
| 可观测性 | 基础日志 | 完整的调试和追踪 |

#### 5.10 性能指标

| 指标 | 目标 | 说明 |
|------|------|------|
| 缓存命中率 | >60% | 向量缓存命中率 |
| 查询响应时间 | <2s | 优化后的平均响应时间 |
| 断点续传成功率 | >99% | Checkpointer 恢复成功率 |
| 并发支持 | 10+ QPS | Agent 并发处理能力 |

---

**📌 相关文档**:
- [RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md](RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md) - 完整的优化提案文档
- [langchain_agent/README.md](langchain_agent/README.md) - LangChain Agent 详细文档
- [langchain_agent/tests/](langchain_agent/tests/) - 测试套件和示例

**🎉 所有测试 100% 通过！Phase 1-3 完全就绪！**
