# 2026-09-28 — Team shared memory: implementation (M1–M4)

**Status: in_progress.** Owner: kimi-code (lead + dev-worker agents). Depends on:
[`2026-09-27-team-shared-memory-design.md`](2026-09-27-team-shared-memory-design.md)
(design, done). The **contract** is the design doc
[`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md) — §4
(model), §5 (threat model T1–T13), §8 (acceptance mapping), §9 (milestones). This plan
owns execution state only; design questions route back to the design doc. Source issue:
[`../issues/2026-09-27-team-shared-memory-design.md`](../issues/2026-09-27-team-shared-memory-design.md).

## Verification baseline (run before and after every milestone)

```bash
cd <repo>  # apps/agents_memory
source scripts/secrets.sh   # AGENTS_MEMORY_DSN (local PG 18.4)
.venv/bin/python -m pytest -q extensions/memory extensions/auth \
  extensions/claude-code-skills extensions/custom_services
.venv/bin/ruff check extensions tests scripts
```

Live targets: PG 18.4 via `AGENTS_MEMORY_DSN`; RAGFlow at `127.0.0.1:9380` (conda env
`ragflow`, embedding tenant default `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`).
Migration 0005 is the next free number (0001–0004 applied).

Hard rules: TDD (failing test first where practical); **no git commits**; never touch
`secrets.env`, `scripts/render_ragflow_conf.py`, `ragflow/deepdoc/parser/mineru_online.py`;
**zero changes under `ragflow/`**; docs prose English-only; keep each stream's files
disjoint from parallel streams.

## M1 — schema, mint, authorization seams (design §4.2, §4.3, §4.5, §5 T1/T2/T11/T12) — DONE

Wave 1 (4 parallel dev agents, disjoint files):

- **A — migration 0005 + trigger tests.** New
  `extensions/memory/migrations/0005_team_shared_memory.sql` exactly per design §4.2
  (regex CHECK `^team_[0-9a-f]{32}$`; trigger BEFORE INSERT **OR UPDATE OF tenant,
  user_id**; team-shaped tenant ⇒ membership required regardless of `tenant = user_id`;
  uniform generic error messages; no GRANT statements). Find how migrations are applied
  in tests/CI (`migrate.py`, `scripts/ci/provision_test_db.sql`) and make 0005 apply.
  Tests: trigger rejects INSERT/UPDATE without membership; accepts with membership;
  rejects team-tenant `tenant == user_id` smuggle without membership; rejects
  non-team-shaped `tenant != user_id`; idempotent re-apply.
- **B — keymint origin.** `extensions/memory/keymint.py`: `mint_key` gains
  `tenant_origin: str = 'provisioned'`; cap/revoke/list filters →
  `tenant_origin IN ('provisioned','team')`. Tests in `test_keymint.py` (align its
  `tenant != user` fixtures: seed teams+memberships or use `tenant == user`):
  team key counts against cap, listed, revocable.
- **C — HTTP plane.** `extensions/custom_services/langchain_agent/app.py` +
  `orchestrator.py`: derive `sub` from `principal.user_id` in `/provision-key`, `/keys`,
  `DELETE /keys/{id}` and the synthesized claims (`app.py:196`); `/provision-key` gains
  optional `team` field → membership assert → uniform 404-shaped failure (trigger
  violation mapped identically, never 500-with-detail); `require_principal` rejects
  `tenant != user` identities with 403; `run_agent_step` raises on
  `tenant_id != user_id`. Tests in `test_provision_key.py` (+ auth tests): acceptance
  check 3's API half.
- **D — identity seams.** `repo.py`: `Scope` gains `shared: bool = False`;
  `event_group_id()` drops `user_id` when shared (byte-identical otherwise); new shared
  builder `scope_for(identity, namespace, thread_id)` (new module
  `extensions/memory/scopes.py` or repo — pick the fit). `server.py`:
  `KeyResolver.resolve` performs the membership exchange (`tenant != user` ⇒ membership
  assert, failure → `MemoryError(NOT_FOUND)`); `_scope`/`_ns_scope` route through
  `scope_for`. `cli.py`: all 7 inline `Scope(...)` sites + the `am investigations` bypass
  route through `scope_for`. **Fixture alignment sweep**: every test/skill fixture that
  mints `tenant != user` keys (`test_cli.py:81,137`, `test_server*.py` cases,
  `test_server_corpus*.py`, `test_server_forget_purge.py`,
  `memory_client.py:432-445` selftest) moves to `tenant == user` or seeds memberships.
  Tests: uuid5 byte-compat (`shared=False` unchanged; A and B share one team group);
  resolver exchange NOT_FOUND for removed member; scope builder sets `shared`.

Wave 2 (1 agent, after wave 1 lands — touches `cli.py`):

- **E — CLI teams verbs.** `am teams create / list / members / add-member /
  remove-member` (local-DSN admin verbs; last-owner DELETE/demote rejected, T12) +
  `am keys mint --team <id>` (membership assert). Tests.

**Lead gate M1:** suite green + ruff clean; live: apply 0005 to the dev DB; direct-SQL
trigger rejection (INSERT and UPDATE); create team → add member →
`POST /provision-key?team=` with personal credential → team key resolves; removed member
→ NOT_FOUND on a memory tool **and** a corpus tool; `/agent` with team key → 403.

## M2 — shared reads + escalation (design §4.4–§4.6, §5 T3/T5/T6/T13) — DONE (live gate 21/21)

- `_read_filter(scope, alias="")` helper + the **12 enumerated read sites**
  (`repo.py:809-812, 863, 883, 890, 897, 1004, 1018, 1039, 1102, 1135, 1452-1453, 1614`);
  signature changes for `list_investigations` / `list_memories` (take `Scope`);
  **must-not-touch** write/gate sites stay (`454, 682, 1211, 1387-1391, 1528-1529,
  1567-1571`).
- Owner override in `forget_memory`/`redact_claim_content`: author-scoped miss +
  `scope.shared` ⇒ in-transaction role fetch; owner → tenant-scoped re-lookup + distinct
  audit verb (`memory_forgotten_owner_override`); else NOT_FOUND. Server strips reserved
  tag keys (`owner_override`, `actor_sub`, `am_*`) from caller `tags` (T13).
- `redact_quote` wires the `delete_memory(tenant, event_id)` purge seam (T6); `forget`'s
  purge uses `m.event_id` from the lookup (`repo.py:1525`) instead of the 10k pre-scan
  (`server.py:824-829`).
- `recall` tool description gains the team `cross_scope` sentence.
- **Isolation test matrix (acceptance checks 1–2)**: A/B ∈ T, C outsider — every relaxed
  read path; MCP-level via `_guard`; removed member NOT_FOUND on all 19 tools
  (20 after M3's `list_my_teams`); owner
  override + non-owner NOT_FOUND; tag stripping.

**Lead gate M2:** suite green; live two-member team: A writes investigation + general
memory + provenance under team key, B recalls all three; C → NOT_FOUND; owner-override
forget with audit event visible in the event log; redact propagates to the index.

## M3 — team corpus + discovery (design §4.7, §6) — DONE (code + unit tests; live gate in progress)

- MCP `list_my_teams` (personal key → `WHERE user_id = :user`; append to `TOOL_ORDER`;
  update tool-list tests + `scripts/ci/smoke_live_stdio.py:70-90` `EXPECTED_TOOL_ORDER`).
- Team corpus tests under team keys: upload/parse/documents/search; foreign `dataset_id`
  NOT_FOUND; forget→purge targets the team dataset.
- CLI `--team <id>` = client-side key selection (pick configured key whose `tenant`
  matches) for the repo verbs.

**Lead gate M3:** live team corpus upload→parse→search under a team key; smoke script
green (degraded mode); suite + ruff green.

## M4 — parity + closure (design §8 docs row) — DONE (docs + CI smoke + four-surface matrix)

- Skill: two-key pattern documented in `extensions/claude-code-skills/memory/SKILL.md`;
  selftest fixture alignment verified; Skill live exercise via `memory_client.py`.
- `four-surface-parity.md`: `list_my_teams` (MCP-only) + `am teams *` (CLI-only)
  INTENTIONAL rows.
- CI two-key stdio smoke: team/membership fixtures seeded via SQL over the migrate DSN
  (mirror `run_memory_gates.sh` provisioning); assert cross-member recall in smoke.
- Docs: `memory-and-persistence.md` identity section; `component-status.md` status flip;
  architecture README row status; issue → **implemented**; changelog; HANDOFF; this
  plan's checkboxes.

**Lead gate M4 (goal completion criterion):** four surfaces exercised live (API
`/provision-key?team=`, MCP stdio two-key recall, CLI `am teams`/`--team`, Skill
two-key pattern); full suite + ruff green; docs closure complete; residue 0.

## Execution log

- 2026-09-28 — plan opened; M1 wave 1 launched (streams A–D parallel).
- 2026-09-28 — **M1 DONE.** A: migration 0005 applied live (pre-check count 0; 12
  trigger tests). B: keymint `tenant_origin` + filter fixes (14 tests). C: HTTP plane —
  `principal.user_id` derivation, front-door 403 for shared identities, `/provision-key?team=`
  with uniform 404, orchestrator guard, principal remap (101 tests). D: `Scope.shared`,
  uuid5 shared formula, `scopes.py::scope_for`, `KeyResolver.resolve` membership exchange,
  all CLI scope sites, fixture alignment incl. skill selftest (343 tests). E: `teams.py`
  module + `am teams create/list/members/add-member/remove-member` (last-owner guard) +
  `am keys mint --team` (37 tests). **Lead gate: suite 411 passed, ruff clean; live gate
  16/16** (trigger INSERT+UPDATE rejection, CLI team admin, team-key mint via CLI and
  `/provision-key?team=`, uniform 404 for non-member/unknown team, front-door 403 at
  `/agent`+`/keys`, removed member NOT_FOUND on memory **and** corpus tools, remaining
  member unaffected, residue 0).
- 2026-09-28 — **M3 server stream DONE** (CLI `--team` key selection is the parallel CLI
  stream): MCP `list_my_teams` — a personal key lists the caller's memberships (team id,
  display name, role) via the new `teams.list_teams_for_user`; a team key resolves the
  underlying user's rows (uniform `WHERE user_id = identity.user`; the design doc is
  silent on team keys, this is the natural reading and needs no extra gate since the
  membership exchange already passed). Appended to `TOOL_ORDER` (now 20),
  `smoke_live_stdio.py` `EXPECTED_TOOL_ORDER`, and the tool-order test. New
  `test_server_corpus_teams.py` (20 tests): a team key upload/parse/documents/search
  resolves the team dataset; a foreign dataset_id (another team / foreign personal /
  unknown) → NOT_FOUND with the index seam never probed; cross-team dataset isolation;
  a removed member's team key → NOT_FOUND before any corpus call. `test_server.py` +5
  (4 `list_my_teams` tests + 1 extra TOOL_ORDER-parametrized removed-member case).
- 2026-09-28 — **M2 DONE.** `_read_filter` across the enumerated read surface;
  owner override with in-transaction role fetch + distinct audit verbs
  (`memory_forgotten_owner_override` / `claim_content_redacted_owner_override`)
  + server-side reserved-tag stripping (T13); `redact_quote` index purge +
  `forget` `event_id` fix (T6); isolation test matrix (acceptance checks 1–2).
  **Lead gate: live 21/21** — two-member cross-recall (investigation + general +
  provenance), outsider NOT_FOUND, owner-override forget audited, non-owner
  override NOT_FOUND, redact propagates to the index, removed-member revocation.
  En route: `ensure_dataset` made single-flight (`threading.Lock` +
  double-checked cache) — concurrent `_INDEX_WORKERS` projections had raced
  lookup-or-create and RAGFlow deduplicated the name to `<name>(1)`, splitting
  writes across two datasets.
- 2026-09-28 — **M3 CLI stream DONE:** `--team <id>` client-side key selection
  on the 7 repo verbs via the team-key keyring (`$AGENTS_MEMORY_TEAM_KEYRING`,
  default `~/.config/agents_memory/team_keys.json`; `--team` and `--api-key`
  mutually exclusive — the wire call just presents the selected key). Suite now
  **484 collected**, ruff clean.
- 2026-09-28 — **M4 docs stream DONE** (this stream): SKILL.md two-key pattern
  (personal key + team key per team; `list_my_teams` discovery; minting;
  member-visibility + privacy gates; tool-count refresh — 20 MCP tools, skill
  wraps the 16 personal verbs); `four-surface-parity.md` INTENTIONAL rows
  (`list_my_teams` MCP-only, `am teams *` CLI-only local-DSN admin, `--team`
  client-side not wire) + 20-tool counts + team-scope section;
  `memory-and-persistence.md` identity section (tenant_origin, membership
  exchange, uuid5 team scope, `agent-memory::<team_id>` dataset);
  `component-status.md` team row + 20-tool rows; architecture README index;
  issue marked IMPLEMENTED (design §10 items left open); dated changelog;
  HANDOFF rewritten as pickup brief. **Left unchecked on purpose: M3 live gate
  (in progress) and the M4 CI two-key stdio smoke** (SQL-seeded team fixtures
  mirroring `run_memory_gates.sh` provisioning).
- 2026-09-28 — **M3 lead gate PASSED 14/14 live:** team corpus
  upload→parse→DONE→cross-member search; foreign `dataset_id` NOT_FOUND both
  directions; `list_my_teams` roles (owner/member/outsider-empty, team key
  resolves the underlying user); CLI `--team` keyring selection live; removed
  member NOT_FOUND on corpus tools; residue 0.
- 2026-09-28 — **M4 CI smoke stream DONE:** `smoke_live_stdio.py` two-key pass —
  team seeded via `teams.create_team` + `keymint.mint_key` over
  `AGENTS_MEMORY_DSN` (trigger exercised, not bypassed), three real stdio
  sessions (team round-trip; personal `cross_scope` isolation, 0 leaks;
  removed-member closed NOT_FOUND), FK-safe cleanup + `TWO-KEY RESIDUE` line,
  clean SKIP without the live stack. Live run green, residue zero. Suite
  658 passed (extensions + `tests/`), ruff clean.
- 2026-09-28 — **M4 lead gate PASSED 17/17 live (four-surface matrix):** API —
  live `:8009` service: member `/provision-key {team}` → 200 `sk_am_`,
  non-member + unknown team → the same 404 `team not found`, team key at the
  front door → 403, the HTTP-minted team key writes+reads the team scope
  end-to-end. MCP — the real-stdio two-key smoke above. CLI — `am teams list`,
  `am remember/recall --team` via the keyring, personal key never sees the team
  note. Skill — SKILL.md documents the two-key pattern the other legs
  exercised. Residue 0; the `:8009` service was stopped after the gate.
  **Plan complete: M1–M4 DONE.**
