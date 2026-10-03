# 2026-10-03 — Multirole-review remediation Wave 2

## What changed

Executed Wave 2 of the review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md))
per plan [`../plans/2026-10-03-review-wave2-fixes.md`](../plans/2026-10-03-review-wave2-fixes.md):
seven parallel lanes, seven findings fixed — four confirmed Highs (ARCH-01, TESTING-01, PM-04,
ARCH-02) plus USER-01, REL-04, REL-05 (Medium). Wave 1 preceded it
([`2026-10-03-review-wave1-fixes.md`](2026-10-03-review-wave1-fixes.md)). PM-01 stays
owner-gated; zero commits made.

- **Lane F — ARCH-01 (High, TDD):** `extensions/memory/migrate.py` now discovers migrations
  via `importlib.resources.files()` (works identically in editable checkouts and installed
  wheels — no filesystem fallback needed); `pyproject.toml` declares
  `"extensions.memory" = ["migrations/*.sql"]` package data (no `MANIFEST.in` needed —
  setuptools puts declared package data in sdist + wheel); empty/missing discovery raises
  `RuntimeError` and `main()` exits 1 (also fixes USER-04's unset-DSN traceback as a side
  effect). Wheel built via the PEP 517 backend and verified: all 8 `migrations/*.sql`
  present, zero test modules; import-from-wheel discovery returns 8 ordered migrations. 8 new
  tests (`tests/test_migrate_packaging.py`).
- **Lane G — TESTING-01 (High):** all 7 `tests/test_real_a2a.py` scenario functions now
  assert their verdict predicates (`assert all_success`, `assert success_count == 10`,
  `assert error_handling_ok`, …) — a dead fleet now genuinely fails pytest (proven by a
  throwaway monkeypatch run, created/executed/deleted). `record_result(...)` calls kept; the
  JSON/MD reports stay a `main()` side effect; skip conditions and `asyncio_mode = "auto"`
  unchanged.
- **Lane H — PM-04 (High):** `ragflow/UPSTREAM.md`'s false "None / byte-identical" section
  replaced with a per-file ledger of the 8 modified files (+190/-18 — hosted MinerU parser
  integration, DashScope/Aliyun model wiring) + 1 new file (`mineru_online.py`), with the
  rerun verification command and a dated stamp. Diffs security-scanned: no credentials.
- **Lane I — ARCH-02 (High):** `docs/architecture/repository-layout.md` rewritten against the
  verified tree — main canonical (`a859ed4`), vendored MCP = upstream 3-tool server,
  platform's own MCP = 20 tools over stdio, tooling paragraph synced verbatim with
  `pyproject.toml`, runtime-topology rows corrected (:8009 auth-seam app is REAL), partial-
  snapshot gaps aligned with root AGENTS.md. Every written path verified to exist.
- **Lane J — USER-01 (Medium):** ground truth established from `cli.py` — `README.md` tier-b
  quickstart now mints a key (`am keys mint --local --identity <name>`, help output quoted in
  the lane report), `am login` demoted to the orchestrator path (tier c), the "seeded demo
  key" claim deleted (none exists anywhere); `RUNBOOK_ANALYST_DOGFOOD.md` §0/§2 and the
  skill's `SKILL.md` (incl. team-mint syntax) fixed; the `README_zh.md:170` mirror line was
  fixed by the lead after integration.
- **Lane K — REL-04 (Medium, TDD):** `extensions/memory/repo.py` index-projection submissions
  bounded by `AGENTS_MEMORY_INDEX_QUEUE_CAP` (default 1000, malformed env falls back) with
  drop-and-count backpressure (per-drop warning); counters exposed via
  `MemoryRepo.index_projection_stats()`. 3 new tests with a gate-blocking fake index.
- **Lane L — REL-05 (Medium, TDD):** `langchain_agent/app.py` gained a FastAPI `lifespan`
  that disposes the lazy engine/repo singletons on shutdown; `extensions/memory/server.py`
  (FastMCP over stdio — no lifespan exists) registers an atexit hook disposing the repo and
  the RagflowIndex httpx client (`aclose`-or-`close`, best-effort, never raises).
  `MemoryRepo.dispose()` already existed — repo.py needed no close method. 5 new tests.

## Evidence

- Suites: `.venv/bin/python -m pytest tests extensions/memory
  extensions/custom_services/langchain_agent -q -m "not e2e"` → **837 passed, 4 skipped**
  (115.6s; Wave 1 baseline was 821).
- Lint: `.venv/bin/ruff check extensions tests scripts` → **All checks passed!** (0.16.9).
- Wheel: all 8 `.sql` migrations in the built wheel; zero test modules (lane F transcript).
- Issues resolved: `2026-10-03-packaged-install-ships-no-migrations.md`,
  `2026-10-03-fleet-e2e-tests-cannot-fail.md`,
  `2026-10-03-upstream-ledger-denies-vendored-diff.md`,
  `2026-10-03-repository-layout-targets-dead-branch.md`; umbrella updated (USER-01, REL-04,
  REL-05 done + residual items recorded).
- Temp artifacts verified absent (`/tmp/am_whl`, `/tmp/am_site`, throwaway proof test); no
  stray processes; `ragflow/` changes confined to the authorized `UPSTREAM.md` ledger.

## Not done / next

- Wave 3 (hygiene): CRITIC-02/-03/-08 truth anchors, TESTING-02 coverage denominator,
  CRITIC-04 fleet Dockerfile pin, CRITIC-06 schema-provisioning promotion, REL-02 bound the
  circuit-breaker dict, CQ-01..03 modularity splits, TESTING-03/-05 skip hygiene,
  `AGENT_TRUSTED_PROXIES` ops wiring, plus the Wave-2 residuals recorded in the umbrella
  (index-projection stats HTTP surface, `component-status.md` / root AGENTS.md
  contradictions, USER-02/USER-07).
- Wave 4 owner decisions: PM-01 commit/push/tag (sign-off required), SEC-04/REL-12,
  AI-05/AI-06, CRITIC-07.
