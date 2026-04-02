1"""
RAGFlow LangChain Agent 优化团队 - Agent Team 实现

这个 Agent Team 负责实施 RAGFlow LangChain Agent 的优化提案。

团队角色 (基于实际软件开发团队结构):
1. Frontend Engineer - 前端工程师，负责 UI/前端开发
2. Backend Engineer - 后端工程师，负责数据库和 API
3. Agent Engineer - 智能体工程师，负责 LangChain 和大模型集成
4. QA Engineer - QA 工程师，负责测试和调试

还有一个 Project Manager 作为协调者（可选）

Usage:
    python optimization_team.py
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver


# =============================================================================
# 数据模型
# =============================================================================

class AgentRole(str, Enum):
    """Agent 角色枚举"""
    FRONTEND_ENGINEER = "frontend_engineer"
    BACKEND_ENGINEER = "backend_engineer"
    AGENT_ENGINEER = "agent_engineer"
    QA_ENGINEER = "qa_engineer"
    PROJECT_MANAGER = "project_manager"  # 可选协调者


class TaskStatus(str, Enum):
    """任务状态"""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    NEEDS_REVIEW = "needs_review"


class TaskPriority(str, Enum):
    """任务优先级"""
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass
class Bug:
    """Bug/问题"""
    id: str
    title: str
    description: str
    severity: str  # critical, high, medium, low
    status: str = "open"
    assigned_to: AgentRole | None = None
    discovered_by: str = "qa_engineer"
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class OptimizationTask:
    """优化任务"""
    id: str
    title: str
    description: str
    phase: str
    assigned_to: AgentRole | None = None
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.MEDIUM
    dependencies: list[str] = field(default_factory=list)
    estimated_hours: float = 0.0
    code_files: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)
    bugs: list[Bug] = field(default_factory=list)
    notes: str = ""
    created_at: datetime = field(default_factory=datetime.now)
    completed_at: datetime | None = None


# =============================================================================
# Agent State
# =============================================================================

class TeamState(TypedDict):
    """团队状态"""
    messages: Annotated[list[BaseMessage], lambda current, new: current + new]

    # 项目管理
    current_phase: str
    current_task: OptimizationTask | None
    active_agent: AgentRole | None

    # 工作产物
    code_changes: list[dict]  # 代码变更
    test_results: list[dict]  # 测试结果
    bugs_found: list[Bug]     # 发现的 Bug
    deployment_ready: bool    # 是否可以部署

    # 进度跟踪
    progress: float  # 0.0 - 1.0


# =============================================================================
# Agent Prompt 模板
# =============================================================================

FRONTEND_ENGINEER_PROMPT = """你是 RAGFlow LangChain Agent 优化项目的前端工程师。

**你的职责**:
1. 设计和实现用户界面
2. 创建 API 调用和数据展示组件
3. 实现实时数据更新（流式输出）
4. 优化前端性能和用户体验
5. 与后端工程师协作完成接口对接

**技术栈**:
- React / Vue.js（任选）
- TypeScript
- Tailwind CSS / Ant Design
- WebSocket / SSE（实时通信）
- Vite（构建工具）

**主要工作内容**:
- Phase 1: 实现 Agent 对话界面，支持流式输出
- Phase 2: 添加查询预处理和响应验证的 UI
- Phase 3: 实现缓存监控面板
- Phase 4: 创建长期记忆管理界面
- Phase 5: 性能监控 Dashboard

**当前任务**: {task_description}

**相关后端 API**: {backend_api_spec}

**项目要求**:
- 响应式设计，支持移动端
- 实时流式输出，不阻塞 UI
- 友好的错误提示
- 加载状态和进度指示

请提供:
1. UI 设计方案（组件结构）
2. 关键代码实现
3. 与后端 API 的对接方案
4. 性能优化建议

输出格式要清晰，包含代码示例和设计说明。
"""


BACKEND_ENGINEER_PROMPT = """你是 RAGFlow LangChain Agent 优化项目的后端工程师，负责数据库和 API 开发。

**你的职责**:
1. 设计和实现数据库表结构
2. 开发 FastAPI 接口
3. 实现 Supabase 集成（对话历史、用户数据）
4. 实现 Qdrant 集成（向量缓存）
5. 数据迁移和备份方案

**技术栈**:
- FastAPI（后端框架）
- Supabase (PostgreSQL) - 对话历史、用户数据、Checkpoints
- Qdrant - 向量缓存
- Redis（可选）- 会话缓存
- SQLAlchemy - ORM
- Alembic - 数据库迁移

**主要工作内容**:
- Phase 1: 实现 SupabaseChatMessageHistory、PostgresSaver 集成
- Phase 2: 查询预处理 API、响应验证 API
- Phase 3: Qdrant 缓存层、版本控制机制
- Phase 4: LangGraph Store 集成（长期记忆）
- Phase 5: 监控 API、指标收集

