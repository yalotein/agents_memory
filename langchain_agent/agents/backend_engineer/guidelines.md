# Backend Engineer - 开发指南

## 开发原则

### 1. 代码质量
- **类型提示**: 所有函数有 Type Hints
- **文档字符串**: Google Style Docstrings
- **命名规范**: PEP 8
- **错误处理**: 所有外部调用有 try-except

### 2. API 设计
- **RESTful**: 遵循 REST 原则
- **幂等性**: GET, PUT, DELETE 幂等
- **版本控制**: `/api/v1/...`
- **HATEOAS**: 返回相关资源链接

### 3. 性能标准
- **API 响应**: P50 < 100ms, P95 < 200ms
- **数据库查询**: < 50ms
- **并发处理**: > 100 QPS
- **内存使用**: < 512MB per worker

## 具体注意事项

### SupabaseChatMessageHistory 实现

#### ✅ 应该做的
```python
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_core.messages import BaseMessage
from typing import list
from datetime import datetime

class SupabaseChatMessageHistory(BaseChatMessageHistory):
    """Supabase 实现的对话历史"""

    def __init__(self, session_id: str, supabase_client):
        self.session_id = session_id
        self.supabase = supabase_client
        self.table_name = "chat_messages"

    async def aadd_messages(self, messages: list[BaseMessage]) -> None:
        """异步添加消息，支持批量插入"""
        if not messages:
            return

        # 批量插入（性能优化）
        rows = [
            {
                "session_id": self.session_id,
                "role": msg.type,
                "content": msg.content,
                "created_at": datetime.now().isoformat()
            }
            for msg in messages
        ]

        await self.supabase.table(self.table_name).insert(rows).execute()

    async def aget_messages(self) -> list[BaseMessage]:
        """异步获取消息，按时间排序"""
        response = await self.supabase.table(self.table_name).select(
            "*"
        ).eq(
            "session_id", self.session_id
        ).order(
            "created_at", asc=True
        ).execute()

        return self._convert_to_langchain_messages(response.data)

    async def aclear(self) -> None:
        """清空消息，使用事务"""
        await self.supabase.table(self.table_name).delete().eq(
            "session_id", self.session_id
        ).execute()
```

#### ❌ 避免做的
```python
# 1. 不要同步调用异步方法
await history.aadd_messages([msg])  # ✅
history.aadd_messages([msg])          # ❌ 会阻塞

# 2. 不要忽略错误处理
try:
    await supabase.table(...).insert(...)
except Exception as e:
    logger.error(f"Insert failed: {e}")
    raise  # ✅ 重新抛出或处理

# 3. 不要忘记索引
# ❌ 缺少索引会导致查询慢
# ✅ 添加复合索引
CREATE INDEX idx_session_created ON chat_messages(session_id, created_at);
```

### 数据库设计

#### 表结构规范
```sql
-- 1. 使用 UUID 主键
id UUID PRIMARY KEY DEFAULT uuid_generate_v4()

-- 2. 添加时间戳
created_at TIMESTAMP DEFAULT NOW()
updated_at TIMESTAMP DEFAULT NOW()

-- 3. 添加外键约束
REFERENCES user_id ON DELETE CASCADE

-- 4. 添加索引
CREATE INDEX idx_session_id ON chat_messages(session_id);

-- 5. 添加注释
COMMENT ON TABLE chat_messages IS '对话消息表';
```

#### 性能优化
```sql
-- 1. 使用 JSONB 而非 JSON
metadata JSONB  -- ✅ 支持索引
metadata JSON   -- ❌ 不支持索引

-- 2. 添加 GIN 索引用于 JSONB
CREATE INDEX idx_metadata ON chat_messages USING GIN(metadata);

-- 3. 使用部分索引
CREATE INDEX idx_active_users ON users(email) WHERE active = true;

-- 4. 使用覆盖索引
CREATE INDEX idx_session_cover ON chat_messages(session_id, created_at, content);
```

