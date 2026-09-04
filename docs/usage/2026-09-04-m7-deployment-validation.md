# M7 — Deployment validation evidence (2026-09-04)

Owner: dev worker F · Plan: `docs/plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md` (M7) · Branch: `review-and-fix`

**Verdict: PASS (3/3 surfaces).** No repo code changes; the only repo write is this file.

## Deployment target

Pigsty-derived Supabase stack, already running locally via Apple container:

- Kong gateway `http://127.0.0.1:8000` (evidence host-only), containers `supabase-kong` +
  `pigsty-supabase-2c71b6` (autostart daemon from
  `/Users/frankji/Projects/pigsty/.codex/apple-container-pigsty/supabase-autostart.sh`).
- Secrets sourced at runtime from the stack's per-service env files
  (`…/supabase-single/env/{kong,meta,auth}.env`), used in-shell only — never printed,
  never copied into the repo. `secrets.env` does not exist and was not created.
- Postgres superuser connection taken from `meta.env` (`PG_META_DB_*`): TCP to the
  container host on port **5436** (verified by connecting). The homebrew Postgres on
  5432 was not touched.

Secrets handling: all throwaway credentials (GoTrue user password, user JWT, role
passwords, A2A keys) were generated into variables / a mode-600 `/tmp/m7_creds.json`
during the run and **deleted at cleanup**; outputs below are shapes/counts only.

## Step 2 — GoTrue health + throwaway user

- `GET /auth/v1/health` with `apikey` header → **HTTP 200**, body
  `{"version":"v2.186.0","name":"GoTrue",…}`. (Without `apikey`, Kong returns 401 —
  expected.)
- `POST /auth/v1/admin/users` (service key, admin API) → **HTTP 200**, user id present.
  Throwaway email `m7-<unix-ts>@agents-memory.local`, random password (never printed).
- `POST /auth/v1/token?grant_type=password` (anon key) → **HTTP 200**, access token
  length 637, 3 JWT segments, `expires_in=3600`. This mirrors `scripts/supabase_login.py`'s
  direct-GoTrue path (the backend `/login` proxy path was exercised implicitly in M6/CLI tests).

## Step 3 — Memory store on the deployment Postgres

Found pre-existing: **nothing** — no `agents_memory` database, no `am_migrate`/`am_app`
roles on the Pigsty PG (verified via `pg_database`/`pg_roles` as `supabase_admin` over TCP
192.168.64.3:5436; connection works, non-PG16 server).

**Created by me (kept — makes the local deployment usable for the platform):**

1. `CREATE DATABASE agents_memory` (never targeted `postgres`/`template1`).
2. Ran `scripts/ci/provision_test_db.sql` as the superuser against it (throwaway role
   passwords via `-v`, idempotent): `am_migrate` (DDL owner) + `am_app` (runtime DML,
   `search_path` pinned, `public` revoked) + schema `agents_memory` + default privileges.
3. `python -m extensions.memory.migrate` as `am_migrate` via
   `AGENTS_MEMORY_MIGRATE_DSN` → applied `0001_initial.sql`, `0002_general_memory.sql`,
   `0003_apikey_identity.sql`.
4. Verified `AGENTS_MEMORY_DSN` (am_app) connects with `-csearch_path=agents_memory` and
   sees **9 tables**: `api_keys, claim_content, claim_provenance, findings,
   investigation_events, memories, ruled_out, schema_migrations, sources`.

**Deployment change (documented, not repo):** the Pigsty `pg_hba.conf` only allowed TCP
host connections to the `postgres` database (plus system roles), so the new database was
unreachable by the `am_*` roles. Added one narrow line inside the container
(`container machine run -n pigsty-supabase --root`):

```
host agents_memory am_migrate,am_app 192.168.64.0/24 scram-sha-256   # m7-deployment-validation
```

then `SELECT pg_reload_conf()`. Backup of the prior file at
`/pg/data/pg_hba.conf.m7bak` (in-container). If Pigsty/Patroni ever rewrites `pg_hba`,
this line must be re-added (follow-up for the deployment runbook).

## Surface 1 — agent app (`POST /agent`) — **PASS**

`scripts/start_all.sh` was **not usable** for this run: its preconditions require the
RAGFlow backend (`:9380`) and RAGFlow MCP (`:9382`), which are not running in this
checkout (ports closed). Booted the canonical module directly instead (port 8009 free):

```
SUPABASE_URL=http://127.0.0.1:8000  SUPABASE_ANON_KEY=<kong.env>  AGENTS_MEMORY_DSN=<am_app>
python -m extensions.custom_services.langchain_agent
```

