## MCP Test Records

This folder contains **human-readable test reports** for the RAGFlow MCP server tools.

### What gets recorded

- Test date/time, environment (ports, base_url), and commands used
- Per-tool results (pass/fail) and key outputs
- Root-cause notes when failures happen (with pointers to relevant backend logs)
- Follow-up actions and regression checklist

### Naming convention

- `YYYY-MM-DD_<test-name>.md`
  - Example: `2026-01-28_integration_test.md`

### Current reports

- `2026-01-28_integration_test.md`: end-to-end chain (create→upload→parse→chunks→retrieval→download)
- `2026-01-28_tool_matrix.md`: per-tool PASS/FAIL matrix
- `2026-01-29_tool_matrix.md`: per-tool PASS/FAIL matrix (includes MCP retrieval fail-fast improvement)
- `2026-01-29_tool_matrix_v3.md`: tool matrix incl. chat assistant + session + update_document
- `2026-02-03_integration_test.md`: integration test using `test_files` (csv/png/pdf/docx) with full chain + web annotations