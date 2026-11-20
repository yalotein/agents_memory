# Four-surface parity — memory-surface audit (2026-09-27)

> **Historical snapshot.** This document records the 2026-09-27/29 memory-verb audit and its
> then-intentional surface boundaries. The current cross-surface product requirement and 2026-11
> capability inventory live in [`tool-surface-parity.md`](tool-surface-parity.md). New capabilities
> should align across Workbench, MCP, and Skill; legacy differences remain documented and are not
> automatically being retrofitted. The Workbench has a workspace chooser, a team member list and team creation. It has no tool console; task screens arrive in 0.2.0.

> Counts and parity statements below describe the September 2026 snapshot only; current tool and Skill coverage is maintained in [`tool-surface-parity.md`](tool-surface-parity.md).

**Question:** for *personal* memory, are API / MCP / CLI / Skill all usable across
scenarios, and are their functions matched consistently?

**Answer:** yes, by design and now by code. The **MCP server is the full memory
verb surface** (20 tools), the **Skill is a full-parity driver of it** (16 skill
verbs ↔ the 16 personal-memory tools, naming collision resolved), the **CLI is a
thin human-operator wrapper over the same repo seam** (read/operator verbs plus a
deliberate subset of writes), and the **API is the orchestrator front door**
(auth + one agent step that internally recalls and remembers — not a raw verb
surface). Ground truth below; every cell cites code.

Stream: [`../plans/2026-09-27-embedding-corpus-parity-fixes.md`](../plans/2026-09-27-embedding-corpus-parity-fixes.md)
stream C. Companion: [`personal-memory-scenarios.md`](personal-memory-scenarios.md).
**Team-scope additions (2026-09-28; followups 2026-09-29):** a separate section below the matrix records
the team shared-memory surface — one new MCP tool (`list_my_teams`), the CLI-only
`am teams *` admin verbs, and the `--team` client-side key-selection flag — plus the
followups M2/M3/M5/M6 rows: the `/teams*` self-serve HTTP API, the optional
`key_alias` param on all 20 MCP tools, the retention CLI verbs, and the
`/agent` team-principal contract.

> **Line-number caveat:** the matrix citations are against the 2026-09-27 tree
> for the personal-verb rows; the corpus trio (`corpus_upload` / `corpus_parse` /
> `corpus_documents`) landed the same day (stream B) and the `list_my_teams` row
> cites the 2026-09-28 tree. The old "stream B in flight" note is retired.

## Legend

✅ exposed · 🟡 partial / different shape · — not exposed (see the gap ledger
below the matrix: every non-✅ cell is CLOSED, INTENTIONAL, or DEFERRED)

## Verb × surface matrix

Skill verbs are `memory_client.py` subcommands; CLI verbs are `am` subcommands.
Both map 1:1 onto an MCP tool — citations name the mapping's home.

