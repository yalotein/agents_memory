# 2026-09-04 — Review-and-fix milestones M1–M3

Work branch: `review-and-fix`. Governing plan:
[`docs/plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).
Fixes the first three milestones from the
[2026-09-04 review](../review/2026-09-04-codespace-review/README.md) (mean 5.6/10).

## What changed (user-visible)

- **README quickstart is now honest.** Three tiers: (a) A2A demo fleet — runnable today;
  (b) memory + provenance wedge — runnable today; (c) single-agent RAG path — **marked NOT
  runnable in this snapshot** (orchestrator core is design-only), with a pointer to
  `component-status.md`. The old quickstart dead-ended twice and claimed `start_all.sh`
  starts services it only checks. Demo-video claims captioned; mermaid port labels fixed
  (memory wedge MCP is stdio, not :9382). `README_zh.md` kept in sync.
- **`start_all.sh` does what it claims:** installs from the repo root, launches the
  canonical module (`python -m extensions.custom_services.langchain_agent`), matches the
  real `/health` payload, writes a pidfile and verifies liveness before reporting success,
  no longer clobbers a user-supplied `OPENROUTER_API_KEY`, exports `AGENT_PORT`.
- **`stop_all.sh` stops only what `start_all.sh` started** (pidfile + cmdline-exact
  fallback); the ragflow compose teardown moved behind `--with-ragflow`.
- **Fresh installs work:** `mcp` pinned `<2` (2.x removed `FastMCP` and broke the memory
  server at import), `requests` declared, `ruff` pinned `0.9.3` in dev extras.
- **The lint gate is real:** all 18 ruff errors on the committed tree fixed;
  `ruff check .` exits 0.
- **The hardest tests now run:** credential-endpoint tests (`test_provision_key.py`, 15
  tests) added to `testpaths` and to the CI `memory-gates` job (against the job's
  provisioned Postgres); DSN-dependent tests skip cleanly when no DSN is configured (new
  root `conftest.py`).
- **The catch-all error handler no longer crashes:** `error_handlers.py` imports of
  not-yet-vendored orchestrator modules are guarded; an unexpected exception now returns
  the closed `INTERNAL_ERROR` envelope instead of an empty-body 500. Regression test
  `tests/test_error_envelope.py` proves it (fails before / passes after, demonstrated).
- **`component-status.md` drift ledger** re-verified line by line, dated 2026-09-04; three
  stale entries removed (items already fixed in code).

## Evidence

- Fresh py3.11 venv: `pip install -e .[dev]` exit 0 (mcp 1.29.1); `ruff check .` → 0 errors;
  `pytest -m "not e2e"` → **143 passed, 20 skipped, 0 failed** (169 collected, incl.
  provision-key tests; gate-open proof: DSN set → they run, not skip).
- Live boot check: agent module started in a throwaway venv → `/health` returned
  `{"status":"ok","service":"langchain-agent"}`; stop script exercised via pidfile,
  cmdline fallback, and nothing-running paths.
- `bash -n` clean on both scripts; all 14 files referenced by the new README tiers verified
  to exist.

## Known gaps deferred

- `docs/architecture/testing-and-development.md` still cites port 8008 and a nonexistent
  `QUICK_START.md` (drift ledger item 2 records it; fix lands with M4 docs pass or is
  carved into `docs/issues/`).
- Docker-dependent verification (compose fleet, CI memory-gates step end-to-end) not run on
  this host in this change; script-level and path-level verification only.
