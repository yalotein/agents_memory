# 2026-11-20 Release rescue 0.2.1 closure (Phase 7)

Phase 7 of the [release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([phase file](../plans/2026-11-19-release-rescue/phase-7-structure-docs.md)) closes the 0.2.x
rescue on `rescue/2026-11-19`: phases 0-7 shipped 0.1.1 to 0.2.1. The 0.3.0 overhaul (phases
8-13) is next. This entry holds what Phase 7 changed, links to every earlier phase record, and
the 0.2.1 evidence.

## What changed in Phase 7

| Task | Commit | Change |
|---|---|---|
| P7-1 | `519d8d6` | deleted the `extensions/a2a/` placeholder package and `extensions/claude-code-skills/auto_commit.py` (with its test); moved `ragflow_qa_support.py` to `tests/_support/`; split `scripts/security/scan_secrets.py` into the scanner and `scan_secrets_rules.py`; added the 500-line size guard `tests/test_repository_layout.py` (CI harness exceptions listed with line ceilings); closed the [modularity record](../issues/2026-10-03-modularity-target-structures.md) (CQ-03, CODE-04, PROJ-12) |
| P7-2 | `71c0bb3` | [`tool-surface-parity.md`](../architecture/tool-surface-parity.md) generated from the verb registry by `render_parity_matrix()` and pinned by `tests/test_surface_parity.py` (`AM_WRITE_PARITY_DOC=1` rewrites it); `tests/test_docs_cli_examples.py` parses every documented `am` example and checks every backticked tool name against the registry; old tool names swept from the usage docs |
| P7-3 | this commit | the 0.3.0 [alias-removal ticket](../issues/2026-11-20-remove-0.2-aliases.md), this closure entry, the boards and [HANDOFF](../HANDOFF.md) |

No product code changed in P7-3.

## Earlier phases

- Phase 0 (0.1.1): [Rescue Phase 0 closed](2026-11-20-rescue-p0.md), operator notes in the [gateway deny-by-default hotfix](2026-11-19-gateway-deny-by-default.md).
- Phase 1 (0.1.2): [Rescue Phase 1 closed](2026-11-20-rescue-p1.md), changelog [local gate and honest gates](2026-11-19-ci-green-and-test-honesty.md).
- Phase 2 (internal): [Rescue Phase 2 closed](2026-11-20-rescue-p2.md).
- Phase 3 (0.1.3): [Rescue Phase 3 closed](2026-11-20-rescue-p3.md), changelog [0.1.3 domain and data](2026-11-20-0.1.3-domain-data.md).
- Phase 4 (0.2.0-rc1): [Rescue Phase 4 closed](2026-11-20-rescue-p4.md), changelog [interface v1 with aliases](2026-11-20-interface-v1-rc1.md).
- Phase 5 (0.2.0-rc2): [Rescue Phase 5 closed](2026-11-20-rescue-p5.md), changelog [human surfaces](2026-11-20-human-surfaces.md).
- Phase 6 (0.2.0): [Rescue Phase 6 closed](2026-11-20-rescue-p6.md), changelog [interface contract 0.2.0](2026-11-20-interface-contract-0.2.0.md).

## What comes next (0.3.0)

The ids once marked deferred (SECU-10, ARCH-02, ARCH-09, the FEAT-07 viewer remainder and the
CODE-10 rename) are scheduled, not deferred, so no deferral issues are filed (owner decision 8,
replaced):

| Phase | Release | Scope | Carries |
|---|---|---|---|
| [P8](../plans/2026-11-19-release-rescue/phase-8-live-acceptance.md) | 0.2.2 | live acceptance suite as the release oracle | O5-F1 to O5-F16 |
| [P9](../plans/2026-11-19-release-rescue/phase-9-viewer-annotations.md) | 0.2.3 | viewer annotations | FEAT-07 remainder (P9-6) |
| [P10](../plans/2026-11-19-release-rescue/phase-10-workspace-tenants.md) | 0.3.0-rc1 | workspace tenants | ARCH-02 (P10-12) |
| [P11](../plans/2026-11-19-release-rescue/phase-11-workspace-datasets.md) | 0.3.0-rc2 | workspace datasets | ARCH-09 (P11-5) |
| [P12](../plans/2026-11-19-release-rescue/phase-12-rls.md) | 0.3.0-rc3 | row-level security | SECU-10 (P12-7) |
| [P13](../plans/2026-11-19-release-rescue/phase-13-release-0.3.0.md) | 0.3.0 | alias removal and 0.3.0 | the [alias ticket](../issues/2026-11-20-remove-0.2-aliases.md) (P13-1, P13-2), CODE-10 (P13-3) |

## Evidence

Run on the loopback QA database `agents_memory_qa_3` with
`AGENTS_MEMORY_REQUIRE_DB=1`.

**SUITE:**

- `.venv/bin/ruff check .`: `All checks passed!`
- `pytest -q -m "not e2e"`: 1647 passed, 34 skipped, 11 deselected, 0 failed. Every skip is an
  environment opt-in: RAGFlow QA opt-in 13, GNU coreutils runbook 12, owner DSN for the
  provisioning test 4, browser suite 2, psycopg2 2, A2A fleet keys 1. A first run had one
  failure, `extensions/testing/test_apikey.py::test_compare_secret_timing_independent_of_match_position`,
  a statistical timing test, while the machine was loaded; it passed 3 of 3 alone and the
  whole rerun above passed.
- `scripts/ci/run_memory_gates.sh`: 828 passed (the gate's `memory-gates` step below).

**Phase 7 exit check:**

| # | Command | Result |
|---|---|---|
| 1 | `pytest -q tests/test_repository_layout.py tests/test_docs_cli_examples.py tests/test_surface_parity.py` | 39 passed, 0 failed, 0 skipped |
| 2 | `AM_WRITE_PARITY_DOC=1 pytest -q tests/test_surface_parity.py && git diff --exit-code docs/architecture/tool-surface-parity.md` | 6 passed; no diff, exit 0 |
| 3 | `grep -n -i 'status:.*open' docs/issues/2026-10-03-modularity-target-structures.md` | no output, exit 1 |
| 4 | `ls docs/issues/*remove-0.2-aliases*.md && grep -c remove-0.2-aliases docs/issues/README.md` | `docs/issues/2026-11-20-remove-0.2-aliases.md`, then `1` |
| 5 | `test ! -e extensions/a2a && test ! -e ragflow_qa_support.py && echo ok` | `ok` |

**Full gate** (`bash scripts/gate_local.sh`, no flags) on `71c0bb3`, the Phase 7 code head. The
P7-3 commit after it changes docs only.

```text
commit: 71c0bb30920093a98fe94122c6c2995ee4bd0716 dirty=no
mode: full
ruff: PASS
secrets: PASS
collect: PASS
unit: PASS 811 passed, 857 skipped, 24 deselected, 17 warnings in 33.23s
memory-gates: PASS 828 passed, 17 warnings in 42.17s
platform-db: PASS 804 passed, 17 skipped, 24 deselected, 17 warnings in 98.37s (0:01:38)
e2e: PASS 11 passed, 3 skipped, 1678 deselected, 17 warnings in 4.22s
js: PASS 13 files
image: PASS
result: PASS
```

## Open items

- **Owner:** rotate the RAGFlow service API key on every host that ran `0e8de3a` before
  deploying (P0-10, owner decision 2); not completed or waived yet.
- **Owner:** tick the `### 0.1.2` and `### 0.2.0` blocks of the
  [release gate record](../plans/2026-11-17-github-refresh.md#release-gate-record), publish the
  `demo-2026-11-17` release and push the local tags.
- **Phase exit:** done. The exit run re-ran exit checks 1-5 and SUITE on the main QA database,
  added review fixes `e74c869` and `d98ad4c` and the version bump `2bf7366`, and ran the full
  gate on the phase head; `v0.2.1` is tagged locally. Evidence:
  [Rescue Phase 7 closed](2026-11-20-rescue-p7.md).

**Full gate on the phase head** (`2bf7366`):

```text
commit: 2bf7366bd668e45c60591e76c213555c4ba14c7a dirty=no
mode: full
ruff: PASS
secrets: PASS
collect: PASS
unit: PASS 811 passed, 858 skipped, 24 deselected, 17 warnings in 30.53s
memory-gates: PASS 828 passed, 17 warnings in 34.61s
platform-db: PASS 805 passed, 17 skipped, 24 deselected, 17 warnings in 87.33s (0:01:27)
e2e: PASS 11 passed, 3 skipped, 1679 deselected, 17 warnings in 3.21s
js: PASS 13 files
image: PASS
result: PASS
```
