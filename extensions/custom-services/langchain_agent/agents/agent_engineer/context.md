# Agent Engineer - Project Context

## Mission Objectives

Implement the core agent logic for RAGFlow LangChain Agent, including LangGraph workflows, RAG retrieval, and Checkpoint management.

## Tech Stack

- **LangChain**: 0.1.0+
- **LangGraph**: 0.0.20+
- **LLM**: OpenAI GPT-4 / Anthropic Claude / Qwen
- **Embeddings**: OpenAI text-embedding-3-small
- **Vector Store**: Qdrant
- **Checkpoint**: PostgresSaver (Supabase)

## Optimization Proposal Related

### Phase 1: Standardization
- Implement SupabaseChatMessageHistory
- Migrate to LangGraph StateGraph
- Integrate PostgresSaver

### Phase 2: Quick Optimization
- Implement query preprocessing node
- Implement response validation node
- Implement degradation strategy

### Phase 3: Cache Layer
- Implement Qdrant local cache
- Implement version control
- Implement hybrid retrieval

### Phase 4: Advanced Features
- Implement long-term memory (LangGraph Store)
- Implement Agent Team

## Existing Code

```
langchain_agent/
├── agent_runner.py       # TrueAgent - using AgentExecutor
├── agent_tools.py        # RAGFlow MCP tools
└── supabase_memory.py    # SupabaseRlsMemory
```

## Files to Create

```
langchain_agent/
├── agent_state.py         # AgentState definition
├── agent_nodes.py         # LangGraph nodes
├── agent_graph.py         # LangGraph workflow
├── supabase_chat_history.py  # BaseChatMessageHistory implementation
└── checkpointer.py        # PostgresSaver integration
```

## Key Decisions

### 1. LLM Selection
- **Development/Testing**: Qwen (low cost)
- **Production**: GPT-4 / Claude 3.5 (high quality)

### 2. Embedding Model
- **Recommended**: OpenAI text-embedding-3-small
- **Alternative**: BGE-large-zh (open source)

### 3. Vector Database
- **Selection**: Qdrant
- **Reason**: High performance, easy deployment

## Reference Resources

- LangGraph Documentation: https://langchain-ai.github.io/langgraph/
- RAG From Scratch: https://github.com/langchain-ai/rag-from-scratch
- Optimization Proposal: [RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md](../../../RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md)
