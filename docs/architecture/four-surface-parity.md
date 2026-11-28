# Four-surface parity: memory-surface audit (2026-09-27)

This page is a **historical record**. It keeps the 2026-09-27 to 2026-09-29 audit of whether
the memory features could be used the same way from every surface, and which differences
were deliberate at the time. Read it for the reasoning behind today's surface boundaries.
For the current state, read [`tool-surface-parity.md`](tool-surface-parity.md): its
generated [parity table](tool-surface-parity.md#parity) lists every tool on every surface
today.

The rule for new work is that new capabilities line up across the Workbench, MCP and the
Skill. Older differences recorded here stay documented and are not being retrofitted
automatically.

**What changed since this audit.** Routes and verbs below use their 2026-09 names. The 0.2
root HTTP aliases (`/login`, `/tenant`, `/provision-key`, `/keys`, `/teams`, `/agent` and
others) and the old Skill verb names were removed in 0.3.0; the current routes are listed in
[`orchestrator.md`](orchestrator.md#routes), and the upgrade steps are in
[Upgrading to 0.3](../usage/upgrading-to-0.3.md). Line numbers cite the code as it was on the
audit dates.

## The question and the answer

**Question:** for *personal* memory, can the API, MCP, the CLI and the Skill all be used
across the same scenarios, and do their functions match?

**Answer at the time:** yes, by design and in code.

- The **MCP server** is the full memory surface (20 tools).
- The **Skill** fully drives it: its 16 verbs map to the 16 personal-memory tools.
- The **CLI** (`am`) is a thin wrapper for human operators over the same repository code: the
  read and operator verbs plus a deliberate subset of writes.
- The **API** is the orchestrator's front door: sign-in plus one agent step that recalls and
  remembers internally. It is not a raw verb surface.

Every cell below cites code.

**Context.** The audit was one work stream of the plan
[`../plans/2026-09-27-embedding-corpus-parity-fixes.md`](../plans/2026-09-27-embedding-corpus-parity-fixes.md)
(called *stream C* there; *stream B* was the parallel corpus-ingest work that added the
`corpus_*` tools the same day). Companion page:
[`personal-memory-scenarios.md`](personal-memory-scenarios.md). The team section below adds
the team shared-memory surface from 2026-09-28 and its follow-up milestones of 2026-09-29
(called M2, M3, M5 and M6 in [`team-shared-memory.md`](team-shared-memory.md)): the
self-serve team HTTP API (M2), team keys on the agent route (M3), the per-call `key_alias`
parameter (M5) and the retention CLI verbs (M6).

## Legend

- **yes**: exposed.
- **partial**: exposed in a different or reduced shape.
- **—**: not exposed. Every such cell is explained in the [gap ledger](#gap-ledger) as
  CLOSED, INTENTIONAL or DEFERRED.

## Verb by surface

Skill verbs are `memory_client.py` subcommands; CLI verbs are `am` subcommands. Both map
one-to-one onto an MCP tool, and the citations name where each mapping lives.

| # | MCP tool | MCP | Skill (`memory_client.py`) | CLI (`am`) | API (:8009) |
|---|----------|:---:|------------------------------|------------|-------------|
| 1 | `start_investigation` | yes `server.py:369` | yes `start` — `_VERBS:227`, parser `:291` | yes `am start` — `cli.py:166`, `cli.py:560` | — INTENTIONAL |
| 2 | `record_finding` | yes `server.py:406` | yes `record-finding` — `_VERBS:228` | — DEFERRED | — INTENTIONAL |
| 3 | `record_ruled_out` | yes `server.py:442` | yes `record-ruled-out` — `_VERBS:232` | — DEFERRED | — INTENTIONAL |
| 4 | `record_claim_provenance` | yes `server.py:474` | yes `record-provenance` — `_VERBS:239` | — DEFERRED | — INTENTIONAL |
| 5 | `recall_investigation` | yes `server.py:523` | yes `recall` — `_VERBS:247` | yes `am recall <id>` — `cli.py:110`, `cli.py:470` | — INTENTIONAL |
| 6 | `what_have_we_ruled_out` | yes `server.py:558` | yes `ruled-out` — `_VERBS:248` | yes `am ruled-out` — `cli.py:184`, `cli.py:589` | — INTENTIONAL |
| 7 | `provenance_for` | yes `server.py:584` | yes `provenance` — `_VERBS:249` | — DEFERRED | — INTENTIONAL |
| 8 | `redact_quote` | yes `server.py:613` | yes `redact-quote` — `_VERBS:250` | yes `am redact-quote` — `cli.py:148`, `cli.py:528` | — INTENTIONAL |
| 9 | `list_investigations` | yes `server.py:645` | yes `list` — `_VERBS:251` | yes `am investigations` — `cli.py:91`, `cli.py:449` | — INTENTIONAL |
| 10 | `remember` | yes `server.py:679` | yes `remember` — `_VERBS:252`, parser `:337` | yes `am remember` — `cli.py:196`, `cli.py:609` | partial: indirect — `/agent` step calls `repo.record_memory` (`orchestrator.py:72`) |
| 11 | `recall` (general) | yes `server.py:711` | yes `recall-memories` — `_VERBS:253`, parser `:344` | partial: `am recall --cross-scope` (union form only) — `cli.py:470` | partial: indirect — `/agent` step calls `repo.recall_memories` (`orchestrator.py:68`) |
| 12 | `forget` | yes `server.py:758` | yes `forget` — `_VERBS:257`, parser `:360` | yes `am forget` — `cli.py:226`, `cli.py:635` | — INTENTIONAL |
| 13 | `recall_latest` | yes `server.py:783` | yes `recall-latest` — `_VERBS:258` | — INTENTIONAL | — INTENTIONAL |
| 14 | `list_my_memory` | yes `server.py:815` | yes `list-my-memory` — `_VERBS:259` | partial: `am recall --cross-scope` covers the union read; namespace listing is Skill/MCP-side | — INTENTIONAL |
| 15 | `search_memory` | yes `server.py:844` | yes `search-memory` — `_VERBS:260` | — INTENTIONAL | — INTENTIONAL |
| 16 | `search_corpus` | yes `server.py:1009` | yes `search-corpus` — `_VERBS:261` (degraded envelope passes through) | — INTENTIONAL | — INTENTIONAL |
| — | `corpus_upload` (corpus-ingest work) | yes `server.py:873` | — INTENTIONAL | — INTENTIONAL | — INTENTIONAL |
| — | `corpus_parse` (corpus-ingest work) | yes `server.py:922` | — INTENTIONAL | — INTENTIONAL | — INTENTIONAL |
| — | `corpus_documents` (corpus-ingest work) | yes `server.py:966` | — INTENTIONAL | — INTENTIONAL | — INTENTIONAL |
| — | `list_my_teams` (team discovery, 2026-09-28) | yes `server.py:1256` | yes `list-my-teams` — `memory_client.py:264` (added 2026-09-29, closing a same-day gap — [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md)) | — INTENTIONAL (see team section) | — INTENTIONAL (see team section) |

### Identity and auth (every surface accepts the same `sk_am_` key)

| Capability | MCP | Skill | CLI | API |
|---|:---:|:---:|:---:|:---:|
| Key → `(tenant, user)` identity | yes `KeyResolver` — `server.py:99` | yes, passes the key per call — `memory_client.py:199` | yes, `KeyResolver` reuse — `cli.py:47`, `_presented_key` `cli.py:658` | yes, dual-plane `require_principal` — `app.py:100` |
| Team key → team scope (membership checked per request) | yes `KeyResolver.resolve` — `server.py:148` | yes, same per-call key mechanism | yes, team-key keyring + `--team` client-side — `cli.py:106`, `:817` | — INTENTIONAL (front door rejected shared identities with 403) |
| Key lifecycle (mint, list, revoke) | — (assumes a minted key) | — (same) | yes `am keys mint/list/revoke --local` — `cli.py:273`, `:297`, `:321` | yes `/provision-key`, `/keys`, `/keys/{id}` — `app.py:474`, `:514`, `:541` |
| Login and session (orchestrator) | — INTENTIONAL | — INTENTIONAL | yes `am login`/`logout` — `cli.py:237`, `:259` | yes `/am/v1/auth/session`, `/am/v1/auth/magic-link` (then aliased as `/login`, `/magic-link`; no `/refresh` since the switch to native sign-in) — `app_routes_auth.py` |

## Why each surface had the scope it had

**API (:8009): the orchestrator's front door and the self-serve team API.** Its routes were
sign-in and agent entry (`/health` `app.py:397`, `/login` `:402`, `/tenant` `:426`, `/agent`
`:446`, `/magic-link` `:461`, `/provision-key` `:474`, `/keys` `:514`, `/keys/{key_id}`
`:541`), plus the self-serve team API added on 2026-09-29: `POST /teams`,
`POST /teams/{tenant}/invites`, `POST /invites/{id}/accept`, `POST /invites/{id}/decline`,
`POST /teams/{tenant}/members/{sub}/role` and `DELETE /teams/{tenant}/members/{sub}`. Those
accept personal credentials only, and every failure gives the same closed 404.

The only memory verbs behind the API are the ones the agent step needs: `recall_memories`
before it answers and `record_memory` after (`orchestrator.py:68`, `:72`, namespace
`agent`). Since 2026-09-29 a **team key may drive `/agent`** (`require_agent_principal`):
the step recalls and remembers across the team, and the response shows `tenant_id` and
`sub`, which then differ. Management routes (`/tenant`, `/keys`, `/provision-key`, all
`/teams*`) still refuse team keys with 403. Exposing the other memory verbs over HTTP would
duplicate the MCP surface with a second auth contract. The front door is where agents
*converse*; the memory verbs reach the same store through MCP, the Skill or the CLI.

**MCP (`python -m agents_memory.memory`): the full memory surface.** It has all 16
personal-memory tools plus retrieval and the three corpus-ingest tools, and since 2026-09-28
team discovery with `list_my_teams` (registered after the annotation tools; `TOOL_ORDER` in
`server.py` sets the order, memory verbs first). The server owns authentication
(`KeyResolver`, including the per-request team membership check), scope enforcement and the
closed error envelope. Every other surface either drives it (the Skill) or calls the same
repository behind the same identity resolution (the CLI and `/agent`).

**Team scope (2026-09-28, milestones M1–M3 of
[`team-shared-memory.md`](team-shared-memory.md)).** Team access is a *different key*, not a
new parameter. A team key (`tenant = team_id`, `user_id = member sub`) reaches the team's
memory through the same personal verbs, and `list_my_teams` (MCP-only in the first version)
is how an agent finds its teams. The differences beyond the main table:

| Capability | MCP | Skill | CLI (`am`) | API (:8009) |
|---|:---:|:---:|:---:|:---:|
| `list_my_teams` (team discovery) | yes `server.py:1256` | yes `list-my-teams` — `memory_client.py:264` (2026-09-29; same-day gap closed, see [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md)) | — INTENTIONAL | — INTENTIONAL |
| `am teams create/list/members/add-member/remove-member` | — INTENTIONAL | — INTENTIONAL | yes `teams.py`, `cli.py:1409-1463` (local-DSN admin) | — INTENTIONAL (the self-serve API below replaced the first CLI-only plan) |
| Team-key mint (`--team <id>`) | — (key presented per call) | — (same) | yes `am keys mint --team` — `cli.py:327` | yes `POST /provision-key?team=` — `app.py:474` |
| `--team <id>` key selection on the 7 repo verbs | n/a | n/a | yes, client-side key pick, not a wire feature — `cli.py:106-115`, `:795-817` | n/a |
| `/teams*` self-serve team API (six routes) | n/a | n/a | n/a | yes `POST /teams`, `/teams/{t}/invites`, `/invites/{id}/accept`, `/invites/{id}/decline`, `/teams/{t}/members/{sub}/role`, `DELETE …/members/{sub}` (2026-09-29) — personal credentials only; team keys get 403 at every management route |
| `key_alias` parameter (all 20 MCP tools; **removed in 0.2.0-rc1**, the alias now comes from `AGENTS_MEMORY_KEY_ALIAS`) | yes, optional, resolved inside `_guard` over `AGENTS_MEMORY_KEYRING` | — INTENTIONAL (per-call key mechanism unchanged) | n/a (the CLI uses its own keyrings) | n/a |
| `am teams retention set\|enforce --local --by` | n/a | n/a | yes, owner-only policy and enforcement, local-DSN admin | — INTENTIONAL (the admin plane is CLI-local) |
| `/agent` under a team key | n/a | n/a | n/a | partial: ADMITTED via `require_agent_principal`: team recall and team writes; the response shows `tenant_id` and `sub` (they differ); management routes still 403 |

Team scope never mixes with personal scope (the key is the grant), so the 16 personal-verb
rows above behave the same under both kinds of key; only the memory they address changes.
The Skill documents the two-key pattern in its SKILL.md. The CLI resolved `--team` against
the team-key keyring (`$AGENTS_MEMORY_TEAM_KEYRING`, default
`~/.config/agents_memory/team_keys.json`) at the time.

**CLI (`am`): a thin wrapper for human operators.** Every `am` memory verb resolves the same
`sk_am_` identity and calls the same `MemoryRepo` methods the MCP tools call; the CLI never
parses keys, scopes or time itself (`cli.py:1-21`). Its verbs are chosen for operators:
discover (`investigations`), resume (`recall`, `start`), audit (`ruled-out`), keep and erase
personal notes (`remember`, `forget`), redact personal data (`redact-quote`), and bootstrap
keys (`keys … --local`) and sign in. Writes shaped for agents (`record-finding` and the
others) and agent conveniences (`recall_latest`) stay on MCP and the Skill (see the ledger).

**Skill (`agents_memory/claude-code-skills/agents-memory/`): the agent's driver for MCP.** The
Skill starts the real server over stdio and talks to it with the official `mcp` client
(`MemorySession` in `memory_client.py`), so it exercises exactly what any MCP host does.
Since 0.2.0 its subcommands and flags are generated from the verb registry
(`agents_memory/memory/verbs.py`): one subcommand per MCP tool (the tool name with dashes) and
one flag per schema argument, pinned by `test_memory_skill.py`. The old Skill verb names
(`recall`, `recall-memories`, `start`, …) were kept as deprecated aliases in 0.2.x and
removed in 0.3.0. Design notes: [`memory-skill-design.md`](memory-skill-design.md).

## Gap ledger

**CLOSED by this audit (2026-09-27):**

- The Skill lacked `remember`, general `recall`, `forget`, `recall_latest`,
  `list_my_memory`, `search_memory` and `search_corpus`; all 7 were added
  (`memory_client.py:252-261`, parsers `:337-380`). The selftest grew from 13 to 22 steps,
  including the honest degraded-result contract (`memory_client.py:853-947`), and cleanup
  was widened to memory rows (`:451-520`). Evidence:
  [`../changelogs/2026-09-27-four-surface-parity.md`](../changelogs/2026-09-27-four-surface-parity.md).
- The CLI lacked `start`, `ruled-out`, `remember` and `forget`; they were added as thin calls
  into the repository (`cli.py:560`, `:589`, `:609`, `:635`) with 9 live DB tests.
- The CLI `recall` exact-scope gap: `am recall` only offered the investigation form, and the
  `--cross-scope` union form already existed. No change.

**INTENTIONAL (one-line reasons):**

- API: no raw memory verbs (it is the front door; see above). The internal remember and
  recall of `/agent` are the designed extent.
- CLI `record-finding`, `record-ruled-out`, `record-provenance`, `provenance`: these capture
  agent work, which the agent surfaces (MCP and the Skill) own; the CLI is for operators.
  Recorded as DEFERRED below instead.
- CLI `recall_latest`: an agent convenience for "I do not know the thread_id"; operators use
  `am investigations` or `am recall --cross-scope`.
- CLI `search_memory`, `search_corpus` and all `corpus_*`: retrieval belongs to MCP and
  RAGFlow; repeating RAGFlow's settings in the CLI would make a second retrieval stack, not
  a thin wrapper.
- Skill `corpus_*`: the same retrieval reasoning; also owned by the corpus-ingest work.
- MCP key-lifecycle tools: keys are minted elsewhere (CLI or API) and *presented* to MCP on
  each call, by design.
- `list_my_teams` (2026-09-28): **MCP-only in the first version**, because team discovery is
  a concern of the agent runtime; Skill and CLI users hold explicit keys and pick one per
  call (`--api-key` / `--team`). **Reopened as a gap on 2026-09-29 and closed the same
  day:** the Skill gained `list-my-teams` (`memory_client.py:264`) so the two-key pattern in
  its SKILL.md is complete —
  [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md).
- `am teams create/list/members/add-member/remove-member` (2026-09-28): **CLI-only**, a
  local-DSN admin plane for team owners. Membership admin over MCP or the API was deferred
  by design (§4.3 of [`team-shared-memory.md`](team-shared-memory.md); the self-serve team
  API was a §10 deferred item).
- `--team <id>` on the 7 repo verbs (2026-09-28): **client-side key selection, not a wire
  feature**. The CLI picks the configured key whose tenant matches and sends an ordinary
  request; nothing on the wire carries a team parameter.
- HTTP team behavior (2026-09-28, replaced 2026-09-29): the first version allowed no
  shared-scope identity at the front door and had one HTTP team touchpoint
  (`POST /provision-key?team=`). The 2026-09-29 follow-ups replaced that: the six `/teams*`
  routes accept personal credentials only (team keys get 403), and `/agent` ADMITS team keys
  via `require_agent_principal`, while `/tenant`, `/keys`, `/provision-key` and `/teams*`
  still refuse them.

**DEFERRED (reported to the technical lead for an issue file):**

- CLI `record-finding`, `record-ruled-out`, `record-provenance`, `provenance`: they would be
  thin over the same repository (methods at `repo.py:472`, `:535`, `:586`, `:1023`) but were
  outside this audit's list. The natural home is a follow-up on
  [`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md) (a
  resolved record; reopen or replace it).

## Verification pointers

- **Live acceptance suite (since 0.2.2).** The parity evidence above is replayed live on
  every release by `scripts/acceptance/run.sh`: the `personas` scenario drives each test
  persona over `/am/v1`, remote MCP, stdio MCP, the CLI, the Skill and the gateway. It
  replaced the 2026-09-29 real-user scenario gate (86/86 twice, residue 0; evidence:
  [`../changelogs/2026-09-29-real-user-acceptance.md`](../changelogs/2026-09-29-real-user-acceptance.md)).
  Operator recipe: [`../usage/acceptance.md`](../usage/acceptance.md).
- Suites at audit time: `pytest -q agents_memory/claude-code-skills agents_memory/memory
  agents_memory/auth` — 240 passed (199 before the audit, plus 41: this audit's 14 new tests and
  the corpus-ingest tests).
- Skill selftest: `memory_client.py selftest` → **22/22 PASS** (live Postgres, two stdio
  sessions, zero residue verified by a direct scoped count).
- CLI live check: mint → `start` → `remember` → `forget` → `ruled-out` → revoke over real
  Postgres, zero residue.
- Lint: `ruff check` clean on all touched files.
