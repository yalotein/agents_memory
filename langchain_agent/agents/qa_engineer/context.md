# QA Engineer - 项目上下文

## 任务目标

保证 RAGFlow LangChain Agent 优化项目的质量，包括测试策略、Bug 追踪、性能验证。

## 技术栈

- **测试框架**: pytest
- **异步测试**: pytest-asyncio
- **性能测试**: pytest-benchmark, locust
- **覆盖率**: pytest-cov
- **调试**: pdb, ipdb

## 测试范围

### Phase 1: 标准化
- SupabaseChatMessageHistory 单元测试
- PostgresSaver 集成测试
- 数据迁移测试

### Phase 2: 检索增强
- 查询预处理测试
- 缓存一致性测试
- 性能基准测试

### Phase 3: 高级特性
- 长期记忆测试
- Agent Team 测试
- 压力测试

## 测试环境

### 开发环境
- Python: 3.10+
- pytest: 7.0+
- pytest-asyncio: 0.21+

### 测试数据
- Mock 数据: 使用 fixture
- 测试数据库: SQLite 内存
- Mock API: responses 库

## 性能目标

| 指标 | 当前 | 目标 |
|------|------|------|
| 测试覆盖率 | 0% | > 80% |
| P50 延迟 | ? | < 1s |
| P95 延迟 | ? | < 2s |
| 并发能力 | ? | > 100 QPS |

## 常用命令

### 运行测试
```bash
pytest                              # 运行所有测试
pytest tests/test_api.py            # 运行单个文件
pytest -k "test_add"               # 运行匹配的测试
pytest -v                           # 详细输出
pytest -s                           # 打印输出
pytest --cov=api                    # 带覆盖率
```

### 性能测试
```bash
pytest --benchmark                  # 基准测试
locust -f locustfile.py            # 压力测试
```

## 联系人

- **开发对接**: Backend Engineer, Agent Engineer
- **产品**: [待定]
