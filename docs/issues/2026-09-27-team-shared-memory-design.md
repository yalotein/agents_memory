# 2026-09-27 — No team scope: identity == tenant == sub everywhere

## What is wrong

There is no team/shared memory. The platform's identity model hardcodes one principal per
Supabase account with tenant pinned to the user at every mint/resolve site:

- `extensions/custom_services/langchain_agent/auth/provisioning.py:30-35` —
  `tenant_for` returns `tenant_id == sub`.
- `extensions/auth/principal.py:87-92` — `principal_from_claims` sets
  `principal_id == tenant_id == user_id == claims["sub"]`.
- `extensions/custom_services/langchain_agent/app.py:343-353` — `/provision-key` mints
  `sk_am_` keys with `tenant == user == sub`.

A case-insensitive grep for `team|group|shared|membership` across `extensions/` finds no
membership table, no ACL, no shared-scope read path — "shared memory" in the history means
one account used across hosts. Meanwhile the vendored RAGFlow v0.27.2 engine *does* ship a
native team model (`UserTenantRole`, `TenantPermission.ME/TEAM` in
`ragflow/api/db/__init__.py:22-32`; team KB visibility in
`ragflow/api/db/services/knowledgebase_service.py:118-128`; a 12-route Memory API with
me/team checks in `ragflow/api/apps/restful_apis/memory_api.py` and
`ragflow/api/apps/services/memory_api_service.py:51-61`) that nothing under `extensions/`
calls. The wedge seam is structurally ready for it — `Scope` is plain strings and
`principal_from_identity` already preserves `tenant != user`
(`extensions/auth/principal.py:95-113`).

## Risk

Requirement "team + individual shared memory" (see
[`../architecture/shared-memory-fit.md`](../architecture/shared-memory-fit.md)) is
unmet: two agents acting for different humans can never share a memory space, and an
agent's per-tenant RAGFlow datasets (`permission: "me"`,
`extensions/memory/ragflow_index.py:210-214`) are invisible to teammates. Any team-shaped
shortcut (e.g. minting one key per team) would silently share the *personal* namespace
including its provenance/PII — the current model makes the wrong thing easy.

## Bounded fix prompt

Design-first, then implement behind the existing seams:

- **(a) Team = RAGFlow tenant.** Map each team to a RAGFlow tenant with team datasets
  (`permission: "team"`) and route team recalls through `RagflowIndex` against the team
  tenant; personal memory stays on the user's own tenant.
- **(b) Per-user tenants + membership.** Add a `memberships` (tenant, user, role) table in
  the `agents_memory` schema mirroring RAGFlow `user_tenant`; extend `Identity`/key minting
  with an explicit scope grant; teach `Scope` construction about shared namespaces.
- **(c) Adopt RAGFlow's native Memory API** (`memory_api.py`) as the shared substrate and
  bridge the Supabase principal to RAGFlow `user_tenant` invites.

Whichever option, write the threat model first: who may mint a key for a shared scope, and
how forget/redaction propagates into shared datasets.

## Acceptance checks

- **Isolation tests prove non-leakage:** personal memory of user A is never returned to
  user B (or to a team scope A never joined) on any read path — repo-level
  (extend `extensions/memory/test_repo.py` cross-tenant cases) and MCP-level
  (`test_server.py`).
- A team-scope write by user A is recallable by teammate B; a non-member gets NOT_FOUND,
  not an empty list.
- `/provision-key` (or its successor) cannot mint a shared-scope key without the
  membership grant enforced in SQL.
- Docs: `memory-and-persistence.md` identity section + `component-status.md` updated.

## Why deferred

The 2026-09-27 audit was read-only docs sync, and this is a schema/ACL design decision
(product + security) that must be made before code. The per-user wedge is fully working
today, so there is no pressure to rush a team layer onto it.

## Decision (2026-09-27) — DESIGN COMPLETE; FULLY IMPLEMENTED incl. follow-ups

