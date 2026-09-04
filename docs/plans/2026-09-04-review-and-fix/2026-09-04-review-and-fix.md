# Review & Fix — harden and perfect the repo (2026-09-04)

**Status:** completed · **Branch:** `review-and-fix` · **Tracker:** [`2026-09-04-review-and-fix.track.yaml`](2026-09-04-review-and-fix.track.yaml)

## Trigger and authority

The 15-dimension multi-role review of this repo (mean 5.6/10) found excellent verified
engineering in the memory/auth wedge but a missing center (the orchestrator is design-only),
a broken front door (README quickstart not followable), and red gates
([`../../review/2026-09-04-codespace-review/README.md`](../../review/2026-09-04-codespace-review/README.md)).
The owner directed: "harden and perfect the repo," with deployment capability
(`~/Projects/setup-pigsty`, Apple container) available for validation. That directive is the
authority for this plan; individual review findings remain advisory evidence for scoping.

## Outcome (acceptance-dependent)

Review Criticals/Highs are resolved or explicitly re-scoped with evidence; the documented
front door is truthful; `ruff` + `pytest` are green on a fresh `pip install -e .[dev]`; the
stack is validated against the Pigsty Supabase deployment.

## Milestones

> Technical-lead brief: outcomes + acceptance evidence. The dev worker authors the concrete
> engineering detail per milestone in the Execution Log below before implementing.

### M1 — Truthful front door (docs & run scripts)

- **Outcome:** a fresh clone can follow the README to a running path — or the README states
  exactly what cannot run and why. `start_all.sh`/`stop_all.sh` do what they claim.
- **Covers:** README quickstart (currently dead-ends twice: nothing starts RAGFlow/MCP/:9222),
  `start_all.sh` (pip-installs from wrong dir, clobbers `OPENROUTER_API_KEY`, launches
  nonexistent `python -m langchain_agent`, health-grep can never match), `stop_all.sh`
  (over-broad `pkill`, tears down a compose file nothing starts), stale drift entries in
  `component-status.md` (items already fixed in code).
- **Acceptance evidence:** scripted fresh-clone walkthrough (clean checkout → README steps →
  observable running service or honest README limits); script `--help`/smoke behavior matches
  README prose; drift ledger re-verified item by item.

### M2 — Gates green (dependencies, lint, test wiring)

- **Outcome:** clean `pip install -e .[dev]` yields green `ruff check .` and green
  `pytest`, including the credential-endpoint tests.
- **Covers:** pin `mcp<2` (mcp 2.x removed `FastMCP` — memory server fails at import today),
  declare `requests` (both user CLIs import it undeclared), fix the 18 ruff errors on the
  committed tree, bring `test_provision_key.py` into `testpaths`/CI.
- **Acceptance evidence:** run in a fresh venv: install → `ruff check .` (0 errors) →
  `pytest` (all non-skipped pass; provision-key tests collected and run in CI job list).

### M3 — Error-path integrity

- **Outcome:** an unhandled exception in the agent app returns the closed error envelope; the
  catch-all handler never crashes.
- **Covers:** `error_handlers.py:202,233,377` import absent `langchain_agent.*` modules
  (verified empty-body 500 today); add a regression test for the catch-all.
- **Acceptance evidence:** new test fails before the fix (imports absent) and passes after;
  manual probe of an endpoint that raises returns the documented envelope.

### M4 — Identity unification decision

- **Outcome:** one documented identity model (or an explicit bridge contract) covering GoTrue
  JWT `sub` vs hashed `sk_am_` keys and `thread_id` vs `investigation_id` scoping.
- **Acceptance evidence:** decision record in this plan folder + the seam implemented and
  tested for whichever option is chosen.

### M5 — Secrets hygiene

- **Outcome:** no reachable secrets in git history; rotation done or ruled; history scan is
  CI-gated.
- **Covers:** 65 `--refs HEAD` findings (live OpenRouter key in 3 blobs, JWTs in a plan doc);
  plaintext HTTP + demo JWT secret on the Pigsty deployment.
- **Acceptance evidence:** `scan_secrets.py --refs HEAD` clean (or SECRETS.md ruling);
  rotation confirmation; CI job added. **Note:** history rewrite + rotation is destructive
  and owner-confirmable — execute only with explicit go-ahead recorded here.

### M6 — Minimal orchestrator slice (the missing center)

- **Outcome:** the smallest real agent behind `POST /agent` — enough to make "orchestrator
  owns memory" true in code: request → identity → memory recall/write via the existing
  `Scope`/repo seam → response. Not the full LangGraph roadmap.
