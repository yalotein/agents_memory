# 30 — Completeness critic

Method: read all reviewer output; independently re-verified every verifier
verdict statically (file reads, greps, `git diff`) and probed the surfaces the
swarm named but never cross-checked (README/README_zh parity, component-status
matrix internals, CLAUDE.md/AGENTS.md guidance, migrate.py, demo_agent
Dockerfile, ragflow diff). No stack was stood up.

## 1. The dimension that was not actually covered

No brief was dropped — all ten were executed with real evidence. The genuine
gap is a dimension **no brief assigned: performance/scale**. Not one reviewer
measured latency, throughput, or behavior under a seeded dataset. The only
benchmark in the tree (`extensions/testing/test_vector_benchmark.py`) is a
permanent skip (TESTING-03). The natural owner, reliability-ops, audited
unbounded *structures* but produced zero load numbers; its "docker-compose
restart policy" dimension is listed as covered with no finding and no analysis
(`restart: unless-stopped` on all 5 services — noted, never assessed). Two
within-brief checks were also superficial: fullstack's
"packaging-and-build-context" measured the context but never opened the fleet
Dockerfile (CRITIC-04), and no reviewer read the 0005–0008 migration SQL as
code — SEC-03 found one trigger-message drift, but trigger/backfill logic
correctness was never reviewed.

## 2. The README/docs contradiction nobody filed

Four, all in the repo's own trust-anchor layer:

- **README_zh still ships RAGFlow v0.21.1** at README_zh.md:11 (badge) and
  README_zh.md:61 (comparison table) while README.md:11/:65 say v0.27.2 and
  the tree synced 2026-09-26. PM-03 filed the identical staleness only in
  NOTICE:13/23. (CRITIC-01)
- **The ground-truth drift ledger contains a false item**:
  component-status.md:78-79 claims testing-and-development.md:118 "cites a
  `QUICK_START.md` that **does not exist** — meta-drift", but
  docs/plans/QUICK_START.md exists (marked "superseded") and is cited at
  testing-and-development.md:143. The doc whose authority rests on
  re-verified precision misinforms in its own ledger. (CRITIC-02)
- **component-status test counts are mutually inconsistent** and match no
  measured run: line 41 "`pytest extensions/memory` 542 passed", line 48
  "Suite 484 (extensions) / 658 (incl. `tests/`)", line 32 "suites 610 + 211
  passed" vs plans/README.md:71 "547 + 222 + 283" and the testing reviewer's
  measured 283 passed/14 skipped/6 deselected. (CRITIC-03)
- **README Tests section and CLAUDE.md misdescribe the default test run**:
  README.md:231 advertises `pytest  # unit + gate tests` and CLAUDE.md:92
  claims `testpaths = ["tests", "extensions/testing"]` — the actual
  pyproject.toml:177-183 has three entries, and bare `pytest` silently omits
  the 547-test memory suite (the security floor). (CRITIC-08)

## 3. The score that disagrees with its own findings

**testing at 7.5.** Its own two structural findings: TESTING-01 — proven live,
"7 passed" against a dead fleet, a gate where "every A2A regression ships
silently"; TESTING-02 — measured forensics that the 27% floor's denominator is
60% test files. The reviewer's own verdict: "Two structural repairs are needed
**before the numbers can be trusted**." A 7.5 cannot coexist with a proven
fake-green gate plus a miscalibrated ratchet; fullstack scored 6.8 with one
reproduced High and one-line fixes. Runner-up: **architect 8.1** — the swarm's
highest score carrying 2 Highs that the same review calls golden-rule
violations. Inverse check: feature-implementation's 8.0 with zero Highs is
generous given FEAT-01 (permanent self-DoS) and FEAT-02 (the product's only
fabricated success). PM 6.4, user 6.5, security 7.8 are consistent with their
findings.

## 4. The verdict that disagrees with a measurement

All CONFIRMEDs survived re-checks: ARCH-01 (0 `.sql` in the wheel; no
MANIFEST.in, no package-data — the "no pending migrations" exit-0 path is
real), PM-04 (exactly 8 files, +190/−18, plus untracked
`ragflow/deepdoc/parser/mineru_online.py`), TESTING-01 (test functions return
booleans; pytest ignores them), SEC-01 (`DEFAULT_HOST = "0.0.0.0"`).

The disagreement is **PM-02's downgrade to Medium**. Its failure is
deterministic and measured-class — a zh-first user on the documented
"Python ≥ 3.11" floor (README_zh.md:124-125, CONTRIBUTING.md:18,53) hard-fails
at the first `pip install` — the same stranger-dead-end class the swarm rated
High elsewhere. The USER-01 and PM-03 downgrades, by contrast, are consistent
with the swarm's calibration.

## New findings

| ID | Severity | File:line | Finding |
|---|---|---|---|
| CRITIC-01 | Medium | `README_zh.md:11` | Chinese front door still advertises RAGFlow v0.21.1 in badge and comparison table. Fix: bump both lines with PM-03's NOTICE fix. |
| CRITIC-02 | Medium | `docs/architecture/component-status.md:78` | Drift item 2 asserts QUICK_START.md "does not exist"; it exists (superseded). Fix: correct the ledger + the :143 row. |
| CRITIC-03 | Low | `docs/architecture/component-status.md:41` | Three mutually inconsistent suite counts. Fix: regenerate from CI, date-stamp, drop weekly-changing counts. |
| CRITIC-04 | Low | `extensions/testing/demo_agent/Dockerfile:4` | Hard-gated fleet image: unpinned base, root user, Chinese comments. Fix: pin digest, add USER, translate. |
| CRITIC-05 | Medium | `tests/test_real_a2a.py:388` | Error-handling scenario records success unconditionally — even the direct-run path lies. Fix: `record_result("error_handling", not result['success'] and not result2['success'], …)`. |
| CRITIC-06 | Low | `scripts/ci/provision_test_db.sql:15` | No operator-grade schema/role provisioning path; CI-only script disclaims live use. Fix: promote `scripts/provision_schema.sql` + name it in README tier b. |
| CRITIC-07 | Low | `extensions/memory/repo.py:952` | No latency contract/benchmark for the advertised recall path. Direction: seed a 100k-event fixture, pin a p95 budget. First check: ask lead whether M9 gate timing can be the baseline. |
| CRITIC-08 | Low | `README.md:231` | Documented test entry omits the 547-test memory suite; CLAUDE.md:92 testpaths list wrong (2 vs actual 3). Fix: document `run_memory_gates.sh` / `pytest extensions/memory`; sync CLAUDE.md from pyproject. |

## What this review could not cover

This pass was static plus targeted reads: no Postgres, RAGFlow, or MCP stack
was stood up, so every DB-dependent claim rests on the original reviewers'
live evidence (the compose rc=15, the dead-fleet 7/7, the ConnectError probe)
rather than re-execution; the vendored ragflow/ tree was out of charter, so
the correctness of the 8 uncommitted local modifications (PM-04) is
unassessed; the 73-finding git-history secret scan was too slow to re-run and
is taken as documented (the OpenRouter rotation remains an act of faith in the
record); no concurrency or failure-injection testing was possible (the
migrate-run race, `ensure_dataset` single-flight under contention, breaker
behavior under partial RAGFlow failure); and no performance measurement exists
to check against (CRITIC-07). Finally, the product is an uncommitted working
tree — every line number above is valid today and drifts the moment anyone
edits, which is itself PM-01's point.
