# 2026-10-03 — Review Wave 2 fixes

## Status: done

## Goal

Execute Wave 2 of the multirole-review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md)):
seven structural fixes, one lane each. Wave 1 is done
([`2026-10-03-review-wave1-fixes.md`](2026-10-03-review-wave1-fixes.md)). PM-01 stays
owner-gated; the zero-commit invariant holds.

## Scope (one lane per row, no shared files)

| Lane | Finding | File(s) | Change |
|---|---|---|---|
| F | ARCH-01 (High) | `extensions/memory/migrate.py`, `pyproject.toml`/`setup.py`, `MANIFEST.in` | Ship `migrations/*.sql` as package data, load via `importlib.resources`, empty discovery = hard error; wheel-verified |
| G | TESTING-01 (High) | `tests/test_real_a2a.py` | Convert the 7 scenario verdicts into real assertions; JSON/MD reports stay a `main()` side effect |
| H | PM-04 (High) | `ragflow/UPSTREAM.md` | Replace the false "byte-identical" ledger with a per-file record of the 8 local mods + 1 new file (MINERU/DashScope) |
| I | ARCH-02 (High) | `docs/architecture/repository-layout.md` | Rewrite: main is canonical, vendored MCP = upstream 3-tool server, tooling paragraph syncs pyproject |
| J | USER-01 (Medium) | `README.md`, `docs/RUNBOOK_ANALYST_DOGFOOD.md`, `SKILL.md` | Document the real bootstrap (`am keys mint --local --identity <name>`), demote `am login`, delete the false "seeded demo key" claim |
| K | REL-04 (Medium) | `extensions/memory/repo.py` | Bound the index-projection submit queue with drop-and-count backpressure |
| L | REL-05 (Medium) | `langchain_agent/app.py`, `extensions/memory/server.py` | Lifespan/atexit disposal for engine, repo, RagflowIndex httpx client |

## Rules

- TDD for lanes F/G/K/L (failing test first); lanes H/I/J are docs (verify by grep + reading
  the underlying code/commands they cite).
- Lane H touches `ragflow/UPSTREAM.md` only — the one `ragflow/` file this plan authorizes
  (it is the local-mods ledger, not vendored code). No other `ragflow/` changes. Redact any
  key material seen in diffs.
- Docs prose English-only. No git commits. Unit tests only — no live stack, no docker.
- After lanes land: `.venv/bin/python -m pytest tests extensions/memory
  extensions/custom_services/langchain_agent -q -m "not e2e"` + `ruff check extensions tests
  scripts`; then resolve 4 issue files (ARCH-01/TESTING-01/PM-04/ARCH-02), update the
  umbrella (USER-01, REL-04, REL-05), indexes, changelog, HANDOFF.

## Execution Log

- [x] Plan opened; lanes F–L dispatched (7 parallel dev-worker agents).
- [x] Lane results integrated; suites + ruff green — all seven lanes landed. F: resources +
      package data, wheel-verified 8 sql (TDD 8 tests; also fixed USER-04 as a side effect).
      G: 7 scenarios assert (throwaway dead-fleet proof genuinely FAILED, then deleted).
      H: per-file ledger, diffs credential-free. I: layout rewritten, every path verified;
      residual contradictions handed to the umbrella. J: bootstrap docs from code truth;
      lead fixed the README_zh mirror line at integration. K: TDD 3 tests (cap=3 gate fake);
      caught a missing `global` in `_index_release` via the red phase. L: TDD 5 tests;
      `MemoryRepo.dispose()` already existed, no repo.py close needed; httpx sync client has
      no `aclose` — duck-typed fallback.
- [x] Records closed (issues ×4 resolved, umbrella updated, changelog, HANDOFF).

## Outcome (Done 2026-10-03)

All seven Wave 2 findings fixed: ARCH-01, TESTING-01, PM-04, ARCH-02 (High) + USER-01,
REL-04, REL-05 (Medium). Integration: **837 passed, 4 skipped** across
`tests extensions/memory extensions/custom_services/langchain_agent -m "not e2e"`;
`ruff check extensions tests scripts` clean (0.16.9); zero commits; `ragflow/` change
confined to the authorized `UPSTREAM.md` ledger. Changelog:
[`../changelogs/2026-10-03-review-wave2-fixes.md`](../changelogs/2026-10-03-review-wave2-fixes.md).
Next: Wave 3 (hygiene sweep + Wave-2 residuals in the umbrella) per the remediation plan.
