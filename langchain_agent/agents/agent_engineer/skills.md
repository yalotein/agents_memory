# Agent Engineer - 技能清单

## 核心技能

### LangChain
- **Chat Models**: OpenAI, Anthropic, Qwen
- **Prompt Templates**: ChatPromptTemplate, MessagesPlaceholder
- **Output Parsers**: StrOutputParser, JsonOutputParser
- **Chains**: LLMChain, SequentialChain
- **Memory**: ConversationBufferMemory, VectorStoreMemory

### LangGraph
- **StateGraph**: 工作流图
- **Nodes**: 同步和异步节点
- **Edges**: 条件边、普通边
- **Checkpoint**: MemorySaver, PostgresSaver
- **State**: TypedDict 状态定义

### RAG (检索增强生成)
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

## 专项技能

### 查询预处理
- **查询分类**: 判断是否需要检索
- **查询重写**: 改善查询表达
- **查询扩展**: 生成多个查询变体
- **意图识别**: 理解用户意图

### 响应验证
- **相关性检查**: 答案是否回答问题
- **事实一致性**: 答案是否基于上下文
- **完整性**: 答案是否充分
- **触发重检索**: 低质量时重新检索

### Checkpointer 集成
- **PostgresSaver**: PostgreSQL 持久化
- **状态序列化**: JSON 序列化
- **状态恢复**: 从 Checkpoint 恢复
- **时间旅行**: 回到历史状态

## 常见任务

1. **实现 LangGraph 工作流** - 2 天
2. **集成 Checkpointer** - 1 天
3. **实现 RAG 检索** - 2 天
4. **优化 Prompt** - 1 天
5. **性能调优** - 1 天
