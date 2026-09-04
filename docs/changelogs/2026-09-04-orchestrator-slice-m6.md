# 2026-09-04 — Minimal orchestrator slice (M6)

Work branch: `review-and-fix`. Governing plan:
[`docs/plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).
Makes the review's #1 finding ("the orchestrator that owns memory is design-only") no longer
true — in minimal slice form.

## What changed (user-visible)

- **`POST /agent` is a real memory-owning step.** New
  `extensions/custom_services/langchain_agent/orchestrator.py`:
  `run_agent_step(principal, thread_id, message, repo)` recalls memories scoped
  `(principal_id, thread_id)` via the same `MemoryRepo`/`Scope` seam the MCP server uses,
  composes a deterministic response (echo + recalled evidence), and records the interaction
  (`kind=episode`, `via=orchestrator`). No new schema; the LLM/LangGraph stage stays
  design-only behind the seam.
- **Fail-closed contract** (per the M4 identity decision): unauthenticated → 401; missing
  scope → 400; memory store not configured → closed 500 envelope.
- **Response shape:** `response`, `recalled[]`, `recorded_memory_id`, `thread_id` replace
  the old `{status, note, echo}` placeholder. `scripts/chat_with_agent.py` renders the new
  shape.
- `component-status.md` / `orchestrator.md` updated: the `/agent` slice is 🟡 minimal real;
  LLM body 📐 design-only.

## Evidence

- **E2E against a newly created database** (owner rule — the default `postgres` database
  was never a test target): throwaway roles `agents_memory_m6_{migrate,app}` and
  `CREATE DATABASE agents_memory_m6_e2e` on the local PG 18.4; migrations 0001–0003
  applied; `tests/test_orchestrator_slice_e2e.py` **4 passed** — request 1 recorded
  "My favorite editor is Vim-m6-proof", request 2's response recalled it verbatim.
  Cleanup executed afterwards (database + roles dropped).
- Suite: **171 passed / 20 skipped / 0 failed** (`pytest -m "not e2e"`); full run
  178 passed / 24 skipped; `ruff check .` 0 errors. New: 6 orchestrator unit tests
  (fake repo), 4 e2e tests (skip without `AGENTS_MEMORY_DSN`, wired into CI
  `memory-gates`), 2 new auth_app tests.
