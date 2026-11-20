# 2026-10-03 — Umbrella — multirole review Medium/Low follow-ups

## Status: OPEN

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md). The
register (`01-findings-register.md`) holds 106 findings (98 from the 10 role/dimension reviewers +
8 from the completeness critic). The 1 Critical and 7 CONFIRMED Highs each have their own dated
issue file — **all 7 Highs RESOLVED (Waves 1–2)**; the Critical (PM-01) stays owner-gated. This
umbrella tracks everything else so no finding is silently dropped.

## Resolved (Waves 1–3, all 2026-10-03)

- **PM-02** (Wave 1, lanes A+B) — Python floor swept to `>=3.13` across 6 live surfaces.
- **PM-03 / CRITIC-01** (Wave 1, lane B) — v0.21.1 → v0.27.2 in NOTICE + README_zh.
- **CRITIC-05** (Wave 1, lane E) — `test_real_a2a.py` error-handling verdict is real.
- **USER-01** (Wave 2, lane J) — bootstrap docs mint keys (`am keys mint --local --identity`);
  `am login` demoted; seeded-demo-key claim deleted (incl. README_zh mirror).
- **REL-04** (Wave 2, lane K) — index-projection queue bounded (drop-and-count,
  `AGENTS_MEMORY_INDEX_QUEUE_CAP`).
- **REL-05** (Wave 2, lane L) — lifespan/atexit disposal of engine/repo/httpx clients.
- **REL-02** (Wave 3, lane N) — circuit breakers keyed by route template (`/teams/{team_id}`),
  bounded LRU table (`_MAX_ROUTE_BREAKERS = 1_000`).
- **TESTING-02** (Wave 3, lane M) — coverage denominator is product code only
  (27.76% → 48.35% measured; floor 27 → 46).
- **TESTING-03** (Wave 3, lane M) — 9 dead structural skips deleted
  (`test_vector_benchmark.py` 651→308 lines; `test_a2a_integration.py` removed).
- **TESTING-05** (Wave 3, lane M) — CI e2e selection is mark-based (`-m e2e`), no hard-coded
  file; every e2e test lands in exactly one job.
- **CQ-01 / CQ-02** (Wave 3, lane Q) — `_auth_envelope` single-sourced (`envelope.py`); engine
  factory single-sourced (`db.py`); schema literals gone from app.py/cli.py.
- **CRITIC-02 / -03** (Wave 3, lane P) — component-status drift ledger corrected; suite counts
  replaced by one date-stamped measured set.
- **CRITIC-04** (Wave 3, lane O) — fleet Dockerfile: base pinned by digest, non-root `USER app`,
  English comments.
- **CRITIC-06** (Wave 3, lane P) — `scripts/provision_schema.sql` created as the operator-grade
  provisioning path and named in README tier b (the register's path was wrong — the file did
  not exist; it was created from the verified CI twin).
- **CRITIC-08** (Wave 3, lane P) — README Tests section + CLAUDE.md testpaths synced to
  pyproject; memory-suite invocation documented.
- **USER-02** (Wave 3, lane S) — smoke script keys off `AGENTS_MEMORY_API_KEY` (DEMO_KEY kept
  as legacy fallback because `gate_four_surface_matrix.py` still seeds it — see residuals).
- **USER-07** (Wave 3, lane S) — runbook anchor fixed (GitHub-slug verified).
- Wave-2 residuals closed in Wave 3: index-projection stats surface (MCP tool
  `index_projection_stats`, #21, lane Q); component-status contradictions + AGENTS.md a2a line
  (lane P); `AGENT_TRUSTED_PROXIES` documented in `secrets.env.example` + usage docs (lane S).

## Still open

- **CQ-03** — modularity target structures for the six files >870 lines: **RECORDED** in
  [`2026-10-03-modularity-target-structures.md`](2026-10-03-modularity-target-structures.md)
  (target module layouts + bounded fix prompts); **SCHEDULED** as the next engineering plan
  on the owner's go (Wave 4 ruling, 2026-10-03).

## Wave 4 owner decisions — ALL RULED 2026-10-03

Ruled by the owner and recorded in
[`../changelogs/2026-10-03-wave4-owner-rulings.md`](../changelogs/2026-10-03-wave4-owner-rulings.md):

- **SEC-04/REL-12** — retention = operator-scheduled daily job (no in-app scheduler for the
  pilot); secret rotation = documented runbook. Both in
  [`../usage/operations.md`](../usage/operations.md).
- **AI-05/AI-06** — untrusted-content contract adopted (retrieved text is data, never
  instructions; provenance metadata already live). Normative text in
  `docs/architecture/team-shared-memory.md` §11 + `SKILL.md` guidance.
- **CRITIC-07** — performance budgets declared out of scope for the pilot; harness retained;
  revisit before GA.
- **PM-01** — RESOLVED separately (commit `782eac1` + push, 2026-10-03).

## Small residuals recorded from Wave 3 lanes (non-blocking)

- `repo.py` still builds its own engine inside `from_url` (already parameterizes `SCHEMA`;
  parity pinned by `test_db.py::test_schema_is_single_sourced`) — a future repo-owner lane can
  adopt `db.create_engine`.
- ~~`gate_four_surface_matrix.py:242` still seeds the smoke subprocess with
  `AGENTS_MEMORY_DEMO_KEY`; rekey it to `AGENTS_MEMORY_API_KEY` when the gate is next touched.~~
  **Closed 2026-11-20:** the gate was deleted in 0.2.2 (rescue P8-13, `814dd34`); its proofs live
  in `scripts/acceptance/`.
- Fleet bind-mounted config (`./config:/app/config:ro`) must be world-readable for uid 10001
  after the non-root Dockerfile change (default umasks satisfy this).
- Pre-existing `RuntimeWarning: coroutine never awaited` in
  `test_cached_decorator_performance` (benchmark runner measures the wrapper lazily).

Acceptance: the open rows above either land their fix (CQ-03 splits) or get an explicit owner
ruling (Wave 4), at which point this file is deleted per the issue convention.