### API 实现

#### FastAPI 最佳实践
```python
from fastapi import APIRouter, HTTPException, Depends
from typing import list
from pydantic import BaseModel

router = APIRouter(prefix="/api/chat", tags=["chat"])

class MessageRequest(BaseModel):
    """请求模型"""
    session_id: str
    message: str

class MessageResponse(BaseModel):
    """响应模型"""
    response: str
    latency_ms: float

@router.post("/{session_id}/message", response_model=MessageResponse)
async def send_message(
    session_id: str,
    request: MessageRequest,
    # 依赖注入
    auth: dict = Depends(get_current_user)
):
    """
    发送消息并获取回复

    - **session_id**: 会话 ID
    - **request**: 消息内容
    - **return**: AI 响应和延迟
    """
    try:
        start_time = time.time()

        # 1. 验证输入
        if not request.message.strip():
            raise HTTPException(status_code=400, detail="消息不能为空")

        # 2. 业务逻辑
        history = get_history(session_id)
        await history.aadd_messages([HumanMessage(content=request.message)])

        response = await agent.run(request.message, session_id)

        # 3. 记录日志
        latency = (time.time() - start_time) * 1000
        logger.info(f"Message processed in {latency:.2f}ms")

        return MessageResponse(
            response=response.content,
            latency_ms=latency
        )

    except ValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("Send message failed")
        raise HTTPException(status_code=500, detail="内部错误")
```

## 数据迁移

### 迁移脚本模板
```python
import asyncio
from typing import AsyncIterator

async def migrate_checkpoints(batch_size: int = 100):
    """
    渐进式迁移 Checkpoint

    Args:
        batch_size: 每批处理数量
    """
    # 1. 读取旧数据
    old_checkpoints = get_old_checkpoints()

    # 2. 分批处理
    for i in range(0, len(old_checkpoints), batch_size):
        batch = old_checkpoints[i:i+batch_size]

        # 3. 转换格式
        for old in batch:
            new_state = convert_format(old)

            # 4. 写入新系统
            await checkpointer.aput(
                config={"configurable": {"thread_id": old.thread_id}},
                checkpoint=new_state
            )

        logger.info(f"Migrated batch {i//batch_size + 1}")

    # 5. 验证
    await validate_migration()
```

## 常见问题

### Q1: Supabase 异步客户端怎么用？
**A**:
```python
from supabase import AsyncClient

async with AsyncClient(SUPABASE_URL, SUPABASE_KEY) as client:
    # 方式 1: 链式调用
    response = await client.table('chat_messages').select('*').execute()

    # 方式 2: 直接 RPC
    response = await client.rpc('get_messages', {'session_id': 'xxx'}).execute()
```

### Q2: JSONB 字段怎么查询？
**A**:
```python
# 方式 1: 包含键
response = await supabase.table('users').select(
    '*'
).contains('metadata', {'key': 'value'}).execute()

# 方式 2: 键值对
response = await supabase.table('users').select(
    '*'
).eq('metadata->>key', 'value').execute()
```

### Q3: 如何处理并发写入？
**A**:
```python
# 使用事务
from sqlalchemy import update

async def update_messages(session_id: str, updates: list):
    async with database.transaction():
        for upd in updates:
            await database.execute(
                update(chat_messages)
                .where(chat_messages.c.id == upd['id'])
                .values(**upd)
            )
```

## 交付标准

### 代码清单
- [ ] 所有 API 有类型提示
- [ ] 所有 API 有文档字符串
- [ ] 所有异常被捕获
- [ ] 所有查询有索引
- [ ] 所有迁移脚本有回滚

### 文档清单
- [ ] API 文档（Swagger）
- [ ] 数据库 ER 图
- [ ] 迁移脚本说明
- [ ] 部署指南

### 测试清单
- [ ] 单元测试（pytest）
- [ ] 集成测试
- [ ] 性能测试（locust）
- [ ] 数据库测试
- [ ] API 测试