- Boot OK; `GET /health` → `{"status":"ok","service":"lang-chain-agent"}`.
- `POST /agent` (Bearer user JWT) body `{"message":"M7 validation: favorite color is teal-<ts>","session_id":"m7-<ts>"}`
  → **HTTP 200**; keys exactly
  `[principal_id, recalled, recorded_memory_id, response, session_id, status, sub, tenant_id, thread_id]`;
  `status=accepted`; `recorded_memory_id` present; `session_id == thread_id` (M4 alias
  resolution proven); response `"<message>\n\n(no prior memory on this thread)"`.
- Second `POST /agent` `"what is my favorite color?"`, same session → **HTTP 200**;
  `recalled` count 1 and it contains the recorded fact; response ends with
  `Recalled from memory:\n- user said: M7 validation: favorite color is teal-<ts>`.
- Stopped (`kill <pid>`); port 8009 confirmed closed. (`scripts/stop_all.sh` not used —
  it only stops what `start_all.sh` started, which was nothing.)

## Surface 2 — memory wedge (`sk_am_` plane) — **PASS**

1. `POST /provision-key` (Bearer user JWT, body `{"label":"m7-wedge","host":"m7-host"}`)
   → **HTTP 200**; `api_key` starts `sk_am_` (len 49), `key_id` present,
   `tenant_id == user_id == JWT sub` (M4 unified namespace).
2. Repo seam (`MemoryRepo` + `KeyResolver` from `extensions.memory`, same seam the MCP
   server uses): `KeyResolver.resolve(sk_am_ key)` → `Identity(tenant=sub, user=sub)` — the
   provisioned key and the JWT resolve to the **same** namespace.
3. `record_memory` in scope `(tenant, user, namespace="investigation", thread_id=<uuid>)`
   — i.e. the `investigation_id` scope alias end-to-end → memory row created, `kind=fact`.
4. `recall_memories(query="m7w")` → 1 row, the fact recalled.
5. `forget_memory(memory_id)` → `status=forgotten`; recall afterwards → 0 active rows.
6. Store-level redaction verified: `memories.status='forgotten'`, `memories.content IS NULL`,
   `claim_content.redacted = true` (soft-redact audit-trail contract — the structural row
   stays, the content is gone from the live surface).

## Surface 3 — A2A fleet — **PASS**

- Docker daemon was down; `open -a Docker` → daemon up after ~50 s.
- `docker compose -f docker-compose.test.yml up -d --build` fails on this machine:
  **Docker Compose v2.15.1** cannot parse the committed long-form `env_file`
  (`path:`/`required:` needs ≥ v2.24.1) and the file also interpolates `A2A_*_KEY`.
  Workaround that changes **no repo files**: rendered an equivalent compose copy in
  `/tmp/m7compose/` (long-form `env_file` rewritten to classic `- /tmp/m7_a2a.env`,
  build context copied), with 4 freshly generated throwaway `A2A_*` keys exported in the
  shell (never printed). Follow-up: document/enforce a compose ≥ v2.24.1 minimum.
- `up -d --build` → 3 agents + redis + postgres healthy and started.
- `python -m pytest tests/test_real_a2a.py -q` → **7 passed in 0.66s**.
- `docker compose -f <rendered> down -v` → all containers, both volumes, and the network
  removed.

## Cleanup (all confirmed)

- GoTrue throwaway user: `DELETE /auth/v1/admin/users/{id}` → HTTP 200; follow-up GET → **404**.
- Provisioned `sk_am_` key: `DELETE /keys/{key_id}` → `{"revoked": true}`; store row
  `status=revoked`, `revoked_at` set (soft-revoke contract).
- Surface-1 episode memories (2 rows on thread `m7-<ts>`): all `forget_memory`-ed;
  `active m7-* memories remaining: 0`.
- Agent process stopped, port 8009 closed.
- Temp credential files removed: `/tmp/m7_creds.json`, `/tmp/m7_a2a.env`, `/tmp/m7_env.sh`,
  all `/tmp/m7_*.py` scripts, `/tmp/m7compose/` (mode-600 creds file and A2A env gone).
- **Kept (created by me, intentionally):** the `agents_memory` database, `am_migrate` /
  `am_app` roles + schema + migrations, and the one-line `pg_hba` addition with its
  in-container backup (`pg_hba.conf.m7bak`). Nothing that pre-existed was modified or
  dropped. `secrets.env` was never created; no secrets are in the repo or this file.

## Overall M7 verdict

**PASS.** All three working surfaces (memory wedge, agent app, A2A fleet) were exercised
against the real Pigsty Supabase deployment with recorded, redacted evidence; the shared
store was left clean (throwaway principal fully redacted/deleted). Two deployment notes
for the runbook, neither blocking: (1) the `pg_hba` line for `am_*` on `agents_memory`
must survive Pigsty rewrites; (2) compose ≥ v2.24.1 is required for
`docker-compose.test.yml` as committed.
