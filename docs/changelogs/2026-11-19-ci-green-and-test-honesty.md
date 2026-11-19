# 2026-11-19 Local gate and honest gates (rescue Phase 1, 0.1.2)

Phase 1 of the [release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([phase file](../plans/2026-11-19-release-rescue/phase-1-ci-honest-gates.md)), on branch
`rescue/2026-11-19`. Hosted CI is retired (owner decision 4): `bash scripts/gate_local.sh` is
the one gate, DB-backed tests can no longer skip silently inside it, the dead Workbench console
and dead hardening code are gone, the shipped platform image builds on a fresh clone, and the
status docs stop quoting stale counts. The phase exit passed on 2026-11-20 ([exit record](2026-11-20-rescue-p1.md)); the owner boxes of the release gate record stay open.

## What changed

| Task | Commit | Findings closed | Summary |
| --- | --- | --- | --- |
| P1-2 | `375c54a` | CRIT-07 | Every run reports DB-gated skips; `AGENTS_MEMORY_REQUIRE_DB=1` fails on any of them and exits 4 without a QA DSN. |
| P1-1 | `b089534` | INTE-01, UI-U-01, FULL-04 (Workbench part) | The unreachable Workbench tool console is deleted; docs and tests describe the workspace chooser only. |
| P1-2b | `71c1954` | none (owner decision 4) | `scripts/gate_local.sh` replaces the three GitHub checks: ruff, tracked secret scan, collection, unit run with the coverage floor, real-Postgres memory gates, platform DB and e2e suites, Workbench JS check, image build. |
| P1-3 | `24c1f0d` | PROJ-04, TEST-03, FEAT-04 (a, b) | `test_server.py` split under 500 lines; Postgres tests for workspace selection, annotations and migration 0010. |
| P1-5 | `f95d032` | CODE-06 | Dead error mappings and the unwired `unified_cache.py` deleted; platform error text in English; coverage floor re-ratcheted. |
| P1-4 | `9a98099` | TEST-10 | `Dockerfile.platform` builds the RAGFlow web UI in a node stage, so a fresh clone builds the image; the gate builds it. |
| P1-6 | `29fca66` | PROJ-02, TEST-01, CODE-11, PROJ-09, PROJ-10 | `.github/workflows/` removed; CLAUDE.md, AGENTS.md, HANDOFF, component-status and the plans board tell the current truth; test roots and the local gate documented in [testing-and-development](../architecture/testing-and-development.md#local-gate); CONTRIBUTING gains "Releases"; the [release gate record](../plans/2026-11-17-github-refresh.md#release-gate-record) exists. |

**Coverage floor:** `COV_FLOOR` defaults to 62 in `scripts/gate_local.sh` (unit `TOTAL` measured
64% on 2026-11-20 in P1-5, minus 2). The exit run below measured 64%.

## Gate summary

Full `bash scripts/gate_local.sh` (no flags) at the Phase 1 exit, on `f4535eb` (the phase
code head, after the two exit fixes), with the main QA database
exported (the external-DSN path). Log path shortened.

```text
== gate_local summary ==
commit: f4535eb5597c118732ee3bd414d965969af78425 dirty=no
mode: full
ruff: PASS
secrets: PASS
collect: PASS
unit: PASS 597 passed, 594 skipped, 24 deselected, 20 warnings in 11.69s
memory-gates: PASS 660 passed, 17 warnings in 30.13s
platform-db: PASS 516 passed, 15 skipped, 24 deselected, 20 warnings in 15.77s
e2e: PASS 11 passed, 1 skipped, 1203 deselected, 17 warnings in 2.67s
js: PASS 1 files
image: PASS
result: PASS
logs: $TMPDIR/gate_local.f4535eb5597c
== end gate_local summary ==
```

Other evidence from the same run: 1214 tests collected; the unit log prints
`agents_memory: 579 DB-backed test(s) skipped`, as expected without a DSN; the memory-gates,
platform-db and e2e logs have no DB-skip line. The earlier run on `9a98099` failed `secrets`
(plan-text literals) and `image` (host Compose 2.15.1); both causes are fixed or worked around
as recorded in the [exit record](2026-11-20-rescue-p1.md).

## Open items

- **Owner.** Tick key rotation or waiver, visibility, workflows removed and approval in the
  [release gate record](../plans/2026-11-17-github-refresh.md#release-gate-record) before
  0.1.2 is tagged. Phase 1 pushed nothing, so the "no workflow ran" check
  (`gh run list -b <branch> -L 1`) is pending until a push.

## Deviations

- P1-6 also rewrites `.github/README.md` (it indexed the deleted `workflows/` folder),
  `docs/architecture/repository-layout.md` (it listed `ci.yml`) and the CI mentions in other
  `component-status.md` rows, so no status doc points at the deleted workflow.
- `AGENTS.md` had no copied testpaths block; it gains the test-roots pointer and the gate line.
- The gate summary is from the code head, not from this docs commit, as in Phase 0: pasting
  the block changes the commit it would describe.
