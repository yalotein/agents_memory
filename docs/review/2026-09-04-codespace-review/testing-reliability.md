# Testing & Reliability

**Reviewer perspective:** experienced full-stack developer + PM. Scope: `tests/`,
`extensions/testing/`, co-located tests under `extensions/memory/`,
`extensions/auth/`, `extensions/custom_services/langchain_agent/`, pytest/ruff
config in `pyproject.toml`, CI wiring in `.github/workflows/ci.yml` and
`scripts/ci/`. Verified empirically where possible (see "Verification" notes).

**Verdict: 6/10.** This is a genuinely well-bred test suite — hermetic unit
tests with mocks placed at the right seams, honest skip reasons for code that
isn't vendored, a real Postgres-backed security hard-gate job in CI, and e2e
tests correctly quarantined behind a marker. The craft is well above average
for a project this size. But it currently fails in three ways that matter more
than craft: **(1)** a fresh `pip install -e .[dev]` today resolves `mcp` 2.x,
which breaks the memory MCP server at import and turns the CI `memory-gates`
job red; **(2)** the only tests for the `/provision-key`, `/keys`,
`/magic-link` endpoints live outside both `testpaths` and every CI invocation,
so they never run in CI; **(3)** a large share of the "suite" is skip-gated
dead weight (whole A2A integration module, a 650-line benchmark file for an
absent module) that inflates the perceived coverage of components that are
design-only. As a PM I'd trust the green unit job and wrongly assume the whole
surface is guarded; as a dev I'd flag the split-brain test layout first.

## Strengths

- **Mocking strategy is at the right seams.** Network boundaries are stubbed,
  not the code under test: `jwt_verify._get` and `gotrue._post` are
  monkeypatched so auth tests exercise the real FastAPI routes and the real
  brokering logic (`tests/test_auth_app.py:62-78`, `:174-200`). Redis failure
  modes are tested with a hand-rolled raising fake, not a skipped integration
  (`tests/test_cache_reliability.py:111-131`). No unit test needs network,
  Docker, or a live Supabase.
- **Honest contracts instead of aspirational assertions.** `POST /agent` tests
  assert the honest `"not wired" in body["note"]` placeholder
  (`tests/test_auth_app.py:147`), and absent components skip at module level
  with explicit reasons (`extensions/testing/test_a2a_integration.py:23-26`,
  `extensions/testing/test_vector_benchmark.py:189`). Tests never pretend
  design-only code works.
- **A real DB-backed security gate in CI.** `memory-gates`
  (`.github/workflows/ci.yml:46-101`) stands up throwaway Postgres, provisions
  the two-role (`am_migrate`/`am_app`) split, and runs isolation/idempotency
  tests that *fail red* on a seeded cross-tenant leak — the comments
  explicitly call out that skip-on-no-DSN would let a leak through green. This
  is exactly the right shape for a multi-tenant memory store.
- **Hermeticity is actively defended.** `extensions/memory/conftest.py:26-29`
  has an autouse fixture that strips LLM env vars so recall tests always take
  the deterministic heuristic path even on a developer machine with live keys
  sourced. That is a subtle, real flakiness source that most teams miss.
- **E2E is correctly quarantined.** `tests/test_real_a2a.py:26` marks the
  whole live-fleet module `e2e`, CI runs `-m "not e2e"`, and the live stdio
  smoke (`scripts/ci/smoke_live_stdio.py`) is a real subprocess-over-stdio
  test driving two separate sessions to prove persistence — genuinely strong,
  just not wired into CI.
- **Secret scanning is tested as code**, with fixtures for compromised-vs-fresh
  env files (`tests/security/test_scan_secrets.py:1-30`), and CI runs the
  scanner with `--fail-on-defaults` (`.github/workflows/ci.yml:37-38`).
- **Fast.** Full unit pass is ~1.4 s (133 tests). No flaky sleeps or
  wall-clock dependence in the default suite.

## Findings

### Critical — Unpinned `mcp>=1.2` breaks the memory server on fresh installs; CI `memory-gates` is red today

