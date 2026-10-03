# Team shared memory — deferred follow-ups implementation plan (2026-09-28)

Goal: execute every remaining follow-up from
[`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md)
§10 (seven deferred items) plus persisting the /tmp live lead gates into
`scripts/ci/`. Standing invariants: plan-first, TDD (red → green) for every
behavior change, English-only docs, no git commits, no edits under `ragflow/`,
no touching `secrets.env` / `scripts/render_ragflow_conf.py` /
`ragflow/deepdoc/parser/mineru_online.py`, residue 0 after every gate.

Mandate note (review-folded): §10 originally deferred these items pending
triggers (concrete use case / roadmap / compliance persona). The product owner
re-litigated all deferrals on 2026-09-28 by directing this goal ("execute all
remaining follow-ups"); that direction is the trigger of record.

Verification commands (baseline at opening: 484 passed extensions / 658 incl.
`tests/`, ruff clean):

```bash
source scripts/secrets.sh && .venv/bin/python -m pytest -q \
  extensions/memory extensions/auth extensions/claude-code-skills extensions/custom_services
.venv/bin/ruff check extensions tests scripts
```

Live stack: PG 18.4 via `AGENTS_MEMORY_DSN`; RAGFlow on 127.0.0.1:9380
(`RAGFLOW_API_KEY` from its `api_token` table); agent service via
`python -m extensions.custom_services.langchain_agent` on :8009.

## Milestone map (§10 item → milestone)

| §10 item | Milestone | Deliverable class |
|---|---|---|
| Membership audit table | M1 | migration 0006 + trigger writer + tests + live |
| Self-serve team API + invites | M2 (depends on M1) | migration 0007 + HTTP endpoints + tests + live gate |
| `/agent` team semantics | M3 | decision record + implementation + tests |
| A2A surface | M4 | boundary proof tests + access-design note |
| Multi-key MCP hosting | M5 | keyring stdio mode + tests + live stdio |
| Per-team retention/redaction policies | M6 | migration 0008 + enforcement + audit + tests + live |
| RAGFlow `user_tenant` mirror | M7 | WON'T-DO-UNLESS decision record (docs only, per §10) |
| (extra) lead-gate persistence | M8 | three runnable gates under `scripts/ci/` |
| closure | M9 | changelog, status docs, HANDOFF, issue §10 strike-through, final sweep |

## What already exists (review-folded; reused, not rebuilt)

- `extensions/memory/scopes.py:22-35` `scope_for` — the ONE shared-aware scope
  builder (`shared = identity.tenant != identity.user`). M3 reuses it.
- `extensions/memory/repo.py:145-164` `_read_filter` — the ONE read-isolation
  predicate; already serves team scopes for MCP/CLI team flows. M3 relies on it.
- `extensions/memory/repo.py:439-497` `_append_event` + `investigation_events`
  DDL (0001:20-42, structure-only payload contract) — audit channel for M1/M6.
- `extensions/memory/migrations/0005` `api_keys_shared_scope_check()` — the
  backstop-trigger philosophy M1 mirrors; the mint exchange M2 relies on
  (no membership → no team key → unaccepted invite grants nothing).
- `extensions/memory/server.py:228-256` `_guard` — the ONE MCP choke point;
  already maps `MemoryError` to closed envelopes. M5 resolves aliases inside it.
- `extensions/memory/server.py:307-348` `_index_purge_result` +
  `ragflow_index.py:465-523` `delete_memory` (already-gone → `True`) — the
  honest, idempotent index purge seam M6 reuses.
- `scripts/ci/smoke_live_stdio.py:825-856` — FK-safe delete order + the
  `claim_content` orphan-guard SQL. M6 hard-delete adopts it verbatim; M8 ports
  it into the persisted gates.
- `extensions/memory/migrations/0002:5-11` `set_updated_at()` — trigger
  function reused for `team_policies.updated_at` (M6).
- CLI admin plane (`am teams *`, `--local` DSN) + keymint seam — M2's live gate
  seeds the second user's personal key here (JWT plane is 503 without
  Supabase; self-serve HTTP covers team management, not first-login).

## M1 — membership_events audit

Review-locked design (single writer, no double rows):

- Migration `0006_membership_events.sql`:
  - Table `membership_events` (`id uuid pk default gen_random_uuid()`,
    `tenant text not null`, `subject_sub text not null`,
    `actor_sub text` (NULL = unattributable out-of-band write),
    `action text not null CHECK (action IN ('grant','revoke','role_change'))`,
    `role text`, `old_role text`, `created_at timestamptz not null default now()`),
    indexed on `(tenant, created_at)`.
  - The trigger on `agents_memory.memberships` is the ONLY writer (AFTER
    INSERT OR UPDATE OF role OR DELETE). Actor resolution:
    `current_setting('am.actor_sub', true)` → for INSERT fall back to
    `NEW.created_by` (the granter is row-attributable); UPDATE captures
    `OLD.role`/`NEW.role`; DELETE captures `OLD.role`; out-of-band
    UPDATE/DELETE rows get `actor_sub = NULL`. UPDATE granularity is
    `OF role` only — no other column is mutable by design.
  - `teams.py` mutations (`create_team`, `add_member`, `remove_member`, new
    `change_role`) issue `SET LOCAL am.actor_sub = :actor` in the same
    transaction before mutating — one extra statement per verb; the module
    never INSERTs into `membership_events` itself (no dedup problem by
    construction). This keeps the 0005 backstop philosophy: direct SQL can
    never bypass the audit.
  - New `teams.change_role(conn, *, team, user_id, role, actor)`: in-tx
    owner-count guard mirroring `remove_member`'s `LastOwnerError` (demoting
    the last owner is rejected — closes the role-endpoint hole T12).
- Tests: GUC actor recorded on every module verb; out-of-band INSERT backstop
  row (actor = `created_by`); out-of-band UPDATE role old→new (actor NULL);
  out-of-band DELETE (actor NULL); exactly ONE row per mutation (no
  double-write); idempotent migration reapply; `change_role` last-owner guard.
  Note: existing test fixtures that seed memberships via direct SQL now
  produce backstop audit rows — count assertions must scope by
  subject/action, not table-wide counts.
- Gate: live grant/role-change/revoke via CLI + raw SQL, audit rows exact
  (actor present for module paths, backstop shape for raw SQL), residue 0.
  Gate cleanup adds `membership_events` (by tenant) to the FK-safe order.

## M2 — self-serve team HTTP API + invite-acceptance flow

Depends on M1 (API-driven mutations are audited via the GUC actor).

- Migration `0007_team_invites.sql`: `team_invites` (`id uuid pk`, `tenant`,
  `invitee_sub`, `role`, `invited_by`, `status`
  (`pending|accepted|declined|revoked`), `created_at`, `responded_at`).
  **An unaccepted invite grants nothing**: the ONLY membership-creating paths
  are (a) team creation (creator becomes owner) and (b) invite acceptance.
  The 0005 mint trigger is untouched — no membership, no team key.
- Role model is unchanged: schema CHECK stays `('owner','member')`. There is
  NO moderator role in v1 (review-locked; adding a third role is a separate
  role-model design, recorded in NOT-in-scope).
- Endpoints on the :8009 service (personal keys/JWT only; team keys stay 403
  at the existing choke point):
  - `POST /teams` — create team (server mints `team_<32hex>`), creator = owner.
  - `POST /teams/{tenant}/invites` — OWNER invites a sub with a role.
  - `POST /invites/{id}/accept` / `POST /invites/{id}/decline` — invitee only;
    accept updates `status` with an in-tx `WHERE status='pending'` guard
    (accept-after-revoke / double-accept lose the race to a closed envelope),
    then creates the membership with `created_by = invited_by` (granter) and
    GUC actor = invitee (performer).
  - `POST /teams/{tenant}/members/{sub}/role` — owner only, target role
    `owner|member`, in-tx last-owner demotion guard (via `teams.change_role`).
  - `DELETE /teams/{tenant}/members/{sub}` — owner only; last-owner guard.
  - All failures closed: unknown team / not a member / not an owner /
    not the invitee → the same 404 shape; team existence never leaks (T2).
- Every mutation sets the M1 GUC actor to the HTTP caller's sub.
- Tests: route tests (auth matrix, closed envelopes, last-owner guard on both
  DELETE and role-demotion, invite grants nothing until accepted — mint
  trigger rejects and the MCP membership exchange rejects, accept is
  invitee-only, status-guard races), migration tests (status CHECK, idempotent
  reapply).
- Gate: live HTTP — two users (user 2's personal key seeded via the keymint
  admin seam, not `/login`), full create→invite→accept→mint→shared-recall
  flow; decline/revoke paths; non-member NOT_FOUND everywhere; residue 0.

## M3 — `/agent` team semantics

Feasibility verified by code reading (the honesty fallback is REMOVED; the
repo already serves shared scopes to MCP/CLI team flows):

- Decision (recorded in `team-shared-memory.md` §10 + `agent-services.md`):
  **a team key MAY drive `/agent`.** Identity mapping is unchanged
  (`principal.user_id` = member sub, `principal.tenant_id` = team id — author
  attribution survives on every written row).
- Mechanism (review-locked, closes the choke-point contradiction):
  - `require_principal` keeps rejecting shared-scope keys for `/tenant`,
    `/keys`, `/provision-key` — unchanged, existing tests stay green.
  - A NEW dependency (e.g. `require_agent_principal`) is bound ONLY by the
    `/agent` route and admits shared-scope identities; the other three routes
    never see it.
  - `orchestrator.run_agent_step` drops its `ValueError` guard and builds the
    scope via `scopes.scope_for(...)` (shared = tenant != user) instead of an
    inline `Scope(...)`. Under a team principal this yields `shared=True`:
    recall spans the whole team (not just the caller's rows) and all members'
    writes land in ONE event-log group per (team, namespace, thread) via the
    shared uuid5 `event_group_id` form (`repo.py:228-239`).
- Thread semantics (the deferred §10 question, answered): `thread_id` is
  caller-chosen within the shared team namespace; when `session_id` is absent
  the step uses the shared default thread — one shared team conversation.
  Distinct `session_id`s are distinct team-visible threads (shared-scope reads
  span the team by design; there are no per-member private threads inside a
  team scope). Rows always keep `user_id` = authoring member.
- Surface contract: `/agent` responses echo `tenant_id`/`sub`, which diverge
  under team principals — recorded in `four-surface-parity.md`.
- Tests: team key at `/agent` → 200, step persists under the team tenant with
  author sub, recall sees a teammate's row, one event group; team key at
  `/tenant`/`/keys`/`/provision-key` → still 403 (existing tests unmodified);
  personal-key `/agent` behavior byte-identical (existing orchestrator and
  e2e tests green untouched — regression rule).

## M4 — A2A boundary proof + access note

- Tests (review-corrected seam expectations):
  - MCP seam: `KeyResolver.resolve` on `sk_a2a_`-shaped (and any
    non-`sk_am_`) credential fails closed UNAUTHORIZED — never a NOT_FOUND
    with detail.
  - HTTP seam: an `sk_a2a_` Bearer never resolves a wedge identity — it falls
    to the JWT plane (401, or 503 when Supabase is unprovisioned), never 200,
    never a detail leak. Assert the fail-closed property, not a specific
    status code (env-dependent).
- Note: `docs/architecture/team-shared-memory.md` §10 gets the "how A2A would
  gain memory access" pointer (wedge-issued scoped key per fleet agent, never
  direct repo access) — or a short dedicated section in `multi-agent-a2a.md`.
- No code beyond tests unless the proof fails (then fix as its own red test).

## M5 — multi-key MCP hosting (keyring stdio mode)

- New module `extensions/memory/keyring.py`: loads an optional JSON map
  `{"alias": "sk_am_…"}` from `AGENTS_MEMORY_KEYRING` (new env var —
  deliberately NOT the CLI's `AGENTS_MEMORY_TEAM_KEYRING`; different key
  space, do not unify). Missing/unset file → empty map (default single-key
  behavior byte-identical). Malformed JSON → closed envelope, never a
  traceback. `resolve(alias)` raises `MemoryError(NOT_FOUND)` for unknown
  aliases.
- Resolution lives INSIDE `_guard` (review-locked): key resolution order
  explicit `api_key` → `key_alias` lookup → `AGENTS_MEMORY_API_KEY`, all
  inside `_guard`'s existing `try`, so an unknown alias flows through the
  existing `except MemoryError → closed envelope` path for free. The 20
  identical `key = api_key or os.environ.get(API_KEY_ENV)` lines are deleted;
  the 20 tool signatures gain `key_alias: str | None = None` and forward it.
  `TOOL_ORDER` and tool count (20) unchanged.
- Server-side selection only — no caller-supplied scope parameters (the
  alias picks a CREDENTIAL; the credential still carries the scope).
- Trust note (recorded in changelog + usage docs): with a keyring configured,
  any local stdio caller may use every alias — same posture as the CLI
  keyring today; multi-key hosting is a single-operator convenience, not a
  multi-tenant boundary. tools/list input schemas gain the optional
  `key_alias` property (behavioral default unchanged; schema delta stated).
- Tests: alias resolution order, `api_key` beats alias, unknown alias
  envelope, keyring-unset parity, malformed keyring, removed-member alias
  still hits the membership exchange.
- Gate: live stdio — one server, two aliases (personal + team), both flows
  green; tool list unchanged (20 tools, no new registration).

## M6 — per-team retention/redaction policies

Review-locked purge semantics (projection purge; the ledger survives):

- Migration `0008_team_policies.sql`: `team_policies`
  (`tenant pk`, `retention_days int > 0`, `set_by`, `updated_at` via the
  existing `set_updated_at()` trigger).
- Purge unit = the `memories` PROJECTION only: hard-delete team `memories`
  rows with `created_at` older than the policy (age basis is `created_at` —
  `forget` bumps `updated_at`, so `updated_at` would keep forgotten rows
  alive), purge each row's RAGFlow index copy, and hard-delete
  `claim_content` rows orphaned by the purge using the gate's verbatim
  orphan-guard SQL (`NOT EXISTS claim_provenance AND NOT EXISTS memories`).
  The append-only `investigation_events` ledger is RETAINED by design: its
  payloads are structure-only by the 0001 contract, so raw content is purged
  while compliance evidence (including the retention audit trail itself)
  survives. Findings/sources/provenance/ruled_out projections and corpus
  documents are explicitly out of scope (recorded; corpus retention is a
  separate future item).
- Ordering (review-locked, rerun-safe): for each expired row — index purge
  FIRST (`delete_memory` treats already-gone as success), then store delete,
  then audit event. An index failure aborts THAT ROW (store row survives),
  is recorded in the run summary, and the next enforce run retries it —
  no permanent index orphans.
- Repo (new `extensions/memory/retention.py`, keeps `teams.py` slim):
  `set_team_retention(scope_owner, days)` (owner-only) and
  `enforce_team_retention(tenant)`. Per-row audit verb
  `memory_retention_purged` under the purged memory's own `investigation_id`
  with `idempotency_key = 'retention:<memory_id>'` (replay-safe), plus one
  summary event `memory_retention_enforced` per run (counts + index
  failures). Bounded batches (single tx per ~200 rows). Idempotent; no-op
  without a policy. The considered simpler fork (redact-in-place instead of
  row delete) was rejected: the goal mandates purge "from the store", and
  projection-only hard delete keeps the ledger intact anyway.
- CLI: `am teams retention set <team> --days N` / `am teams retention enforce
  <team>` (local-DSN admin plane, owner sub required).
- Out of scope (recorded): background scheduling — the enforcement path is
  the deliverable; a cron entry is an operator decision.
- Tests: policy set/owner-gate, enforce purge + index-first ordering +
  orphan-guard + audit verbs + idempotency keys, index-failure row survives
  and is retried, ledger rows untouched, non-team tenant rejection.
- Gate: live — set policy, age rows (`created_at` backdated in SQL), enforce,
  store + RAGFlow purged, audit rows exact, rerun is a no-op, residue 0.

## M7 — RAGFlow `user_tenant` mirror: WON'T-DO-UNLESS record

- Docs only (per §10: unnecessary while the wedge is the only ACL and no
  native RAGFlow UI access exists). Record the decision + trigger condition
  in `team-shared-memory.md` §10 status line and the issue; component-status
  one-liner. No code.

## M8 — persist the live lead gates into `scripts/ci/`

- Port `/tmp/m2_gate.py`, `/tmp/m3_gate.py`, `/tmp/m4_gate.py` to
  `scripts/ci/gate_team_shared_reads.py`, `gate_team_corpus.py`,
  `gate_four_surface_matrix.py`: env-driven (no hardcoded repo paths —
  derive from the script location), FK-safe cleanup extended with
  `membership_events` / `team_invites` / `team_policies` (by tenant) as those
  tables land, residue summary lines, clear skip semantics when the live
  stack is absent (exit 0 + SKIP line).
- Doc: one section in the CI/usage docs; ruff clean.

## M9 — closure

- Dated changelog `docs/changelogs/2026-09-28-team-followups.md`; indexes
  (changelogs/plans/issues/architecture READMEs); `component-status.md` rows;
  `four-surface-parity.md` new rows (`/teams *` API, `key_alias`, retention
  CLI, `/agent` team-principal contract); `team-shared-memory.md` §10 status
  line (all items resolved); issue updates; HANDOFF rewrite; this plan's
  checkboxes.
- Final sweep: full suite + ruff, every milestone gate re-run or cited,
  residue 0, zero commits.

## NOT in scope (review-locked deferrals)

- Moderator / third role — schema CHECK stays `('owner','member')`; a richer
  role model is its own design.
- Invite TTL/expiry and invite-listing endpoints — v1 lifecycle only.
- Background retention scheduling — enforcement path only; cron is an
  operator decision.
- Investigation-ledger retention — `investigation_events` is retained by
  design (structure-only payloads); ledger retention would be a separate,
  compliance-driven design.
- Corpus/document retention for team datasets — separate item; record in
  `docs/issues/` at M9.
- RAGFlow `user_tenant` mirror code — M7 decision record only.
- Unifying the CLI and MCP keyrings — different key spaces by design.
- RLS / broader GUC infrastructure — only `am.actor_sub` is introduced.
- A2A credential issuance — M4 is proof + note only.

## Parallelization (module-level)

| Step | Modules touched | Depends on |
|---|---|---|
| M1 | migrations/, teams.py | — |
| M2 | migrations/, app.py (new routes), teams.py | M1 |
| M3 | app.py (dependency split), orchestrator.py | — (flag below) |
| M4 | extensions/auth, server.py (tests only) | — |
| M5 | server.py, keyring.py (new) | — |
| M6 | migrations/, retention.py (new), cli.py | M1 (audit channel) |
| M7 | docs only | — |
| M8 | scripts/ci/ | M1 (cleanup tables) |

- Lane A: M1 → M2 (shared teams.py, ordered migrations 0006/0007)
- Lane B: M3 (independent modules, but both M2 and M3 edit `app.py` —
  CONFLICT FLAG: run B after A merges, or partition hunks carefully)
- Lane C: M5 (independent)
- Lane D: M6 (retention.py new; cli.py untouched by A/B/C — clean)
- Lane E: M4 + M7 + M8 (tests/docs/scripts; M8 after M1 tables exist)
- Execution: A + C + D + E in parallel; B after A; M9 last.

## Implementation Tasks

Synthesized from the engineering review findings; each maps to a milestone.

- [x] **T1 (P1, human: ~1d / CC: ~1h)** — memory wedge — M1 single-writer
  `membership_events` trigger + `SET LOCAL am.actor_sub` + `teams.change_role`
  - Surfaced by: Architecture 1 (double-write), Outside voice 1/12/16
  - Files: `extensions/memory/migrations/0006_membership_events.sql`,
    `extensions/memory/teams.py`, `extensions/memory/test_migration_0006.py`,
    `extensions/memory/test_teams.py`
  - Verify: `pytest -q extensions/memory -k "membership or teams"` + live gate
- [x] **T2 (P1, human: ~2d / CC: ~2h)** — HTTP service — M2 owner-only team
  API with invite acceptance, closed envelopes, last-owner guards
  - Surfaced by: Architecture 2, Outside voice 6/7/14/16
  - Files: `extensions/memory/migrations/0007_team_invites.sql`,
    `extensions/custom_services/langchain_agent/app.py`,
    `extensions/memory/teams.py`, route tests
  - Verify: `pytest -q extensions/custom_services` + live HTTP gate
- [x] **T3 (P1, human: ~1d / CC: ~1h)** — agent slice — M3 `/agent`-only
  dependency + `scope_for`-built orchestrator scope + thread semantics record
  - Surfaced by: Architecture 3, Outside voice 2/3/10/16
  - Files: `extensions/custom_services/langchain_agent/app.py`,
    `.../orchestrator.py`, `.../test_orchestrator.py`,
    `tests/test_orchestrator_slice_e2e.py`, design docs
  - Verify: `pytest -q extensions/custom_services tests -k agent`
- [x] **T4 (P2, human: ~2h / CC: ~15min)** — auth seam — M4 fail-closed
  proofs (MCP UNAUTHORIZED; HTTP never-200) + A2A access note
  - Surfaced by: Outside voice 9
  - Files: `extensions/memory/test_server.py` (or new),
    `tests/test_auth_app.py`, `docs/architecture/team-shared-memory.md`
  - Verify: `pytest -q extensions/memory extensions/auth -k a2a`
- [x] **T5 (P2, human: ~1d / CC: ~1h)** — MCP server — M5 `keyring.py` +
  `_guard`-internal alias resolution across 20 tools
  - Surfaced by: Code quality 7/8, Outside voice 13
  - Files: `extensions/memory/keyring.py`, `extensions/memory/server.py`,
    `extensions/memory/test_server_keyring.py`
  - Verify: `pytest -q extensions/memory -k keyring` + live stdio gate
- [x] **T6 (P1, human: ~2d / CC: ~2h)** — memory wedge — M6 projection-only
  retention purge (index-first, `created_at` basis, ledger retained)
  - Surfaced by: Architecture 4/5/6, Outside voice 4/5/8/11/15/16
  - Files: `extensions/memory/migrations/0008_team_policies.sql`,
    `extensions/memory/retention.py`, `extensions/memory/cli.py`,
    `extensions/memory/test_retention.py`
  - Verify: `pytest -q extensions/memory -k retention` + live gate
- [x] **T7 (P3, human: ~1h / CC: ~10min)** — docs — M7 WON'T-DO-UNLESS record
  - Surfaced by: plan M7
  - Files: `docs/architecture/team-shared-memory.md`,
    `docs/architecture/component-status.md`, issue file
- [x] **T8 (P2, human: ~4h / CC: ~30min)** — CI — M8 persist three live gates
  - Surfaced by: plan M8 + M1 cleanup-table fallout
  - Files: `scripts/ci/gate_team_shared_reads.py`,
    `scripts/ci/gate_team_corpus.py`, `scripts/ci/gate_four_surface_matrix.py`,
    usage docs
  - Verify: each gate live, then residue-0; SKIP path with stack down
- [x] **T9 (P2, human: ~4h / CC: ~30min)** — docs — M9 closure sweep
  - Surfaced by: plan M9
  - Files: changelogs, indexes, component-status, four-surface-parity, HANDOFF

## Execution log

- 2026-09-28 — plan opened (lead), pending engineering review before streams.
- 2026-09-29 — engineering review (plan-eng-review, FULL_REVIEW) + independent
  outside voice (Claude subagent, CODEX not_authed): 20 deduped findings, ALL
  folded into milestones M1–M6 (single-writer audit trigger + GUC actor;
  owner-only M2 with last-owner demotion guard; M3 two-dependency split +
  `scope_for` scope + thread semantics; M4 seam-corrected assertions; M5
  `_guard`-internal keyring; M6 projection-only purge with index-first
  ordering and retained ledger). 0 unresolved decisions. Streams may start.
- 2026-09-29 — Lane A M1 COMPLETE: 0006 applied live (single-writer trigger,
  NULLIF-hardened after the gate caught the defined-but-empty GUC quirk —
  regression test added), teams.py GUC actor + `change_role` (last-owner
  guard), CLI `remove-member --removed-by`; 118 targeted green; live gate
  11/11 (CLI + module + raw-SQL matrix, exact 9-event ledger); residue 0.
  Cleanup fallout fixed at all committing sites (e2e, provision_key e2e,
  smoke_live_stdio) — all sweep membership_events after memberships deletes.
- 2026-09-29 — Lane B M3 COMPLETE: dependency split (`_resolve_principal` +
  `require_principal` / `require_agent_principal`), orchestrator builds scope
  via `scope_for` (shared rule single-homed); e2e proves two-member team
  recall + one investigation group; decision recorded in agent-services.md
  (absent session_id → 400 for every principal, unchanged); 59 targeted green.
- 2026-09-29 — Lane C M5 implementation COMPLETE (live stdio gate pending):
  keyring.py + `_guard`-internal alias resolution, 20 tools on one helper,
  TOOL_ORDER unchanged; 132 targeted green.
- 2026-09-29 — Lane E M4+M7 COMPLETE: 28 boundary proofs green on first run
  (MCP UNAUTHORIZED / HTTP never-200, no detail leak); §10 A2A access note +
  user_tenant WON'T-DO-UNLESS recorded; component-status + issue updated.
- 2026-09-29 — Lane A M2 COMPLETE: migration 0007 + six /teams* routes
  (closed 404s everywhere, last-owner 409s, invitee-only accept with
  pending-status race guard) + route/migration tests green.
- 2026-09-29 — M2 live HTTP gate RAN AND PASSED: **22/22 checks, residue 0**
  over raw HTTP against the live :8009 — create→invite→(pre-accept mint 404 +
  raw-SQL team-key INSERT rejected by the 0005 trigger)→accept→(double-accept /
  accept-after-decline 404s)→mint→403 at all five management routes→two
  members' distinct team keys sharing one namespace over stdio MCP→outsider
  closed 404s→role change→owner remove→both last-owner 409s; the audit ledger
  was EXACTLY 4 membership_events rows with HTTP-caller actors, revoke rows
  recording role=old_role.
- 2026-09-29 — Lane C M5 live gate COMPLETE: one stdio server, personal + team
  aliases, both flows green (tool list unchanged: 20 tools).
- 2026-09-29 — Lane D M6 COMPLETE: migration 0008 + retention.py enforce
  (index-purge-first per row, skip-and-retry-next-run, idempotency keys,
  ledger retained) + `am teams retention set|enforce --by`; targeted green.
- 2026-09-29 — M6 live retention gate RAN AND PASSED: all checks green,
  **residue 0, WITH the live RAGFlow index** — owner-only set (byte-identical
  NOT_FOUND for outsider/non-owner), 30-day policy, 3 seeded memories (2
  backdated), enforce → purged=2 / index_failures=0 / batches=1, expired
  markers gone from the live index, fresh survives, rerun no-op with no
  duplicate events, no-policy team pure no-op, cleanup forget index_purged.
- 2026-09-29 — M8 COMPLETE: three /tmp gates ported to scripts/ci/
  (gate_team_shared_reads / gate_team_corpus / gate_four_surface_matrix),
  each live-verified (21/21 · 14/14 · 17/17, residue 0) with SKIP-clean
  semantics; detail in docs/changelogs/2026-09-29-m8-ci-lead-gates.md.
- 2026-09-29 — FINAL SWEEP: full suites re-run green — 592 passed
  (extensions/memory auth claude-code-skills custom_services), 202 passed +
  3 skipped (tests); ruff check extensions tests scripts clean. Persisted
  CI gates re-run LIVE: 21/21 · 14/14 · 17/17, all residue 0. Zero commits.

## GSTACK REVIEW REPORT

| Review | Trigger | Why | Runs | Status | Findings |
|--------|---------|-----|------|--------|----------|
| CEO Review | `/plan-ceo-review` | Scope & strategy | 0 | — | — |
| Codex Review | `/codex review` | Independent 2nd opinion | 0 | — | — |
| Eng Review | `/plan-eng-review` | Architecture & tests (required) | 1 | CLEAR | 12 issues, 0 critical gaps — all folded |
| Design Review | `/plan-design-review` | UI/UX gaps | 0 | — | — |
| DX Review | `/plan-devex-review` | Developer experience gaps | 0 | — | — |
| Outside Voice | subagent (CODEX not_authed) | Independent plan challenge | 1 | CLEAR | 16 findings — all folded or recorded |

- **CROSS-MODEL:** convergent, no unresolved tension — the outside voice
  independently confirmed the audit double-write, the missing role model, the
  M3 choke-point contradiction, and the M6 delete-subsystem risk; its two
  alternative framings (app-only audit; redact-instead-of-delete) were
  evaluated and rejected against the goal's explicit completion contract
  (SQL backstop required; store purge required).
- **VERDICT:** ENG CLEARED — ready to implement. Stream order: Lane A (M1→M2)
  + Lane C (M5) + Lane D (M6) + Lane E (M4/M7/M8) parallel; Lane B (M3) after
  A (both touch `app.py`).

NO UNRESOLVED DECISIONS