| # | MCP tool | MCP | Skill (`memory_client.py`) | CLI (`am`) | API (:8009) |
|---|----------|:---:|------------------------------|------------|-------------|
| 1 | `start_investigation` | ✅ `server.py:369` | ✅ `start` — `_VERBS:227`, parser `:291` | ✅ `am start` — `cli.py:166`, `cli.py:560` | — INTENTIONAL |
| 2 | `record_finding` | ✅ `server.py:406` | ✅ `record-finding` — `_VERBS:228` | — DEFERRED | — INTENTIONAL |
| 3 | `record_ruled_out` | ✅ `server.py:442` | ✅ `record-ruled-out` — `_VERBS:232` | — DEFERRED | — INTENTIONAL |
| 4 | `record_claim_provenance` | ✅ `server.py:474` | ✅ `record-provenance` — `_VERBS:239` | — DEFERRED | — INTENTIONAL |
| 5 | `recall_investigation` | ✅ `server.py:523` | ✅ `recall` — `_VERBS:247` | ✅ `am recall <id>` — `cli.py:110`, `cli.py:470` | — INTENTIONAL |
| 6 | `what_have_we_ruled_out` | ✅ `server.py:558` | ✅ `ruled-out` — `_VERBS:248` | ✅ `am ruled-out` — `cli.py:184`, `cli.py:589` | — INTENTIONAL |
| 7 | `provenance_for` | ✅ `server.py:584` | ✅ `provenance` — `_VERBS:249` | — DEFERRED | — INTENTIONAL |
| 8 | `redact_quote` | ✅ `server.py:613` | ✅ `redact-quote` — `_VERBS:250` | ✅ `am redact-quote` — `cli.py:148`, `cli.py:528` | — INTENTIONAL |
| 9 | `list_investigations` | ✅ `server.py:645` | ✅ `list` — `_VERBS:251` | ✅ `am investigations` — `cli.py:91`, `cli.py:449` | — INTENTIONAL |
| 10 | `remember` | ✅ `server.py:679` | ✅ `remember` — `_VERBS:252`, parser `:337` | ✅ `am remember` — `cli.py:196`, `cli.py:609` | 🟡 indirect — `/agent` step calls `repo.record_memory` (`orchestrator.py:72`) |
| 11 | `recall` (general) | ✅ `server.py:711` | ✅ `recall-memories` — `_VERBS:253`, parser `:344` | 🟡 `am recall --cross-scope` (union form only) — `cli.py:470` | 🟡 indirect — `/agent` step calls `repo.recall_memories` (`orchestrator.py:68`) |
| 12 | `forget` | ✅ `server.py:758` | ✅ `forget` — `_VERBS:257`, parser `:360` | ✅ `am forget` — `cli.py:226`, `cli.py:635` | — INTENTIONAL |
| 13 | `recall_latest` | ✅ `server.py:783` | ✅ `recall-latest` — `_VERBS:258` | — INTENTIONAL | — INTENTIONAL |
| 14 | `list_my_memory` | ✅ `server.py:815` | ✅ `list-my-memory` — `_VERBS:259` | 🟡 `am recall --cross-scope` covers the union read; namespace listing is Skill/MCP-side | — INTENTIONAL |
| 15 | `search_memory` | ✅ `server.py:844` | ✅ `search-memory` — `_VERBS:260` | — INTENTIONAL | — INTENTIONAL |
| 16 | `search_corpus` | ✅ `server.py:1009` | ✅ `search-corpus` — `_VERBS:261` (degraded envelope passes through) | — INTENTIONAL | — INTENTIONAL |
| — | `corpus_upload` *(stream B)* | ✅ `server.py:873` | — INTENTIONAL | — INTENTIONAL | — INTENTIONAL |
| — | `corpus_parse` *(stream B)* | ✅ `server.py:922` | — INTENTIONAL | — INTENTIONAL | — INTENTIONAL |
| — | `corpus_documents` *(stream B)* | ✅ `server.py:966` | — INTENTIONAL | — INTENTIONAL | — INTENTIONAL |
| — | `list_my_teams` *(team discovery, 2026-09-28)* | ✅ `server.py:1256` | ✅ `list-my-teams` — `memory_client.py:264` (added 2026-09-29; was a same-day gap, now closed — [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md)) | — INTENTIONAL (see team section) | — INTENTIONAL (see team section) |

### Identity / auth row (every surface authenticates the same `sk_am_` key)

| Capability | MCP | Skill | CLI | API |
|---|:---:|:---:|:---:|:---:|
| Key → `(tenant, user)` identity | ✅ `KeyResolver` — `server.py:99` | ✅ passes the key per call — `memory_client.py:199` | ✅ `KeyResolver` reuse — `cli.py:47`, `_presented_key` `cli.py:658` | ✅ dual-plane `require_principal` — `app.py:100` |
| Team key → team scope (per-request membership exchange) | ✅ `KeyResolver.resolve` — `server.py:148` | ✅ same per-call key mechanism | ✅ team-key keyring + `--team` client-side — `cli.py:106`, `:817` | — INTENTIONAL (front door rejects shared identities, 403) |
| Key lifecycle (mint/list/revoke) | — (assumes a minted key) | — (same) | ✅ `am keys mint/list/revoke --local` — `cli.py:273`, `:297`, `:321` | ✅ `/provision-key`, `/keys`, `/keys/{id}` — `app.py:474`, `:514`, `:541` |
| Login/session (orchestrator) | — INTENTIONAL | — INTENTIONAL | ✅ `am login`/`logout` — `cli.py:237`, `:259` | ✅ `/am/v1/auth/session`, `/am/v1/auth/magic-link` (aliases `/login`, `/magic-link`; no `/refresh` since rescue P5-2) — `app_routes_auth.py` |