- **Acceptance evidence:** end-to-end test: authenticated chat request persists and recalls a
  memory through the orchestrator path; `component-status.md` updated to 🟢 for the slice.

### M7 — Deployment validation

- **Outcome:** the stack is brought up against the Pigsty Supabase (via `setup-pigsty`,
  Apple container where useful) and the M1 walkthrough + memory wedge + A2A fleet are
  exercised live.
- **Acceptance evidence:** recorded run — services healthy, e2e smoke outputs, transcript or
  screenshots archived under `docs/usage/` or the changelog entry.

### Sequencing

M1–M3 are independent of each other and parallelizable (separate files, no shared state
beyond `pyproject.toml` in M2). M4 blocks M6. M5 is owner-gated and can proceed in parallel
once approved. M7 last — it validates the whole.

## Execution log

- [x] 2026-09-04 — Branch `review-and-fix` created off `main`.
- [x] 2026-09-04 — Repo organization initiated per clean-repo-org: `docs/index.md`,
  `docs/usage/`, `docs/changelogs/`, `docs/issues/`, `docs/HANDOFF.md`,
  `docs/practices/technical-lead-dev-worker-ops.md`; `CLAUDE.md`/`AGENTS.md` rewritten as
  thin routers (branch truth, ports, hold-out rules fixed); router check passes.
- [x] 2026-09-04 — Tracker initialized (`*.track.yaml` + history).
- [x] 2026-09-04 — M1 done (worker A, evidence below): README/ README_zh quickstarts restructured
  into three honest tiers (A2A fleet runnable; memory wedge runnable; single-agent RAG path
  marked NOT runnable with pointer to component-status.md); demo-video claim captioned;
  mermaid port labels fixed. `start_all.sh`: no longer clobbers `OPENROUTER_API_KEY`, exports
  `AGENT_PORT`, pip-installs from `REPO_ROOT`, launches canonical module
  `python -m extensions.custom_services.langchain_agent`, health-grep matches the real
  `/health` payload, pidfile + liveness check before any green banner, explicit precondition
  errors. `stop_all.sh` rewritten: pidfile/cmdline-exact stop only; ragflow teardown gated
  behind `--with-ragflow`. Drift ledger re-verified line-by-line, dated 2026-09-04: items 4–6
  deleted (already fixed in code), items 1–3, 7–9 kept with re-confirmation. Verified:
  `bash -n` both scripts; live boot in throwaway venv → `/health` returns
  `{"status":"ok","service":"langchain-agent"}`; precondition path exits 1 with exact
  message; stop paths exercised (pidfile, fallback pgrep, nothing-running); all 14 README
  references `ls`-verified. Files: README.md, README_zh.md, scripts/start_all.sh,
  scripts/stop_all.sh, docs/architecture/component-status.md, docs/usage/README.md.
  Remaining known gap (deferred): `testing-and-development.md` still cites 8008 and a
  nonexistent QUICK_START.md — recorded in drift ledger item 2.
- [x] 2026-09-04 — M2 done (worker B, evidence below): `pyproject.toml` pinned `mcp>=1.2,<2`
  (fresh installs were resolving mcp 2.x and breaking the memory server at import), declared
  `requests`, added `extensions/custom_services/langchain_agent` to `testpaths` (that's where
  `test_provision_key.py` lives — 15 tests), pinned `ruff==0.9.3` in dev extras (unpinned
  resolved 0.16.6 whose new defaults reported 315 errors on the previously clean tree —
  deterministic gate). All 18 ruff errors fixed (behavior-preserving E401/E702/F401 splits in
  `scripts/burn_cursor.py`, `record_demo_video.py`, `record_hybrid.py`, `seed_demo_data.py`).
  New root `conftest.py` skips the 6 genuinely DSN-dependent provision-key tests when no DSN
  is configured (they failed rather than skipped before). CI (`ci.yml`): bare pytest
  invocations honor testpaths; new memory-gates step runs the provision-key suite against the
  job's provisioned Postgres. Verified in fresh py3.11 venv (`/tmp/m2-venv`): install exit 0
  (mcp 1.29.1), `ruff check .` exit 0, 169 tests collected, gate-open proof (DSN set → tests
  run, not skip).
