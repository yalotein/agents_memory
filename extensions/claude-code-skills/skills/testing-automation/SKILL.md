---
name: testing-automation
description: agents_memory test automation skill - Automatically run tests, generate reports, analyze coverage
origin: agents-memory
---

# agents_memory Test Automation Skill

## Features

Automate the testing process of the agents_memory project:
1. Automatically run unit tests
2. Automatically run integration tests
3. Automatically run E2E tests
4. Generate test reports
5. Analyze test coverage
6. Provide improvement suggestions

## Test Types

### Unit Tests

**Purpose**: Test individual functions, classes, components

**Tools**: pytest

**Run**:
```bash
# Run all unit tests
pytest extensions/testing/unit/ -v

# Run specific file
pytest extensions/testing/unit/test_agent.py -v

# Generate coverage report
pytest extensions/testing/unit/ --cov=extensions --cov-report=html
```

**Example**:
```python
# test_my_service.py
import pytest
from my_service import MyService

@pytest.fixture
def service():
    return MyService(config={})

def test_process_success(service):
    """Test successful processing."""
    result = service.process({"input": "test"})
    assert result["status"] == "success"

def test_process_failure(service):
    """Test processing with invalid data."""
    with pytest.raises(ValueError):
        service.process({"input": None})
```

### Integration Tests

**Purpose**: Test interactions between modules

**Tools**: pytest, Docker Compose

**Run**:
```bash
# Start test environment
cd ragflow/docker
docker compose -f docker-compose-test.yml up -d

# Run integration tests
pytest extensions/testing/integration/ -v

# Cleanup
docker compose -f docker-compose-test.yml down
```

**Example**:
```python
# test_integration.py
import pytest
from api import app
from extensions.custom_services.langchain_agent import LangchainAgent

@pytest.fixture
def client():
    return app.test_client()

def test_api_integration(client):
    """Test API integration."""
    response = client.get("/api/documents")
    assert response.status_code == 200
```

### E2E Tests

**Purpose**: Test complete user flows

**Tools**: Playwright

**Run**:
```bash
# Run E2E tests
pytest extensions/testing/e2e/ --browser=chromium

# Generate test report
pytest extensions/testing/e2e/ --html=report.html
```

**Example**:
```python
# test_e2e.py
from playwright.sync_api import Page, expect

def test_login_flow(page: Page):
    """Test complete login flow."""
    page.goto("http://localhost:80")
    page.click("text=Login")
    page.fill("input[name='username']", "admin")
    page.fill("input[name='password']", "password")
    page.click("button[type='submit']")
    expect(page).to_have_url("http://localhost:80/dashboard")
```

## Slash Commands

### /run-tests

**Purpose**: Run test suite

**Options**:
- `--all` - Run all tests
- `--unit` - Only run unit tests
- `--integration` - Only run integration tests
- `--e2e` - Only run E2E tests
- `--extension <name>` - Test specific extension
- `--coverage` - Generate coverage report
- `--verbose` - Verbose output

**Example**:
```bash
User: /run-tests --all
Agent: Running complete test suite...
       Unit tests (pytest)...
       ✅ 245/245 passed
       Integration tests (Docker Compose)...
       ✅ 12/12 passed
       E2E tests (Playwright)...
       ✅ 8/10 passed
       Extension tests...
       ✅ langchain_agent: 15/15 passed
       ✅ supabase: 8/8 passed
       Total coverage: 82.3%
```

### /test-coverage

**Purpose**: Analyze test coverage

**Output**:
- Overall coverage percentage
- Coverage for each module
- Uncovered code lines
- Improvement suggestions

**Example**:
```bash
User: /test-coverage
Agent: Test coverage analysis:
       Overall coverage: 82.3%
       Module coverage:
       - langchain_agent: 85.2%
       - knowledge: 78.9%
       - supabase: 80.1%
       Uncovered code:
       - langchain_agent/optimization_nodes.py: 45 lines
       - knowledge/frontend-vue/src/api/client.ts: 23 lines
       Improvement suggestions:
       - Add unit tests for optimization_nodes.py
       - Add integration tests for API client
```

### /generate-test-report

**Purpose**: Generate detailed test report

**Output Format**: HTML

**Includes**:
- Test execution summary
- Failed test details
- Coverage report
- Performance metrics
- Trend analysis

## Test Strategy

### Test Pyramid

```
        /\
       /E2E\          Few, end-to-end, slow
      /------\
     /Integration \    Moderate, module interactions, medium
    /--------\
   /  Unit   \        Many, fast, low-level
  /----------\
```

### Coverage Targets

- **Unit Tests**: >= 80%
- **Integration Tests**: >= 70%
- **E2E Tests**: Core paths 100%

## Test Environment

### Local Development

```bash
# 1. Install dependencies
pip install -r requirements.txt
npm install -g playwright
playwright install

# 2. Set environment variables
export RAGFLOW_API_URL=http://localhost:80
export DATABASE_URL=postgresql://...

# 3. Run tests
pytest extensions/testing/ -v
```

### Docker Environment

```bash
# 1. Start test containers
cd ragflow/docker
docker compose -f docker-compose-test.yml up -d

# 2. Run tests
pytest extensions/testing/ -v

# 3. Cleanup
docker compose -f docker-compose-test.yml down
```

## Continuous Integration

### CI/CD Configuration

**GitHub Actions**:
```yaml
name: Test

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.10'
      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          pip install pytest pytest-cov
      - name: Run tests
        run: |
          pytest extensions/testing/ --cov=extensions --cov-report=xml
      - name: Upload coverage
        uses: codecov/codecov-action@v3
```

## Best Practices

### 1. Test Naming

```python
# Good naming
def test_user_login_success():
    """Test user can login with valid credentials."""
    pass

def test_user_login_with_invalid_credentials_fails():
    """Test user login fails with invalid credentials."""
    pass

# Bad naming
def test1():
    pass

def test_login():
    pass  # Not specific enough
```

### 2. Test Isolation

```python
# Each test is independent
def test_create_user():
    user = create_user("test")
    assert user.id is not None

def test_delete_user():
    user = create_user("test2")
    delete_user(user.id)
    assert get_user(user.id) is None
```

### 3. Use Fixtures

```python
@pytest.fixture
def authenticated_client():
    client = app.test_client()
    client.post("/login", json={
        "username": "test",
        "password": "password"
    })
    return client

def test_api_endpoint(authenticated_client):
    response = authenticated_client.get("/api/documents")
    assert response.status_code == 200
```

### 4. Mock External Dependencies

```python
from unittest.mock import patch

def test_external_api():
    with patch('requests.get') as mock_get:
        mock_get.return_value.json.return_value = {"result": "success"}
        result = call_external_api()
        assert result == "success"
```

## FAQ

### Q: Tests running too slow?

A:
- Use pytest-xdist for parallel execution
- Only run related tests
- Use mocks to isolate external dependencies

### Q: Flaky tests (unstable)?

A:
- Check test isolation
- Use explicit waits
- Add retry mechanism
- Check timezone/time issues

### Q: How to test async code?

A:
```python
import pytest

@pytest.mark.asyncio
async def test_async_function():
    result = await my_async_function()
    assert result == "success"
```

## Related Skills

- `agents-memory-dev` - Development workflow
- `ragflow-updater` - RAGFlow update management

## Related Documentation

- [Development Guide](../../../docs/DEVELOPMENT.md)
- [Testing Strategy](../../../docs/TESTING.md)
- [Extension Index](../README.md)
