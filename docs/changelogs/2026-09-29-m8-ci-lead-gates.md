# M8: persist the live lead gates into `scripts/ci/`

**Date:** 2026-09-29
**Plan:** [2026-09-28-team-shared-memory-followups.md](../plans/2026-09-28-team-shared-memory-followups.md) (M8)

## What changed

Ported the three ad-hoc `/tmp` lead-gate scripts into first-class, CI-friendly
tools under `scripts/ci/`, alongside the stdio smoke:

- `scripts/ci/gate_team_shared_reads.py` (was `/tmp/m2_gate.py`) — the M2 live
  matrix: two-member team shared reads, personal-scope isolation, author-only
  `forget`, audited owner override, live RAGFlow projection/purge, removed
  member -> NOT_FOUND. 21 checks.
- `scripts/ci/gate_team_corpus.py` (was `/tmp/m3_gate.py`) — the M3 live
  matrix: `list_my_teams` roles, cross-member team corpus upload -> parse ->
  search/list, foreign `dataset_id` -> NOT_FOUND, CLI `--team` keyring, removed
  member corpus revocation. 14 checks.
- `scripts/ci/gate_four_surface_matrix.py` (was `/tmp/m4_gate.py`) — the M4
  four-surface matrix: live HTTP `/provision-key` (200/404/403), the real stdio
  two-key smoke pass, CLI teams/keyring verbs, SKILL.md two-key documentation.
  17 checks; drives `scripts/ci/smoke_live_stdio.py` as a subprocess.

Port deltas versus the `/tmp` originals:

- **No hardcoded paths** — repo root derived from `Path(__file__).resolve()`
  (`parents[2]`); interpreter is `sys.executable` (the gates run under
  `.venv/bin/python`).
- **SKIP semantics** — each gate probes `AGENTS_MEMORY_DSN` (env only), the
  0005 teams schema, `RAGFLOW_API_KEY`, and RAGFlow reachability before
  running; anything missing prints one `SKIP: <reason>` line and exits 0. The
  M2 original's "RAGFLOW_API_KEY present" FAIL branch is replaced by this
  whole-gate SKIP.
- **FK-safe cleanup extended past 0006** — every cleanup path now deletes
  `memberships` first (its DELETE fires the 0006 audit trigger, writing NEW
  `membership_events` backstop rows), sweeps `membership_events` by tenant
  AFTER memberships and BEFORE `teams`, and sweeps `team_invites` /
  `team_policies` guarded by `to_regclass(...)` so the gates run whether or
  not 0007/0008 are applied. The residue check now also asserts
  `membership_events = 0` (check names unchanged).
- **Machine-readable output** — each gate prints `<name> RESIDUE: {json}`
  (either way) and a final `GATE REPORT: {json}` line with per-check results;
  the human `PASS/FAIL` lines and non-zero-on-failure contract are unchanged.
- **Call-site fix for the concurrent `--removed-by` change** — the
  `am teams remove-member` verb now requires `--removed-by <name>` (written by
  the concurrent M2 stream for the 0006 audit actor); both gates pass
  `--removed-by <owner>` so the removal semantics the original gates asserted
  are preserved. No check matrix changed.
- Temp keyrings/agent logs use `tempfile` instead of fixed `/tmp` paths.

Docs: new section in [`usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md#team-shared-memory-live-lead-gates-m2m3m4)
(what each gate proves, run command, SKIP semantics, residue convention);
index rows in [`usage/README.md`](../usage/README.md),
[`architecture/testing-and-development.md`](../architecture/testing-and-development.md)
(dev scripts table), and [`scripts/ci/README.md`](../../scripts/ci/README.md).

## Evidence

Live runs against the loopback stack (throwaway parse-queue waits included),
`RAGFLOW_API_KEY` minted from the RAGFlow `api_token` table:

- `gate_team_shared_reads.py` — **21/21 passed**, exit 0,
  `RESIDUE {"keys": 0, "membership_events": 0, "ragflow_datasets_left": 0, "teams": 0}`.
- `gate_team_corpus.py` — **14/14 passed**, exit 0,
  `RESIDUE {"keys": 0, "membership_events": 0, "ragflow_datasets_left": 0, "teams": 0}`.
- `gate_four_surface_matrix.py` — **17/17 passed**, exit 0,
  `RESIDUE {"keys": 0, "membership_events": 0, "teams": 0}` (the stdio smoke's
  own `TWO-KEY RESIDUE` was also all-zero, `ragflow_dataset` deleted).
- SKIP path: `env -u AGENTS_MEMORY_DSN .venv/bin/python scripts/ci/gate_team_shared_reads.py`
  → `SKIP: AGENTS_MEMORY_DSN is not set (source scripts/secrets.sh first)`, exit 0.
- `.venv/bin/ruff check scripts/ci` → clean.

## Notes / follow-ups

- First M2/M3 live attempt failed exactly one/two checks ("removed member … ->
  NOT_FOUND") because the concurrent M2 stream's `remove-member` verb now
  requires `--removed-by`; fixed at the gate call sites (owner performs the
  removal) and re-run green. The M4 matrix never calls `remove-member` and
  passed on the first attempt.
- The gates are env-first on purpose: unlike the smoke's `secrets.env`
  fallback, an unset `AGENTS_MEMORY_DSN` SKIPs even when `secrets.env` exists,
  so the SKIP path is deterministic under `env -u`.