- [x] 2026-09-04 — M3 done (worker C, evidence below): `error_handlers.py` — optional
  orchestrator imports wrapped in `try/except ImportError` with logged reason; missing
  sibling now falls through to the closed generic `INTERNAL_ERROR` envelope instead of
  raising `ModuleNotFoundError`; imports use canonical relative package paths; stale
  "not wired" NOTE corrected (app.py wires it); `main()` self-test guarded. New
  `tests/test_error_envelope.py`: real app via `create_app()` + TestClient route that raises;
  asserts wire envelope (500, exact `{error:{code,message,details,timestamp,request_id}}`)
  and that only the original exception may re-raise. Fails-before/passes-after demonstrated
  via stash. Verified: `tests/` suite 117 passed/3 skipped; integrated re-run with M2's env:
  **143 passed, 20 skipped, 0 failed; ruff 0 errors** (the 2 concurrent-run failures M2 saw
  were these tests pre-fix).
- [x] 2026-09-04 — M4 done (worker D, evidence below): decision record at
  [`identity-unification-decision.md`](identity-unification-decision.md) — **Option A:
  platform principal canonical**. GoTrue JWT `sub` is the canonical identity; `sk_am_` API
  keys resolve *into* it (the data already converges: `keymint.mint_key` is invoked with
  `tenant=user=sub` and `api_keys` carries a `sub` column). Canonical scoping term
  `thread_id` (`Scope.investigation_id` already a compat alias); `investigation_id` (MCP
  surface) and `session_id` (app body) documented edge aliases. Seam implemented:
  `extensions/auth/principal.py` (`Principal`, `principal_from_claims`,
  `principal_from_identity`, `resolve_thread_id`, fail-closed), re-exported from
  `extensions/auth/__init__.py`; app `/agent` resolves the principal from verified claims
  and passes it into `_run_agent` (documented contract for M6, `principal_id` added to the
  response); memory MCP server resolves API-key identities to principals and routes
  `investigation_id` through `resolve_thread_id`. No schema migration; existing `sk_am_`
  clients and error envelopes unchanged. Verified: new `tests/test_principal.py` (21 tests);
  suite 143 → **164 passed / 20 skipped, 0 failed**; ruff 0 errors.
- [~] 2026-09-04 — M5 partially executed under owner direction "proceed": **ruling
  recorded** (history retained, rotation as compensating control — SECRETS.md) and **CI
  refs-scan gate wired in advisory mode** (`history-secret-scan` job, `fetch-depth: 0`,
  `continue-on-error` until any future scrub). **Remaining owner action: rotate the
  exposed OpenRouter key at the provider** — the only step that needs the owner's
  account. Brief: [`../../issues/2026-09-04-git-history-secrets.md`](../../issues/2026-09-04-git-history-secrets.md).
- [x] 2026-09-04 — M6 done (worker E, evidence below): `POST /agent` now runs a real
  memory-owning step. New `extensions/custom_services/langchain_agent/orchestrator.py`:
  `run_agent_step(principal, thread_id, message, repo)` — recall scoped
  `(principal_id, thread_id)` via the same `MemoryRepo`/`Scope` seam the MCP server uses,
  deterministic response echo + recalled evidence, `record_memory` (kind `episode`,
  `via=orchestrator`). No new schema; no LLM (stage left design-only behind the seam).
  `_run_agent` resolves canonical `thread_id` via M4 `resolve_thread_id` (missing scope →
  400; DSN unset → closed 500 "memory store not configured"; unauthenticated → 401);
  lazy `_memory_repo()` singleton with the `am_app` DSN contract. Response now carries
  `response`, `recalled[]`, `recorded_memory_id`, `thread_id` (old `{status,note,echo}`
  placeholder gone); `scripts/chat_with_agent.py` updated to render the new shape.
  Tests: 6 unit (fake repo) + `tests/test_orchestrator_slice_e2e.py` (4 tests, marked e2e,
  skips without `AGENTS_MEMORY_DSN`) + 2 new auth_app tests; e2e wired into CI
  `memory-gates`. **E2E proof against a newly created database** (owner rule): throwaway
  roles `agents_memory_m6_{migrate,app}` + `CREATE DATABASE agents_memory_m6_e2e` on local
  PG 18.4 (admin statements via `template1` only; default `postgres` db never a test
  target), migrations 0001–0003 applied, e2e **4 passed** — request 1 recorded
  "My favorite editor is Vim-m6-proof", request 2 recalled it in the response; rows verified
  in the new DB. Cleanup executed: DB + both roles dropped, creds file removed.
  Suite: **171 passed / 20 skipped / 0 failed** (`-m "not e2e"`), full run 178 passed /
  24 skipped; ruff 0 errors. `component-status.md` + `orchestrator.md` updated: /agent =
  🟡 minimal real slice, LLM/LangGraph body 📐 design-only.