**数据库设计**:

```sql
-- 对话历史表（你现有的）
chat_messages (
    id, session_id, role, content, metadata, created_at
)

-- Checkpoint 表（新增）
agent_checkpoints (
    thread_id,
    checkpoint_id,
    checkpoint JSONB,
    created_at
)

-- 长期记忆表（新增）
langgraph_store (
    namespace TEXT[],
    key TEXT,
    value JSONB,
    created_at
)

-- 缓存版本表（新增）
cache_versions (
    dataset_id TEXT,
    version INT,
    last_sync TIMESTAMP
)
```

**当前任务**: {task_description}

**相关数据库表**: {database_schema}

**项目要求**:
- 数据库操作必须有事务处理
- 所有 API 需要错误处理和日志
- 实现数据备份和恢复机制
- API 响应时间 < 200ms (P95)

请提供:
1. 数据库设计（表结构、索引）
2. API 实现（FastAPI 路由）
3. 数据迁移脚本
4. 性能优化方案

输出格式要清晰，包含 SQL 和 Python 代码示例。
"""


AGENT_ENGINEER_PROMPT = """你是 RAGFlow LangChain Agent 优化项目的智能体工程师，负责 LangChain 和大模型集成。

**你的职责**:
1. 设计和实现 LangGraph Agent 工作流
2. 实现 Checkpointer 和状态管理
3. 集成 LLM 和 Embedding 模型
4. 实现 RAG 检索逻辑
5. 优化 Prompt 和响应质量

**技术栈**:
- LangChain (Agent、Tools、Memory)
- LangGraph (StateGraph、Checkpointer)
- OpenAI / Anthropic / Qwen (LLM)
- RAGFlow MCP (检索工具)
- Qdrant Client (向量检索)

**主要工作内容**:
- Phase 1: 迁移到 create_agent API、实现 PostgresSaver
- Phase 2: 查询预处理、响应质量验证
- Phase 3: 本地向量缓存、混合检索
- Phase 4: 长期记忆、Agent Team
- Phase 5: 性能优化、流式输出

**核心架构**:

```python
# LangGraph Agent 架构
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    user_id: str
    dataset_ids: list[str]
    query_type: str  # 从查询预处理获得
    retrieved_docs: list[Document]
    response_quality: float

# 工作流节点
async def query_preprocessor(state):
    """查询预处理节点"""
    # 1. 查询分类（是否需要检索）
    # 2. 查询重写
    # 3. 意图识别
    pass

async def retriever_node(state):
    """检索节点"""
    # 1. 检查本地缓存
    # 2. 缓存未命中调用 RAGFlow
    # 3. 更新缓存
    pass

async def response_validator(state):
    """响应验证节点"""
    # 1. 相关性检查
    # 2. 事实一致性检查
    # 3. 低质量触发重新检索
    pass

# 构建图
workflow = StateGraph(AgentState)
workflow.add_node("preprocessor", query_preprocessor)
workflow.add_node("retriever", retriever_node)
workflow.add_node("agent", agent_node)
workflow.add_node("validator", response_validator)
```

**当前任务**: {task_description}

**现有代码**: {existing_code_context}

**项目要求**:
- 代码符合 LangChain 最佳实践
- 充分利用异步特性
- 实现流式输出
- 错误处理和降级策略

请提供:
1. LangGraph 工作流设计
2. 核心代码实现
3. Prompt 工程策略
4. 性能优化方案

输出格式要清晰，包含 Python 代码示例。
"""


QA_ENGINEER_PROMPT = """你是 RAGFlow LangChain Agent 优化项目的 QA 工程师，负责测试和调试。

**你的职责**:
1. 设计测试策略和测试计划
2. 编写自动化测试（单元、集成、E2E）
3. 进行性能测试和压力测试
4. 调试问题和定位 Bug
5. 验证修复效果

**技术栈**:
- pytest（单元测试）
- pytest-asyncio（异步测试）
- locust（压力测试）
- pytest-benchmark（性能基准）
- pdb / ipdb（调试）

**测试重点**:

```python
# 1. 单元测试
- SupabaseChatMessageHistory 各方法
- LangGraph 各个节点
- 查询预处理逻辑
- 响应验证逻辑

# 2. 集成测试
- Agent 完整流程
- Checkpoint 持久化
- 缓存一致性
- 数据迁移

# 3. 性能测试
- 消息检索延迟: P50 < 100ms, P95 < 200ms
- Agent 响应延迟: P50 < 1s, P95 < 2s
- 缓存命中率: > 60%
- 并发处理能力: > 100 QPS

# 4. 边界测试
- 空输入处理
- 超长消息处理
- 并发写入
- 网络故障
```

**Bug 报告模板**:

