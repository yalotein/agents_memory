## Supabase Self-Hosting (Method 2: Docker Compose) From Zero to Production (Corporate Intranet for 20 Users)

This guide is for deploying Supabase **to your own server** (data stays local/intranet), and using it as the **memory storage** for this project's `ragflow/langchain_agent` (only stores `chat_sessions/chat_messages`, documents/chunking/annotation still go through RAGFlow).

参考官方文档：
- [Self-Hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker)
- [Self-Hosting](https://supabase.com/docs/guides/self-hosting)
- 官方 compose 模板（对照）：[supabase/supabase docker-compose.yml](https://github.com/supabase/supabase/blob/master/docker/docker-compose.yml)

---

### 0. 你将得到什么

部署完成后，你会得到（默认通过 API 网关 Kong 暴露在同一个端口）：
- **Supabase API 网关（Kong）**：`http://<你的服务器>:8000`
  - REST：`/rest/v1/*`
  - Auth：`/auth/v1/*`
  - Storage：`/storage/v1/*`（本项目可不用）
- **Supabase Studio**：同样通过 `:8000` 访问（带 Basic Auth）
- **Postgres（通过 Supavisor pooler）**：默认端口 `5432`（session）与 `6543`（transaction）
- 数据持久化目录：部署目录下的 `./volumes/*`

---

### 1) 服务器前置条件（检查）

#### 1.1 机器规格建议（20 人规模）
依据官方建议（小到中型生产负载）：
- **RAM**：至少 8GB（官方最低 4GB，但建议 8GB+）
- **CPU**：4 核+
- **磁盘**：80GB+ SSD

#### 1.2 必装软件
- Git
- Docker Engine + Docker Compose plugin

如何确认是否安装（命令可用且 daemon 正常）：

```bash
git --version
docker --version
docker compose version
docker info
```

#### 1.3 网络与安全（非常重要）
建议仅在内网/VPN 暴露服务，至少限制访问源：
- 允许公司办公网段访问 `:8000`
- **不要**把 Postgres 端口（`5432/6543`）直接暴露到公网（除非你做了严格防火墙/网络策略）

---

### 2) 选择部署目录（没有 /opt 权限的情况）

如果你当前没有 `/opt` 写权限，建议先放在你有权限的位置，例如：
- `/home/<user>/supabase-project/`
- 或 `ragflow/langchain_agent/supabase_self_host/`

注意：部署目录会包含 `volumes/`，它会很大且是数据库数据。不要放在容易误删/误提交到 git 的位置。

下面以 `/home/$USER/supabase-project` 为例。

---

### 3) 获取 Supabase Compose 模板并初始化目录

为了避免大仓库 `git clone` 超时（你已经遇到 `Recv failure: Connection timed out`），这里采用 **方案 A：sparse checkout + filter**，只拉取 Supabase 仓库的 `docker/` 目录（我们部署只需要这一部分）。

```bash
# 1) 只拉取 supabase 仓库的 docker/ 目录（轻量、抗断线）
WORKDIR="/home/$USER/Projects"   # 你也可以换成别的路径
mkdir -p "$WORKDIR"
cd "$WORKDIR"

rm -rf supabase
git clone --depth 1 --filter=blob:none --sparse https://github.com/supabase/supabase
cd supabase
git sparse-checkout set docker

# 2) 创建你的部署目录（你也可以换成别的路径）
DEPLOY_DIR="/home/xiaozhou/Projects/ragflow/supabase-project"
mkdir -p "$DEPLOY_DIR"

# 3) 从刚 sparse-checkout 的 docker/ 目录拷贝 compose 文件
# 注意：不要用 `docker/*` 的方式拷贝，因为 `*` 不会匹配以 `.` 开头的隐藏文件，
# 例如 `.env.example` 会漏掉，导致后面 `cp "$DEPLOY_DIR/.env.example" ...` 报 “No such file”.
#
# 使用 `docker/.` 可以把隐藏文件也一起拷过去。
cp -a "/home/xiaozhou/Projects/supabase/docker/." "$DEPLOY_DIR/"

# 4) 复制 env 模板（一定要改默认值，不能直接用）
cp "$DEPLOY_DIR/.env.example" "$DEPLOY_DIR/.env"

# 5) 进入项目目录
cd "$DEPLOY_DIR"

# 6) 拉取镜像（需要能访问 Docker Hub 的 443）
docker compose pull
```

到这里目录结构大致是：
- `docker-compose.yml`
- `.env`
- `volumes/`（首次启动后会填充大量数据）

---

### 3.1) 如果你的服务器无法直连外网 443（Docker Hub 拉镜像失败）

有些公司/机房网络会 **放通 HTTP(80) 但拦截 HTTPS(443)**，这会导致：
- `docker compose pull` / `docker pull` 无法访问 `registry-1.docker.io:443`
- 典型报错：`connect: connection timed out`、`context canceled`

你有三种可选方案，优先推荐 **方案 B** 或 **方案 C**。

#### 方案 A：让网络侧放通 443（最省事）

让该服务器能访问：
- `registry-1.docker.io:443`（Docker Hub registry）
- 以及 Docker Hub 相关 CDN 域名的 443（由网络侧策略决定）

放通后直接执行：

```bash
docker compose pull
```

#### 方案 B：离线导入镜像（无需该服务器出网）

这个方案里：
- **目标服务器**：负责放置 compose 文件、配置 `.env`、持久化 `volumes/`、最终 `docker compose up`
- **能上网的机器**：只负责把 compose 里引用到的镜像 **pull 下来并打包**，再把 tar 包回传到目标服务器

下面给出一个“最省事”的操作方式：**直接把目标服务器上的 `supabase-project/` 目录（至少包含 compose 文件）拷到能上网的机器**，在那边打包镜像。

1) 在 **能上网的机器** 上，把目标服务器的 compose 目录拷过来（只需 compose 文件即可）：

```bash
# 在能上网的机器上执行
# 把 <server> 换成目标服务器的 IP/主机名；把 <user> 换成你的 SSH 用户名

mkdir -p ~/supabase-project-offline

# 方式 1：直接拉取整个目录（简单粗暴；目录里有 volumes/ 时会很大，不建议包含 volumes）
rsync -av --delete \
  --exclude 'volumes/' \
  --exclude '*.tar.gz' \
  "<user>@<server>:/home/xiaozhou/Projects/ragflow/supabase-project/" \
  ~/supabase-project-offline/

# 方式 2：只拷 compose 文件（更干净）
# scp "<user>@<server>:/home/xiaozhou/Projects/ragflow/supabase-project/docker-compose.yml" ~/supabase-project-offline/
# scp "<user>@<server>:/home/xiaozhou/Projects/ragflow/supabase-project/docker-compose.s3.yml" ~/supabase-project-offline/ 2>/dev/null || true
# scp -r "<user>@<server>:/home/xiaozhou/Projects/ragflow/supabase-project/dev" ~/supabase-project-offline/ 2>/dev/null || true
```

2) 在 **能上网的机器** 上准备镜像并打包：

```bash
# 在你刚拷过来的目录（包含 docker-compose.yml）里
cd ~/supabase-project-offline

# 提取镜像清单（supabase 官方 compose 的 image: 行没有变量，直接抽取即可）
awk '/^[[:space:]]*image:/{print $2}' docker-compose.yml docker-compose.s3.yml dev/docker-compose.dev.yml 2>/dev/null | sort -u > images.txt

# 拉取镜像
cat images.txt | xargs -n 1 docker pull

# 打包导出（体积较大，建议用 gzip/pigz 压缩）
docker save $(cat images.txt) | gzip > supabase-images.tar.gz
```

3) 把 `supabase-images.tar.gz` 传回 **目标服务器**（例如 scp/rsync/内网共享盘）：

```bash
# 在能上网的机器上执行

```

4) 在 **目标服务器** 导入并启动：

```bash
cd "/home/$USER/supabase-project"
gzip -dc supabase-images.tar.gz | docker load

# 启动时禁止 compose 再去 pull（避免再次触发 443 访问）
docker compose up -d --pull never
```

#### 方案 C：使用内网镜像仓库 / 镜像加速器（公司常用）

如果公司提供了可访问的镜像仓库（Harbor/Nexus/registry mirror）或代理出口：
- 配置 Docker daemon 的 `registry-mirrors` 或 `HTTP_PROXY/HTTPS_PROXY`
- 然后再执行 `docker compose pull`

（这部分配置强依赖你们的内网基础设施地址与策略，建议找管理员要一份标准配置。）

---

### 4) 配置并加固 `.env`（必须做）

> 官方强调：**绝对不要**用 `.env.example` 的默认占位符启动。

编辑：
- `/home/$USER/supabase-project/.env`

你必须至少完成以下项：

#### 4.1 设置数据库密码
- `POSTGRES_PASSWORD`：建议**只用字母+数字**（官方建议避免 URL 编码问题）

#### 4.2 生成并配置 JWT/API keys
你需要：
- `JWT_SECRET`
- `ANON_KEY`
- `SERVICE_ROLE_KEY`

官方提供一个（实验性）脚本可以一次生成：

```bash
cd "/home/$USER/supabase-project"
sh ./utils/generate-keys.sh
```

跑完后务必再打开 `.env` 复核（确认真的替换了占位符）。

#### 4.3 生成其它关键密钥（按官方要求）
通常你需要为 `.env` 里的这些项配置安全随机值（名称以你的 `.env.example` 为准）：
- `SECRET_KEY_BASE`（>= 64 chars）
- `VAULT_ENC_KEY`（exactly 32 chars）
- `PG_META_CRYPTO_KEY`（>= 32 chars）
- `LOGFLARE_PUBLIC_ACCESS_TOKEN`（>= 32 chars）
- `LOGFLARE_PRIVATE_ACCESS_TOKEN`（>= 32 chars）

官方建议的生成方式（示例）：

```bash
# >= 64 chars
openssl rand -base64 48

# exactly 32 chars (hex 16 bytes -> 32 hex chars)
openssl rand -hex 16

# >= 32 chars
openssl rand -base64 24
```

#### 4.4 配置 URL（影响 Auth 回调与客户端连接）
把这些 URL 改成你实际会访问的地址：
- `SUPABASE_PUBLIC_URL`：例如 `http://<server-ip-or-domain>:8000`
- `API_EXTERNAL_URL`：一般同上
- `SITE_URL`：你的站点 URL（先不做前端也可以先填 `http://<server-ip-or-domain>:8000`，后续再改）

#### 4.5 Studio Basic Auth（必须改）
Studio 通过 Basic Auth 保护：
- `DASHBOARD_USERNAME`
- `DASHBOARD_PASSWORD`（必须包含至少一个字母；不要只用数字；不要用特殊字符）

#### 4.6 公司内部建议项（可选但推荐）
公司内部使用通常建议：
- `DISABLE_SIGNUP=true`（禁止开放注册）
- 通过 Studio 管理员创建/邀请用户

---

### 5) 启动 Supabase（首次启动）

```bash
cd "/home/$USER/supabase-project"
docker compose up -d
docker compose ps
```

期待结果：多数服务为 `Up (healthy)`。

如果某个服务不是 healthy：
- 看日志：`docker compose logs <service>`
- 官方也建议先用 `docker compose ps` + `docker compose logs` 排查

---

### 6) 访问 Studio 并做初始验证

#### 6.1 打开 Studio
浏览器访问：
- `http://192.168.110.55:8000`

输入 `.env` 中的：
- `DASHBOARD_USERNAME`
- `DASHBOARD_PASSWORD`

> 说明：
> - 首次打开一般会跳转到 `http://<server>:8000/project/default`
> - 如果你用命令行验证，看到 `401 Unauthorized` 且响应头有 `WWW-Authenticate: Basic realm="kong"`，这代表 **Basic Auth 正常生效**，并不是服务挂了。

可选（用 curl 在服务器上自测 Studio 是否能访问）：

```bash
# 在服务器上执行（用 .env 的 Basic Auth 账号）
curl -I -L --max-time 5 -u "${DASHBOARD_USERNAME}:${DASHBOARD_PASSWORD}" "http://192.168.110.55:8000/"
```

如果你在“本地电脑”访问失败（打不开/超时），但服务器上访问没问题：
- 优先用 SSH 隧道（不需要放通 8000 给全内网）：

```bash
# 在本地电脑执行，把 18000 换成一个你本地空闲端口
ssh -N -L 18000:127.0.0.1:8000 xiaozhou@192.168.110.55
# 然后浏览器打开 http://127.0.0.1:18000
```

#### 6.2 获取给应用使用的连接信息
对本项目 `langchain_agent` 来说，你至少需要两项（来自 `.env`）：
- **Supabase URL**：`SUPABASE_PUBLIC_URL`（例如 `http://<server>:8000`）
- **anon key**：`ANON_KEY`

（本项目不使用 service role key 写 memory，以免绕过 RLS。）

你可以在 Studio 顶部的 **Connect** 按钮里看到这些信息（不同版本 UI 文案略有差异）：
- Project URL / API URL：对应你的 `SUPABASE_PUBLIC_URL`
- anon key：对应 `.env` 的 `ANON_KEY`
- service_role key：对应 `.env` 的 `SERVICE_ROLE_KEY`（本项目不建议用于写入 memory）

---

### 7) 创建 memory 表并启用 RLS（与你的 Agent 对齐）

目标：把 `langchain_agent` 的 memory 表（`chat_sessions/chat_messages`）落到 Supabase，并用 RLS 按 `auth.uid()` 做用户隔离。

#### 7.1 在 Studio 执行 schema SQL

在 Studio 左侧菜单进入：
- **SQL Editor**（SQL 编辑器） -> New query（新建查询）

把本仓库的 SQL 文件内容复制进去并执行：
- `ragflow/langchain_agent/supabase_schema.sql`

该 SQL 的副作用（你执行后应看到）：
- 创建表：`public.chat_sessions`、`public.chat_messages`
- 开启 RLS：两张表都 `enable row level security`
- 创建 policies：只允许“当前 JWT 对应 user”访问自己的数据（`auth.uid()`）

执行后应有：
- `public.chat_sessions`
- `public.chat_messages`

并且两表均启用 RLS（按 `auth.uid()` 隔离）。

#### 7.2 在 Studio 验证表与 RLS 是否生效（推荐做一次）

方法 A（UI）：在 **Table Editor** 里能看到 `chat_sessions/chat_messages` 两张表。

方法 B（SQL）：在 SQL Editor 跑下面两段（只读查询）：

```sql
-- 1) 是否启用 RLS
select c.relname as table_name, c.relrowsecurity as rls_enabled
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'public'
  and c.relname in ('chat_sessions','chat_messages');
```

```sql
-- 2) 是否有 policies
select schemaname, tablename, policyname, cmd
from pg_policies
where schemaname = 'public'
  and tablename in ('chat_sessions','chat_messages')
order by tablename, policyname;
```

---

### 8) 创建公司内部用户，并拿到 JWT（用于调用你的 Agent）

你不考虑前端时，可以用 Auth API 直接拿 token 做验证。

#### 8.0 在 Studio 创建用户（推荐用这种方式初始化）

在 Studio 左侧菜单进入：
- **Authentication** -> **Users** -> Add user（添加用户）

建议：
- 用公司邮箱创建（便于后续审计）
- 密码你自己设定（后面 password grant 要用）
- 如果你禁用了注册（`DISABLE_SIGNUP=true`），后续也主要靠管理员在这里创建/邀请用户

#### 8.1 用邮箱密码换取 access_token（JWT）
GoTrue 支持 password grant：
- `POST http://<server>:8000/auth/v1/token?grant_type=password`

示例（替换 `<ANON_KEY>` 与账号密码）：

```bash
curl -sS -X POST "http://<server>:8000/auth/v1/token?grant_type=password" \
  -H "apikey: <ANON_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"email":"user@company.com","password":"your-password"}'
```

响应 JSON 中的：
- `access_token`

就是你调用 `langchain_agent` 的 Bearer JWT。

> 如果你调用 API 时遇到 `401` 并看到 `WWW-Authenticate: Basic realm="kong"`，
> 说明你的 Kong 对该路径也启用了 Basic Auth。此时在 curl 里额外加上：
> `-u "${DASHBOARD_USERNAME}:${DASHBOARD_PASSWORD}"`

---

### 9) 把 `ragflow/langchain_agent` 指向自托管 Supabase

在运行 `langchain_agent` 的机器上设置：
- `SUPABASE_URL=http://<server>:8000`
- `SUPABASE_ANON_KEY=<ANON_KEY>`

并确保已执行 `supabase_schema.sql`。

---

### 10) 验证 RLS 是否生效（强烈建议做一次）

用第 8 步拿到的 `access_token` 调你的服务：

```bash
curl -sS -X POST "http://127.0.0.1:8008/agent" \
  -H "Authorization: Bearer <SUPABASE_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"session_id": null, "message": "请列出可用数据集，然后总结默认数据集的主题并给引用", "debug": true}'
```

再用另一个用户的 JWT，尝试写入/读取第一个用户的 `session_id`，应该被拒绝（403/401），以确认 RLS 真正在工作。

---

### 11) 运维最小清单：启动/停止/升级/备份

#### 11.1 启动/停止
```bash
docker compose up -d
docker compose down
```

#### 11.2 升级
官方建议：更新 compose（从 supabase 仓库拉最新模板）+ pull + 重启：
```bash
docker compose pull
docker compose down
docker compose up -d
```

升级前建议先做数据库备份。

#### 11.3 备份（至少做数据库备份）
最简单方式：定期 `pg_dump`（或磁盘快照，但要注意一致性）。

---

### 12) 常见坑（快速排查）

- **Studio 打不开**：确认 `:8000` 端口放通；`docker compose ps` 中 kong/studio healthy；Basic Auth 配置正确。
- **JWT/登录报错**：检查 `.env` 中 `JWT_SECRET`、`SUPABASE_PUBLIC_URL`、`API_EXTERNAL_URL`、`SITE_URL` 是否一致且可达。
- **RLS 不生效**：确认应用侧使用的是 `ANON_KEY + 用户 JWT`，不是 service role key；并确认已执行 `supabase_schema.sql`。
- **启动报错 `failed to bind port 0.0.0.0:5432 ... address already in use`**：
  - 含义：宿主机端口 `5432` 已被其它进程占用（常见：本机/同机运行着 Postgres，或旧的容器还在占用）。
  - 处理方式 A（推荐，不影响内部连接）：把 **Supavisor(pooler)** 映射到宿主机的其它端口，例如 `54322`。
    - 在 `.env` 增加或修改：`POOLER_PROXY_PORT_SESSION=54322`
    - 并确保 `docker-compose.yml` 的 `supavisor.ports` 使用的是 `${POOLER_PROXY_PORT_SESSION}:5432`
    - 然后重启：
      ```bash
      docker compose down
      docker compose up -d
      ```
  - 处理方式 B：释放宿主机 `5432`（停止/移除占用该端口的服务），再启动 Supabase。

