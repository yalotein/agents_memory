# 真实环境测试完整指南

> 更新日期: 2024-12-20
> 基于鸡丁老师反馈 + 实际代码结构分析

---

## 一、完整启动步骤

### 1.1 启动 RAGFlow 后端和 MCP 服务

```bash
# 进入 RAGFlow 目录
cd /home/xiaozhou/Projects/ragflow

# 启动基础服务（MySQL, Redis, MinIO）
docker compose -f docker/docker-compose-base.yml up -d

# 激活 ragflow 环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 设置 PYTHONPATH
export PYTHONPATH=$(pwd)

# 启动后端服务（终端1）
python api/ragflow_server.py

# 启动 MCP 服务（终端2）
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

**验证服务运行**：
```bash
# 检查 RAGFlow 后端
curl http://127.0.0.1:9380/v1/system/version

# 检查 MCP 服务
curl http://127.0.0.1:9382/mcp/
```

### 1.2 启动 Supabase（用于记忆层）

```bash
# 进入 agents_memory 目录
cd /home/xiaozhou/Projects/agents_memory

# 启动 Supabase 服务
docker compose -f docker/docker-compose.yml up -d supabase_db supabase_auth supabase_rest supabase_realtime

# 等待服务就绪
docker compose -f docker/docker-compose.yml ps
```

**验证 Supabase 运行**：
```bash
# 检查 PostgREST
curl http://localhost:3000/

# 检查 Auth
curl http://localhost:9999/
```

### 1.3 创建 Supabase 表结构

```bash
# 连接到 Supabase 数据库
docker exec -it agents_memory_supabase_db psql -U postgres -d supabase

# 执行以下 SQL 创建表
CREATE TABLE IF NOT EXISTS chat_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 为多 Agent 记忆添加额外字段
ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS agent_id TEXT;
ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS meeting_id UUID;

CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id);
CREATE INDEX IF NOT EXISTS idx_chat_messages_agent ON chat_messages(agent_id);
```

---

## 二、获取配置信息

### 2.1 Supabase 配置

根据 Docker Compose 配置：

```bash
# Supabase REST API URL
export SUPABASE_URL="http://localhost:3000"

# JWT Secret（用于生成 token）
export SUPABASE_JWT_SECRET="your-jwt-secret"

# Anon Key（PostgREST 使用）
# 从环境变量或默认值获取
export SUPABASE_ANON_KEY="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZS1kZW1vIiwicm9sZSI6ImFub24iLCJleHAiOjE5ODM4MTI5MTZ9.CRXP1A7WOeoJeXxjNni43kdQwgnWNReilDMblYTn_I0"
```

### 2.2 生成 JWT Token

```bash
# 使用 Python 生成简单的测试 JWT
python3 << 'EOF'
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
}

secret = "your-jwt-secret"
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
EOF
```

**保存 JWT 到环境变量**：
```bash
export JWT="生成的token"
```

### 2.3 RAGFlow 数据集 ID

```bash
# 通过 RAGFlow API 获取数据集列表
curl -X POST http://127.0.0.1:9380/v1/kb/list \
  -H "Content-Type: application/json" \
  -d '{
    "page": 1,
    "page_size": 100
  }'

# 从响应中提取数据集 ID
export RAGFLOW_DATASET_IDS='["your-dataset-id"]'
```

---

## 三、启动 LangChain Agent

### 3.1 启动单个 Agent

```bash
# 进入 agents_memory 目录
cd /home/xiaozhou/Projects/agents_memory/extensions/custom-services/langchain_agent

# 激活 ragflow 环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

# 设置环境变量
export SUPABASE_URL="http://localhost:3000"
export SUPABASE_ANON_KEY="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZS1kZW1vIiwicm9sZSI6ImFub24iLCJleHAiOjE5ODM4MTI5MTZ9.CRXP1A7WOeoJeXxjNni43kdQwgnWNReilDMblYTn_I0"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["your-dataset-id"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"
export LANGCHAIN_AGENT_PORT=8008
export A2A_AGENT_ID=ragflow_agent_1

# 启动 Agent
python -m langchain_agent
```

### 3.2 启动多个 Agent（用于 A2A 测试）

```bash
# Agent 1 (终端1)
export LANGCHAIN_AGENT_PORT=8008
export A2A_AGENT_ID=ragflow_agent_1
# ... 其他环境变量同上
python -m langchain_agent

# Agent 2 (终端2)
export LANGCHAIN_AGENT_PORT=8009
export A2A_AGENT_ID=ragflow_agent_2
# ... 其他环境变量同上
python -m langchain_agent

# Agent 3 (终端3)
export LANGCHAIN_AGENT_PORT=8010
export A2A_AGENT_ID=ragflow_agent_3
# ... 其他环境变量同上
python -m langchain_agent
```

---

## 四、手动测试步骤

### 4.1 健康检查

```bash
# 检查 Agent 1
curl http://localhost:8008/health

# 检查 Agent 2
curl http://localhost:8009/health

# 检查 Agent 3
curl http://localhost:8010/health
```

### 4.2 查看 MCP 工具

```bash
curl http://localhost:8008/ragflow/tools
```

### 4.3 固定链路测试（/chat）

```bash
# 需要有效的 JWT token
JWT="your-jwt-token"

curl -X POST http://localhost:8008/chat \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "你好，请介绍一下项目架构",
    "session_id": "test_session_001"
  }'
