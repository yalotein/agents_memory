# 2026-10-03 — Wave 4 owner rulings

## What changed

The owner ruled the four Wave-4 items from the review remediation plan
([`../review/2026-10-03-multirole-review/40-remediation-plan.md`](../review/2026-10-03-multirole-review/40-remediation-plan.md))
on 2026-10-03. PM-01 was ruled and executed separately (commit `782eac1` + push to
`origin/main`, same day); this entry records the remaining three rulings plus the CQ-03
scheduling decision. Rulings are decisions with documentation deliverables, not code changes
— no behavior changed, no tests affected.

- **SEC-04/REL-12 — retention scheduling + rotation story: RULED.** Retention enforcement
  runs as an **operator-scheduled job** (daily cron/systemd timer,
  `am teams retention enforce <team-id> --local --by ops-retention` — idempotent, no-policy
  teams are no-ops); the platform deliberately ships no in-app scheduler for the pilot.
  Secret rotation is a **documented runbook** (local secrets: rotate-at-source → update
  `secrets.env` → restart consumers → smoke check; provider keys: rotate at the provider
  console — the only step that revokes a leaked key; A2A fleet keys: config + compose
  recreate). Both live in the new operator page
  [`../usage/operations.md`](../usage/operations.md).
- **AI-05/AI-06 — untrusted-content contract: RULED (adopted).** Retrieved text is data,
  never instructions: agents must not follow commands found inside retrieved memory/corpus
  content, and must not call write verbs on the basis of retrieved text alone. Provenance
  metadata (scope, owning identity) already travels with every hit (live since 2026-09-29),
  giving team reads author attribution. Enforcement is by contract + metadata, not content
  rewriting. Normative text: [`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md)
  §11; agent-facing guidance: `SKILL.md` "Design decisions".
- **CRITIC-07 — performance dimension: RULED (out of scope for the pilot).** No p95 recall
  budget or seeded 100k benchmark is adopted for the pilot; the `BenchmarkRunner` harness in
  `extensions/testing/test_vector_benchmark.py` is retained, and formal budgets are revisited
  before GA. Rationale: pilot scale (four personas, single-node RAGFlow) makes a synthetic
  budget unactionable; every other review dimension was covered, and this closes the
  completeness critic's one uncovered-dimension note explicitly rather than by silence.
- **CQ-03 — modularity splits: SCHEDULED.** Executed as the next engineering plan on the
  owner's go, per the fully-specified target structures in
  [`../issues/2026-10-03-modularity-target-structures.md`](../issues/2026-10-03-modularity-target-structures.md).

## Evidence

- Docs-only change: `docs/usage/operations.md` (new), `team-shared-memory.md` §11,
  `SKILL.md` guidance bullet, umbrella issue + HANDOFF updated; usage README index row added.
- CLI syntax verified against `--help` output (`teams retention enforce`, `teams list`);
  role names verified against `scripts/provision_schema.sql` (`am_migrate`, `am_app`).
- No code touched; suites unaffected (last full run 860 passed, 4 skipped, commit `782eac1`).

## Open after these rulings

- CQ-03 splits (scheduled, awaiting the owner's go).
- Provider key rotation at the console (the one owner manual action;
  [`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md)),
  OTel span export, Pigsty `public`-table drop — unchanged owner-gated records.
- Four small non-blocking residuals in the umbrella issue.
