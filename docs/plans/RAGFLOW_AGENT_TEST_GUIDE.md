# RAGFlow Agent 测试指南

> 基于 how_to_start.md 的正确启动步骤

---

## 一、启动 RAGFlow（本地方式）

### 1.1 启动 RAGFlow 后端

```bash
cd /home/xiaozhou/Projects/ragflow

# 1. 启动 Docker 基础服务
docker compose -f docker/docker-compose-base.yml up -d

# 2. 激活 ragflow 环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 3. 设置 PYTHONPATH
export PYTHONPATH=$(pwd)

# 4. 启动后端服务（终端1）
python api/ragflow_server.py
```

后端运行在: **http://127.0.0.1:9380**

### 1.2 启动 RAGFlow MCP 服务

```bash
cd /home/xiaozhou/Projects/ragflow

# 确保在 ragflow 环境中
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=$(pwd)

# 启动 MCP 服务（终端2）
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

MCP 服务运行在: **http://127.0.0.1:9382/mcp/**

---

## 二、启动 LangChain Agent

```bash
cd /home/xiaozhou/Projects/agents_memory/extensions/custom-services/langchain_agent

# 确保在 ragflow 环境中
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 设置环境变量
export SUPABASE_URL="https://<YOUR_SUPABASE_PROJECT>.supabase.co"
export SUPABASE_ANON_KEY="从 Supabase Dashboard 获取"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["你的数据集ID"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"

# 启动 Agent（终端3）
python -m langchain_agent
```

Agent 运行在: **http://127.0.0.1:8008**

---

## 三、验证服务运行

```bash
# 检查 RAGFlow 后端
curl http://127.0.0.1:9380/v1/system/version

# 检查 MCP 服务
curl http://127.0.0.1:9382/mcp/

# 检查 Agent
curl http://127.0.0.1:8008/health

# 查看可用的 MCP 工具
curl http://127.0.0.1:8008/ragflow/tools
```

---

## 四、创建测试数据集

### 方式 1：通过 RAGFlow Web 界面

```bash
# 启动前端（可选，终端4）
cd /home/xiaozhou/Projects/ragflow/knowledge/frontend-vue
pnpm dev
```

访问: http://localhost:3001

1. 登录/注册 RAGFlow
2. 创建知识库
3. 复制知识库 ID

### 方式 2：通过 API

```bash
# 登录
curl -X POST http://127.0.0.1:9380/v1/user/login \
  -H "Content-Type: application/json" \
  -d '{"username": "your_username", "password": "your_password"}'

# 创建知识库（需要登录后的 token）
curl -X POST http://127.0.0.1:9380/v1/kb/create \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "测试数据集",
    "description": "用于 Agent 测试"
  }'
```

---

## 五、获取 Supabase 配置

访问: https://supabase.com/dashboard/project/<YOUR_SUPABASE_PROJECT>/settings/api

复制以下信息：
- **project URL**: `https://<YOUR_SUPABASE_PROJECT>.supabase.co`
- **anon/public key**: 用于 `SUPABASE_ANON_KEY`
- **JWT secret**: 用于生成 JWT token

---

## 六、自然语言交互测试

### 6.1 生成 JWT Token

```python
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
}

secret = "你的_JWT_SECRET"
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
```

### 6.2 与 Agent 对话

```bash
export JWT="你的_jwt_token"

# 直接用自然语言对话
curl -X POST http://127.0.0.1:8008/agent \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "有哪些知识库？",
    "session_id": "test_001"
  }'
```

---

## 七、RAGFlow 功能测试示例

| 功能 | 自然语言命令 |
|------|-------------|
| 列出数据集 | "有哪些知识库？" |
| 创建数据集 | "创建一个叫测试的知识库" |
| 上传文档 | "上传文件 xxx.pdf 到测试知识库" |
| 解析文档 | "解析刚上传的文档" |
| 列出文档 | "测试知识库里有哪些文档？" |
| 检索内容 | "在测试知识库中搜索关于 AI 的内容" |
| 列出文档块 | "文档 xxx 有哪些内容块？" |
| 创建聊天助手 | "创建一个叫助理的聊天助手" |

---

## 八、启动顺序总结

1. **终端1**: RAGFlow Docker 基础服务 + 后端
2. **终端2**: RAGFlow MCP 服务
3. **终端3**: LangChain Agent
4. **可选**: RAGFlow 前端（通过 Web 界面操作）

---

> 按照以上步骤启动后，就可以用自然语言与 Agent 对话测试所有 RAGFlow 功能了！
