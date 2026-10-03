# 2026-09-27 — Team shared memory: design complete (option b, adversarially reviewed)

## What changed

The last un-tackled headline from the 2026-09-27 shared-memory audit — **team/shared
memory** — now has a complete, code-grounded, adversarially reviewed design:
[`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md).
No code changed; implementation is a separate follow-up plan (M1–M4 in the design doc §9).

The decision:

- **Option (b)** — wedge-owned `teams` + `memberships` tables (migration 0005), team
  scopes carried by **team keys** (`api_keys` rows with `tenant = team_id`,
  `user_id = member_sub`, `tenant_origin = 'team'`). Option (c) (adopt RAGFlow's native
  Memory API) rejected: it would strand the wedge's event sourcing, redaction cascade,
  provenance, honest degradation, and `sk_am_` auth for a store with FIFO eviction and
  INVITE-row-is-grant semantics. Option (a) (team = RAGFlow tenant) rejected as an
  identity model: corpus tenancy ≠ identity, and the real ACL must live in the wedge
  regardless — its one insight (a corpus dataset per team) falls out of (b) for free.
- **Key-bound scopes** (the key IS the scope grant; no caller-supplied scope parameter)
  and **per-author rows** (writes keep `user_id = author`, so author-only forget/redact
  gates and per-member audit survive unchanged; reads relax across an enumerated 12-site
  allowlist behind one `_read_filter` helper).
- **Authorization at identity resolution**: the per-request membership exchange lives in
  `KeyResolver.resolve` (NOT_FOUND-shaped), covering all 19 MCP tools — including the 5
  corpus/search tools that never build a `Scope` — and the CLI; a SQL trigger on
  INSERT **or** UPDATE makes shared-scope keys unmintable/unre-scopable without a
  membership row; the HTTP front door rejects shared-scope identities from M1.
- Threat model T1–T13 covers mint forgery, oracle channels, cross-scope leakage,
  removed-member revocation, owner-override tampering (in-transaction role fetch,
  distinct audit verb, caller-tag reserved-key stripping), derived-store propagation
  (forget purge `event_id` fix + redact→index purge), and in-team privilege escalation.

## Why

Requirement "team + individual shared memory" (`shared-memory-fit.md`) is the platform's
founding goal and the only audit headline still untouched. The identity model pins
`tenant == user == sub` at three sites, so the schema/ACL decision had to be made against
ground truth before any code — per the source issue
([`../issues/2026-09-27-team-shared-memory-design.md`](../issues/2026-09-27-team-shared-memory-design.md),
now marked design-complete).

## Evidence

- Design plan: [`../plans/2026-09-27-team-shared-memory-design.md`](../plans/2026-09-27-team-shared-memory-design.md)
  (all four phases checked off).
- Ground truth: 4 parallel explore agents (identity seams, wedge SQL/event model,
  RAGFlow native team surface, corpus binding + four surfaces), lead re-verified every
  load-bearing citation firsthand after context compaction (`server.py`, `repo.py`,
  `keymint.py`, `apikey.py`, `principal.py`, `provisioning.py`, `app.py`,
  `ragflow_index.py`, migrations 0001–0004).
- Adversarial review: 2 parallel review agents (security/isolation + architecture/fit)
  found **3 BLOCKERs and 9 MAJORs** — DDL LIKE-escaping bug that would reject every team
  id; confused-deputy mint (`sub := principal.tenant_id` is the team for team keys);
  T4 gap on the 5 no-Scope tools; INSERT-only trigger bypassable via UPDATE; keymint
  `tenant_origin` filters contradicting lifecycle claims; owner-override role TOCTOU;
  audit-tag forgery; redact↔index purge conflation; M1/M4 `/agent` contradiction. All
  incorporated into the design (both reviewers' "verified sound" lists also recorded).
- Test/lint suites not run: docs-only change (baseline remains 314 passed from the
  2026-09-27 wedge-gap-closure plan).

## Follow-ups

- Implementation plan for M1–M4 (schema+mint+auth seams → shared reads+owner override →
  team corpus+discovery → parity+CI two-key smoke) — not yet scheduled.
- Deferred by design (design doc §10): membership audit table, self-serve team API +
  invite-acceptance flow, `/agent` team semantics, A2A memory contact, multi-key MCP
  hosting, per-team retention policies, RAGFlow `user_tenant` mirror.
