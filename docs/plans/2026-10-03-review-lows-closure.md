# 2026-10-03 — Review-lows closure: disposition all 17 open 2026-09-29 issues

**Created:** 2026-10-03 · **Status:** complete (2026-10-03, W4 closeout) · **Owner:** technical-lead + dev-worker (goal mode)

## Scope

The 17 still-open low findings filed by the 2026-09-29 review-lows audit
(lane C of [`2026-09-29-close-all-open-issues.md`](2026-09-29-close-all-open-issues.md)).
Each gets exactly one end state: **RESOLVED** (code + tests + live evidence) or
**WON'T-DO** (reasoned, recorded). Owner-gated items get an explicit checklist
and stay flagged.

## Waves

- [x] W1 — triage (swarm, read-only): per issue read the issue doc + referenced
      code; return disposition proposal (fix-now / won't-do / owner-gated),
      effort estimate, and exact touch points. **Done 2026-10-03: all 17
      still-valid (2 partially), all fix-now; owner-gated carve-outs: OTel
      exporter, XFF trust, Pigsty public-table drop (owner notes only).**
- [x] W2 — fix lanes (parallel, file-ownership partitioned):
      A scripts (#5+#8+#16) · B a2a fleet (#1+#2+#3) · C1 mcp-visibility (#11)
      · C2 cli-login (#7) · D1 cache/app facades (#10) · D2 rate-limit (#15)
      · E docs-only (#4+#9+#13+#14+#12) · F ci+hygiene (#6+#17).
      Shared files (component-status.md, issues README, changelogs, HANDOFF)
      reserved for W4 closeout. **Done 2026-10-03: all 8 lanes green.**
- [x] W3 — fix wave B: anything touching shared modules, sequenced alone.
      **Vacuous — the ownership partition held; no shared-module collisions
      materialized.**
- [x] W4 — closeout: issue banners (per lane), issues README 17 rows, dated
      changelog + index, component-status rows (A2A fleet/registry,
      provisioning, orphan SQL, packaging/hygiene, hardening), stale
      `a2a/skills.py` references swept (overview/team-shared-memory/
      repository-layout), CLAUDE.md port comment, `secrets.sh` placeholder
      list (+`A2A_FLEET_PG_PASSWORD`), HANDOFF, plans README row, this plan's
      log + checkboxes, final sweep.

## Issue list (17)

| # | Issue | Disposition | Evidence |
|---|-------|-------------|----------|
| 1 | a2a-can-call-dead-config | RESOLVED (lane B) | dead keys deleted; ACL documented inbound-only |
| 2 | a2a-skills-registry-placeholder | RESOLVED (lane B) | registry deleted; contract at `extensions/testing/a2a_skills_contract.py` |
| 3 | a2a-test-fleet-network-posture | RESOLVED (lane B) | loopback binds; `A2A_FLEET_PG_PASSWORD`; compose config verified |
| 4 | agents-claude-drift-insurance | RESOLVED (lane E) | gstack single-sourced; `stop_all.sh` bullet corrected |
| 5 | chat-client-session-persistence | RESOLVED (lane A) | `--session-id`/`--new-session` + 0600 store; 9 tests |
| 6 | ci-compose-build-advisory | RESOLVED (lane F) | hard gate, all 3 images; Dockerfile build green locally |
| 7 | cli-login-double-provision | RESOLVED (lane C2) | single provision with host/label; 2 tests |
| 8 | e2e-fleet-placeholder-keys | RESOLVED (lane A) | skip-with-reason guard + fail-fast exit 2 |
| 9 | git-lfs-media-policy | RESOLVED (lane E) | media-not-tracked policy in CONTRIBUTING.md |
| 10 | hardening-module-facade-gaps | RESOLVED (lane D1) | failure recording + typed holders; L3/OTel carve-outs recorded |
| 11 | mcp-env-key-fallback-visibility | RESOLVED (lane C1) | stderr source line; 3 tests + stdio probe |
| 12 | orphan-sql-artifacts | RESOLVED (lane E) | both scripts deleted; Pigsty drop = owner note |
| 13 | plan-docs-machine-reality | RESOLVED (lane E) | banners on both plan docs |
| 14 | platform-half-governance | RESOLVED (lane E) | per-plane `provisioned` documented + pinned by tests |
| 15 | rate-limit-circuit-breaker-scope | RESOLVED (lane D2) | per-route breakers + bounds; 7 tests; XFF owner-gated |
| 16 | scripts-language-and-hygiene | RESOLVED (lane A) | English scripts; import-safe; README taxonomy |
| 17 | test-suite-hygiene | RESOLVED (lane F) | filterwarnings 66→5; wheel exclusion; 27% coverage floor |

## Execution log

- 2026-10-03 · goal created; plan written; triage swarm dispatched (W1).
- 2026-10-03 · **W1 done.** 17/17 triaged still-valid (2 partially: hardening
  had 4/7 sub-claims already fixed since filing; platform-half's headline was
  stale with a docs-sync residual). All dispositioned fix-now; carve-outs:
  OTel exporter, XFF trust, Pigsty public-table drop (owner-gated records).
- 2026-10-03 · **W2 done.** All 8 lanes reported green with TDD evidence.
  Notable lane findings: F proved pyproject-only mechanisms cannot exclude
  `.py` test modules from the wheel (fixed via a minimal `setup.py` build_py
  override — flagged for lead review, kept); D1 found literal module-globals
  would break the DSN-reset test seam and kept function-object storage with
  typed `vars()` access (same seam, ignores dropped); C2 observed a transient
  `test_server_keyring.py` flake mid-wave that did not reproduce afterwards
  (13+ full-suite runs green) — noted for the watch list.
- 2026-10-03 · **W4 closeout done.** Post-settle verification:
  `pytest tests` 222 passed/4 skipped · `pytest extensions/memory` 547 passed
  · `pytest -q -m "not e2e"` 283 passed/14 skipped · coverage gate 27.05% ≥
  27 floor · `ruff check extensions tests scripts setup.py` clean (0.16.9).
  Component-status rows updated (A2A package/registry/fleet, provisioning,
  packaging/hygiene, hardening); stale `a2a/skills.py` references swept from
  overview/team-shared-memory/repository-layout; CLAUDE.md loopback comment;
  `secrets.sh` placeholder list gained `A2A_FLEET_PG_PASSWORD`; issues README
  17 rows marked RESOLVED; changelog
  [`../changelogs/2026-10-03-review-lows-closure.md`](../changelogs/2026-10-03-review-lows-closure.md);
  HANDOFF refreshed. Zero residue, zero commits (HEAD `a859ed4`).
