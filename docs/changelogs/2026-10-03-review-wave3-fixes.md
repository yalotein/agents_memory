# 2026-10-03 — Multirole-review remediation Wave 3

## What changed

Executed Wave 3 of the review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md))
per plan [`../plans/2026-10-03-review-wave3-fixes.md`](../plans/2026-10-03-review-wave3-fixes.md):
seven parallel lanes — hygiene sweep (coverage/skip truth, small hardening refactors, docs
trust-anchor repair) plus the Wave-2 residuals. Waves 1–2 preceded it
([`2026-10-03-review-wave1-fixes.md`](2026-10-03-review-wave1-fixes.md),
[`2026-10-03-review-wave2-fixes.md`](2026-10-03-review-wave2-fixes.md)). PM-01 and the other
Wave-4 items stay owner-gated; zero commits made.

- **Lane M — TESTING-02/-03/-05 + `ragflow` mark:** coverage denominator is now product code
  only (`[tool.coverage.run] omit` test files/conftest) — measured **27.76% → 48.35%**, CI
  floor 27 → 46 (~2-point buffer, value+date in the comment); `ragflow` marker registered (3
  unknown-mark warnings gone); 9 structurally dead skips deleted (`test_vector_benchmark.py`
  651→308 lines, `test_a2a_integration.py` removed — components absent from this checkout);
  CI e2e selection is mark-based (`-m e2e` in memory-gates) so any future e2e file lands in
  exactly one job — verified: `-m e2e` collects exactly the 6 orchestrator-slice tests.
- **Lane N — REL-02 (TDD):** circuit breakers are keyed by the Starlette route template
  (`/teams/{team_id}`, pre-matched lazily because middleware runs before routing; raw-path
  fallback for 404s/app-less construction) and the table is a bounded LRU
  (`_MAX_ROUTE_BREAKERS = 1_000`, evict-oldest). 4 new tests (template collapse, 404
  fallback, LRU eviction, no-app fallback).
- **Lane O — CRITIC-04:** fleet `demo_agent/Dockerfile` base pinned by digest
  (`python:3.11-slim@sha256:bab1b7…`, resolved 2026-10-03 via the anonymous registry API and
  re-fetched by digest to prove pullability), non-root `USER app` (uid 10001), comments in
  English.
- **Lane P — CRITIC-02/-03/-06/-08 + status residuals:** component-status drift ledger
  corrected (QUICK_START exists as a superseded stub; drift item 6 →
  `a2a_skills_contract.py`; :5 parenthetical → review-and-fix fast-forwarded); ALL suite
  counts replaced by one date-stamped measured set (860 passed, 4 skipped); README Tests
  section + CLAUDE.md testpaths synced verbatim from pyproject (3 entries + asyncio auto +
  markers) with the memory-suite invocation documented; `scripts/provision_schema.sql`
  created as the operator-grade provisioning path (the register's path never existed — built
  from the verified CI twin, header documents usage) and named in README tier b; AGENTS.md /
  CLAUDE.md a2a lines fixed and byte-synced (md5-verified).
- **Lane Q — CQ-01/-02 + stats surface (TDD):** `_auth_envelope` single-sourced in new
  `extensions/memory/envelope.py` (shape byte-identical, pinned by 6 tests); search_path
  engine factory single-sourced in new `extensions/memory/db.py` (schema literals gone from
  app.py/cli.py, grep-verified 0 hits); MCP tool #21 `index_projection_stats` exposes the
  Wave-2 counters through the standard guard (7 tests). 19 new tests total.
- **Lane R — CQ-03:** [`../issues/2026-10-03-modularity-target-structures.md`](../issues/2026-10-03-modularity-target-structures.md)
  records target module layouts + bounded fix prompts for the six files >870 lines
  (date-stamped sizes; actual splits are a future plan).
- **Lane S — USER-02/-07 + proxy wiring:** smoke script keys off `AGENTS_MEMORY_API_KEY`
  (DEMO_KEY kept as legacy fallback — `gate_four_surface_matrix.py` still seeds it, recorded
  as a residual); failure path is stdio-safe (0 bytes on stdout, mint instructions on
  stderr); runbook anchor fixed (GitHub-slug verified); `AGENT_TRUSTED_PROXIES` documented in
  `secrets.env.example` + `docs/usage/ragflow-live-tests.md`.
- **Lead integration fixes:** swept the three live-doc references to the files lane M deleted
  (`multi-agent-a2a.md:147`, `component-status.md:35`, `testing-and-development.md:116`) and
  updated the component-status coverage sentence to the new floor/measurement.

## Evidence

- Suites: `.venv/bin/python -m pytest tests extensions/memory
  extensions/custom_services/langchain_agent -q -m "not e2e"` → **860 passed, 4 skipped**
  (46.4s; Wave 2 baseline 837).
- Lint: `.venv/bin/ruff check extensions tests scripts` → **All checks passed!** (0.16.9).
- Coverage: 48.35% product code (was 27.76% with test files in the denominator); floor 46.
- e2e partition: `-m e2e --collect-only` → exactly 6 tests; `-m "not e2e"` → 860 passed.
- No stray processes (uvicorn/8009 clean); `ragflow/` untouched; HEAD still `a859ed4`.
- Umbrella issue rewritten: 22 findings resolved across Waves 1–3; remaining = CQ-03
  (recorded), Wave 4 owner decisions, 4 small non-blocking residuals.

## Not done / next

- **CQ-03 splits** — target structures recorded; execution is its own future plan.
- **Wave 4 (owner decisions):** PM-01 commit/push/tag; SEC-04/REL-12 retention scheduling +
  rotation; AI-05/AI-06 untrusted-content contract; CRITIC-07 performance budget (p95 recall
  + seeded benchmark, or declare out of scope for the pilot).
- Small residuals (recorded in the umbrella): repo.py engine factory adoption, gate matrix
  DEMO_KEY rekey, fleet config world-read note, benchmark RuntimeWarning.