## Intentional scope (one paragraph per surface)

**API (:8009) — the orchestrator front door + the self-serve team management surface.**
Its routes are auth + agent entry (`/health` `app.py:397`, `/login` `:402`,
`/tenant` `:426`, `/agent` `:446`, `/magic-link` `:461`,
`/provision-key` `:474`, `/keys` `:514`, `/keys/{key_id}` `:541`) plus the
self-serve team API from followups M2 (2026-09-29): `POST /teams`,
`POST /teams/{tenant}/invites`, `POST /invites/{id}/accept`,
`POST /invites/{id}/decline`, `POST /teams/{tenant}/members/{sub}/role`,
`DELETE /teams/{tenant}/members/{sub}` — personal principals only, every
failure closed to the identical 404 shape. The only memory
verbs behind it are the ones the M6 agent step needs: `recall_memories` before
composing the answer and `record_memory` after (`orchestrator.py:68`, `:72`,
namespace `agent`) — and since followups M3 a **team key may drive `/agent`**
(`require_agent_principal`): the step recalls and remembers across the team
namespace, and the response echoes the (then-diverging) `tenant_id`/`sub`.
Management routes (`/tenant`, `/keys`, `/provision-key`, all `/teams*`) still
reject team keys with 403. Exposing the remaining verbs over HTTP would
duplicate the MCP surface with a second auth contract; the front door is where
agents *converse*, and memory verbs reach the same store via MCP/Skill/CLI.

**MCP (`python -m extensions.memory`) — the full memory verb surface.**
All 16 personal-memory tools plus retrieval and the corpus-ingest trio, and —
since 2026-09-28 — team discovery `list_my_teams` (registered after the annotation tools;
`TOOL_ORDER` in `server.py` is the order; memory verbs first). The server owns auth
(`KeyResolver`, including the per-request team-membership exchange), scope
enforcement, and the closed error envelope; every other surface either drives it
(Skill) or delegates to the same repo behind the same identity resolution (CLI,
`/agent`).

**Team scope (2026-09-28, M1–M3 of
[`team-shared-memory.md`](team-shared-memory.md)).** Team access is a *different
key*, not a new parameter: a team key (`tenant = team_id`, `user_id = member sub`)
reaches the team namespace through the unchanged personal verbs, and
`list_my_teams` (MCP-only in v1) is how an agent runtime discovers its teams. The
surface deltas beyond the matrix:

