# Backend Engineer - 技能清单

## 核心技能

### 1. Python 开发
- **异步编程**: async/await, asyncio
- **类型提示**: Type Hints, Pydantic
- **面向对象**: 类设计、继承、多态
- **函数式编程**: map, filter, reduce
- **装饰器**: @router, @app, @cache

### 2. FastAPI
- **路由定义**: APIRouter, @get, @post
- **请求处理**: Request, Response, Form, File
- **依赖注入**: Depends, Annotated
- **中间件**: CORS, Auth, Logging
- **异常处理**: HTTPException, Exception Handlers

### 3. Supabase (PostgreSQL)
- **数据库连接**: supabase-py
- **CRUD 操作**: table.select(), insert(), update(), delete()
- **复杂查询**: filters, joins, aggregations
- **事务处理**: ACID 保证
- **索引优化**: 查询性能

### 4. SQLAlchemy / Alembic
- **ORM 模型**: Table, Column, Relationship
- **查询构建**: select(), where(), join()
- **数据库迁移**: alembic upgrade, downgrade
- **数据建模**: 范式化、反范式化

### 5. 数据设计
- **表结构设计**: 主键、外键、索引
- **数据类型**: UUID, TEXT, JSONB, TIMESTAMP
- **约束条件**: NOT NULL, UNIQUE, CHECK, FOREIGN KEY
- **触发器**: 自动更新时间戳
- **视图**: 简化复杂查询

### 6. API 设计
- **RESTful**: GET, POST, PUT, DELETE
- **JSON Schema**: 请求/响应格式
- **版本控制**: /api/v1/, /api/v2/
- **分页**: Limit/Offset, Cursor
- **过滤和排序**: Query Parameters

## 专项技能

### 对话历史存储
- **SupabaseChatMessageHistory**: 实现 BaseChatMessageHistory
- **消息格式**: LangChain Messages
- **分页加载**: 历史消息分页
- **会话管理**: Session ID 生成和验证

### Checkpoint 实现
- **PostgresSaver**: LangGraph Checkpoint
- **状态序列化**: JSON 序列化
- **状态恢复**: 从数据库恢复
- **版本控制**: Checkpoint 版本

### Qdrant 集成
- **向量存储**: Qdrant Client
- **相似度搜索**: Search API
- **过滤**: Filter by payload
- **批量操作**: Upsert, Delete

### 数据迁移
- **格式转换**: 旧格式 → 新格式
- **增量迁移**: 分批处理
- **回滚方案**: 备份和恢复
- **验证**: 数据一致性检查

## 技术栈矩阵

| 领域 | 主选 | 备选 |
|------|------|------|
| **框架** | FastAPI | Flask |
| **ORM** | SQLAlchemy | Django ORM |
| **数据库** | Supabase (PostgreSQL) | SQLite |
| **向量库** | Qdrant | Chroma |
| **迁移** | Alembic | custom |
| **验证** | Pydantic | Marshmallow |

## 常见任务

1. **实现 SupabaseChatMessageHistory** - 1 天
2. **实现 PostgresSaver 集成** - 1 天
3. **编写 CRUD API** - 2 天
4. **数据迁移脚本** - 1 天
5. **性能优化** - 1 天

## 工时估算

| 任务类型 | 简单 | 中等 | 复杂 |
|---------|------|------|------|
| **单个 API** | 2h | 4h | 8h |
| **数据库表** | 1h | 3h | 1d |
| **数据迁移** | 2h | 1d | 2d |
| **功能模块** | 1d | 3d | 1w |