- [x] 2026-09-04 — M7 done (worker F, evidence below): **PASS 3/3 surfaces** against the
  live Pigsty-derived Supabase (Apple container: Kong :8000 + PG :5436; secrets sourced from
  the stack's env files, used never printed). Surface 1 agent app: booted canonical module on
  :8009 with real DSN → authenticated `POST /agent` persisted ("favorite color is teal-<ts>")
  and a second request recalled it (`session_id == thread_id` proving the M4 alias);
  stopped cleanly. Surface 2 memory wedge: authenticated `/provision-key` minted an `sk_am_`
  key with tenant==user==JWT sub (same canonical namespace); record → recall → forget via
  the `investigation_id` alias path; redaction verified at store level (flag-based contract).
  Surface 3 A2A fleet: docker started via `open -a Docker`; compose file rendered to /tmp
  (committed long-form `env_file` needs compose ≥2.24.1, host has 2.15.1 — no repo change);
  `test_real_a2a.py` **7 passed**, `down -v` clean. Created and kept on the deployment:
  `agents_memory` database + `am_migrate`/`am_app` roles + migrations 0001–0003 (nothing
  pre-existed) and one pg_hba line for the new DB (backup `pg_hba.conf.m7bak`). Cleanup
  verified: throwaway GoTrue user deleted (404 after), `sk_am_` key revoked, episode
  memories forgotten (0 active m7-* rows), temp cred files removed. Evidence:
  [`../../usage/2026-09-04-m7-deployment-validation.md`](../../usage/2026-09-04-m7-deployment-validation.md).

### M7 — deployment validation (owner: dev worker F; files: docs/usage/, docs/changelogs/, evidence artifacts; live services only, no repo code changes expected)

- **Outcome:** the three working surfaces are exercised against the real Pigsty Supabase
  deployment with recorded evidence: (1) memory wedge — authenticate, record + recall a
  memory, then redact it (`forget_memory`) so the shared store is left clean; (2) agent
  app — `start_all.sh` boots `:8009` with real DSN and an authenticated `POST /agent`
  persists + recalls; (3) A2A fleet — `docker compose -f docker-compose.test.yml up`,
  `tests/test_real_a2a.py` green, `down -v`.
- **Rules:** secrets come from `source scripts/secrets.sh` and are used, never printed or
  copied into files/evidence (redact URLs to host-only); the shared Pigsty store gets only
  throwaway-principal data, always redacted afterwards; docker may be started via
  `open -a Docker` if the daemon is down; if the Pigsty stack is unreachable, record the
  exact failure and stop — do not fake evidence.
- **Acceptance evidence:** a dated evidence file under `docs/usage/` (or the changelog)
  with each surface's commands, redacted outputs, and pass/fail.

## Dev-worker engineering detail

### M1 — truthful front door (owner: dev worker A; files: README*, scripts/start_all.sh, scripts/stop_all.sh, docs/architecture/component-status.md, docs/usage/)

- **README.md / README_zh.md:** restructure Quick Start into three honest tiers — (a) **A2A
  demo fleet** (fully runnable: `docker compose -f docker-compose.test.yml up -d --build`,
  `python tests/test_real_a2a.py`); (b) **memory wedge** (`pip install -e .[dev]`, MCP server /
  `am` CLI, analyst runbook link); (c) **single-agent RAG path — NOT runnable in this
  snapshot** (orchestrator core design-only), stated plainly with a link to
  component-status.md. Caption or remove demo-video claims that show unreachable flows.
- **start_all.sh:** run pip install from `REPO_ROOT` (has pyproject.toml); stop clobbering a
  user-supplied `OPENROUTER_API_KEY`; launch via canonical module
  `python -m extensions.custom_services.langchain_agent`; health-check must match the actual
  `/health` payload (`{"status":"ok"}`); verify the process survived before printing a green
  banner; precondition failures print exactly what is missing.
- **stop_all.sh:** only stop what start_all started (pidfile or exact match); drop the
  ragflow compose `down` (or gate it behind an explicit flag).
- **component-status.md:** re-verify every drift-ledger item line by line; delete stale
  entries (e.g. demo-agent init.sql, A2A ACL — already fixed in code), keep real ones, date
  the ledger.
- **Verify:** scripted fresh-clone walkthrough: clean `git worktree`/`git archive` checkout →
  follow the new README tier (a) and (b) to running services; capture outputs.

### M2 — gates green (owner: dev worker B; files: pyproject.toml, .github/workflows/, scripts/*.py, tests/, extensions/memory/)

- **pyproject.toml:** pin `mcp>=1.2,<2` (2.x removed `FastMCP`); declare `requests` (imported
  by `scripts/chat_with_agent.py` and `scripts/supabase_login.py`); add the credential-test
  location to `testpaths` (locate `test_provision_key.py`) and make DSN-dependent tests
  **skip** (not fail) without `AGENTS_MEMORY_DSN`.
- **Ruff:** fix the 18 errors on the committed tree (E702/E401/F401 in demo/recording
  scripts); `ruff check .` must exit 0.
- **CI:** wire the credential-endpoint tests into a workflow job so they run in CI.
- **Verify (fresh venv, py3.11):** `pip install -e .[dev]` → `ruff check .` (0 errors) →
  `pytest` (green; provision-key tests collected). Report install + counts as evidence.

### M3 — error-path integrity (owner: dev worker C; files: extensions/custom_services/langchain_agent/error_handlers.py, tests/)

- `error_handlers.py`: make the optional orchestrator integrations import-safe
  (`try/except ImportError` around `langchain_agent.*` imports, falling back to a closed
  generic envelope with a logged reason); correct absolute import paths to the canonical
  package where siblings exist; fix the stale NOTE block (~line 310) that contradicts
  `app.py` wiring.
- New regression test (e.g. `tests/test_error_envelope.py`): an endpoint that raises an
  unexpected error returns the documented JSON envelope (not an empty-body 500) and never
  raises `ModuleNotFoundError`. Must fail before the fix, pass after.
- **Verify:** run the new test plus the existing app/hardening suite; report counts.

### M4 — identity unification (owner: dev worker D; files: docs/plans/2026-09-04-review-and-fix/, extensions/auth/, extensions/memory/, extensions/custom_services/langchain_agent/, tests/)

- **Analyze first:** read `extensions/auth/` (GoTrue JWT verify, key minting), the app auth
  seam in `extensions/custom_services/langchain_agent/app.py`, the memory wedge identity
  (`extensions/memory/` keymint, `Scope`, server/cli), and the design docs
  (`docs/architecture/orchestrator.md`, the 2026-06-22 memory-first-flip design).
- **Decision record** → `identity-unification-decision.md` in this plan folder: options
  (A: platform principal canonical, `sk_am_` keys map into it; B: separate trust boundaries
  with a bridge table; C: keep both, document the boundary), the decision, rationale, the
  canonical scoping term (`thread_id` vs `investigation_id` — one canonical, one alias),
  and the migration path. Review findings F2 remain advisory input.
- **Implement the smallest seam:** one identity-resolution helper in `extensions/auth/`
  consumed by both the app seam and the memory wedge, so any authenticated principal
  resolves to a single canonical `principal_id` and one scoping vocabulary. No behavior
  breaks for existing `sk_am_` clients.
- **Tests:** resolution unit tests (JWT principal, API-key principal → same namespace;
  alias handling); full suite green.

### M6 — minimal orchestrator slice (owner: dev worker E; files: extensions/custom_services/langchain_agent/, tests/, .github/workflows/ci.yml, docs/architecture/)

- **Outcome:** `POST /agent` runs a real memory-owning agent step: recall → respond → persist,
  through the M4 principal seam and the existing `extensions/memory/` store. No LLM required
  for the slice (deterministic response composed from recalled memory); an LLM stage can be
  layered later behind the same seam.
- **Implement:** a minimal orchestrator module in the `langchain_agent` package
  (e.g. `orchestrator.py`) with a `run_agent_step(principal, thread_id, message, repo) ->
  response` function: recall memories scoped `(principal_id, thread_id)` via the same
  `MemoryRepo` seam the MCP server uses, compose the response (echo + recalled evidence),
  and `record_memory` for the interaction — all through the orchestrator path, canonical
  package imports, no new schema (current migrations only). `_run_agent` in `app.py` calls
  it; unauthenticated/missing-scope behavior stays fail-closed per M4.
- **Tests:** (a) unit tests with a fake/in-memory repo seam for the step logic; (b) e2e
  test `tests/test_orchestrator_slice_e2e.py`: real app via `create_app()` + TestClient,
  authenticated request persists a memory and a second request recalls it — marked to run
  when `AGENTS_MEMORY_DSN` is set, skipped otherwise; (c) wire the e2e into the CI
  `memory-gates` job (provisioned Postgres) so it runs for real in CI.
- **Verify locally with real Postgres:** spin a throwaway `postgres:16` container, run the
  repo's own migrations, run the e2e against it (do NOT read or print secrets.env; the
  container gets its own throwaway credentials). Evidence: e2e green against the container,
  full suite green, ruff clean.
- **Docs:** update `component-status.md` — the `/agent` slice moves from design-only echo to
  🟡 minimal real slice (memory recall/persist), with the LLM stage marked design-only.