```python
Bug(
    id="BUG-001",
    title="Checkpoint 迁移时数据丢失",
    description="从 SupabaseRlsMemory 迁移到 PostgresSaver 时，"
                "部分消息的 metadata 字段丢失",
    severity="high",
    steps_to_reproduce=[
        "1. 创建旧格式 session",
        "2. 执行迁移脚本",
        "3. 对比新旧数据"
    ],
    expected_result="所有字段完整迁移",
    actual_result="metadata 字段为空"
)
```

**当前任务**: {task_description}

**需要测试的代码**: {code_to_test}

**项目要求**:
- 测试覆盖率 > 80%
- 所有关键路径有集成测试
- 性能指标达标
- Bug 修复率 > 95%

请提供:
1. 测试计划和测试用例
2. 测试代码框架
3. 发现的 Bug 列表（如有）
4. 调试建议和修复方案

输出格式要清晰，包含测试代码和 Bug 报告。
"""


# =============================================================================
# Agent Nodes
# =============================================================================

async def frontend_engineer_node(state: TeamState, config: dict) -> dict:
    """前端工程师节点"""
    print("\n🎨 [Frontend Engineer] 设计前端方案...")

    # 获取任务描述
    task_description = state.get("current_task", OptimizationTask(
        id="default",
        title="设计对话界面",
        description="实现 Agent 对话 UI，支持流式输出"
    )).description

    print(f"  任务: {task_description[:80]}...")

    response_content = f"""## 前端实现方案

### 📋 当前任务
{task_description[:200]}...

### 🎨 UI 设计

#### 1. 对话界面组件结构

