# Agent Engineer - Skills Checklist

## Core Skills

### LangChain
- **Chat Models**: OpenAI, Anthropic, Qwen
- **Prompt Templates**: ChatPromptTemplate, MessagesPlaceholder
- **Output Parsers**: StrOutputParser, JsonOutputParser
- **Chains**: LLMChain, SequentialChain
- **Memory**: ConversationBufferMemory, VectorStoreMemory

### LangGraph
- **StateGraph**: Workflow graph
- **Nodes**: Sync and async nodes
- **Edges**: Conditional edges, normal edges
- **Checkpoint**: MemorySaver, PostgresSaver
- **State**: TypedDict state definition

### RAG (Retrieval Augmented Generation)
- **Vector Stores**: Qdrant, Chroma
- **Embeddings**: OpenAI Embeddings, HuggingFace
- **Retrievers**: VectorStoreRetriever, MultiQueryRetriever
- **Chains**: RetrievalQA, ConversationalRetrievalChain
- **Rerankers**: Cohere Rerank, BGE Reranker

### LLM Ops
- **Prompt Engineering**: Few-shot, Chain-of-Thought
- **Fine-tuning**: LoRA, QLoAN
- **Evaluation**: RAGAS, TruLens
- **Observability**: LangSmith, W&B

## Specialized Skills

### Query Preprocessing
- **Query Classification**: Determine if retrieval is needed
- **Query Rewriting**: Improve query expression
- **Query Expansion**: Generate multiple query variants
- **Intent Detection**: Understand user intent

### Response Validation
- **Relevance Check**: Does the answer answer the question
- **Fact Consistency**: Is the answer based on context
- **Completeness**: Is the answer sufficient
- **Trigger Re-retrieval**: Re-retrieve on low quality

### Checkpointer Integration
- **PostgresSaver**: PostgreSQL persistence
- **State Serialization**: JSON serialization
- **State Recovery**: Recover from checkpoint
- **Time Travel**: Return to historical state

## Common Tasks

1. **Implement LangGraph Workflow** - 2 days
2. **Integrate Checkpointer** - 1 day
3. **Implement RAG Retrieval** - 2 days
4. **Optimize Prompt** - 1 day
5. **Performance Tuning** - 1 day
