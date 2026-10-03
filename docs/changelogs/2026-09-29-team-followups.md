# 2026-09-29 — Team shared memory follow-ups M1–M8 (umbrella)

**Date:** 2026-09-29
**Plan:** [`../plans/2026-09-28-team-shared-memory-followups.md`](../plans/2026-09-28-team-shared-memory-followups.md)
**Design:** [`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md) §10 (deferred items)
**Predecessor:** [`2026-09-28-team-shared-memory.md`](2026-09-28-team-shared-memory.md) (the M1–M4 base build)

This is the umbrella record for the follow-ups arc: every §10 deferred item
executed (M1–M6), the M7 decision record, and the M8 gate persistence. The
base M1–M4 build (teams/memberships, team keys, shared reads, team corpus)
landed 2026-09-28; this arc closes everything the design doc had deferred.

## What changed (by milestone)

- **M1 — membership audit** (`membership_events`, migration 0006): single-writer
  AFTER trigger on `memberships` (INSERT / UPDATE OF role / DELETE) is the ONLY
  writer; `teams.py` verbs stamp the `am.actor_sub` GUC in-transaction
  (`SET LOCAL` equivalent); `change_role` with a last-owner demotion guard;
  CLI `remove-member --removed-by`. Revoke events record `role = old_role`.
  Evidence: live gate 11/11 (CLI + module + raw-SQL matrix, exact ledger);
  the M2 HTTP gate re-verified the ledger shape end to end.
- **M2 — self-serve team HTTP API + invites** (migration 0007): six routes on
  :8009 — `POST /teams`, `POST /teams/{tenant}/invites`,
  `POST /invites/{id}/accept`, `POST /invites/{id}/decline`,
  `POST /teams/{tenant}/members/{sub}/role`, `DELETE /teams/{tenant}/members/{sub}`.
  Personal principals only (team keys get 403 at every management route);
  all failures closed to the identical 404 shape (T2: team existence never
  leaks); an unaccepted invite grants nothing (the 0005 mint trigger is
  untouched — no membership, no team key); accept is invitee-only with an
  in-tx `WHERE status='pending'` race guard; last-owner demote/remove both
  409. Evidence: **live HTTP gate 22/22 checks, residue 0** — full
  create→invite→accept→mint→shared-recall flow over raw HTTP, double-accept /
  accept-after-decline 404s, role change, owner remove, both last-owner 409s,
  and the audit ledger EXACTLY 4 `membership_events` rows with HTTP-caller
  actors (grant owner actor=creator, grant member actor=invitee,
  role_change actor=owner, revoke actor=owner with role=old_role).
- **M3 — `/agent` team semantics:** a team key MAY drive `/agent` — a new
  `require_agent_principal` dependency admits shared-scope identities at the
  `/agent` route only; `/tenant` `/keys` `/provision-key` keep rejecting them
  (403). The orchestrator builds its scope via `scopes.scope_for` (shared =
  tenant != user): recall spans the team, all members' writes land in ONE
  event-log group per (team, namespace, thread), rows keep `user_id` = author.
  Response echoes `tenant_id`/`sub` — the divergence is recorded in
  [`four-surface-parity.md`](../architecture/four-surface-parity.md).
  Evidence: e2e two-member recall + one investigation group; 59 targeted green.
- **M4 — A2A boundary proof:** `tests/test_a2a_boundary.py` — the wedge never
  resolves `sk_a2a_`-shaped credentials: MCP `KeyResolver.resolve` fails closed
  UNAUTHORIZED (prefix gate, no store lookup); HTTP never routes a non-`sk_am_`
  Bearer to the api-key plane (401/503, never 200, never a detail leak). Access
  path for the fleet recorded (wedge-issued scoped `sk_am_` key per agent).
  28 boundary proofs green.
- **M5 — multi-key MCP hosting (keyring stdio mode):** `extensions/memory/keyring.py`
  loads `AGENTS_MEMORY_KEYRING` (`{"alias": "sk_am_…"}`); resolution lives inside
  `_guard` (explicit `api_key` → `key_alias` → `AGENTS_MEMORY_API_KEY`), so an
  unknown alias flows through the existing closed-envelope path. All 20 tool
  signatures gained the optional `key_alias` param; `TOOL_ORDER` and tool count
  unchanged; tools/list input schemas gained the optional `key_alias` property.
  **Trust note:** with a keyring configured, any local stdio caller may use
  every alias — same posture as the CLI keyring today. The keyring is a
  single-operator convenience (aliases select among keys the operator already
  holds), **NOT a multi-tenant boundary**. Evidence: 132 targeted green; live
  stdio gate (one server, personal + team aliases).
- **M6 — per-team retention policies** (migration 0008): `team_policies`
  (`tenant pk`, `retention_days > 0`, `set_by`); owner-only
  `set_team_retention`; `enforce_team_retention` hard-deletes expired
  `memories` projections (age basis `created_at`), **index purge FIRST per
  row, then store delete, then audit** — an index failure aborts THAT ROW
  (store row survives, recorded in the run summary) and the next run retries
  it (skip-and-retry-next-run; no permanent index orphans). Per-row audit verb
  `memory_retention_purged` under the row's own `investigation_id` with
  idempotency_key `retention:<memory_id>` (replay-safe) + one
  `memory_retention_enforced` summary per run (actor = `--by`). The
  append-only `investigation_events` ledger is RETAINED by design; **retention
  is the store's FIRST hard delete** (`forget` stays soft-delete). CLI:
  `am teams retention set <team> --days N` / `am teams retention enforce <team>`.
  Evidence: **live gate with the live RAGFlow index — all checks green,
  residue 0**: owner-only set (outsider/non-owner byte-identical NOT_FOUND),
  30-day policy, 3 seeded memories (2 backdated 40 days), enforce → purged=2 /
  index_failures=0 / batches=1, expired markers gone from the live index,
  fresh survives, rerun purges 0 with no duplicate events, no-policy team is a
  pure no-op, cleanup forget → `index_purged=true`, zero RAGFlow residue.
- **M7 — RAGFlow `user_tenant` mirror:** WON'T-DO-UNLESS decision record (docs
  only): unnecessary while the wedge is the only ACL and no native RAGFlow
  UI/API access exists; trigger condition recorded (native RAGFlow UI/API
  access introduced → revisit; a mirror would only ever be a projection of
  wedge memberships, never a second grant path). Recorded in design §10,
  component-status, and the issue.
- **M8 — persisted CI gates:** the three /tmp lead gates ported to
  `scripts/ci/gate_team_shared_reads.py` / `gate_team_corpus.py` /
  `gate_four_surface_matrix.py` — repo-root derived from the script location,
  FK-safe cleanup extended past 0006 (memberships → membership_events →
  to_regclass-guarded 0007/0008 tables → teams), SKIP-clean semantics when the
  live stack is absent (exit 0 + SKIP line), `<gate> RESIDUE: {json}` +
  `GATE REPORT: {json}` lines. See
  [`2026-09-29-m8-ci-lead-gates.md`](2026-09-29-m8-ci-lead-gates.md).

## Verification (final, lead-run)

- Suites: `pytest -q extensions/memory extensions/auth extensions/claude-code-skills extensions/custom_services` → **592 passed**; `pytest -q tests` → **202 passed, 3 skipped**; `ruff check extensions tests scripts` → clean.
- Live gates: M2 self-serve HTTP gate **22/22**; M6 retention gate (live RAGFlow index) all green; persisted CI gates re-run live — `gate_team_shared_reads` **21/21**, `gate_team_corpus` **14/14**, `gate_four_surface_matrix` **17/17** — every one residue 0 (db + RAGFlow datasets).
- Zero git commits; residue 0 after every gate.

## Deferred from this arc (recorded, not gaps)

- Corpus/document retention for team datasets — memory retention purges
  memory projections + their index copies; `corpus_*` documents/datasets are
  NOT purged. Recorded in
  [`../issues/2026-09-29-corpus-retention-deferred.md`](../issues/2026-09-29-corpus-retention-deferred.md).
- Background retention scheduling (enforcement path only; cron is an operator
  decision), moderator role, invite TTL — review-locked deferrals, see the
  plan's NOT-in-scope section.
