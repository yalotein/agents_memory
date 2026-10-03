# 2026-10-03 — Multirole-review remediation Wave 1

## What changed

Executed Wave 1 of the review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md))
per plan [`../plans/2026-10-03-review-wave1-fixes.md`](../plans/2026-10-03-review-wave1-fixes.md):
five parallel lanes, six findings fixed — three confirmed Highs (FULLSTACK-01, SEC-01, AI-01)
plus PM-02, PM-03/CRITIC-01, CRITIC-05. PM-01 (commit/push/tag) stays owner-gated; zero
commits made.

- **Lane A — FULLSTACK-01 (High):** `.github/workflows/ci.yml` compose job gained
  `A2A_FLEET_PG_PASSWORD: ci-dummy-fleet-pg-pw`; all four `${...:?}` required vars now resolve
  (YAML-parse verified). Also renamed three `Set up Python 3.11` step names to 3.13 (they
  already installed 3.13).
- **Lane B — PM-02 + PM-03/CRITIC-01 (Medium):** Python floor swept to `>=3.13` in
  `README_zh.md` (×2), `CONTRIBUTING.md` (×2), `component-status.md`, `repository-layout.md`;
  RAGFlow v0.21.1 → v0.27.2 in `NOTICE` (×2) and `README_zh.md` (×2). Zero live-doc stale
  hits remain (dated records untouched by design).
- **Lane C — SEC-01 (High, TDD):** `langchain_agent/__main__.py` `DEFAULT_HOST` →
  `127.0.0.1`; `AGENT_HOST` remains the explicit opt-in and any non-loopback bind logs a
  startup WARNING (plaintext HTTP, no socket-layer TLS/auth). `start_all.sh` verified not to
  depend on a non-loopback bind. 7 new colocated tests (`test___main__.py`, uvicorn mocked,
  red→green).
- **Lane D — AI-01 (High, TDD):** `rate_limit.py` honors `X-Forwarded-For`/`X-Real-IP` only
  when the transport peer is in the new `AGENT_TRUSTED_PROXIES` allowlist (IPs/CIDRs, default
  empty = trust nothing); `ip_limiters` is now a bounded LRU — table-full evicts oldest and
  admits the new IP instead of 429-ing it. 9 new tests incl. a rotating-XFF HTTP regression;
  `docs/architecture/agent-services.md` updated. Supersedes the owner-gated XFF carve-out in
  the (resolved) 2026-09-29 rate-limit issue.
- **Lane E — CRITIC-05 (Medium):** `tests/test_real_a2a.py` `test_07_error_handling` now
  records the real verdict — both the invalid-action and nonexistent-agent calls must be
  rejected for the scenario to pass (was unconditional `True`).

## Evidence

- Suites: `.venv/bin/python -m pytest tests extensions/memory
  extensions/custom_services/langchain_agent -q -m "not e2e"` → **821 passed, 4 skipped**
  (17.6s); `tests/test_real_a2a.py` collects/skips cleanly (fleet keys unset).
- Lint: `.venv/bin/ruff check extensions tests scripts` → **All checks passed!** (0.16.9).
- Lane-level TDD red→green transcripts in the plan execution log
  ([`../plans/2026-10-03-review-wave1-fixes.md`](../plans/2026-10-03-review-wave1-fixes.md)).
- Issues resolved: `2026-10-03-ci-compose-gate-red-by-omission.md`,
  `2026-10-03-front-door-binds-all-interfaces.md`,
  `2026-10-03-xff-throttle-bypass-self-dos.md`; umbrella
  `2026-10-03-multirole-review-followups.md` updated (PM-02, PM-03/CRITIC-01, CRITIC-05 done).

## Not done / next

- Wave 2 (structural): ARCH-01 packaged migrations, TESTING-01 real e2e assertions, PM-04
  UPSTREAM.md ledger, ARCH-02 repository-layout rewrite, USER-01 bootstrap docs, REL-04/-05.
- Wave 3 hygiene + Wave 4 owner decisions — see the remediation plan.
- Ops follow-up (non-blocking): `AGENT_TRUSTED_PROXIES` works with default-empty; wiring it
  into `secrets.env.example` / `docs/usage/` is a Wave 3 candidate.