| Capability | MCP | Skill | CLI (`am`) | API (:8009) |
|---|:---:|:---:|:---:|:---:|
| `list_my_teams` (team discovery) | ✅ `server.py:1256` | ✅ `list-my-teams` — `memory_client.py:264` (2026-09-29; gap closed same-day, see [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md)) | — INTENTIONAL | — INTENTIONAL |
| `am teams create/list/members/add-member/remove-member` | — INTENTIONAL | — INTENTIONAL | ✅ `teams.py`, `cli.py:1409-1463` (local-DSN admin) | — INTENTIONAL (self-serve API below replaced the v1 CLI-first plan) |
| Team-key mint (`--team <id>`) | — (key presented per call) | — (same) | ✅ `am keys mint --team` — `cli.py:327` | ✅ `POST /provision-key?team=` — `app.py:474` |
| `--team <id>` key selection on the 7 repo verbs | n/a | n/a | ✅ client-side key pick, not a wire feature — `cli.py:106-115`, `:795-817` | n/a |
| `/teams*` self-serve team API (six routes) | n/a | n/a | n/a | ✅ `POST /teams`, `/teams/{t}/invites`, `/invites/{id}/accept`, `/invites/{id}/decline`, `/teams/{t}/members/{sub}/role`, `DELETE …/members/{sub}` (followups M2, 2026-09-29) — personal principals only; team keys 403 at every management route |
| `key_alias` param (all 20 MCP tools; **removed in 0.2.0-rc1**, the alias now comes from `AGENTS_MEMORY_KEY_ALIAS`) | ✅ optional, `_guard`-internal resolution over `AGENTS_MEMORY_KEYRING` (followups M5) | — INTENTIONAL (per-call key mechanism unchanged) | n/a (CLI uses its own keyrings) | n/a |
| `am teams retention set\|enforce --local --by` | n/a | n/a | ✅ owner-only policy + enforce, local-DSN admin (followups M6) | — INTENTIONAL (admin plane is CLI-local) |
| `/agent` under a team key | n/a | n/a | n/a | 🟡 ADMITTED via `require_agent_principal` (followups M3): team recall + team-namespace writes; response echoes `tenant_id`/`sub` (they diverge) — management routes still 403 |

Team scope never mixes with personal scope (the key is the scope grant), so the
16 personal-verb rows above are byte-identical under both key kinds; what changes
is only which namespace they address. The Skill documents the two-key pattern in
its SKILL.md; the CLI resolves `--team` against the team-key keyring
(`$AGENTS_MEMORY_TEAM_KEYRING`, default `~/.config/agents_memory/team_keys.json`).

**CLI (`am`) — the human operator's thin wrapper.**
Every `am` memory verb resolves the same `sk_am_` identity and calls the same
`MemoryRepo` methods the MCP tools call — the CLI never parses keys, scopes, or
time itself (`cli.py:1-21`). Its verb set is deliberately operator-shaped:
discover (`investigations`), resume (`recall`, `start`), audit (`ruled-out`),
capture/erase personal notes (`remember`, `forget`), redact PII
(`redact-quote`), and key bootstrap (`keys … --local`) / orchestrator login.
Agent-shaped writes (`record-finding` and friends) and agent conveniences
(`recall_latest`) stay on the MCP/Skill surface (see ledger).

**Skill (`extensions/claude-code-skills/agents-memory/`) — the agent driver of MCP.**
The skill launches the real server over stdio and speaks the official `mcp`
client (`MemorySession` in `memory_client.py`), so what the skill drives is exactly
what any MCP host exercises. Since P4-11 (0.2.0) its subcommands and flags are
generated from the verb registry (`extensions/memory/verbs.py`): one subcommand per
MCP tool (the tool name with dashes), one flag per schema argument, pinned by
`test_memory_skill.py`. Old Skill verbs (`recall`, `recall-memories`, `start`, …)
remain as deprecated aliases for 0.2.x. Design notes:
[`memory-skill-design.md`](memory-skill-design.md).

## Gap ledger

**CLOSED by stream C (2026-09-27):**

- Skill missing `remember` / general `recall` / `forget` / `recall_latest` /
  `list_my_memory` / `search_memory` / `search_corpus` → all 7 added
  (`memory_client.py:252-261` + parsers `:337-380`), selftest extended from 13 to
  22 steps incl. the honest-degraded envelope contract (`memory_client.py:853-947`),
  cleanup widened for memory rows (`:451-520`). Evidence:
  [`../changelogs/2026-09-27-four-surface-parity.md`](../changelogs/2026-09-27-four-surface-parity.md).
- CLI missing `start` / `ruled-out` / `remember` / `forget` → added as thin repo
  delegations (`cli.py:560`, `:589`, `:609`, `:635`) with 9 live DB tests.
- CLI `recall` exact-scope gap: pre-existing `am recall` only offered the
  investigation form; `--cross-scope` union form already existed — unchanged.

**INTENTIONAL (one-line justifications):**