`pyproject.toml:32` declares `mcp>=1.2` with no upper bound, and the comment
at `pyproject.toml:23-24` explicitly justifies the dep by the v1 API:
"`mcp.server.fastmcp.FastMCP`, the MCP front door". The mcp SDK 2.x removed
that module (`FastMCP` → `MCPServer`).

Verification (throwaway py3.11 venv, `uv pip install -e .[dev]`, 2026-09-04):
resolves **mcp 2.1.1**; `from mcp.server.fastmcp import FastMCP` raises
`ModuleNotFoundError` with the SDK's own migration message;
`extensions/memory/server.py:247` does exactly that import inside
`build_server`, so every test that builds the server errors. In the same venv,
`pytest extensions/memory extensions/auth` → **8 failed, 44 passed, 69
skipped, 9 errors**; pinning `mcp<2` drops that to provision-key DSN failures
only (see next finding) and all server tests pass. The CI `memory-gates` job
installs fresh on ubuntu-latest (`.github/workflows/ci.yml:87-90`), so it
resolves mcp 2.x and goes red regardless of Postgres. This also silently
invalidates the component-status claim "Memory + provenance wedge — MCP server:
REAL & tested" — it is tested only against the now-uninstallable v1 pin.

### High — The only tests for `/provision-key`, `/keys`, `/magic-link` never run in CI

`extensions/custom_services/langchain_agent/test_provision_key.py` (410 lines)
is the sole coverage of the Phase-4 key-management endpoints. It lives at
`extensions/custom_services/langchain_agent/`, which is in **neither**
`testpaths` (`pyproject.toml:71`: `["tests", "extensions/testing"]`) **nor**
either CI pytest invocation: the unit job runs `pytest -q tests
extensions/testing -m "not e2e"` (`.github/workflows/ci.yml:44`) and the gate
job runs `pytest -q extensions/memory extensions/auth`
(`scripts/ci/run_memory_gates.sh:45`). Verified: `pytest --collect-only -q
tests extensions/testing` → 152 tests, none from that file. These endpoints
(minting `sk_am_` keys, the 10-key cap → 409, list/revoke with ownership 404)
are the app's credential-issuance surface — exactly what you want CI guarding,
currently guarded by nothing.

### High — Split-brain test layout: two pytest invocations needed for one suite, and the default invocation silently misses ~130 tests

Co-located tests (`extensions/memory/test_*.py` — 7 files, ~107 tests — and
`test_provision_key.py`) sit outside `testpaths`, so plain `pytest` (what a
developer or an agent runs by default) collects **only** `tests/` +
`extensions/testing/` (152 tests). The memory tests only run when someone
explicitly points pytest at `extensions/memory extensions/auth`
(`scripts/ci/run_memory_gates.sh:45`) or passes the same paths by hand.
Consequences: (a) the finding above; (b) local "it passes" claims routinely
exclude the hardest tests; (c) `test_provision_key.py` *fails* rather than
skips without `AGENTS_MEMORY_DSN` (verified: 6 failed — the routes open a real
engine connection even with `keymint` mocked, so mocked-logic tests still
require a live Postgres), making the co-located run look broken on any machine
without secrets sourced. Either move co-located tests under `tests/`, or add
their directories to `testpaths` and gate DB tests on a DSN fixture.

### Medium — DB-backed tests are green-by-omission outside the gate job

69 of 130 memory/auth tests skip without `AGENTS_MEMORY_DSN` (verified). CI
handles this correctly for the gate job by *providing* Postgres (the comments
at `.github/workflows/ci.yml:49-52` show the team understands skip ≠ pass).
But the same tests run nowhere else, and locally they degrade to a mostly-skip
run with a misleading exit code 0. There is no marker or CI check that fails
if the DB-backed fraction falls below a threshold — e.g. if someone breaks the
`am_app` DSN wiring so everything skips, the gate job would… still provision
Postgres and catch real failures, but a *local* "memory tests pass" claim is
meaningless without `-rs` inspection.

### Medium — The A2A integration suite is dead weight that inflates perceived coverage

