# 计划：拉起全部后端服务，供 Web 前端使用（2026-08-26）

> 目标：在本机启动所有后端依赖，让用户能在浏览器里打开 RAGFlow Web 并完整使用
> （注册/登录 → 知识库 → 对话），并附带本仓库的 MCP(9382) / 编排器(8009) /
> 记忆层。全程对接**线上 Pigsty Supabase 栈**——只做增量操作，零破坏性操作。

## 本机现状（2026-08-26 实测，与文档不一致处以实测为准）

- 仓库路径：`/home/xiaozhou/Projects/agents_memory`（分支 `master`）。
- **本机就是 Pigsty 管理节点**（`100.77.136.33`，hosts 别名 `i.pigsty`、`sss.pigsty`）：
  Patroni + Postgres 跑在 `:5432`（数据目录 `/pg/data`），pgbouncer `:6432`，
  MinIO 原生部署 `:9000/:9001`，Kong `:8000/:8443`，supabase-* 全套容器健康。
- 用户 `xiaozhou` 在 `docker` 组内，但**没有免密 sudo**。
- conda 环境 `ragflow` 已存在。
- 按此前 T7 计划已配置好：Postgres 角色 `ragflow`（拥有 `ragflow` schema）、
  `am_app`/`am_migrate`（拥有 `agents_memory` schema），loopback scram HBA 已含这些角色。
- 六月以来丢失/未运行：`secrets.env`（git-ignore，不存在）、
  `ragflow/conf/local.service_conf.yaml`（生成物，不存在）、RAGFlow 未运行、
  无 Redis、无 Infinity、MinIO 里未见 `ragflow` 用户。

## 步骤

- [x] 1. 摸清线上栈并找回凭据（2026-08-26 完成）
- [x] 2. 重建 `secrets.env` + 渲染 RAGFlow 配置（`conf/local.service_conf.yaml` 已生成，与
      secrets.env/valkey 容器密码一致，2026-08-27 校验通过）
- [x] 3. 部署增量基础设施：`ragflow-valkey`(127.0.0.1:6379) + `ragflow-infinity`(127.0.0.1:23817)
      两容器 Up。
- [x] 4. MinIO `ragflow` 用户已配置（RAGFlow healthz 报 storage:ok）。
- [x] 5. RAGFlow 后端 (9380) 运行中：`/v1/system/healthz` 全绿
      (db/doc_engine/redis/storage 全 ok)。注意 task_executor 需 `NLTK_DATA=$RAGFLOW_DIR/nltk_data`
      环境变量（否则 wordnet 加载失败崩溃）；2026-08-27 已带该变量重启（PID 见 ps）。
- [x] 6. Web 前端 (umi dev)：2026-08-27 起来了，但有两个坑：
      - **必须用 node v20**（`~/Softwares/node20/bin`；node 24 缺 `http_parser` 报错）。
      - **必须保持 stdin 打开启动**：tailwind `--watch` 在 stdin EOF 时立即退出
        （tailwindcli 防僵尸机制），umi 的 tailwindcss 插件用 `stdio:inherit` spawn 它，
        后台 `< /dev/null` 启动会导致 tailwind 秒退 → 插件 5s 超时 → umi `process.exit(1)`。
        启动命令：`sleep infinity | npx cross-env UMI_DEV_SERVER_COMPRESS=none umi dev`。
      - umi 实际绑定 **9222**（`PORT=8080` 未生效，9222 是其内置端口）。前端 → 9380 代理已验证。
- [x] 7. MCP self-host (9382, api-key `ragflow-mcp-test-token`) + 编排器 (8009,
      `python -m langchain_agent`，PYTHONPATH=ragflow+extensions/custom_services) 均运行中。
- [ ] 8. 浏览器全流程验证（注册/登录→知识库→对话）：**待用户在浏览器中测试**。

## 安全护栏

- 不盲改 Pigsty 托管文件；优先用 ALTER ROLE 重置密码而非新建角色。
- MinIO 只做 `mcli admin user add`/策略绑定新增 `ragflow` 用户；绝不碰 s3user_data/pgbackrest。
- Infinity 仅绑定 127.0.0.1，并设置 docker 内存上限。
- 秘钥绝不打印到日志或提交入库。