- API: no raw memory verbs (front door; see scope paragraph). `/agent`'s internal
  remember/recall is the designed extent.
- CLI `record-finding` / `record-ruled-out` / `record-provenance` / `provenance`:
  agent-shaped capture — the agent surfaces (MCP/Skill) own it; the CLI is the
  human operator surface. → recorded as DEFERRED below instead.
- CLI `recall_latest`: agent convenience for "unknown thread_id"; operators
  discover via `am investigations` / `am recall --cross-scope`.
- CLI `search_memory` / `search_corpus` (+ all `corpus_*`): retrieval belongs to
  the MCP/RAGFlow surface; duplicating RAGFlow env handling in the CLI would be a
  second retrieval stack, not a thin closure.
- Skill `corpus_*`: same retrieval-surface reasoning; also owned by stream B.
- MCP key-lifecycle tools: keys are minted out-of-band (CLI/API) and *presented*
  to MCP per call by design.
- `list_my_teams` (2026-09-28, team discovery): **MCP-only in v1** — team
  discovery is an agent-runtime concern; Skill/CLI consumers hold explicit keys
  and select them per call (`--api-key` / `--team`), so a discovery verb adds no
  operational capability there. **Reopened as a parity gap 2026-09-29 and
  closed the same day:** the skill gained `list-my-teams`
  (`memory_client.py:264`) so the SKILL.md-documented two-key pattern is
  complete on the skill surface —
  [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md).
- `am teams create/list/members/add-member/remove-member` (2026-09-28):
  **CLI-only** — a local-DSN admin plane for team owners; exposing membership
  admin over MCP/API is deferred by design (§4.3 of
  [`team-shared-memory.md`](team-shared-memory.md); self-serve team API is a
  §10 deferred item).
- `--team <id>` on the 7 repo verbs (2026-09-28): **client-side key selection,
  not a wire feature** — the CLI picks the configured key whose tenant matches
  and sends an ordinary request; nothing on the wire carries a team parameter.
- HTTP team semantics (2026-09-28, superseded 2026-09-29): the original v1
  posture — front door rejects shared-scope identities, one HTTP team
  touchpoint (`POST /provision-key?team=`) — was superseded by followups M2/M3:
  the six `/teams*` self-serve routes accept personal principals only (team
  keys 403), and `/agent` ADMITS team keys via `require_agent_principal` while
  `/tenant` `/keys` `/provision-key` `/teams*` still reject them.

**DEFERRED (reported to the lead; needs a `docs/issues/` entry — files are
lead-owned in this stream):**

- CLI `record-finding` / `record-ruled-out` / `record-provenance` / `provenance`:
  technically thin over the same repo seam (methods at `repo.py:472`, `:535`,
  `:586`, `:1023`) but out of stream C's candidate list; the natural home is a
  follow-up on [`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md)
  (resolved record; reopen or supersede).

## Verification pointers

- **Real-user scenario acceptance gate (2026-09-29)** — the parity evidence
  above replayed end-to-end with real users and real artifacts:
  `scripts/ci/gate_real_user_scenarios.py` drives all four surfaces per
  scenario (HTTP `:8009`, MCP stdio, CLI, Skill) with personas minted only via
  the documented flows; **86/86 checks PASS, run twice live, residue 0**.
  Evidence: [`../changelogs/2026-09-29-real-user-acceptance.md`](../changelogs/2026-09-29-real-user-acceptance.md);
  operator recipe: [`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md#real-user-scenario-acceptance-gate).
- Suites: `pytest -q extensions/claude-code-skills extensions/memory
  extensions/auth` — 240 passed (199 pre-stream baseline + 41: stream C's 14 new
  tests + stream B's in-flight corpus tests).
- Skill selftest: `memory_client.py selftest` → **22/22 PASS** (live PG, two stdio
  sessions, zero residue verified by direct scoped count).
- CLI live check: mint → `start` → `remember` → `forget` → `ruled-out` → revoke
  over real PG, zero residue.
- Lint: `ruff check` clean on all touched files.
