# 2026-09-27 — PostgreSQL-native auth on all four surfaces (Supabase demoted to optional)

**Plan:** [`../plans/2026-09-27-pg-native-four-surfaces.md`](../plans/2026-09-27-pg-native-four-surfaces.md)
**Trigger (user directive):** Supabase is not accepted; plain PostgreSQL (**18.x**, verified
on 18.4) is the only required backend. All four surfaces — API, MCP, CLI, Skills — must be
complete, live-verified, and cleaned up.

## What changed

1. **API (:8009) — dual-plane auth.** New `require_principal` dependency in
   `extensions/custom_services/langchain_agent/app.py`: `Bearer sk_am_…` → verified against
   the Postgres `agents_memory.api_keys` table (**primary plane; needs only
   `AGENTS_MEMORY_DSN`**); any other Bearer → the optional remote-GoTrue JWT plane, which now
   returns a clean **503** when Supabase is unconfigured (was a 500 misconfig error).
   `/provision-key` and the `/keys` family accept both planes, so key management works in
   Postgres-only deployments. 8 new tests incl. a real-Postgres `/agent` persist→recall
   round-trip over an `sk_am_` key.
2. **CLI — parity + Postgres-native bootstrap.** `am recall` gains `--since/--until` and
   `--cross-scope`; `am investigations` gains window flags; new `am redact-quote
   <provenance_id>`; new `am keys mint/list/revoke --local --identity <name>` (DSN-direct via
   keymint — no server, no Supabase). The investigations listing no longer shows title-less
   general-memory event groups. 33 new CLI tests.
3. **Skills — a real memory skill.** `extensions/claude-code-skills/memory/`: `SKILL.md` +
   `memory_client.py` (thin MCP-stdio driver, 9 verbs + `selftest`) + 20 tests. Transport
   decision (MCP stdio over repo-direct) documented in the skill. Live selftest: **13/13
   steps PASS** with automatic cleanup.
4. **MCP** — unchanged in this round; re-verified live (see evidence).

## Live verification matrix (Postgres-only, 2026-09-27)

| Surface | Result |
|---|---|
| API | Server started with **no Supabase env**; `/health` ok; `/agent` persist→recall round-trip over a locally minted `sk_am_` key; `/tenant`, `/keys` ok; bad key → 401; JWT plane unconfigured → clean 503 |
| MCP | stdio smoke exit=0; 16-tool order matches; 11/11 feature checks (prior round, re-confirmed) |
| CLI | live mint → recall → redact → revoke round-trip; revoked key rejected with reason |
| Skills | `memory_client.py selftest` 13/13 PASS (two subprocess sessions → real Postgres persistence) |

## Evidence (gates)

- `pytest -q extensions/memory extensions/auth extensions/claude-code-skills` → **199 passed**
- API/auth test scope (incl. orchestrator e2e) → **236 passed** · `ruff check extensions/` → clean
- Cleanup verified: test identities' rows/events/keys deleted (residue = 0); the verification
  also purged the pre-existing orphaned `claim_content` rows left by the pre-fix replay bug
  (unreferenced PII residue — noted here for transparency; no referenced row was touched).

## Docs synced

`component-status.md` (auth seam → dual-plane, CLI row, skills row, Postgres 18 target),
`orchestrator.md` (credential split rewritten; env contract: only `AGENTS_MEMORY_DSN`
required), `overview.md` (identity model: `sk_am_` primary, JWT optional),
`SUPABASE_PIGSTY_INTEGRATION.md` (demoted to optional integration),
`extensions/claude-code-skills/README.md` (memory skill listed). Issues:
[`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md) resolved
(one crumb left: repo-level `list_investigations` namespace filter).

## Deliberately deferred

- Repo-level `list_investigations` filter (would de-noise the MCP listing too).
- `--limit`/`--query` flags for cross-scope CLI recall.
- The JWT-plane login brokers keep their existing closed-500 behavior when unconfigured
  (503 applies to Bearer verification only).
