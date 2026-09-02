# 计划：拉起完整后端 + 盘点 Web 功能 + App 风格 README（2026-09-01）

> 目标（用户口述）：
> 1. 打开 `agents_memory` 的后端，让用户能在前端测试 RAGFlow 所有功能，并给出**功能清单**。
> 2. 把工程化的 `README.md` 重写成 **App 类型** 的 README（参考 RAGFlow 等 repo：详细、多图、有视频）。
>    我先完成所有能完成的；需要用户自己做的（截图/录屏/logo）明确列出。

## 现状（2026-09-01 实测）

- 栈大部分已在跑：RAGFlow API 9380、MCP 9382、编排器 8009、umi dev 9222、task_executor。
- **问题**：`ragflow-infinity` 容器 Exited(132)，`/v1/system/healthz` 报 `doc_engine: nok`。
- 崩溃点：启动恢复 HNSW 索引时 `I8IPAVX` SIMD 指令 SIGILL（Illegal instruction）——
  Infinity v0.6.1 二进制与 CPU/数据状态在 AVX 路径上不兼容（或持久化数据损坏）。
  奇怪点：CPU 实际支持 avx512 全家，理论上不该 SIGILL；更可能是持久化数据/索引损坏。
- 本地另有 `infiniflow/infinity:v0.6.15` 和 `elasticsearch:8.11.3` 镜像可用。

## 步骤

- [x] 1. 修复 Infinity：数据卷基本为空（persistence 仅 1 个文件、WAL 88KB，316MB 全是
      崩溃循环留下的 catalog 元数据），无真实数据损失风险。方案：旧数据挪入卷内
      `_broken_20260901/` 备份子目录 → 容器以空数据重建（配置与原容器完全一致：
      v0.6.1、23817 仅绑 127.0.0.1、mem 4g）。启动恢复无 WAL 可回放 → 不再触发 SIGILL。
- [x] 2. `/v1/system/healthz` 全绿（db/doc_engine/redis/storage 全 ok）。
      收尾：44 篇文档在 PG 里的 parse 进度重置为 0（旧向量已随卷清理，UI 可重新 parse）。
- [x] 3. 盘点 `ragflow/web` 路由/页面 → 功能清单已交给用户（见会话）。
- [x] 4. 新 README 已写入 `README.md`（app 风格，参考 RAGFlow 官方 README 结构）。
      图片/视频以 `TODO(you)` 注释占位，资源目录 `docs/assets/` 已建。
- [x] 5. "需要用户做的事"清单已交给用户（见会话）。
- [x] 6. **实机截图 + demo GIF（2026-09-02 追加）**：headless Chrome（Playwright，
      系统 chrome channel）注册 demo 账号（demo@agents-memory.dev）→ 造数据
      （KB "Product Handbook" + 3 篇 md 文档 + 解析 + "Product Assistant" 助手 +
      一轮带引用的真实对话）→ 截 13 张功能页图（docs/assets/screenshots/）→
      ffmpeg 拼 5 页轮播 demo.gif（783KB）→ 已嵌入 README（hero GIF + 截图表格）。
      脚本：`scripts/capture_screenshots.py`、`scripts/seed_demo_data.py`、
      `scripts/ragflow_page_api.py`。

## 追加发现与修复（2026-09-02）

- **Infinity v0.6.1 二进制在本机不可用**：修好启动崩溃后，真实向量插入时再次 SIGILL
  （HNSW InsertVecs/LVQCosDist AVX 路径）。v0.6.15 服务端与 PyPI 上最高 0.6.10 的
  SDK 协议不兼容（服务端 expected 0.6.15, connecting 0.6.10）。**最终方案：切换
  doc engine 到 Elasticsearch 8.11.3**（容器 ragflow-elasticsearch，127.0.0.1:1200，
  ES_JAVA_OPTS=1g heap，卷 ragflow_es_data），`DOC_ENGINE=elasticsearch`（secrets.env
  已改），解析/检索/对话全部验证可用。ragflow-infinity 容器已停（保留）。
- **vendored 代码 bug 修复 2 处**（ragflow/api/apps/document_app.py run() 路由）：
  1) `_scheduler_submit_document_job` 未定义（NameError）→ 改为
     `DocumentService._scheduler_submit_document_job`（staticmethod 实际定义于
     api/db/services/document_service.py:744）；
  2) `task_type=req["run"]` 传 int 触发 beartype 校验失败 → `str(req["run"])`。
  这两处需要 task_executor + ragflow_server 重启生效（均已重启）。
- **Web API 认证方式**：前端 localStorage 的 `Authorization` 是 itsdangerous 签名
  token（`Serializer(SECRET_KEY)`），请求头需带 `Authorization: <该签名值>`；
  Flask session cookie 只用于登录跳转。api() helper 已封装（ragflow_page_api.py）。
- **坑**：conversation/set 创建会话必须带 `is_new: true`，且所属 dialog 的
  prompt_config 必须含 `prologue`；kb/create 必须传 `embd_id`（取 tenant_info）；
  document/list 与 kb/list 是 POST。
- **内存**：16GB 机器全栈 + headless Chrome 截图会打满内存（load 116）。
  已释放：supabase-analytics 容器停掉（622MB，可选日志服务）、ES heap 2g→1g。
  截图时 chrome 用 `--js-flags=--max-old-space-size=512 --disable-dev-shm-usage`。

## 执行日志

- 2026-09-01: 建plan；确认栈状态；infinity 崩溃复现（docker start → Exited 132，
  SIGILL at I8IPAVX during HNSW build/recovery）。
- 2026-09-01: infinity 修复完成（见步骤 1），healthz 全绿；文档进度重置。
- 2026-09-01: 功能清单盘点（routes.ts、Operator 枚举、DocumentParserType、
  api/apps 模块、memory server 工具名）；README 重写完成。
- 2026-09-02: Infinity 再次崩溃（真实向量插入 SIGILL）→ 切 ES 8.11.3，全绿。
  修 2 个 vendored bug；造 demo 数据；截图 13 张 + demo.gif；README 嵌图完成。
