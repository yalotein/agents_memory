# 2026-10-03 — Review Wave 3 fixes

## Status: done

## Goal

Execute Wave 3 of the multirole-review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md)):
hygiene sweep — coverage/skip truth, small hardening refactors, docs trust-anchor repair —
plus the Wave-2 residuals recorded in the umbrella issue. Waves 1–2 are done
([`2026-10-03-review-wave1-fixes.md`](2026-10-03-review-wave1-fixes.md),
[`2026-10-03-review-wave2-fixes.md`](2026-10-03-review-wave2-fixes.md)). PM-01 and the other
Wave-4 items stay owner-gated; the zero-commit invariant holds.

## Scope (one lane per row, no shared files)

| Lane | Finding(s) | File(s) | Change |
|---|---|---|---|
| M | TESTING-02/-03/-05 + `ragflow` mark | `pyproject.toml`, `.github/workflows/ci.yml`, `extensions/testing/` | Coverage denominator = product code only (re-measure, reset floor); register `ragflow` mark; disposition the permanent structural skips; mark-based e2e wiring in CI |
| N | REL-02 | `rate_limit.py`, `tests/test_rate_limit.py` | Bound the per-path `circuit_breakers` dict (normalize param'd paths via route templates, cap distinct keys); TDD |
| O | CRITIC-04 | `extensions/testing/demo_agent/Dockerfile` | Pin base digest, non-root USER, English comments |
| P | CRITIC-02/-03/-06/-08 + status residuals | `component-status.md`, `README.md`, `CLAUDE.md`, `AGENTS.md`, `testing-and-development.md`, `scripts/provision_schema.sql` | Trust-anchor repair: drift-ledger truth, date-stamped measured counts, test-entry docs, schema-provisioning promotion, a2a line |
| Q | CQ-01/-02 + stats surface | `server.py`, `cli.py`, `app.py`, new shared module(s) | Single-source `_auth_envelope` and the search_path-pinned engine factory; expose `index_projection_stats` via MCP; TDD |
| R | CQ-03 | new `docs/issues/` file | Record modularity target structures + fix prompts for the 6 files >870 lines |
| S | USER-02/-07 + proxy wiring | `scripts/ci/smoke_live_stdio.py`, `RUNBOOK_ANALYST_DOGFOOD.md`, `secrets.env.example`, `docs/usage/` | Smoke script keyed by the minted-key var; runbook anchor fixed; `AGENT_TRUSTED_PROXIES` documented |

## Rules

- TDD for lanes N/Q (and M's code-adjacent changes where sensible); lanes O/P/R/S verified by
  grep/build-static checks/reading the code they cite.
- Docs prose English-only. No git commits. No `ragflow/` changes. Unit tests only — no live
  stack, no docker builds (lane O is static + digest resolution via registry API if reachable).
- After lanes land: `.venv/bin/python -m pytest tests extensions/memory
  extensions/custom_services/langchain_agent -q -m "not e2e"` + `ruff check extensions tests
  scripts`; then update the umbrella issue, indexes, changelog, HANDOFF.

## Execution Log

- [x] Plan opened; lanes M–S dispatched (7 parallel dev-worker agents).
- [x] Lane results integrated; suites + ruff green — all seven lanes landed. M: coverage
      27.76%→48.35% (floor 46), 9 dead skips deleted, e2e mark partition verified (6
      collected). N: route-template breakers + bounded LRU (TDD, 4 tests). O: digest pinned
      via anonymous registry API, non-root user. P: trust anchors repaired, counts
      re-measured once (860/4), provision_schema.sql CREATED (register's path never
      existed). Q: envelope.py + db.py single-sourced, MCP tool #21 (TDD, 19 tests).
      R: CQ-03 issue with six target structures (sizes re-verified — register counts were
      stale). S: smoke rekey with justified DEMO_KEY fallback (gate matrix still seeds it),
      anchor GitHub-verified. Lead fixed 3 cross-lane doc refs to lane-M-deleted files +
      the component-status coverage sentence.
- [x] Records closed (umbrella rewritten — 22 findings resolved, CQ-03 issue indexed,
      changelog, HANDOFF).

## Outcome (Done 2026-10-03)

Wave 3 complete: TESTING-02/-03/-05, REL-02, CRITIC-02/-03/-04/-06/-08, CQ-01/-02,
USER-02/-07 fixed; CQ-03 recorded as target structures
([`../issues/2026-10-03-modularity-target-structures.md`](../issues/2026-10-03-modularity-target-structures.md));
Wave-2 residuals closed (stats MCP surface, status contradictions, proxy wiring).
Integration: **860 passed, 4 skipped** across
`tests extensions/memory extensions/custom_services/langchain_agent -m "not e2e"`;
`ruff check extensions tests scripts` clean (0.16.9); coverage floor 46 (product-code
denominator); zero commits; `ragflow/` untouched. Changelog:
[`../changelogs/2026-10-03-review-wave3-fixes.md`](../changelogs/2026-10-03-review-wave3-fixes.md).
Remaining: CQ-03 splits (future plan) + Wave 4 owner decisions (PM-01, SEC-04/REL-12,
AI-05/AI-06, CRITIC-07).
