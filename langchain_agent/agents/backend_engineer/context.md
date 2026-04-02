# Backend Engineer - 项目上下文

## 项目概述

### 目标
实现 RAGFlow LangChain Agent 的后端服务，包括对话历史存储、Checkpoint 管理、API 服务和数据迁移。

### 技术栈
- **框架**: FastAPI
- **数据库**: Supabase (PostgreSQL 15)
- **向量库**: Qdrant
- **ORM**: SQLAlchemy
- **迁移**: Alembic
- **异步**: asyncio, asyncpg

## 数据库设计

### 现有表
```sql
-- 对话消息表（已有）
chat_messages
├── id UUID PK
├── session_id UUID
├── role TEXT CHECK (role IN ('user', 'assistant', 'system'))
├── content TEXT NOT NULL
├── metadata JSONB DEFAULT '{}'
└── created_at TIMESTAMP DEFAULT NOW()

-- 会话表（已有）
chat_sessions
├── id UUID PK
├── title TEXT
├── created_at TIMESTAMP DEFAULT NOW()
└── updated_at TIMESTAMP DEFAULT NOW()
```

### 新增表
```sql
-- LangGraph Checkpoint 存储
CREATE TABLE agent_checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    checkpoint JSONB NOT NULL,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (thread_id, checkpoint_id)
);

CREATE INDEX idx_checkpoints_thread ON agent_checkpoints(thread_id, created_at DESC);

-- LangGraph Store 存储
CREATE TABLE langgraph_store (
    namespace TEXT[] NOT NULL,
    key TEXT NOT NULL,
    value JSONB NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (namespace, key)
);

CREATE INDEX idx_store_namespace ON langgraph_store USING GIN(namespace);

-- 缓存版本控制
CREATE TABLE cache_versions (
    dataset_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    last_sync TIMESTAMP DEFAULT NOW(),
    last_checked TIMESTAMP DEFAULT NOW()
);
```

## API 端点设计

### 对话 API
```
POST   /api/chat/{session_id}/message    # 发送消息
GET    /api/chat/{session_id}/history    # 获取历史
GET    /api/chat/{session_id}/stream     # 流式输出
DELETE /api/chat/{session_id}            # 清空对话
```

### 监控 API
```
GET    /api/metrics                        # 系统指标
GET    /api/metrics/cache                 # 缓存状态
GET    /api/metrics/performance           # 性能数据
```

## Supabase 配置

### 连接信息
- **URL**: `SUPABASE_URL` 环境变量
- **Key**: `SUPABASE_ANON_KEY` (公开) / `SUPABASE_SERVICE_KEY` (私有)
- **Pool Size**: 20 连接
- **Timeout**: 30 秒

### RLS 策略
```sql
-- 启用 RLS
ALTER TABLE chat_messages ENABLE ROW LEVEL SECURITY;

-- 用户只能访问自己的消息
CREATE POLICY "User can access own messages"
ON chat_messages
FOR ALL
USING (auth.uid() = user_id)
WITH CHECK (auth.uid() = user_id);
```

## 约束条件

### 性能要求
- **API 延迟**: P50 < 100ms, P95 < 200ms
- **数据库查询**: < 50ms
- **并发处理**: > 100 QPS
- **连接池**: 最小 5，最大 20

### 安全要求
- **认证**: JWT Token
- **授权**: RLS 策略
- **输入验证**: Pydantic 模型
- **SQL 注入**: 使用 ORM，避免原始 SQL

## 常用命令

### 开发
```bash
uvicorn api:app --reload --host 0.0.0.0 --port 8000
```

### 数据库迁移
```bash
alembic revision --autogenerate -m "Add agent checkpoints"
alembic upgrade head
```

### 测试
```bash
pytest tests/
pytest --cov=api tests/     # 带覆盖率
pytest -xvs tests/test_api.py  # 详细输出
```

## 联系人

- **前端对接**: Frontend Engineer
- **测试**: QA Engineer
- **DBA**: [待定]
