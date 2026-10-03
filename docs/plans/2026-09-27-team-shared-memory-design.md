# 2026-09-27 — Team shared memory: design to completion

Deliverable: a **complete, code-grounded design** for team/shared memory — option
decision (a/b/c per the issue), threat model, schema + seam changes, four-surface
impact, migration path, and an implementation plan with mapped acceptance tests —
adversarially reviewed before close. Source issue:
[`../issues/2026-09-27-team-shared-memory-design.md`](../issues/2026-09-27-team-shared-memory-design.md).

## Why design-first

The identity model pins `tenant == user == sub` at three sites; the vendored RAGFlow
ships a native team model nothing calls; the memory wedge is real, event-sourced, and
privacy-hardened (2026-09-27 gap closure). The wrong call here either strands the wedge
(option c) or conflates corpus tenancy with identity (option a) — so the decision must
be made against ground truth, then reviewed, then implemented in a follow-up plan.

## Phases

- [x] **1 — Ground truth (4 explore agents, read-only, parallel)**
  - E1 identity seam: the three pinned sites, keymint, resolver, `_scope` construction —
    what breaks when a key carries `tenant != user`.
  - E2 wedge SQL/event model: every read-path WHERE clause, event authorship,
    idempotency under two writers per tenant, redact/forget cascade.
  - E3 RAGFlow native team surface: `memory_api.py` 12 routes, `UserTenant*`,
    `TenantPermission`, KB visibility, dataset `permission` semantics — viability of
    option (c) and concrete cost of option (a).
  - E4 corpus binding + four surfaces: `_corpus_bound_dataset`, how a team scope would
    surface on API/MCP/CLI/Skill, stream-2's forward note, parity-matrix impact.
- [x] **2 — Synthesis (lead)**: option decision + threat model + design doc
  `docs/architecture/team-shared-memory.md` + implementation plan
  (milestones, seams, acceptance-test mapping per the issue's checks).
- [x] **3 — Adversarial review (2 agents, parallel)**: security/isolation lens and
  architecture/upstream-divergence lens on the design; lead incorporates fixes.
  Outcome: 3 BLOCKERs + 9 MAJORs + MINORs found and incorporated into the design
  (DDL escaping bug, confused-deputy mint via `principal.tenant_id`, membership
  exchange moved to `KeyResolver.resolve` so the 5 no-Scope tools are covered,
  keymint origin filters, in-transaction owner-override role fetch, audit-tag forgery
  closed, redact→index purge wired, milestones restructured so uuid5/T11/T12 land in M1).
- [x] **4 — Closure**: issue updated with the decision; indexes (architecture, plans,
  changelogs); changelog; HANDOFF. Implementation stays a separate follow-up plan.

## Outcome

**Done 2026-09-27.** Option **(b)** — wedge-owned `teams` + `memberships` (migration
0005) with key-bound team scopes and per-author rows — designed against re-verified
ground truth and adversarially reviewed. The design doc
[`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md) carries
the full threat model (T1–T13), the 0005 DDL, the enumerated 12-site read-predicate
surgery list, the four-surface impact, and the M1–M4 implementation contract with the
issue's acceptance checks mapped to milestones. Implementation is a separate follow-up
plan; the issue is updated to "design complete, implementation pending".