`extensions/testing/test_a2a_integration.py` (487 lines) skips at module
level because `extensions.a2a.server` is absent (`:23-26`); it contributes one
collected skip. It tests a server/registry/client/ACL stack that does not
exist in this checkout (component-status row: A2A package 📐 absent). Keeping
487 lines of uncollectable tests next to real ones lets a casual reader
conclude "A2A is integration-tested" when the only real A2A coverage is the
in-process demo-agent tests (`test_demo_agent.py`, `test_demo_agent_auth.py`)
plus the e2e fleet test. Same for `test_vector_benchmark.py` (652 lines): 8 of
its 13 unit-run skips are "absent orchestrator core:
langchain_agent.vector_cache_v2 not vendored", plus one needing a real
embedding API — a benchmark harness for a module that isn't here.

### Medium — The e2e fleet cannot actually stand up, and e2e runs nowhere

`tests/test_real_a2a.py` (454 lines, correctly `e2e`-marked) drives
`docker-compose.test.yml`, but `extensions/testing/demo_agent/sql/init.sql`
uses MySQL-style inline `INDEX` clauses that are invalid Postgres DDL
(documented drift, `component-status.md:61-64`), so `pgvector/pg16` fails the
init script and the fleet never becomes healthy. Additionally the e2e job is
not in CI at all (only a `compose config` + best-effort build,
`.github/workflows/ci.yml:103-134`), so this rot is invisible. The live
RAGFlow index tests also use fixed `time.sleep(2.0)` polls
(`tests/extensions/test_ragflow_index_live.py:151,198,214`) — tolerable for an
opt-in live test, but they'd be flaky if ever promoted into CI.

### Low — No coverage measurement anywhere

