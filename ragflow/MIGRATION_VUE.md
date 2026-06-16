# Vue 前端迁移进度（方案 A：Next 与 Vue 并行，最终全量切换到 Vue）

## 目标

- **短期**：Vue 版能独立登录、调用 `/v1/*`，并优先跑通高频核心页面（多知识库对话）。
- **中期**：逐页把 Next/React 功能迁移到 Vue，Vue 覆盖面达到 100%。
- **最终**：切换默认前端到 Vue，**下线** `ragflow/knowledge/frontend`（Next）。

## 当前状态（已完成）

- **Vue 项目骨架**：`ragflow/knowledge/frontend-vue`（Vue 3 + Vite + TS）
- **开发代理**：`/v1/*` 代理到后端（见 `frontend-vue/vite.config.ts`）
- **最小登录能力**：
  - `src/views/Login.vue`：登录 / token 导入，写入 `localStorage.token`
  - `src/router/index.ts`：最小路由守卫（无 token -> `/login`）
- **API 迁移（部分）**：
  - `src/lib/api/ragflowConversation.ts`：conversation CRUD + SSE completion（支持 `kb_scopes` / `doc_ids`）
  - `src/lib/api/knowledgeBases.ts`：KB 列表
  - `src/lib/api/documents.ts`：文档聚合列表 + infos/run/轮询（索引预检）
  - `src/lib/api/tags.ts`：tags 聚合
- **多知识库对话（核心）**：`src/views/MultiChat.vue`
  - scope 选库/选文件（kb_scopes）
  - per-conversation scope 持久化（localStorage）
  - 发送前索引预检（run/status/chunk_num）
  - 引用来源展示（含“未召回”）

## 待迁移清单（按优先级）

### P0（确保 Vue 能替代 Next 的主路径）

- **知识库列表/详情（DashboardHome）**
  - 列表、创建、编辑、删除
  - KB 详情页（文档列表、配置）
- **文档管理**
  - 上传、解析/索引进度、删除
  - 文档预览（pdf/md/txt）
- **直接对话（DirectChat）**
  - 单知识库 / 无知识库模式对齐 Next
  - 引用来源展示与 UI 体验一致

### P1（体验与一致性）

- 统一 UI 组件与样式（对齐现有设计系统）
- 更完整的 scope 规则（tag / docInclude / docExclude）与 UI
- 更精细的错误处理与提示（401、后端 code!=0、SSE 异常）

### P2（最终切换与下线）

- 将部署/入口从 Next 切到 Vue（构建、静态资源、反向代理）
- 移除 Next 前端与相关配置（rewrites、依赖、文档）

## 切换策略（最终下线 Next）

1. Vue 覆盖 P0 页面且线上验证稳定
2. 将默认入口路由/反向代理指向 Vue
   - 选项 A（推荐）：后端托管 Vue dist  
     - 启动后端前设置：`RAGFLOW_SERVE_FRONTEND=1`
     - 默认 dist：`ragflow/knowledge/frontend-vue/dist`
3. 下线/移除 Next（已完成）：删除 `ragflow/knowledge/frontend`，同步更新文档与 CI


