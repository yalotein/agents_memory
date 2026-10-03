# 2026-09-28 — Team shared memory: M1–M3 implemented (+ M4 docs closure)

## What changed

The 2026-09-27 shared-memory audit's last headline — **team/shared memory** — is
implemented per the load-bearing design
[`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md)
(option (b), key-bound team scopes), across four milestones in
[`../plans/2026-09-28-team-shared-memory-implementation.md`](../plans/2026-09-28-team-shared-memory-implementation.md):

- **M1 — schema, mint, authorization seams.** Migration
  `0005_team_shared_memory.sql` (`teams` + `memberships`, regex CHECK, and a
  trigger on INSERT **or** UPDATE of `(tenant, user_id)` making shared-scope keys
  unmintable/unre-scopable without membership); keymint `tenant_origin` +
  cap/revoke/list filter fixes (team keys count against the member's cap and are
  listed/revocable like personal keys); `/provision-key?team=` with
  `principal.user_id` derivation and a uniform 404-shaped failure; HTTP front
  door rejects shared-scope identities (403); per-request membership exchange in
  `KeyResolver.resolve` (removed member → NOT_FOUND); `Scope.shared` +
  `scopes.py::scope_for` + the uuid5 shared event-group formula; CLI
  `am teams create/list/members/add-member/remove-member` (last-owner guard) +
  `am keys mint --team`; ~15 fixture/selftest alignments.
- **M2 — shared reads + the escalation path.** One `_read_filter` helper across
  the enumerated read surface; author-only `forget`/`redact` gates preserved,
  plus an audited owner override (in-transaction role fetch, distinct repo-emitted
  verbs `memory_forgotten_owner_override` / `claim_content_redacted_owner_override`,
  server-side reserved-tag stripping); `redact_quote` now purges the RAGFlow
  index and `forget` purges via the lookup row's `event_id`; isolation test
  matrix.
- **M3 — team corpus + discovery.** Corpus upload/parse/documents/search under
  team keys resolve the per-team dataset `agent-memory::<team_id>` (foreign
  `dataset_id` → NOT_FOUND, seam never probed); MCP `list_my_teams` (tool #20,
  registered LAST; the MCP surface is now **20 tools**); CLI `--team <id>` =
  client-side key selection over the team-key keyring (`$AGENTS_MEMORY_TEAM_KEYRING`,
  default `~/.config/agents_memory/team_keys.json`).
- **Concurrency fix en route (extensions/memory/ragflow_index.py):**
  `ensure_dataset` is now single-flight (`threading.Lock` + double-checked
  cache). Concurrent `_INDEX_WORKERS` projections had raced lookup-or-create;
  RAGFlow deduplicated the colliding name to `<name>(1)`, silently splitting
  writes across two datasets.
- **M4 — parity + docs closure (this stream).** SKILL.md two-key pattern;
  `four-surface-parity.md` INTENTIONAL rows (`list_my_teams` MCP-only, `am
  teams *` CLI-only, `--team` client-side) + 20-tool counts;
  `memory-and-persistence.md` identity section; `component-status.md` status
  flip; architecture README; issue marked implemented; HANDOFF; this changelog.
- **M4 — CI two-key stdio smoke (same day).** `smoke_live_stdio.py` seeds a
  team + membership + team key over `AGENTS_MEMORY_DSN` (via
  `teams.create_team`/`keymint.mint_key`, so the 0005 trigger is exercised),
  then runs three real stdio sessions: team round-trip
  (remember/recall + investigation finding), personal `cross_scope` isolation
  (0 leaks), removed-member closed NOT_FOUND. FK-safe cleanup with a
  `TWO-KEY RESIDUE` summary; clean SKIP without the live stack.

## Why

Requirement "team + individual shared memory" (`shared-memory-fit.md`) is the
platform's founding goal and the only audit headline still unmet on 2026-09-27.
The design (option (b)) keeps the wedge as the only ACL: team scopes ride on
team keys, rows keep their author, and authorization happens at identity
resolution — so every personal-memory guarantee (event sourcing, redaction
cascade, provenance, honest degradation, `sk_am_` auth) survives unchanged.

## Evidence

- Suite: **484 tests collected** (`pytest --collect-only` over
  `extensions/memory extensions/auth extensions/claude-code-skills
  extensions/custom_services`, re-verified 2026-09-28); ruff clean per the
  milestone gates.
- **M1 live gate 16/16:** trigger INSERT+UPDATE rejection; CLI team admin;
  team-key mint via CLI and `/provision-key?team=`; uniform 404 for
  non-member/unknown team; front-door 403 at `/agent` + `/keys`; removed member
  NOT_FOUND on memory **and** corpus tools; remaining member unaffected;
  residue 0.
- **M2 live gate 21/21:** two-member team cross-recall (investigation + general
  + provenance); outsider NOT_FOUND; owner-override forget with the audit event
  in the event log; non-owner override → NOT_FOUND; redact propagates to the
  index; removed-member revocation.
- **M3 live gate 14/14:** team corpus upload→parse→DONE→cross-member search;
  foreign `dataset_id` NOT_FOUND both directions; `list_my_teams` roles;
  CLI `--team` keyring selection live; removed-member corpus NOT_FOUND;
  residue 0.
- **M4 four-surface live matrix 17/17:** live HTTP `:8009` — member
  `/provision-key {team}` → 200, non-member/unknown team → the same 404
  `team not found` (T2), team key at the front door → 403, HTTP-minted team key
  writes+reads the team scope; MCP real-stdio two-key smoke (team round-trip,
  personal isolation 0 leaks, removed-member NOT_FOUND, residue zero); CLI
  `am teams list` + `remember`/`recall --team`; SKILL.md two-key pattern
  present.
- Tool-surface check: `EXPECTED_TOOL_ORDER` in `scripts/ci/smoke_live_stdio.py`
  lists all 20 tools with `list_my_teams` last.

## Follow-ups
- Deferred by design (design doc §10), unchanged: membership audit table,
  self-serve team API + invite-acceptance flow, `/agent` team semantics, A2A
  memory contact, multi-key MCP hosting, per-team retention/redaction policies,
  RAGFlow `user_tenant` mirror.
