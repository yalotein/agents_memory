# QA Engineer - Project Context

## Mission Objectives

Ensure quality for the RAGFlow LangChain Agent optimization project, including test strategy, bug tracking, and performance validation.

## Tech Stack

- **Test Framework**: pytest
- **Async Testing**: pytest-asyncio
- **Performance Testing**: pytest-benchmark, locust
- **Coverage**: pytest-cov
- **Debugging**: pdb, ipdb

## Test Scope

### Phase 1: Standardization
- SupabaseChatMessageHistory unit tests
- PostgresSaver integration tests
- Data migration tests

### Phase 2: Retrieval Enhancement
- Query preprocessing tests
- Cache consistency tests
- Performance baseline tests

### Phase 3: Advanced Features
- Long-term memory tests
- Agent Team tests
- Stress tests

## Test Environment

### Development Environment
- Python: 3.10+
- pytest: 7.0+
- pytest-asyncio: 0.21+

### Test Data
- Mock Data: Use fixtures
- Test Database: SQLite in-memory
- Mock API: responses library

## Performance Targets

| Metric | Current | Target |
|--------|---------|--------|
| Test Coverage | 0% | > 80% |
| P50 Latency | ? | < 1s |
| P95 Latency | ? | < 2s |
| Concurrency | ? | > 100 QPS |

## Common Commands

### Run Tests
```bash
pytest                              # Run all tests
pytest tests/test_api.py            # Run single file
pytest -k "test_add"               # Run matching tests
pytest -v                           # Verbose output
pytest -s                           # Print output
pytest --cov=api                    # With coverage
```

### Performance Tests
```bash
pytest --benchmark                  # Benchmark tests
locust -f locustfile.py            # Stress tests
```

## Contacts

- **Development Integration**: Backend Engineer, Agent Engineer
- **Product**: [TBD]
