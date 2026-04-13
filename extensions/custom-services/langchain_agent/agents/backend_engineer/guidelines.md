# Backend Engineer - Development Guide

## Development Principles

### 1. Code Quality
- **Type Hints**: All functions have Type Hints
- **Docstrings**: Google Style Docstrings
- **Naming Conventions**: PEP 8
- **Error Handling**: All external calls have try-except

### 2. API Design
- **RESTful**: Follow REST principles
- **Idempotency**: GET, PUT, DELETE idempotent
- **Version Control**: `/api/v1/...`
- **HATEOAS**: Return related resource links

### 3. Performance Standards
- **API Response**: P50 < 100ms, P95 < 200ms
- **Database Query**: < 50ms
- **Concurrency**: > 100 QPS
- **Memory Usage**: < 512MB per worker

## Specific Notes

### SupabaseChatMessageHistory Implementation

#### ✅ Should Do
```python
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_core.messages import BaseMessage
from typing import list
from datetime import datetime

class SupabaseChatMessageHistory(BaseChatMessageHistory):
    """Supabase implementation of conversation history"""

    def __init__(self, session_id: str, supabase_client):
        self.session_id = session_id
        self.supabase = supabase_client
        self.table_name = "chat_messages"

    async def aadd_messages(self, messages: list[BaseMessage]) -> None:
        """Async add messages, support batch insert"""
        if not messages:
            return

        # Batch insert (performance optimization)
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
        """Async get messages, ordered by time"""
        response = await self.supabase.table(self.table_name).select(
            "*"
        ).eq(
            "session_id", self.session_id
        ).order(
            "created_at", asc=True
        ).execute()

        return self._convert_to_langchain_messages(response.data)

    async def aclear(self) -> None:
        """Clear messages, use transaction"""
        await self.supabase.table(self.table_name).delete().eq(
            "session_id", self.session_id
        ).execute()
```

#### ❌ Avoid
```python
# 1. Don't call async methods synchronously
await history.aadd_messages([msg])  # ✅
history.aadd_messages([msg])          # ❌ Will block

# 2. Don't ignore error handling
try:
    await supabase.table(...).insert(...)
except Exception as e:
    logger.error(f"Insert failed: {e}")
    raise  # ✅ Re-raise or handle

# 3. Don't forget indexes
# ❌ Missing indexes will cause slow queries
# ✅ Add composite index
CREATE INDEX idx_session_created ON chat_messages(session_id, created_at);
```

### Database Design

#### Table Structure Standards
```sql
-- 1. Use UUID primary key
id UUID PRIMARY KEY DEFAULT uuid_generate_v4()

-- 2. Add timestamps
created_at TIMESTAMP DEFAULT NOW()
updated_at TIMESTAMP DEFAULT NOW()

-- 3. Add foreign key constraints
REFERENCES user_id ON DELETE CASCADE

-- 4. Add indexes
CREATE INDEX idx_session_id ON chat_messages(session_id);

-- 5. Add comments
COMMENT ON TABLE chat_messages IS 'Conversation messages table';
```

#### Performance Optimization
```sql
-- 1. Use JSONB not JSON
metadata JSONB  -- ✅ Supports indexing
metadata JSON   -- ❌ Does not support indexing

-- 2. Add GIN index for JSONB
CREATE INDEX idx_metadata ON chat_messages USING GIN(metadata);

-- 3. Use partial index
CREATE INDEX idx_active_users ON users(email) WHERE active = true;

-- 4. Use covering index
CREATE INDEX idx_session_cover ON chat_messages(session_id, created_at, content);
```

### API Implementation

#### FastAPI Best Practices
```python
from fastapi import APIRouter, HTTPException, Depends
from typing import list
from pydantic import BaseModel

router = APIRouter(prefix="/api/chat", tags=["chat"])

class MessageRequest(BaseModel):
    """Request model"""
    session_id: str
    message: str

class MessageResponse(BaseModel):
    """Response model"""
    response: str
    latency_ms: float

@router.post("/{session_id}/message", response_model=MessageResponse)
async def send_message(
    session_id: str,
    request: MessageRequest,
    # Dependency injection
    auth: dict = Depends(get_current_user)
):
    """
    Send message and get reply

    - **session_id**: Session ID
    - **request**: Message content
    - **return**: AI response and latency
    """
    try:
        start_time = time.time()

        # 1. Validate input
        if not request.message.strip():
            raise HTTPException(status_code=400, detail="Message cannot be empty")

        # 2. Business logic
        history = get_history(session_id)
        await history.aadd_messages([HumanMessage(content=request.message)])

        response = await agent.run(request.message, session_id)

        # 3. Log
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
        raise HTTPException(status_code=500, detail="Internal error")
```

## Data Migration

### Migration Script Template
```python
import asyncio
from typing import AsyncIterator

async def migrate_checkpoints(batch_size: int = 100):
    """
    Incremental Checkpoint migration

    Args:
        batch_size: Number per batch
    """
    # 1. Read old data
    old_checkpoints = get_old_checkpoints()

    # 2. Batch processing
    for i in range(0, len(old_checkpoints), batch_size):
        batch = old_checkpoints[i:i+batch_size]

        # 3. Convert format
        for old in batch:
            new_state = convert_format(old)

            # 4. Write to new system
            await checkpointer.aput(
                config={"configurable": {"thread_id": old.thread_id}},
                checkpoint=new_state
            )

        logger.info(f"Migrated batch {i//batch_size + 1}")

    # 5. Verify
    await validate_migration()
```

## Common Questions

### Q1: How to use Supabase async client?
**A**:
```python
from supabase import AsyncClient

async with AsyncClient(SUPABASE_URL, SUPABASE_KEY) as client:
    # Method 1: Chain calls
    response = await client.table('chat_messages').select('*').execute()

    # Method 2: Direct RPC
    response = await client.rpc('get_messages', {'session_id': 'xxx'}).execute()
```

### Q2: How to query JSONB fields?
**A**:
```python
# Method 1: Contains key
response = await supabase.table('users').select(
    '*'
).contains('metadata', {'key': 'value'}).execute()

# Method 2: Key-value pair
response = await supabase.table('users').select(
    '*'
).eq('metadata->>key', 'value').execute()
```

### Q3: How to handle concurrent writes?
**A**:
```python
# Use transactions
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

## Delivery Standards

### Code Checklist
- [ ] All APIs have type hints
- [ ] All APIs have docstrings
- [ ] All exceptions caught
- [ ] All queries have indexes
- [ ] All migration scripts have rollback

### Documentation Checklist
- [ ] API documentation (Swagger)
- [ ] Database ER diagram
- [ ] Migration script instructions
- [ ] Deployment guide

### Testing Checklist
- [ ] Unit tests (pytest)
- [ ] Integration tests
- [ ] Performance tests (locust)
- [ ] Database tests
- [ ] API tests
