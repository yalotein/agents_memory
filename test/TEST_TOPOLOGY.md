# Test Topology Documentation

**Created:** 2026-04-02
**Owner:** @rebeccaz4

## Canonical Test Structure

```
test/
├── testcases/           # MAIN TEST SUITE (Canonical)
│   ├── conftest.py      # Root fixtures (auth, token, tenant setup)
│   ├── test_sdk_api/    # Python SDK tests
│   ├── test_http_api/   # HTTP API tests
│   └── test_frontend_api/ # Frontend API tests
├── archive/             # Historical/ad-hoc test artifacts
├── unit_test/           # Unit tests
└── AGENTS.md            # Test conventions
```

## Test Fixture Ownership

| Fixture | Location | Owner |
|---------|----------|-------|
| `auth` | `test/testcases/conftest.py` | Root |
| `token` | `test/testcases/conftest.py` | Root |
| `set_tenant_info` | `test/testcases/conftest.py` | Root |
| `common.py` helpers | `test/testcases/test_sdk_api/common.py` | SDK team |

## SDK Test Structure

The root `test/testcases/test_sdk_api/` is **canonical** with full helper functions (52 lines).

The SDK `sdk/python/test/test_sdk_api/common.py` is a minimal version (19 lines) with only HOST_ADDRESS.

## Test Levels

Run tests with level markers:
- `p1` - Smoke tests (critical path)
- `p2` - Core tests (p1 + p2)
- `p3` - Full tests (p1 + p2 + p3)

Example:
```bash
pytest test/testcases/ --level=p1 --client-type=http
```

## Async Test Style (langchain_agent)

**Standard:** Use `@pytest.mark.asyncio` decorator

```python
@pytest.mark.asyncio
async def test_something():
    # Your async test code
    pass
```

**Avoid:** Direct `asyncio.run(main())` calls in test files

## Test Client Types

- `http` - HTTP API tests
- `python_sdk` - Python SDK tests
- `web` - Frontend tests