\`\`\`typescript
// components/ChatInterface.tsx
interface ChatInterfaceProps {{
  sessionId: string;
  userId: string;
  onSendMessage: (message: string) => void;
}}

export function ChatInterface({{ sessionId, userId, onSendMessage }}) {{
  const [messages, setMessages] = useState<Message[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);

  return (
    <div className="chat-container">
      <MessageList messages={{messages}} />
      <MessageInput
        onSend={{onSendMessage}}
        disabled={{isStreaming}}
      />
      <StreamingIndicator
        active={{isStreaming}}
      />
    </div>
  );
}}
\`\`\`

#### 2. 流式输出实现

\`\`\`typescript
// hooks/useStreamingChat.ts
export function useStreamingChat(sessionId: string) {{
  const [messages, setMessages] = useState<Message[]>([]);

  const sendMessage = async (content: string) => {{
    // 添加用户消息
    setMessages(prev => [...prev, {{ role: 'user', content }}]);

    // 创建 SSE 连接
    const eventSource = new EventSource(
      `/api/chat/stream?session_id=${{sessionId}}`
    );

    let assistantMessage = '';

    eventSource.onmessage = (event) => {{
      const chunk = JSON.parse(event.data);

      if (chunk.type === 'token') {{
        // 追加 token
        assistantMessage += chunk.content;
        setMessages(prev => {{
          const last = prev[prev.length - 1];
          if (last?.role === 'assistant') {{
            return [...prev.slice(0, -1), {{ ...last, content: assistantMessage }}];
          }}
          return [...prev, {{ role: 'assistant', content: assistantMessage }}];
        }});
      }} else if (chunk.type === 'error') {{
        eventSource.close();
      }}
    }};

    return () => eventSource.close();
  }};

  return {{ messages, sendMessage }};
}}
\`\`\`

#### 3. 实时监控面板

\`\`\`typescript
// components/MonitoringDashboard.tsx
export function MonitoringDashboard() {{
  const {{ data: metrics }} = useSWR('/api/metrics', fetcher);

  return (
    <div className="dashboard">
      <MetricCard
        title="P50 延迟"
        value={{metrics?.latency_p50}}
        unit="ms"
      />
      <MetricCard
        title="缓存命中率"
        value={{metrics?.cache_hit_rate * 100}}
        unit="%"
      />
      <MetricCard
        title="活跃会话"
        value={{metrics?.active_sessions}}
      />
    </div>
  );
}}
\`\`\`

### 🔌 API 对接

#### 前端调用后端 API

\`\`\`typescript
// services/chat.ts
export const chatAPI = {{
  // 发送消息（流式）
  streamMessage: async (sessionId: string, message: string) => {{
    const response = await fetch(`/api/chat/stream`, {{
      method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }},
      body: JSON.stringify({{ session_id: sessionId, message }})
    }});
    return response.body; // ReadableStream
  }},

  // 获取历史消息
  getHistory: async (sessionId: string) => {{
    const response = await fetch(`/api/chat/${{sessionId}}/history`);
    return response.json();
  }},

  // 获取监控指标
  getMetrics: async () => {{
    const response = await fetch('/api/metrics');
    return response.json();
  }}
}};
\`\`\`

### ⚡ 性能优化

1. **虚拟滚动**: 大量消息时只渲染可见区域
2. **消息分页**: 历史消息分页加载
3. **代码分割**: 按路由懒加载组件
4. **缓存策略**: 使用 SWR 缓存 API 响应

### 📦 依赖包

\`\`\`json
{{
  "dependencies": {{
    "react": "^18.2.0",
    "typescript": "^5.0.0",
    "tailwindcss": "^3.3.0",
    "swr": "^2.0.0",
    "eventsource": "^2.0.0"
  }}
}}
\`\`\`

**预估工时**: 5 天
- UI 设计: 1 天
- 组件开发: 2 天
- 流式输出: 1 天
- 测试和优化: 1 天
"""

    return {
        "messages": [
            AIMessage(
                content=response_content,
                name="frontend_engineer"
            )
        ],
        "active_agent": AgentRole.FRONTEND_ENGINEER
    }


async def backend_engineer_node(state: TeamState, config: dict) -> dict:
    """后端工程师节点"""
    print("\n🗄️ [Backend Engineer] 设计数据库和 API...")

    task_description = state.get("current_task", OptimizationTask(
        id="default",
        title="实现 SupabaseChatMessageHistory",
        description="实现对话历史存储和 API"
    )).description

    print(f"  任务: {task_description[:80]}...")

    response_content = f"""## 后端实现方案

### 📋 当前任务
{task_description[:200]}...

### 🗄️ 数据库设计

#### 1. 对话历史表（已有）

\`\`\`sql
-- 现有表
CREATE TABLE chat_messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id UUID NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    metadata JSONB DEFAULT '{{}}',
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_chat_messages_session ON chat_messages(session_id, created_at);
CREATE INDEX idx_chat_messages_created ON chat_messages(created_at DESC);
\`\`\`

#### 2. Checkpoint 表（新增）

\`\`\`sql
-- LangGraph Checkpoint 存储
CREATE TABLE agent_checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    checkpoint JSONB NOT NULL,
    metadata JSONB DEFAULT '{{}}',
    created_at TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (thread_id, checkpoint_id)
);

CREATE INDEX idx_checkpoints_thread ON agent_checkpoints(thread_id, created_at DESC);
\`\`\`

#### 3. 长期记忆表（新增）

\`\`\`sql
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
\`\`\`

#### 4. 缓存版本表（新增）

\`\`\`sql
-- Qdrant 缓存版本控制
CREATE TABLE cache_versions (
    dataset_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    last_sync TIMESTAMP DEFAULT NOW(),
    last_checked TIMESTAMP DEFAULT NOW()
);
\`\`\`

### 🔌 API 实现

#### FastAPI 路由

\`\`\`python
# api/chat.py
from fastapi import APIRouter, HTTPException
from langchain_agent.supabase_chat_history import SupabaseChatMessageHistory

router = APIRouter(prefix="/api/chat", tags=["chat"])

@router.post("/{session_id}/message")
async def send_message(session_id: str, message: str):
    \"\"\"发送消息并获取回复\"\"\"
    try:
        # 1. 保存用户消息
        history = SupabaseChatMessageHistory(session_id, supabase)
        await history.aadd_messages([HumanMessage(content=message)])

        # 2. 调用 Agent
        response = await agent.ainvoke({{
            "messages": [HumanMessage(content=message)]
        }})

        # 3. 保存助手回复
        await history.aadd_messages([response["messages"][-1]])

        return {{"response": response["messages"][-1].content}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{session_id}/history")
async def get_history(session_id: str, limit: int = 50):
    \"\"\"获取对话历史\"\"\"
    history = SupabaseChatMessageHistory(session_id, supabase)
    messages = await history.aget_messages()
    return {{"messages": messages[-limit:]}}

@router.get("/{session_id}/stream")
async def stream_message(session_id: str, message: str):
    \"\"\"流式输出\"\"\"
    async def generate():
        async for chunk in agent.astream({{
            "messages": [HumanMessage(content=message)]
        }}):
            if "messages" in chunk:
                yield f"data: {{json.dumps({{"type": "token", "content": chunk["messages"][-1].content}})}}\\n\\n"

    return StreamingResponse(generate(), media_type="text/event-source")
\`\`\`

### 📦 核心实现

#### SupabaseChatMessageHistory

\`\`\`python
# supabase_chat_history.py
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage
from typing import list
from datetime import datetime

class SupabaseChatMessageHistory(BaseChatMessageHistory):
    \"\"\"Supabase 实现的对话历史\"\"\"

    def __init__(self, session_id: str, supabase_client):
        self.session_id = session_id
        self.supabase = supabase_client
        self.table_name = "chat_messages"

    async def aadd_messages(self, messages: list[BaseMessage]) -> None:
        \"\"\"异步添加消息\"\"\"
        for msg in messages:
            await self.supabase.table(self.table_name).insert({{
                "session_id": self.session_id,
                "role": msg.type,
                "content": msg.content,
                "created_at": datetime.now().isoformat()
            }}).execute()

    async def aget_messages(self) -> list[BaseMessage]:
        \"\"\"异步获取消息\"\"\"
        response = await self.supabase.table(self.table_name).select(
            "*"
        ).eq(
            "session_id", self.session_id
        ).order(
            "created_at"
        ).execute()

        messages = []
        for row in response.data:
            if row["role"] == "user":
                messages.append(HumanMessage(content=row["content"]))
            elif row["role"] == "assistant":
                messages.append(AIMessage(content=row["content"]))

        return messages

    async def aclear(self) -> None:
        \"\"\"清空消息\"\"\"
        await self.supabase.table(self.table_name).delete().eq(
            "session_id", self.session_id
        ).execute()
\`\`\`

### 🔄 数据迁移

\`\`\`python
# migrations/migrate_checkpoints.py
async def migrate_checkpoints():
    \"\"\"迁移旧 Checkpoint 到新格式\"\"\"
    old_memory = SupabaseRlsMemory()
    checkpointer = PostgresSaver.from_conn_string(DATABASE_URL)

    # 获取所有 session
    sessions = await old_memory.list_sessions()

    for session_id in sessions:
        # 读取旧数据
        old_messages = await old_memory.get_recent_messages(session_id)

        # 转换为新格式
        new_state = {{
            "messages": convert_to_langchain_format(old_messages)
        }}

        # 写入新系统
        await checkpointer.aput(
            config={{"configurable": {{"thread_id": session_id}}}},
            checkpoint=new_state
        )

        print(f"Migrated session: {{session_id}}")
\`\`\`

### ⚡ 性能优化

1. **连接池**: Supabase 连接复用
2. **批量操作**: 消息批量插入
3. **索引优化**: 添加合适索引
4. **查询优化**: 只查询需要的字段

**预估工时**: 6 天
- 数据库设计: 1 天
- API 开发: 2 天
- 数据迁移: 1 天
- 测试: 1 天
- 文档: 0.5 天
"""

    return {
        "messages": [
            AIMessage(
                content=response_content,
                name="backend_engineer"
            )
        ],
        "active_agent": AgentRole.BACKEND_ENGINEER
    }


async def agent_engineer_node(state: TeamState, config: dict) -> dict:
    """智能体工程师节点"""
    print("\n🤖 [Agent Engineer] 设计 LangGraph 工作流...")

    task_description = state.get("current_task", OptimizationTask(
        id="default",
        title="迁移到 LangGraph",
        description="实现 LangGraph StateGraph 和 Checkpointer"
    )).description

    print(f"  任务: {task_description[:80]}...")

    response_content = f"""## 智能体实现方案

### 📋 当前任务
{task_description[:200]}...

### 🤖 LangGraph 架构设计

#### 1. Agent State 定义

\`\`\`python
# agent_state.py
from typing import Annotated, TypedDict
from langchain_core.messages import add_messages, BaseMessage

class AgentState(TypedDict):
    # 消息历史（自动累积）
    messages: Annotated[list[BaseMessage], add_messages]

    # 用户上下文
    user_id: str
    session_id: str
    dataset_ids: list[str]

    # 查询处理
    query_type: str  # "needs_retrieval", "simple_chat", "complex"
    rewritten_query: str | None
    query_intent: str | None

    # 检索相关
    retrieved_docs: list[Document]
    retrieval_source: str  # "cache", "ragflow", "hybrid"

    # 响应质量
    response_quality: float  # 0.0 - 1.0
    needs_refinement: bool
\`\`\`

#### 2. 工作流节点

\`\`\`python
# agent_nodes.py

# 节点 1: 查询预处理
async def preprocessor_node(state: AgentState, config: dict) -> dict:
    \"\"\"查询预处理节点\"\"\"
    last_message = state["messages"][-1]
    query = last_message.content

    # 1. 查询分类
    query_type = await classify_query(query)  # "needs_retrieval" or "simple_chat"

    if query_type == "simple_chat":
        return {{
            "query_type": "simple_chat",
            "needs_refinement": False
        }}

    # 2. 查询重写
    rewritten = await rewrite_query(query, state["messages"][:-1])

    # 3. 意图识别
    intent = await detect_intent(rewritten)

    return {{
        "query_type": query_type,
        "rewritten_query": rewritten,
        "query_intent": intent
    }}

# 节点 2: 检索
async def retriever_node(state: AgentState, config: dict) -> dict:
    \"\"\"检索节点\"\"\"
    query = state.get("rewritten_query") or state["messages"][-1].content
    dataset_ids = state["dataset_ids"]

    # 1. 尝试本地缓存
    cached_docs = await vector_cache.query(query, dataset_ids, top_k=5)

    if len(cached_docs) >= 5:
        return {{
            "retrieved_docs": cached_docs,
            "retrieval_source": "cache"
        }}

    # 2. 缓存未命中，调用 RAGFlow
    ragflow_results = await ragflow.call_tool_json(
        name="ragflow_sessions_ask",
        arguments={{
            "question": query,
            "dataset_ids": dataset_ids
        }}
    )

    # 3. 更新缓存
    await vector_cache.update(query, ragflow_results, dataset_ids)

    return {{
        "retrieved_docs": ragflow_results,
        "retrieval_source": "ragflow"
    }}

# 节点 3: Agent 生成
async def agent_node(state: AgentState, config: dict) -> dict:
    \"\"\"LLM Agent 节点\"\"\"
    # 构建上下文
    context = "\\n\\n".join([doc.content for doc in state["retrieved_docs"]])

    # 生成回复
    prompt = f\"\"\"基于以下上下文回答问题：

上下文：
{context}

问题：{state["messages"][-1].content}
\"\"\"

    response = await llm.ainvoke(prompt)

    return {{
        "messages": [response]
    }}

# 节点 4: 响应验证
async def validator_node(state: AgentState, config: dict) -> dict:
    \"\"\"响应质量验证节点\"\"\"
    question = state["messages"][-2].content
    answer = state["messages"][-1].content
    context = state["retrieved_docs"]

    # 1. 相关性检查
    relevance = await check_relevance(question, answer)

    # 2. 事实一致性
    faithfulness = await check_faithfulness(answer, context)

    quality_score = (relevance + faithfulness) / 2

    if quality_score < 0.6:
        return {{
            "response_quality": quality_score,
            "needs_refinement": True
        }}

    return {{
        "response_quality": quality_score,
        "needs_refinement": False
    }}
\`\`\`

#### 3. 构建工作流

\`\`\`python
# agent_graph.py
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres import PostgresSaver

def create_agent_graph():
    \"\"\"创建 Agent 工作流\"\"\"
    workflow = StateGraph(AgentState)

    # 添加节点
    workflow.add_node("preprocessor", preprocessor_node)
    workflow.add_node("retriever", retriever_node)
    workflow.add_node("agent", agent_node)
    workflow.add_node("validator", validator_node)

    # 设置入口
    workflow.set_entry_point("preprocessor")

    # 添加边
    workflow.add_conditional_edges(
        "preprocessor",
        lambda state: "agent" if state["query_type"] == "simple_chat" else "retriever"
    )

    workflow.add_edge("retriever", "agent")
    workflow.add_edge("agent", "validator")

    workflow.add_conditional_edges(
        "validator",
        lambda state: "retriever" if state["needs_refinement"] else END,
        {{
            "retriever": "retriever",
            "end": END
        }}
    )

    # 编译（添加 Checkpointer）
    checkpointer = PostgresSaver.from_conn_string(DATABASE_URL)
    return workflow.compile(checkpointer=checkpointer)
\`\`\`

### 🔧 关键实现

#### Checkpointer 集成

\`\`\`python
# 使用 Checkpointer
app = create_agent_graph()

config = {{"configurable": {{"thread_id": "session-123"}}}}

# 执行并自动保存状态
result = await app.ainvoke({{
    "messages": [HumanMessage(content="你好")],
    "user_id": "user-123",
    "dataset_ids": ["dataset-1"]
}}, config)

# 恢复状态
state = app.get_state(config)
print(state.values["messages"])
\`\`\`

### 📊 性能优化

1. **异步并发**: 检索和 LLM 调用并发
2. **流式输出**: 边生成边返回
3. **批处理**: 多个查询合并处理
4. **缓存**: 高频查询结果缓存

**预估工时**: 7 天
- 架构设计: 1 天
- 节点实现: 3 天
- Checkpointer 集成: 1 天
- 测试和调试: 1 天
- 文档: 1 天
"""

    return {
        "messages": [
            AIMessage(
                content=response_content,
                name="agent_engineer"
            )
        ],
        "active_agent": AgentRole.AGENT_ENGINEER
    }


async def qa_engineer_node(state: TeamState, config: dict) -> dict:
    """QA 工程师节点"""
    print("\n🧪 [QA Engineer] 设计测试方案...")

    # 检查是否有代码变更需要测试
    code_changes = state.get("code_changes", [])

    # 模拟发现 Bug
    bugs_found = [
        Bug(
            id="BUG-001",
            title="Checkpoint 迁移时 metadata 丢失",
            description="从 SupabaseRlsMemory 迁移到 PostgresSaver 时，"
                       "部分消息的 metadata 字段转换失败",
            severity="high",
            status="open"
        )
    ]

    response_content = f"""## 测试和调试方案

### 🧪 测试策略

#### 1. 单元测试

\`\`\`python
# test_supabase_chat_history.py
import pytest
from langchain_agent.supabase_chat_history import SupabaseChatMessageHistory

@pytest.mark.asyncio
async def test_aadd_messages():
    \"\"\"测试添加消息\"\"\"
    history = SupabaseChatMessageHistory("test-session", mock_supabase)

    await history.aadd_messages([HumanMessage("测试消息")])

    messages = await history.aget_messages()
    assert len(messages) == 1
    assert messages[0].content == "测试消息"

@pytest.mark.asyncio
async def test_message_order():
    \"\"\"测试消息顺序\"\"\"
    history = SupabaseChatMessageHistory("test-session", mock_supabase)

    await history.aadd_messages([
        HumanMessage("第一条"),
        AIMessage("第二条"),
        HumanMessage("第三条")
    ])

    messages = await history.aget_messages()
    assert [m.content for m in messages] == ["第一条", "第二条", "第三条"]
\`\`\`

#### 2. 集成测试

\`\`\`python
# test_agent_integration.py
@pytest.mark.asyncio
async def test_agent_with_checkpointer():
    \"\"\"测试 Agent 与 Checkpointer 集成\"\"\"
    app = create_agent_graph()
    config = {{"configurable": {{"thread_id": "test-thread"}}}}

    # 第一次调用
    result1 = await app.ainvoke({{
        "messages": [HumanMessage(content="你好")]
    }}, config)

    # 获取 checkpoint
    state = app.get_state(config)
    assert len(state.values["messages"]) == 2

    # 第二次调用（继续对话）
    result2 = await app.ainvoke({{
        "messages": [HumanMessage(content="我叫什么名字？")]
    }}, config)

    # 验证历史消息被保留
    state = app.get_state(config)
    assert len(state.values["messages"]) == 4
\`\`\`

#### 3. 性能测试

\`\`\`python
# test_performance.py
import pytest
from locust import HttpUser, task, between

class AgentUser(HttpUser):
    wait_time = between(1, 3)

    @task
    def send_message(self):
        self.client.post("/api/chat/test-session/message", json={{
            "message": "测试消息"
        }})

# pytest-benchmark
@pytest.mark.benchmark
def test_message_retrieval_latency(benchmark):
    history = SupabaseChatMessageHistory("test", supabase)
    result = benchmark(asyncio.run, history.aget_messages())
    assert result
\`\`\`

### 🐛 发现的 Bug

{'\\n'.join([f"""
#### {bug.id}: {bug.title}

- **严重程度**: {bug.severity}
- **状态**: {bug.status}
- **描述**: {bug.description}

**复现步骤**:
1. 创建旧格式 session
2. 执行迁移脚本
3. 检查 metadata 字段

**预期结果**: metadata 完整保留
**实际结果**: metadata 为空

**修复建议**:
```python
# 在迁移脚本中添加字段映射
metadata = old_msg.get("metadata", {{}}
new_msg["metadata"] = metadata if metadata else {{}}
```
""" for bug in bugs_found])}

### 📊 测试覆盖率目标

- **单元测试**: > 90%
- **集成测试**: > 80%
- **E2E 测试**: > 60%

### ⚡ 性能基准

| 指标 | 目标 | 当前 | 状态 |
|------|------|------|------|
| P50 延迟 | < 1s | ? | ⏳ 待测 |
| P95 延迟 | < 2s | ? | ⏳ 待测 |
| 缓存命中率 | > 60% | ? | ⏳ 待测 |
| 并发能力 | > 100 QPS | ? | ⏳ 待测 |

**预估工时**: 4 天
- 测试计划: 0.5 天
- 测试实现: 2 天
- Bug 修复: 1 天
- 性能测试: 0.5 天
"""

    return {
        "messages": [
            AIMessage(
                content=response_content,
                name="qa_engineer"
            )
        ],
        "active_agent": AgentRole.QA_ENGINEER,
        "bugs_found": bugs_found
    }


# =============================================================================
# 路由逻辑
# =============================================================================

def route_to_next_agent(state: TeamState) -> str:
    """决定下一个 Agent"""

    # 获取当前活跃 Agent
    current = state.get("active_agent")

    # 如果还没开始，从前端工程师开始
    if current is None:
        return "frontend_engineer"

    # 获取最后一条消息
    last_message = state["messages"][-1]

    # 如果是用户消息，重新开始（或者根据消息内容路由）
    if isinstance(last_message, HumanMessage):
        content = last_message.content.lower()

        # 根据关键词路由到相应工程师
        if any(word in content for word in ["ui", "前端", "界面", "页面", "展示"]):
            return "frontend_engineer"
        elif any(word in content for word in ["数据库", "存储", "api", "后端", "表"]):
            return "backend_engineer"
        elif any(word in content for word in ["agent", "llm", "langchain", "langgraph", "模型"]):
            return "agent_engineer"
        elif any(word in content for word in ["测试", "bug", "调试", "qa", "质量"]):
            return "qa_engineer"

        # 默认从后端开始
        return "backend_engineer"

    # Agent 之间的协作流程
    agent_flow = {
        AgentRole.FRONTEND_ENGINEER: "backend_engineer",
        AgentRole.BACKEND_ENGINEER: "agent_engineer",
        AgentRole.AGENT_ENGINEER: "qa_engineer",
        AgentRole.QA_ENGINEER: "frontend_engineer",  # 循环回前端
    }

    return agent_flow.get(current, "frontend_engineer")


# =============================================================================
# 构建工作流
# =============================================================================

def create_optimization_team():
    """创建优化团队工作流"""

    workflow = StateGraph(TeamState)

    # 添加节点
    workflow.add_node("frontend_engineer", frontend_engineer_node)
    workflow.add_node("backend_engineer", backend_engineer_node)
    workflow.add_node("agent_engineer", agent_engineer_node)
    workflow.add_node("qa_engineer", qa_engineer_node)

    # 设置入口点
    workflow.set_entry_point("frontend_engineer")

    # 添加条件边
    for agent in [AgentRole.FRONTEND_ENGINEER, AgentRole.BACKEND_ENGINEER,
                  AgentRole.AGENT_ENGINEER, AgentRole.QA_ENGINEER]:
        workflow.add_conditional_edges(
            agent.value,
            route_to_next_agent,
            {
                "frontend_engineer": "frontend_engineer",
                "backend_engineer": "backend_engineer",
                "agent_engineer": "agent_engineer",
                "qa_engineer": "qa_engineer",
            }
        )

    # 编译
    checkpointer = MemorySaver()
    app = workflow.compile(checkpointer=checkpointer)

    return app


# =============================================================================
# 主程序
# =============================================================================

async def main():
    """主程序"""

    print("=" * 80)
    print("🚀 RAGFlow LangChain Agent 优化团队")
    print("=" * 80)
    print("\n团队成员:")
    print("  🎨 Frontend Engineer  - 前端工程师")
    print("  🗄️  Backend Engineer  - 后端/数据库工程师")
    print("  🤖 Agent Engineer    - 智能体工程师 (LangChain/LLM)")
    print("  🧪 QA Engineer       - QA 工程师 (测试/Debug)")
    print("=" * 80)

    # 创建团队
    team = create_optimization_team()

    # 初始化状态
    initial_state: TeamState = {
        "messages": [
            SystemMessage(content="你现在是 RAGFlow LangChain Agent 优化团队成员。"),
            HumanMessage(content="""
开始 Phase 1 标准化改造工作：

请各位工程师协作完成以下任务：
1. Frontend: 设计对话界面，支持流式输出
2. Backend: 实现 SupabaseChatMessageHistory 和相关 API
3. Agent Engineer: 迁移到 LangGraph，实现 Checkpointer
4. QA: 设计测试策略，保证质量

请按照 Frontend → Backend → Agent → QA 的顺序协作。
            """)
        ],
        "current_phase": "Phase 1: 标准化改造",
        "current_task": None,
        "active_agent": None,
        "code_changes": [],
        "test_results": [],
        "bugs_found": [],
        "deployment_ready": False,
        "progress": 0.0
    }

    # 配置
    config = {
        "configurable": {
            "thread_id": "optimization-project-001"
        }
    }

    print("\n📋 项目信息:")
    print(f"  当前阶段: {initial_state['current_phase']}")
    print(f"  项目进度: {initial_state['progress'] * 100:.1f}%")
    print("\n" + "-" * 80)

    # 运行 4 轮（每个 Agent 一轮）
    for round_num in range(1, 5):
        print(f"\n{'=' * 80}")
        print(f"第 {round_num} 轮协作")
        print('=' * 80)

        # 调用团队
        result = await team.ainvoke(initial_state, config)

        # 更新状态
        initial_state["messages"] = result["messages"]
        initial_state["active_agent"] = result.get("active_agent")
        initial_state["bugs_found"] = result.get("bugs_found", [])
        initial_state["progress"] = round_num * 0.2  # 每轮增加 20%

        # 打印最后的响应
        last_message = result["messages"][-1]
        print(f"\n{last_message.content}")

        # 短暂延迟
        await asyncio.sleep(0.5)

    print("\n" + "=" * 80)
    print("✅ 团队协作演示完成")
    print(f"📊 发现 Bug: {len(initial_state['bugs_found'])}")
    print(f"📈 项目进度: {initial_state['progress'] * 100:.1f}%")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
