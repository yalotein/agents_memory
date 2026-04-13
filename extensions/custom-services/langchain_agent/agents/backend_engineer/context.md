# Backend Engineer - Project Context

## Project Overview

### Objectives
Implement backend services for RAGFlow LangChain Agent, including conversation history storage, Checkpoint management, API services, and data migration.

### Tech Stack
- **Framework**: FastAPI
- **Database**: Supabase (PostgreSQL 15)
- **Vector Database**: Qdrant
- **ORM**: SQLAlchemy
- **Migrations**: Alembic
- **Async**: asyncio, asyncpg

## Database Design

### Existing Tables
```sql
-- Conversation messages table (existing)
chat_messages
├── id UUID PK
├── session_id UUID
├── role TEXT CHECK (role IN ('user', 'assistant', 'system'))
├── content TEXT NOT NULL
├── metadata JSONB DEFAULT '{}'
└── created_at TIMESTAMP DEFAULT NOW()

-- Sessions table (existing)
chat_sessions
├── id UUID PK
├── title TEXT
├── created_at TIMESTAMP DEFAULT NOW()
└── updated_at TIMESTAMP DEFAULT NOW()
```

### New Tables
```sql
-- LangGraph Checkpoint storage
CREATE TABLE agent_checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    checkpoint JSONB NOT NULL,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (thread_id, checkpoint_id)
);

CREATE INDEX idx_checkpoints_thread ON agent_checkpoints(thread_id, created_at DESC);

-- LangGraph Store storage
CREATE TABLE langgraph_store (
    namespace TEXT[] NOT NULL,
    key TEXT NOT NULL,
    value JSONB NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (namespace, key)
);

CREATE INDEX idx_store_namespace ON langgraph_store USING GIN(namespace);

-- Cache version control
CREATE TABLE cache_versions (
    dataset_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    last_sync TIMESTAMP DEFAULT NOW(),
    last_checked TIMESTAMP DEFAULT NOW()
);
```

## API Endpoint Design

### Conversation API
```
POST   /api/chat/{session_id}/message    # Send message
GET    /api/chat/{session_id}/history    # Get history
GET    /api/chat/{session_id}/stream     # Stream output
DELETE /api/chat/{session_id}            # Clear conversation
```

### Monitoring API
```
GET    /api/metrics                        # System metrics
GET    /api/metrics/cache                 # Cache status
GET    /api/metrics/performance           # Performance data
```

## Supabase Configuration

### Connection Info
- **URL**: `SUPABASE_URL` environment variable
- **Key**: `SUPABASE_ANON_KEY` (public) / `SUPABASE_SERVICE_KEY` (private)
- **Pool Size**: 20 connections
- **Timeout**: 30 seconds

### RLS Policy
```sql
-- Enable RLS
ALTER TABLE chat_messages ENABLE ROW LEVEL SECURITY;

-- Users can only access their own messages
CREATE POLICY "User can access own messages"
ON chat_messages
FOR ALL
USING (auth.uid() = user_id)
WITH CHECK (auth.uid() = user_id);
```

## Constraints

### Performance Requirements
- **API Latency**: P50 < 100ms, P95 < 200ms
- **Database Query**: < 50ms
- **Concurrency**: > 100 QPS
- **Connection Pool**: Min 5, Max 20

### Security Requirements
- **Authentication**: JWT Token
- **Authorization**: RLS Policy
- **Input Validation**: Pydantic models
- **SQL Injection**: Use ORM, avoid raw SQL

## Common Commands

### Development
```bash
uvicorn api:app --reload --host 0.0.0.0 --port 8000
```

### Database Migration
```bash
alembic revision --autogenerate -m "Add agent checkpoints"
alembic upgrade head
```

### Testing
```bash
pytest tests/
pytest --cov=api tests/     # With coverage
pytest -xvs tests/test_api.py  # Verbose output
```

## Contacts

- **Frontend Integration**: Frontend Engineer
- **Testing**: QA Engineer
- **DBA**: [TBD]
