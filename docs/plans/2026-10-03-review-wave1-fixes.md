# 2026-10-03 — Review Wave 1 fixes

## Status: done

## Goal

Execute Wave 1 of the multirole-review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md)):
six tiny diffs, each killing a confirmed finding. PM-01 (commit/push/tag) is **not** in scope —
it stays owner-gated (Wave 4 row 21); the zero-commit invariant holds for this plan.

## Scope (one lane per row, no shared files)

| Lane | Finding | File(s) | Change |
|---|---|---|---|
| A | FULLSTACK-01 (High) + CI half of PM-02 | `.github/workflows/ci.yml` | Add `A2A_FLEET_PG_PASSWORD: ci-dummy-fleet-pg-pw` to the compose job env; fix the "Set up Python 3.11" step name (installs 3.13) |
| B | PM-02 + PM-03 + CRITIC-01 (Medium) | `README_zh.md`, `CONTRIBUTING.md`, `NOTICE`, `docs/architecture/component-status.md` | Python floor → >=3.13 everywhere; RAGFlow v0.21.1 → v0.27.2 |
| C | SEC-01 (High) | `extensions/custom_services/langchain_agent/__main__.py` | `DEFAULT_HOST = "127.0.0.1"`; `AGENT_HOST` opt-in; startup warning when off-loopback; TDD |
| D | AI-01 (High) | `extensions/custom_services/langchain_agent/rate_limit.py` | `_get_client_ip`: transport peer unless trusted-proxy allowlist configured; `_check_ip_limit`: evict-oldest instead of refusing new IPs when table full; TDD |
| E | CRITIC-05 (Medium) | `tests/test_real_a2a.py` | `test_07_error_handling` records the real outcome (both error calls must fail) instead of unconditional `True` |

## Rules

- TDD for lanes C/D/E (failing test first, then fix); lanes A/B verified by grep + CI YAML
  parse.
- Docs prose English-only except `README_zh.md` (Chinese doc by design — edit values, not
  language).
- No git commits. No `ragflow/` changes.
- After lanes land: run `.venv/bin/python -m pytest tests extensions/memory -q -m "not e2e"`,
  the langchain_agent colocated tests, and ruff; then close the three issue files (lane
  findings), update the umbrella issue, indexes, changelog, HANDOFF.

## Execution Log

- [x] Plan opened; lanes A–E dispatched (5 parallel dev-worker agents).
- [x] Lane results integrated; suites + ruff green — all five lanes landed first-pass. A:
      env var + 3 step renames, YAML-verified. B: 11 lines across 6 live docs. C: TDD
      red (`2 failed, 5 passed`) → green (7 tests); one self-inflicted stray uvicorn on
      :8009 during development, killed by the lane and verified free at integration.
      D: TDD red (`10 failed, 6 passed`) → green (16 tests in `test_rate_limit.py`).
      E: verdict fix + honest duration (matches `test_04` precedent).
- [x] Records closed (issues ×3 resolved, umbrella updated, changelog, HANDOFF).

## Outcome (Done 2026-10-03)

All six Wave 1 findings fixed: FULLSTACK-01, SEC-01, AI-01 (High) + PM-02, PM-03/CRITIC-01,
CRITIC-05 (Medium). Integration: **821 passed, 4 skipped** across
`tests extensions/memory extensions/custom_services/langchain_agent -m "not e2e"`;
`ruff check extensions tests scripts` clean (0.16.9); zero commits; `ragflow/` untouched.
Changelog: [`../changelogs/2026-10-03-review-wave1-fixes.md`](../changelogs/2026-10-03-review-wave1-fixes.md).
Next: Wave 2 per the remediation plan (ARCH-01, TESTING-01, PM-04, ARCH-02, USER-01,
REL-04/-05).
