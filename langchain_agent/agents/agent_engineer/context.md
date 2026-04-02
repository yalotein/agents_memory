# Agent Engineer - 项目上下文

## 任务目标

实现 RAGFlow LangChain Agent 的核心智能体逻辑，包括 LangGraph 工作流、RAG 检索、Checkpoint 管理。

## 技术栈

- **LangChain**: 0.1.0+
- **LangGraph**: 0.0.20+
- **LLM**: OpenAI GPT-4 / Anthropic Claude / Qwen
- **Embeddings**: OpenAI text-embedding-3-small
- **Vector Store**: Qdrant
- **Checkpoint**: PostgresSaver (Supabase)

## 优化提案相关

### Phase 1: 标准化
- 实现 SupabaseChatMessageHistory
- 迁移到 LangGraph StateGraph
- 集成 PostgresSaver

### Phase 2: 快速优化
- 实现查询预处理节点
- 实现响应验证节点
- 实现降级策略

### Phase 3: 缓存层
- 实现 Qdrant 本地缓存
- 实现版本控制
- 实现混合检索

### Phase 4: 高级特性
- 实现长期记忆（LangGraph Store）
- 实现 Agent Team

## 现有代码

```
langchain_agent/
├── agent_runner.py       # TrueAgent - 使用 AgentExecutor
├── agent_tools.py        # RAGFlow MCP 工具
└── supabase_memory.py    # SupabaseRlsMemory
```

## 需要创建的文件

```
langchain_agent/
├── agent_state.py         # AgentState 定义
├── agent_nodes.py         # LangGraph 节点
├── agent_graph.py         # LangGraph 工作流
├── supabase_chat_history.py  # BaseChatMessageHistory 实现
└── checkpointer.py        # PostgresSaver 集成
```

## 关键决策

### 1. LLM 选择
- **开发/测试**: Qwen (成本低)
- **生产**: GPT-4 / Claude 3.5 (质量高)

### 2. Embedding 模型
- **推荐**: OpenAI text-embedding-3-small
- **备选**: BGE-large-zh (开源)

### 3. 向量数据库
- **选择**: Qdrant
- **原因**: 高性能、易部署

## 参考资源

- LangGraph 文档: https://langchain-ai.github.io/langgraph/
- RAG From Scratch: https://github.com/langchain-ai/rag-from-scratch
- 优化提案: [RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md](../../../RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md)
