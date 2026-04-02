# Test Archive Directory

**Created:** 2026-04-02
**Purpose:** Archive for ad-hoc test artifacts and debugging scripts

This directory contains historical test artifacts that are not part of the canonical test suite.

## Files

| File | Purpose |
|------|---------|
| `debug_test.py` | Debugging script for test failures |
| `DIAGNOSIS_REPORT.md` | Test failure diagnosis report |
| `FINAL_CONCLUSION.md` | Test investigation conclusions |
| `quick_test.py` | Quick test runner |
| `test_analysis.md` | Test execution analysis |
| `test.md` | Historical test documentation |
| `WHY_CPU_NOT_GPU.md` | GPU/CPU usage investigation |
| `compare_timeout_behavior.py` | Timeout behavior comparison |
| `monitor_server.py` | Server monitoring for tests |
| `run_test_with_monitoring.sh` | Test runner with monitoring |
| `test_interface_endpoints.py` | Interface endpoint test |
| `test_embedding_api.py` | OpenRouter embedding API test |

## Test Output Logs

CSV and JSONL log files in this directory are historical test outputs from automated runs.

## Canonical Test Structure

Active tests are located in:
- **`test/testcases/`** - Main test suite (canonical)
- **`sdk/python/test/`** - SDK-specific contract tests
- **`langchain_agent/tests/`** - LangChain agent tests
- **`mcp/client/`** - MCP client tests
- **`sandbox/tests/`** - Sandbox tests
