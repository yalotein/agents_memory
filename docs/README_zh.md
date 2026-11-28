<div align="center">

<img src="ragflow/web/public/logo.svg" alt="agents-memory" width="160"/>

# agents-memory

**为团队和团队的 AI 助手提供的共享知识库与记忆，可完全自托管。**

[![License: MPL-2.0](https://img.shields.io/badge/License-MPL--2.0-blue.svg)](../LICENSE)
[![Engine: RAGFlow v0.27.2](https://img.shields.io/badge/Engine-RAGFlow%20v0.27.2-1a73e8)](https://github.com/infiniflow/ragflow)

[English](../README.md)

</div>

## agents-memory 是什么？

agents-memory 把开源的文档检索与对话引擎 [RAGFlow](https://github.com/infiniflow/ragflow)
变成团队协作的地方。团队只需上传一次文档，团队里的每个人都能检索、对话和批注这些文档。
你的 AI 助手（例如 Claude Code 或 Cursor）可以使用同样的文档，还能获得跨会话保留的记忆：
它查到了什么、排除了什么，以及每个结论背后的证据。

所有组件都运行在你自己的机器上。文档和记忆保存在你自己的 Postgres 数据库和 RAGFlow 中。

## 你可以用它做什么

- **在共享的团队空间中协作。** 每个人都有一个个人空间，每个团队也有自己的空间。通过邮箱邀请成员；
  他们能看到团队的文档，看不到其他内容。
- **检索文档并基于文档对话。** 上传 PDF、Word、幻灯片或网页。RAGFlow 会解析它们，
  每个回答都会链接到出处原文。
- **批注文档。** 在文档预览中选中一段文字，为自己或整个团队留下批注。
- **为 AI 助手提供记忆。** 助手会记录发现、已排除的思路和结论的来源，下次会话可以接着做。
- **按你习惯的方式使用。** 同样的功能可以在浏览器中使用，也可以通过 MCP（供 AI 助手使用）、
  `am` 命令行工具或 HTTP API 使用。

## 各部分如何协作

```mermaid
flowchart LR
    people["团队成员<br/>（浏览器）"] --> wb["Workbench<br/>登录、空间、团队"]
    wb --> rf["RAGFlow<br/>文档、检索、对话"]
    agents["AI 助手<br/>（MCP、am 命令行、HTTP API）"] --> api["agents-memory API"]
    wb --> api
    api --> pg[("Postgres<br/>账号、团队、记忆")]
    api --> rf
```

- **Workbench** 是成员登录的网页应用。你在这里选择一个空间，它会只为这个空间打开 RAGFlow 的页面。
- **RAGFlow** 负责保存和检索文档。每个空间在 RAGFlow 中都有自己的私有区域（称为 *tenant*，租户），
  因此一个团队永远看不到另一个团队的文件。
- **agents-memory API** 负责账号、团队、访问密钥和助手记忆，这些数据保存在 Postgres 中。

更多内容见[架构概览](architecture/overview.md)（英文）。

## 快速开始

下面的步骤用 Docker 在一台机器上为团队部署 agents-memory。如果你只想为自己的 AI 助手提供记忆，
不需要共享文档，请参阅[不使用 RAGFlow 的助手记忆](usage/agent-memory-only.md)（英文）。

**你需要：**

- Docker，以及 2.20 或更新版本的 Docker Compose
- Python 3.13
- 一个嵌入模型的 API 密钥，RAGFlow 用它为文档建立索引。文档中的示例使用
  [DashScope](usage/keys/dashscope/README.md)。
- 一个对话模型的 API 密钥，RAGFlow 用它回答问题。文档中的示例使用
  [OpenRouter](usage/keys/openrouter/README.md)。

第一次启动需要一些时间，因为 Docker 要下载多个镜像。

### 1. 获取代码并创建配置文件

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
./scripts/gen_secrets.sh                  # 生成 secrets.env，并填入随机密码
python scripts/platform_deploy.py init    # 补充数据库密码
```

所有配置和密码都保存在同一个文件 `secrets.env` 中，git 会忽略它。这些命令不会打印任何密码。
每项配置的说明见 [secrets.md](usage/secrets.md)。

### 2. 启动 RAGFlow

```bash
python scripts/platform_deploy.py ragflow-env   # 生成 RAGFlow 自己的配置文件
docker compose -f ragflow/docker/docker-compose.yml --profile cpu up -d
```

接下来告诉 agents-memory 如何使用 RAGFlow。打开 `secrets.env`，填写：

- **RAGFlow 服务密钥**（`RAGFLOW_API_KEY`），以及平台访问 RAGFlow 的地址。
- **供 agents-memory 使用的 RAGFlow 管理员账号**（`RAGFLOW_PROVISIONER_EMAIL` 和
  `RAGFLOW_PROVISIONER_PASSWORD`）。agents-memory 用它在 RAGFlow 中为每个空间创建私有区域。
  这个账号只需用 RAGFlow 的管理工具创建一次。
- **模型密钥**：嵌入模型密钥，以及对话模型密钥和模型名称。

[RAGFlow 配置指南](usage/platform-deployment.md#self-hosted-ragflow-in-docker)（英文）
说明了每一项的来源，也介绍了如何创建管理员账号，以及如何在没有邮件服务器的情况下创建服务密钥。

### 3. 启动 agents-memory 并创建第一个账号

```bash
python scripts/platform_deploy.py check     # 检查配置；按提示修正所有问题
python scripts/platform_deploy.py up        # 启动 API、数据库和 Workbench
python scripts/platform_deploy.py create-user --email you@example.com
```

`create-user` 会打印一个一次性链接。打开它，设置密码，然后在
<http://127.0.0.1:18081/workbench> 登录。

### 4. 创建团队并添加文档

1. 在 Workbench 中点击 **Create team**（创建团队）。
2. 在新团队的 **Members**（成员）标签页中，通过邮箱添加成员。如果还没有配置邮件，
   请先为每位成员运行一次 `create-user`，再把它打印的链接发给对方。
3. 打开团队空间。上传文档并开始解析，解析完成后在 **Chats**（对话）中提问。

现在，你的团队成员打开这个团队时会看到相同的文档。

### 5. 连接你的 AI 助手（可选）

在 Workbench 中打开 **Access keys**（访问密钥）并创建一个密钥。把它放进启动助手的
shell 的环境变量 `AGENTS_MEMORY_API_KEY` 中。然后把 agents-memory 添加到你的助手中。
以 Claude Code 为例：

```bash
claude mcp add --transport http agents-memory http://127.0.0.1:18080/am/v1/mcp/ \
  --header 'Authorization: Bearer ${AGENTS_MEMORY_API_KEY}'
```

请保留单引号：Claude Code 会按原样保存 `${AGENTS_MEMORY_API_KEY}`，并在连接时读取该变量，
因此密钥不会写入它的配置文件。

现在你的助手可以检索空间中的文档，并保存调查笔记。
[分析师指南](RUNBOOK_ANALYST_DOGFOOD.md)（英文）演示了一次完整的使用过程。

## 下一步看什么

| 我想…… | 阅读 |
| --- | --- |
| 了解 Workbench：空间、团队、数据集、批注 | [空间与批注](usage/workspaces-and-annotations.md) |
| 邀请成员、重置密码、配置邮件 | [账号](usage/accounts.md)和 [Resend 密钥指南](usage/keys/resend/README.md) |
| 为团队部署、放到私有网络后面、做备份 | [部署](usage/platform-deployment.md) |
| 日常运维：数据保留、升级、密钥轮换 | [运维](usage/operations.md) |
| 通过 MCP 或 `am` 命令行使用助手记忆 | [不使用 RAGFlow 的助手记忆](usage/agent-memory-only.md)和[分析师指南](RUNBOOK_ANALYST_DOGFOOD.md) |
| 让助手上传和检索文档 | [助手的文档工具](usage/corpus-file-ingest.md) |
| 从旧版本升级 | [升级到 0.3](usage/upgrading-to-0.3.md) |
| 查看哪些功能已完成、哪些还不完整 | [组件状态](architecture/component-status.md) |
| 了解设计 | [架构](architecture/README.md) |
| 参与开发、运行测试，或试用多助手演示 | [贡献指南](CONTRIBUTING.md)和[测试与开发](architecture/testing-and-development.md) |

完整的文档列表见[文档索引](index.md)。除本页外，文档均为英文。

## 项目状态

当前版本是 agents-memory 0.3.1。团队空间、文档共享、批注和助手记忆已可端到端使用，
并由一套真实环境验收测试覆盖。部分功能仍不完整，例如可选的内置助手。
[组件状态页](architecture/component-status.md)列出了哪些已完成、哪些尚未完成。

## 许可证

agents-memory 采用 [MPL-2.0](../LICENSE) 许可证。内置的 RAGFlow 引擎保留其原有许可证，
见 [NOTICE](../NOTICE)。