**Status: IMPLEMENTED 2026-09-28 (M1–M4, all four acceptance checks met; live gates
M1 16/16 · M2 21/21 · M3 14/14 · M4 matrix 17/17). FOLLOW-UPS COMPLETE 2026-09-29
(followups M1–M8: membership audit 0006, self-serve team API + invites 0007,
`/agent` team semantics, A2A boundary proof, keyring multi-key MCP, retention
0008 + CLI, `user_tenant` WON'T-DO-UNLESS record, persisted CI gates; live
HTTP gate 22/22, retention gate green on the live index, suites 592 + 202,
ruff clean).** Full design:
[`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md);
implementation plan:
[`../plans/2026-09-28-team-shared-memory-implementation.md`](../plans/2026-09-28-team-shared-memory-implementation.md);
follow-ups plan:
[`../plans/2026-09-28-team-shared-memory-followups.md`](../plans/2026-09-28-team-shared-memory-followups.md);
evidence: [`../changelogs/2026-09-28-team-shared-memory.md`](../changelogs/2026-09-28-team-shared-memory.md)
+ [`../changelogs/2026-09-29-team-followups.md`](../changelogs/2026-09-29-team-followups.md).

- **Option (b) chosen** — wedge-owned `teams` + `memberships` tables (migration 0005)
  with team scopes carried by **team keys** (`tenant = team_id`, `user_id = member_sub`).
  (c) rejected (would strand the wedge: no event sourcing, redaction cascade, provenance,
  honest degradation, or `sk_am_` auth; FIFO eviction; INVITE-row-is-grant). (a) rejected
  as an identity model (conflates corpus tenancy with identity; the real ACL must live in
  the wedge anyway); its one corpus-dataset-per-team insight falls out of (b) for free.
- **Key-bound scopes, per-author rows.** No per-verb scope parameter (caller-supplied
  scoping is what the wedge eliminated); writes keep `user_id = author` so the
  author-only forget/redact gates survive unchanged; reads relax the `user_id` conjunct
  across an enumerated 12-site allowlist behind one `_read_filter` helper.
- **Authorization at identity resolution.** The membership exchange lives in
  `KeyResolver.resolve` (per request, NOT_FOUND-shaped), covering all 20 MCP tools —
  including the 5 that never build a `Scope` — and the CLI; a SQL trigger
  (INSERT **or** UPDATE) makes shared-scope keys unmintable without membership; the HTTP
  front door rejects shared-scope identities in M1.
- Adversarial review (security + architecture lenses) surfaced 3 BLOCKERs and 9 MAJORs —
  all incorporated into the design (DDL escaping bug, confused-deputy mint via
  `principal.tenant_id`, the no-Scope-tools T4 gap, keymint origin filters, in-transaction
  owner-override role fetch, audit-tag forgery, redact→index purge, milestone
  restructuring so uuid5/T11/T12 land in M1).
- Acceptance checks map to milestones: check 3 (SQL-enforced mint) → M1; checks 1–2
  (isolation, cross-member recall, NOT_FOUND) → M2; corpus + `list_my_teams` → M3;
  docs/parity/CI two-key smoke → M4. M1–M4 landed per that mapping (2026-09-28).

What landed (all four acceptance checks met, M1–M4):

- **Option (b) as designed** — wedge-owned `teams` + `memberships` (migration 0005,
  SQL trigger on INSERT/UPDATE) with team scopes carried by **team keys**
  (`tenant = team_id`, `user_id = member_sub`, `tenant_origin = 'team'`).
- **M1:** schema + trigger; keymint origin filters; `/provision-key?team=` with
  `principal.user_id` derivation; HTTP front-door 403 for shared identities;
  membership exchange in `KeyResolver.resolve` (per request, NOT_FOUND-shaped);
  `Scope.shared` + uuid5 shared event-group formula; `am teams *` +
  `am keys mint --team`; fixture alignment. Live gate 16/16.
- **M2:** `_read_filter` across the enumerated read surface; owner override with
  in-transaction role fetch + distinct audit verbs (`memory_forgotten_owner_override`,
  `claim_content_redacted_owner_override`) + reserved-tag stripping; `redact_quote`
  index purge + `forget` `event_id` fix; isolation matrix. Live gate 21/21.
- **M3:** team corpus under team keys (per-team dataset `agent-memory::<team_id>`,
  foreign `dataset_id` → NOT_FOUND); MCP `list_my_teams` (tool #20, registered
  last); CLI `--team` client-side key selection (team-key keyring
  `$AGENTS_MEMORY_TEAM_KEYRING`, default `~/.config/agents_memory/team_keys.json`).
  Code + unit tests done; live gate in progress at time of writing.
- **Concurrency fix en route:** `ensure_dataset` is now single-flight
  (`threading.Lock` + double-checked cache) — concurrent projections had raced
  lookup-or-create and RAGFlow deduplicated the dataset name to `<name>(1)`,
  splitting writes across two datasets.
- Suite: 484 tests, ruff clean.

Formerly open, now RESOLVED by the follow-ups arc (2026-09-29):

- **M4 CI two-key stdio smoke** — DONE 2026-09-28 (`scripts/ci/smoke_live_stdio.py`,
  two-key section; the four-surface gate drives it as a subprocess).
- Design §10 deferred items — ALL RESOLVED 2026-09-29, matching
  [design §10](../architecture/team-shared-memory.md): membership audit table
  (0006, live gate 11/11), self-serve team API + invite-acceptance flow (0007,
  six routes, live HTTP gate 22/22), `/agent` team semantics
  (`require_agent_principal`, e2e green), A2A memory contact (boundary proven
  2026-09-29, access path recorded — design §10), multi-key MCP hosting
  (keyring + `key_alias`, 132 targeted + live stdio gate), per-team retention
  (0008 + enforce CLI, live gate on the live RAGFlow index). RAGFlow
  `user_tenant` mirror remains **WON'T-DO-UNLESS** — a recorded decision, not
  a gap ([design §10](../architecture/team-shared-memory.md); trigger: native
  RAGFlow UI/API access by end users). One new deferral recorded from the
  arc: corpus/document retention — [`2026-09-29-corpus-retention-deferred.md`](2026-09-29-corpus-retention-deferred.md).
