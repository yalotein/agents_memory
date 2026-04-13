# /run-tests

**Quick Command**: Run agents_memory test suite

---

## 📋 Command Description

`/run-tests` is the test execution command for the agents_memory project, supporting multiple test modes and options.

---

## 🎯 Features

Run all or part of the project's tests:
- Unit tests
- Integration tests
- E2E tests
- Custom extension tests
- Coverage analysis

---

## 💡 Usage

### Basic Usage

```bash
/run-tests
```

### Options

| Option | Description | Example |
|------|------|------|
| `--all` | Run all tests | `/run-tests --all` |
| `--unit` | Only run unit tests | `/run-tests --unit` |
| `--integration` | Only run integration tests | `/run-tests --integration` |
| `--e2e` | Only run E2E tests | `/run-tests --e2e` |
| `--extension <name>` | Test specific extension | `/run-tests --extension langchain_agent` |
| `--coverage` | Generate coverage report | `/run-tests --coverage` |
| `--verbose` | Verbose output | `/run-tests --verbose` |
| `--parallel` | Run tests in parallel | `/run-tests --parallel` |

---

## 📊 Output Examples

### Run All Tests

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

       Tests complete! Pass rate: 96.5%
```

### Run Specific Tests

```bash
User: /run-tests --unit --coverage
Agent: Running unit tests and generating coverage...

       Running tests...
       ✅ 245/245 passed

       Generating coverage report...
       Total coverage: 85.2%

       Report generated: htmlcov/index.html
```

### Test Failures

```bash
User: /run-tests --e2e
Agent: Running E2E tests...

       Running tests...
       ❌ 2/10 failed

       Failed tests:
       1. test_upload_large_file
       2. test_realtime_sync

       Detailed errors:
       > test_upload_large_file
       File upload timeout (30s)
       Suggestion: Increase timeout or adjust file size limit

       > test_realtime_sync
       WebSocket connection failed
       Suggestion: Check Supabase service status
```

---

## 🔧 How It Works

### 1. Test Discovery

Auto-discover test files:
- `extensions/testing/unit/` - Unit tests
- `extensions/testing/integration/` - Integration tests
- `extensions/testing/e2e/` - E2E tests
- `extensions/custom-services/*/tests/` - Extension tests

### 2. Test Execution

Execute in the following order:
1. Unit tests (fast)
2. Integration tests (medium)
3. E2E tests (slow)

### 3. Result Analysis

Collect and analyze:
- Test pass rate
- Failed test details
- Coverage metrics
- Performance data

### 4. Report Generation

Generate:
- Console output
- HTML report
- Coverage report
- JSON report

---

## 🎯 Equivalent Commands

`/run-tests` is equivalent to:

```bash
# Run all tests
pytest extensions/testing/ -v

# Generate coverage
pytest extensions/testing/ --cov=extensions --cov-report=html

# Or use script
bash scripts/test-upstream-merge.sh
```

---

## 🚀 Advanced Usage

### Parallel Testing

```bash
/run-tests --parallel
```

Use pytest-xdist for parallel execution to speed up tests.

### Only Run Failed Tests

```bash
/run-tests --lf
```

Use `--lf` (last failed) to only run tests that failed last time.

### Continuous Watch Mode

```bash
/run-tests --watch
```

Monitor file changes and automatically re-run related tests.

---

## ⚠️ Notes

### Environment Requirements

- Python 3.10+
- Docker running (for integration tests)
- Playwright browsers installed (for E2E tests)

### Test Order

Recommended order:
1. Unit tests
2. Integration tests
3. E2E tests

This helps quickly identify issues and save time.

---

## 📚 Related Commands

- `/test-coverage` - Detailed coverage analysis
- `/generate-test-report` - Generate test report
- `/dev-setup` - Setup test environment

---

## 📚 Related Documentation

- [Test Automation Skill](../skills/testing-automation/SKILL.md)
- [Development Guide](../../../docs/DEVELOPMENT.md)
- [Extension Index](../../docs/README.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory team
