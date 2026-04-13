# Backend Engineer - Skills Checklist

## Core Skills

### 1. Python Development
- **Async Programming**: async/await, asyncio
- **Type Hints**: Type Hints, Pydantic
- **OOP**: Class design, inheritance, polymorphism
- **Functional Programming**: map, filter, reduce
- **Decorators**: @router, @app, @cache

### 2. FastAPI
- **Route Definition**: APIRouter, @get, @post
- **Request Handling**: Request, Response, Form, File
- **Dependency Injection**: Depends, Annotated
- **Middleware**: CORS, Auth, Logging
- **Exception Handling**: HTTPException, Exception Handlers

### 3. Supabase (PostgreSQL)
- **Database Connection**: supabase-py
- **CRUD Operations**: table.select(), insert(), update(), delete()
- **Complex Queries**: filters, joins, aggregations
- **Transaction Handling**: ACID guarantees
- **Index Optimization**: Query performance

### 4. SQLAlchemy / Alembic
- **ORM Models**: Table, Column, Relationship
- **Query Building**: select(), where(), join()
- **Database Migration**: alembic upgrade, downgrade
- **Data Modeling**: Normalization, denormalization

### 5. Data Design
- **Table Structure Design**: Primary keys, foreign keys, indexes
- **Data Types**: UUID, TEXT, JSONB, TIMESTAMP
- **Constraints**: NOT NULL, UNIQUE, CHECK, FOREIGN KEY
- **Triggers**: Auto-update timestamps
- **Views**: Simplify complex queries

### 6. API Design
- **RESTful**: GET, POST, PUT, DELETE
- **JSON Schema**: Request/response format
- **Version Control**: /api/v1/, /api/v2/
- **Pagination**: Limit/Offset, Cursor
- **Filtering and Sorting**: Query Parameters

## Specialized Skills

### Conversation History Storage
- **SupabaseChatMessageHistory**: Implement BaseChatMessageHistory
- **Message Format**: LangChain Messages
- **Paginated Loading**: History message pagination
- **Session Management**: Session ID generation and validation

### Checkpointer Implementation
- **PostgresSaver**: LangGraph Checkpoint
- **State Serialization**: JSON serialization
- **State Recovery**: Restore from database
- **Version Control**: Checkpoint version

### Qdrant Integration
- **Vector Storage**: Qdrant Client
- **Similarity Search**: Search API
- **Filtering**: Filter by payload
- **Batch Operations**: Upsert, Delete

### Data Migration
- **Format Conversion**: Old format → New format
- **Incremental Migration**: Batch processing
- **Rollback Plan**: Backup and recovery
- **Validation**: Data consistency check

## Tech Stack Matrix

| Area | Primary | Alternative |
|------|---------|-------------|
| **Framework** | FastAPI | Flask |
| **ORM** | SQLAlchemy | Django ORM |
| **Database** | Supabase (PostgreSQL) | SQLite |
| **Vector DB** | Qdrant | Chroma |
| **Migration** | Alembic | custom |
| **Validation** | Pydantic | Marshmallow |

## Common Tasks

1. **Implement SupabaseChatMessageHistory** - 1 day
2. **Implement PostgresSaver Integration** - 1 day
3. **Write CRUD API** - 2 days
4. **Data Migration Script** - 1 day
5. **Performance Optimization** - 1 day

## Time Estimation

| Task Type | Simple | Medium | Complex |
|-----------|--------|--------|---------|
| **Single API** | 2h | 4h | 8h |
| **Database Table** | 1h | 3h | 1d |
| **Data Migration** | 2h | 1d | 2d |
| **Feature Module** | 1d | 3d | 1w |
