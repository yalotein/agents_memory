# 2026-09-27 — Shared-memory audit: docs synced to code reality

**Plan:** [`../plans/2026-09-27-ragflow-shared-memory-audit.md`](../plans/2026-09-27-ragflow-shared-memory-audit.md)

## What changed

A 6-agent read-only code audit answered: *can agents_memory today serve as a RAGFlow-backed
middle platform for team + individual shared memory, with files as first-class carriers and
context compression?* The verdict and all doc updates landed together:

- **New:** [`../architecture/shared-memory-fit.md`](../architecture/shared-memory-fit.md) —
  requirement-by-requirement fit matrix with file:line evidence. Verdict: individual memory
  ✅ real; **team/shared memory ❌ absent**; files-as-carriers 🟡 partial; context
  compression 🟡 partial.
- **New issues** (all under [`../issues/`](../issues/README.md)):
  `2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`, `2026-09-27-team-shared-memory-design.md`,
  `2026-09-27-embedding-blocker-verification.md`, `2026-09-27-memory-wedge-gaps.md`,
  `2026-09-27-stale-demo-scripts.md`.
- **Drift fixed:** `component-status.md` (MCP 49→3 tools post-v0.27.2-sync, new RAGFlow
  Memory-feature row, `rag/` version note, drift item 8 + new item 10, ledger re-verified),
  `ragflow-capability-layer.md` (REST layout `restful_apis/*`, team/sharing section,
  Quart/Vite corrections), `orchestrator.md` (auth seam is remote GoTrue, full route table),
  `agent-services.md` (3 stale gap claims), `overview.md` (Layer-2 cell),
  `multi-agent-a2a.md` (8 stale claims), `architecture/README.md` (index + diagram),
  and the stale `auth/__init__.py` docstring (comment-only; ruff clean).

## Headline discovery

The 2026-09-26 vendored RAGFlow v0.27.2 sync (commit `7afd3f2`) **replaced the locally-extended
49-tool MCP server with upstream's 3-tool server** and deleted `ragflow/mcp_test/` and
`api/frontend.py`. The old server is recoverable from git history
(`git show 6c0ec19:ragflow/mcp/server/server.py`); restore-vs-replace is tracked in
[`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md).

## Evidence

Docs-only change (plus one docstring). Every load-bearing claim was spot-checked against code
by the auditing agents before writing; affected tests re-run clean by the editing agent
(`tests/test_error_envelope.py` + `test_demo_agent_auth.py` 10 passed; ruff clean on the
touched Python file). No behavior changed.
