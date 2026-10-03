# 2026-09-27 — PostgreSQL-native auth on all four surfaces (no Supabase required)

**Status:** done (2026-09-27)
**Owner:** kimi-code
**Depends on:** [`2026-09-27-personal-memory-wedge-fixes.md`](2026-09-27-personal-memory-wedge-fixes.md) (done)

## Decision (user directive, 2026-09-27)

**Supabase is not accepted. Plain PostgreSQL is the only required backend.** The `sk_am_`
key system (`extensions/auth/apikey.py` + `extensions/memory/keymint.py`, already pure
Postgres) becomes the primary auth on every surface. The Supabase JWT path may remain as an
optional integration but must never be required.

## Contract — all four surfaces live-verified against Postgres only

1. **API (:8009)** — accept `Authorization: Bearer sk_am_…` verified against the Postgres
   `api_keys` table (KeyResolver already exists for MCP). `/agent`, `/tenant`, `/keys`
   usable with zero Supabase config. JWT routes stay optional/fail-closed.
2. **MCP** — already Postgres-native; re-verify after changes (smoke + feature checks).
3. **CLI** — close the parity gap ([`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md)):
   `--since/--until` + `--cross-scope` on `am recall`, window flags on `am investigations`,
   `am redact-quote <provenance_id>`, and a Postgres-native bootstrap (e.g.
   `am login --local` / `am keys mint --local` via DSN) so no Supabase login is ever needed.
   Also fix `list_investigations` showing non-investigation event groups.
4. **Skills** — create a real memory skill under `extensions/claude-code-skills/` that
   drives the memory verbs (MCP stdio or HTTP), replacing the design-only status.

Plus: **clean up** — no test residue, no placeholder-driven failures, docs synced
(auth-model change touches component-status, orchestrator.md, overview.md), changelog,
issue statuses.

## Execution log

- [x] Plan opened.
- [x] A1: API `sk_am_` auth + tests. Done — dual-plane `require_principal`; 8 new tests; 236 passed in API/auth scope.
- [x] A2: CLI parity + local bootstrap + tests. Done — 33 new tests; live mint→recall→redact→revoke round-trip; residue 0.
- [x] A3: memory skill + driver test. Done — `extensions/claude-code-skills/memory/` (SKILL.md + MCP-stdio driver + 20 tests); selftest 13/13 PASS live.
- [x] Four-surface live verification matrix (Postgres only, 18.4): API ✅ (no Supabase env; persist→recall round-trip, 401 bad key, 503 unconfigured JWT plane) · MCP ✅ (smoke exit=0, 16 tools) · CLI ✅ · Skills ✅ (13/13).
- [x] Docs sync + changelog + issue updates + cleanup — component-status / orchestrator / overview / SUPABASE_PIGSTY_INTEGRATION / skills README synced; cli-parity-gap issue resolved; test residue = 0 (plus pre-existing orphaned claim_content PII purged); changelog `../changelogs/2026-09-27-pg-native-four-surfaces.md`.
