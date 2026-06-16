# 真实环境测试指南（基于实际代码）

> 更新日期: 2024-12-20
> 基于实际代码结构分析

---

## 一、启动步骤

### 1.1 启动 RAGFlow 基础服务

```bash
# 进入 RAGFlow 目录
cd /home/xiaozhou/Projects/ragflow

# 启动基础服务
docker compose -f docker/docker-compose-base.yml up -d

# 查看状态
docker compose -f docker/docker-compose-base.yml ps
```

### 1.2 启动 RAGFlow 后端

```bash
# 激活 ragflow 环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 设置 PYTHONPATH
export PYTHONPATH=/home/xiaozhou/Projects/ragflow

# 启动后端（终端1）
python api/ragflow_server.py
```

后端将运行在 http://127.0.0.1:9380

### 1.3 启动 MCP 服务

```bash
# 在 RAGFlow 目录
cd /home/xiaozhou/Projects/ragflow
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=/home/xiaozhou/Projects/ragflow

# 启动 MCP 服务（终端2）
python mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

MCP 服务将运行在 http://127.0.0.1:9382/mcp/

---

## 二、启动 LangChain Agent

### 2.1 启动单个 Agent

```bash
# 进入 LangChain Agent 目录
cd /home/xiaozhou/Projects/agents_memory/extensions/custom-services/langchain_agent

# 激活 ragflow 环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 设置环境变量
export SUPABASE_URL="http://127.0.0.1:8000"
export SUPABASE_ANON_KEY="your_anon_key"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["dataset_id_1"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"

# 启动 Agent
python -m langchain_agent
```

Agent 将运行在 http://127.0.0.1:8008

### 2.2 启动多个 Agent（用于 A2A 测试）

需要多个终端窗口：

```bash
# Agent 1 (终端1) - 端口 8008
export LANGCHAIN_AGENT_PORT=8008
export A2A_AGENT_ID=ragflow_agent_1
# ... 其他环境变量同上
python -m langchain_agent

# Agent 2 (终端2) - 端口 8009
export LANGCHAIN_AGENT_PORT=8009
export A2A_AGENT_ID=ragflow_agent_2
# ... 其他环境变量同上
python -m langchain_agent

# Agent 3 (终端3) - 端口 8010
export LANGCHAIN_AGENT_PORT=8010
export A2A_AGENT_ID=ragflow_agent_3
# ... 其他环境变量同上
python -m langchain_agent
```

---

## 三、手动测试命令

### 3.1 健康检查

```bash
# 检查 Agent 1
curl http://127.0.0.1:8008/health

# 检查 Agent 2
curl http://127.0.0.1:8009/health

# 检查 Agent 3
curl http://127.0.0.1:8010/health
```

### 3.2 查看可用的 MCP 工具

```bash
curl http://127.0.0.1:8008/ragflow/tools
```

### 3.3 直接调用 RAGFlow 工具

```bash
curl -X POST http://127.0.0.1:8008/ragflow/call \
  -H "Content-Type: application/json" \
  -d '{
    "name": "ragflow_sessions_ask",
    "arguments": {
      "question": "什么是多智能体系统？"
    }
  }'
```

---

## 四、关于 JWT Token

### 问题：/chat 和 /agent 需要 JWT

这两个端点需要 Supabase JWT token 进行认证。有两种方式获取：

### 方式 1：使用 Supabase Auth（推荐）

如果 Supabase Auth 服务正在运行：

```bash
# 注册用户
curl -X POST http://127.0.0.1:9999/auth/v1/signup \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "password": "password123"
  }'

# 登录获取 token
curl -X POST http://127.0.0.1:9999/auth/v1/token?grant_type=password \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "password": "password123"
  }'
```

从响应中复制 `access_token`

### 方式 2：手动生成测试 Token（仅用于测试）

```python
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
}

# 使用你的 JWT_SECRET
secret = "your-jwt-secret"
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
```

### 使用 JWT

```bash
export JWT="your-jwt-token"

# 测试 /chat
curl -X POST http://127.0.0.1:8008/chat \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "你好",
    "session_id": "test_001"
  }'
```

---

## 五、交互式测试方式

### 5.1 使用浏览器

如果 Agent 前端已启动，可以直接访问：
- RAGFlow 前端: http://localhost:3001
- 或托管在: http://127.0.0.1:9380/

### 5.2 使用 Python 交互式脚本

创建一个简单的 Python 脚本：

```python
import requests

BASE_URL = "http://127.0.0.1:8008"
JWT = "your-jwt-token"

# 直接调用 RAGFlow 工具（不需要 JWT）
response = requests.post(
    f"{BASE_URL}/ragflow/call",
    json={
        "name": "ragflow_sessions_ask",
        "arguments": {"question": "什么是多智能体？"}
    }
)
print(response.json())

# 调用 /chat（需要 JWT）
response = requests.post(
    f"{BASE_URL}/chat",
    headers={"Authorization": f"Bearer {JWT}"},
    json={
        "message": "你好",
        "session_id": "test_001"
    }
)
print(response.json())
```

---

## 六、当前已知问题

### 6.1 需要解决的环境变量

| 环境变量 | 当前值 | 说明 |
|----------|--------|------|
| SUPABASE_URL | ? | Supabase REST API 地址 |
| SUPABASE_ANON_KEY | ? | Supabase 匿名访问密钥 |
| RAGFLOW_DATASET_IDS | ? | RAGFlow 数据集 ID |

### 6.2 如何获取这些值？

**RAGFLOW_DATASET_IDS**:
```bash
# 登录 RAGFlow 后，通过 API 获取
curl http://127.0.0.1:9380/v1/kb/list
```

**SUPABASE_URL 和 ANON_KEY**:
- 需要先启动 Supabase 服务
- 或使用现有的 Supabase 项目

---

## 七、总结

### 你现在可以做的测试

1. **不需要 JWT 的测试**:
   - 健康检查: `curl http://127.0.0.1:8008/health`
   - 查看工具: `curl http://127.0.0.1:8008/ragflow/tools`
   - 直接调用工具: `curl -X POST http://127.0.0.1:8008/ragflow/call ...`

2. **需要 JWT 的测试**:
   - /chat 端点
   - /agent 端点

### 下一步

请告诉我：
1. 你是否已经有 Supabase 配置？
2. 你想先测试哪些功能？
3. 是否需要我帮你配置 Supabase？