No `coverage`/`pytest-cov` dependency, no `--cov` in CI, no threshold. Every
coverage claim in the docs (including this review's estimates below) is
unanwerable from the repo itself, and regressions in rarely-hit paths (error
envelopes, redaction) can land silently.

### Low — Several real modules have token-only or zero test coverage

`rate_limit.py` is covered only for env-config parsing
(`tests/test_cache_config.py:93-110`); no test ever asserts a 429 or the
middleware's allow/deny behavior. `error_handlers.py` is exercised only
incidentally via one login-401 assertion (`tests/test_auth_app.py:203-213`).
`extensions/a2a/skills.py`'s `SkillRegistry` has **no direct unit test** —
only the demo-agent drift guard imports a helper from it
(`extensions/testing/test_demo_agent_auth.py:24`). Given the ACL/auth work
evident in `test_demo_agent_auth.py`, the registry being untested is an odd
gap.

### Low — Deprecation-warning noise (66 warnings) erodes the warning signal

Full unit run emits 66 warnings: FastAPI `on_event` deprecations from the
demo agent (`extensions/testing/demo_agent/main.py:604`), Pydantic v1-style
class `config` (`error_handlers.py:76`), Starlette/anyio aliases. None are
filtered in `pyproject.toml`, so the warnings summary is a firehose; the next
real warning (say, an unawaited coroutine) will scroll past unread.

## Coverage estimate for `extensions/` (meaningful, executed-in-CI coverage)

| Module | Est. meaningful coverage | Notes |
|---|---|---|
| `extensions/auth/apikey.py` | ~85% | solid unit surface (`test_apikey.py`, 12 tests) |
| `extensions/memory/repo.py` | ~70% | 41 tests, strongest paths DB-gated to the gate job |
| `extensions/memory/server.py` | ~70% | tool-order contract + error envelope well tested; DB paths gate-gated |
| `extensions/memory/keymint.py` | ~60% | cap/revoke/list tested only when gate job runs |
| `extensions/memory/cli.py` | ~60% | creds path properly isolated via env (`test_cli_login.py:34-38`) |
| `extensions/memory/recall.py` | ~60% | deterministic path forced by conftest; LLM path untested (dormant) |
| `extensions/memory/ragflow_index.py` | ~25% | hermetic no-op path only; live path skipped in CI |
| `langchain_agent/app.py` | ~55% | auth/health/login/refresh tested; key endpoints **never in CI** |
| `langchain_agent/auth/jwt_verify.py` | ~80% | good seam isolation (`test_auth_lib.py`, 19 tests) |
| `langchain_agent/unified_cache.py` | ~75% | config + correctness + failure-visibility fakes |
| `langchain_agent/rate_limit.py` | ~15% | config only, no behavior |
| `langchain_agent/tracing.py` | ~50% | leak/context-budget tests (`test_tracing_leak.py`) |
| `langchain_agent/error_handlers.py` | ~30% | incidental only |
| `extensions/a2a/skills.py` | ~10% | drift guard only |
| `claude-code-skills/auto_commit.py` | ~50% | parser well tested; `status()` mocked |
| `testing/demo_agent/main.py` | ~50% | in-process dispatch/auth/ACL; e2e can't stand up |

## Recommendations (prioritized)

1. **Pin the MCP SDK:** `mcp>=1.2,<2` in `pyproject.toml:32` (or migrate
   `server.py:247` to the 2.x `MCPServer` API). This is a one-line fix that
   un-reds CI today. Add a CI step that asserts `python -c "from
   extensions.memory.server import build_server"` imports cleanly.
2. **Make CI run every test it ships.** Add `extensions/memory`,
   `extensions/auth`, and
   `extensions/custom_services/langchain_agent/test_provision_key.py` to
   `testpaths` (or move them under `tests/`), and give the DB-backed ones a
   DSN-gated fixture that skips loudly (`-rs` is not enough — add a final CI
   step that fails if gate-test count == 0). Then `/provision-key` and
   `/keys` get their coverage back in the gate job.
3. **Decide the fate of dead-weight suites.** Delete or move to a
   `design-tests/` directory (clearly excluded from CI collection)
   `test_a2a_integration.py` and the absent-module benchmark tests in
   `test_vector_benchmark.py`. If the intent is "re-enable when vendored",
   track it in a plan doc, not in the collected suite.
4. **Fix the e2e path or delete it:** repair `demo_agent/sql/init.sql`
   Postgres DDL, add a scheduled (not per-PR) CI job that brings up
   `docker-compose.test.yml` and runs `-m e2e`, or drop the compose stack from
   the repo until the fleet is maintained.
5. **Add coverage with a floor** on `extensions/` (exclude `ragflow/`): start
   at the current measured line and ratchet. Even a coarse floor prevents the
   silent erosion the current setup allows.
6. **Fill the small gaps:** behavior tests for the rate-limit middleware
   (429 path), direct unit tests for `SkillRegistry`, and a filter for known
   deprecations in `pyproject.toml` so new warnings are visible.
7. **Convert fixed sleeps to polling** in `test_ragflow_index_live.py` before
   anyone considers promoting live tests into CI.

## Summary

- The suite's *craft* is strong — seam-correct mocks, honest skips, hermeticity
  fixtures, a real red-on-leak Postgres gate — but its *wiring* is currently
  broken: unpinned `mcp>=1.2` (2.x removed `FastMCP`) makes the memory server
  fail at import and the CI `memory-gates` job red on any fresh install
  (verified locally: pin `mcp<2` and the failures vanish).
- The only tests of the credential-issuance endpoints (`/provision-key`,
  `/keys`, `/magic-link`, `test_provision_key.py:1`) are outside `testpaths`
  and outside both CI pytest invocations — ~130 co-located tests only run when
  explicitly pointed at, and key endpoints run nowhere in CI.
- A substantial fraction of the collected suite is skip-gated dead weight
  (487-line A2A integration module for an absent server; 650-line benchmark
  for an absent vector-cache module), and the e2e fleet can't stand up because
  the demo agent's init SQL is invalid Postgres DDL — invisible because e2e
  never runs in CI.
- Meaningful, executed-in-CI coverage is concentrated in `extensions/auth`,
  `extensions/memory/*` (via the gate job), the auth seam, and the cache; it
  is thin or zero for rate-limit behavior, error handlers, `SkillRegistry`,
  and the key-management endpoints.
- Score **6/10**: fixable in a day (pin `mcp`, repair testpaths/CI paths,
  prune dead suites), but as it stands a green CI would overstate the
  protection this suite actually provides.
