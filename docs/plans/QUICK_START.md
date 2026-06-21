# RAGFlow Agent 测试指南

> 快速启动脚本版本

---

## 一、快速启动

### 1.1 一键启动所有服务

```bash
bash scripts/start_all.sh
```

这个脚本会自动：
1. 启动 RAGFlow Docker 基础服务
2. 启动 RAGFlow 后端 (端口 9380)
3. 启动 MCP 服务 (端口 9382)
4. 启动 LangChain Agent (端口 8008)

### 1.2 停止所有服务

```bash
bash scripts/stop_all.sh
```

---

## 二、与 Agent 对话

### 2.1 配置 JWT

```bash
# 方式 1: 设置环境变量
export JWT="your_jwt_token"

# 方式 2: 运行时输入
python scripts/chat_with_agent.py
# 然后输入 JWT
```

### 2.2 开始对话

```bash
python scripts/chat_with_agent.py
```

**对话示例**：
```
╔══════════════════════════════════════╗
║     RAGFlow Agent 对话工具          ║
╚══════════════════════════════════════╝

会话 ID: a1b2c3d4e5f6...
Agent URL: http://127.0.0.1:8008

输入 'quit' 或 'exit' 退出

你: 有哪些知识库？
Agent: 目前有以下知识库：...

你: 在测试知识库中搜索关于多智能体的内容
Agent: [搜索结果]...
```

---

## 三、获取配置信息

### 3.1 Supabase 配置

访问: https://supabase.com/dashboard/project/<YOUR_SUPABASE_PROJECT>/settings/api

需要复制：
- **anon/public key** → 设置为 `SUPABASE_ANON_KEY` 环境变量
- **JWT secret** → 用于生成 JWT token

### 3.2 生成 JWT Token

```python
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
}

secret = "你的_JWT_SECRET"  # 从 Supabase Dashboard 获取
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
```

### 3.3 创建测试数据集

访问 RAGFlow Web 界面: http://localhost:3001

1. 登录/注册
2. 创建知识库
3. 复制知识库 ID

---

## 四、测试所有 RAGFlow 功能

| 功能 | 对话命令示例 |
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

## 五、手动启动（如果脚本失败）

### 5.1 启动 RAGFlow 后端

```bash
cd /home/xiaozhou/Projects/ragflow

# Docker 基础服务
docker compose -f docker/docker-compose-base.yml up -d

# 激活环境
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=$(pwd)

# 启动后端
python api/ragflow_server.py
```

### 5.2 启动 MCP 服务

```bash
cd /home/xiaozhou/Projects/ragflow
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
export PYTHONPATH=$(pwd)

python mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

### 5.3 启动 Agent

```bash
cd /home/xiaozhou/Projects/agents_memory/extensions/custom-services/langchain_agent
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

export SUPABASE_URL="https://<YOUR_SUPABASE_PROJECT>.supabase.co"
export SUPABASE_ANON_KEY="你的_anon_key"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["你的数据集ID"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"

python -m langchain_agent
```

---

## 六、验证服务

```bash
# 检查 RAGFlow 后端
curl http://127.0.0.1:9380/v1/system/version

# 检查 MCP 服务
curl http://127.0.0.1:9382/mcp/

# 检查 Agent
curl http://127.0.0.1:8008/health

# 查看可用工具
curl http://127.0.0.1:8008/ragflow/tools
```

---

## 七、文件位置

| 文件 | 路径 |
|------|------|
| 启动脚本 | `scripts/start_all.sh` |
| 停止脚本 | `scripts/stop_all.sh` |
| 对话脚本 | `scripts/chat_with_agent.py` |
| RAGFlow | `/home/xiaozhou/Projects/ragflow` |
| Agent | `/home/xiaozhou/Projects/agents_memory/extensions/custom-services/langchain_agent` |

---

> 快速开始: `bash scripts/start_all.sh` → 设置 JWT → `python scripts/chat_with_agent.py`
