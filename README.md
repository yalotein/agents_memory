# agents_memory — the memory + provenance wedge

A standalone **memory + provenance MCP server** (Approach C) that an analyst drives
through their existing AI client (Claude Code / Cursor) *alongside* RAGFlow. Its
headline tools are memory verbs — `start_investigation`, `record_finding`,
`record_ruled_out`, `record_claim_provenance`, `recall_investigation`,
`what_have_we_ruled_out`, `provenance_for` — backed by the Supabase Postgres
`agents_memory` schema and scoped by `(tenant, user, investigation_id)`. Retrieval
is one secondary, mocked `search_corpus` tool. See
[`docs/plans/2026-06-22-memory-first-flip-design.md`](docs/plans/2026-06-22-memory-first-flip-design.md).

## MCP quickstart (run one investigation)

1. **Provision the DB** (already done in this environment). The server reads
   `AGENTS_MEMORY_DSN` (runtime `am_app`) from `secrets.env`; migrations run as
   `am_migrate`: `python -m extensions.memory.migrate`.

2. **Get an `sk_am_` key.** A demo key is already seeded as `AGENTS_MEMORY_DEMO_KEY`
   in `secrets.env` (tenant `pilot`, user `owner`) — use it as-is. To mint another
   (shown once; only its sha256 hash is stored):
   ```bash
   python -c "from extensions.auth.apikey import generate_key; k,h=generate_key(); print('KEY',k); print('HASH',h)"
   /usr/pgsql/bin/psql "$(grep '^AGENTS_MEMORY_MIGRATE_DSN=' secrets.env | cut -d= -f2-)" \
     -c "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id) VALUES ('<HASH>','acme','analyst1');"
   ```

3. **Register the MCP server** in your Claude Code / Cursor `mcpServers` config.
   The launcher sources `secrets.env` so `AGENTS_MEMORY_DSN` reaches the server —
   no secret is inlined in this JSON:
   ```json
   {
     "mcpServers": {
       "agents_memory": {
         "command": "bash",
         "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m extensions.memory"],
         "cwd": "/absolute/path/to/agents_memory"
       }
     }
   }
   ```

4. **Run an investigation** from your AI client. Pass your `sk_am_` key as the
   `api_key` argument on **every** tool call (it is `AGENTS_MEMORY_DEMO_KEY` in
   `secrets.env`). Call `start_investigation` (let it generate the UUID; don't pass
   a human slug), record findings / ruled-out directions / claim provenance as you
   work, then in a *later session* call `recall_investigation` — it returns a
   **compression** (what matters now / decided / still open / why), not a raw
   timeline — and `provenance_for(claim)` to defend any conclusion with its citation.

> Supersedes the stale `docs/plans/QUICK_START.md` (the old RAGFlow-agent start script).

For the analyst-facing walkthrough — one-investigation flow + the expected recall/provenance checks —
see [`docs/RUNBOOK_ANALYST_DOGFOOD.md`](docs/RUNBOOK_ANALYST_DOGFOOD.md).

## Running the hard-gate tests

The cross-tenant isolation, idempotency, and DSN-down gates run in CI against a
throwaway Postgres (`.github/workflows/ci.yml`, job `memory-gates`). Reproduce
locally against any throwaway DB:

```bash
SUPERUSER_DSN=postgresql://super:pw@127.0.0.1:5432/postgres \
AGENTS_MEMORY_MIGRATE_DSN=postgresql://am_migrate:pw@127.0.0.1:5432/postgres \
AGENTS_MEMORY_DSN=postgresql://am_app:pw@127.0.0.1:5432/postgres \
AM_MIGRATE_PW=pw AM_APP_PW=pw \
bash scripts/ci/run_memory_gates.sh
```