```

### 4.4 真 Agent 测试（/agent）

```bash
curl -X POST http://localhost:8008/agent \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "帮我查询一下多智能体架构相关的文档",
    "session_id": "test_session_002"
  }'
```

### 4.5 A2A 通信测试

```bash
# Agent 1 调用 Agent 2
curl -X POST http://localhost:8009/a2a/call \
  -H "X-Agent-API-Key: ragflow-mcp-test-token" \
  -H "X-Caller-Agent: ragflow_agent_1" \
  -H "X-Request-ID: test-001" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent_2",
    "action": "health_check",
    "params": {}
  }'
```

---

## 五、交互式测试（更人工的方式）

### 5.1 使用交互式 Python

```python
import requests
import json

# 配置
BASE_URL = "http://localhost:8008"
JWT = "your-jwt-token"

# 发送消息
def chat(message, session_id="test"):
    response = requests.post(
        f"{BASE_URL}/chat",
        headers={"Authorization": f"Bearer {JWT}"},
        json={
            "message": message,
            "session_id": session_id
        }
    )
    return response.json()

# 交互式对话
session_id = "my_session"
while True:
    user_input = input("\n你: ")
    if user_input.lower() in ['exit', 'quit']:
        break

    result = chat(user_input, session_id)
    print(f"Agent: {result.get('answer', 'Error')}")
```

### 5.2 检查 Supabase 记录

```bash
# 查看对话历史
docker exec -it agents_memory_supabase_db psql -U postgres -d supabase -c \
  "SELECT * FROM chat_messages WHERE session_id = 'test_session_001' ORDER BY created_at;"
```

---

## 六、验证记忆层

### 6.1 单 Agent 记忆验证

| 步骤 | 操作 | 预期结果 |
|------|------|----------|
| 1 | 发送消息 A | 收到回复 |
| 2 | 发送消息 B（引用 A） | Agent 能记住 A 的内容 |
| 3 | 查询数据库 | 两条消息都存在 |

### 6.2 多 Agent 共享记忆验证

| 步骤 | 操作 | 预期结果 |
|------|------|----------|
| 1 | Agent 1 发送消息 | 存入数据库 |
| 2 | Agent 2 查询同一 session | 能看到 Agent 1 的消息 |

---

## 七、问题排查

### 7.1 常见错误

| 错误 | 原因 | 解决方案 |
|------|------|----------|
| 401 Unauthorized | JWT 无效 | 重新生成 JWT |
| 502 Bad Gateway | RAGFlow MCP 未启动 | 启动 MCP 服务 |
| 504 Gateway Timeout | MCP 超时 | 检查 RAGFlow 后端 |
| Supabase 连接失败 | Supabase 未启动 | 检查 Docker 容器 |

### 7.2 检查日志

```bash
# Agent 日志
# 查看终端输出

# Supabase 日志
docker compose -f docker/docker-compose.yml logs supabase_rest

# RAGFlow 日志
# 查看启动后端的终端输出
```

---

## 八、完整测试脚本

```bash
#!/bin/bash
# test_all.sh - 完整测试脚本

echo "=== 1. 检查服务状态 ==="
curl -s http://localhost:8008/health && echo "✓ Agent 1 OK"
curl -s http://localhost:8009/health && echo "✓ Agent 2 OK"
curl -s http://127.0.0.1:9382/mcp/ > /dev/null && echo "✓ MCP OK"
curl -s http://localhost:3000/ > /dev/null && echo "✓ Supabase OK"

echo ""
echo "=== 2. 测试 /chat 端点 ==="
curl -X POST http://localhost:8008/chat \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"message": "你好", "session_id": "test"}'

echo ""
echo "=== 3. 测试 A2A 通信 ==="
curl -X POST http://localhost:8009/a2a/call \
  -H "X-Agent-API-Key: ragflow-mcp-test-token" \
  -H "X-Caller-Agent: ragflow_agent_1" \
  -H "Content-Type: application/json" \
  -d '{"agent_type": "ragflow_agent_2", "action": "health_check", "params": {}}'

echo ""
echo "=== 4. 检查数据库记录 ==="
docker exec -it agents_memory_supabase_db psql -U postgres -d supabase -c \
  "SELECT COUNT(*) FROM chat_messages;"
```

---

## 九、下一步

### 9.1 需要实现的功能

- [ ] A2A 调用日志记录
- [ ] Trace ID 传递和追踪
- [ ] 多 Agent 共享记忆机制
- [ ] /a2a/skills 端点

### 9.2 测试报告模板

```markdown
# 测试报告

## 环境信息
- RAGFlow 后端: http://127.0.0.1:9380
- RAGFlow MCP: http://127.0.0.1:9382
- Supabase: http://localhost:3000
- Agent 1: http://localhost:8008
- Agent 2: http://localhost:8009
- Agent 3: http://localhost:8010

## 测试结果
| 测试项 | 状态 | 详情 |
|--------|------|------|
| 健康检查 | ✓ | 所有 Agent 响应正常 |
| /chat 端点 | ✓ | 固定链路工作正常 |
| /agent 端点 | ? | 待测试 |
| A2A 通信 | ? | 待测试 |
| 记忆存储 | ? | 待验证 |

## 问题记录
1.
2.
```

---

> **按照以上步骤完成后，请告诉我测试结果。**
