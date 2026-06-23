# T7 — Point RAGFlow's relational metadata DB at the Supabase `ragflow` schema (config, not rewrite)

**Status:** ✅ APPLIED & VERIFIED 2026-06-22 — `ragflow` role provisioned (owns `ragflow` schema, `search_path=ragflow`,
locked out of `public`/`agents_memory`/`auth`/`storage`/`realtime`); managed HBA loopback rule added & reloaded;
all §2 config edits applied; `local.service_conf.yaml` renders a complete `postgres:` section and RAGFlow's exact
rendered params connect + create-in-schema + stay isolated. **Only remaining step:** boot RAGFlow with `DB_TYPE=postgres`
(it is not currently running) — peewee then creates its tables in the `ragflow` schema. Generated 2026-06-22.
**Workstream:** T7 — a **separate lane** that does **NOT** gate the `agents_memory` memory wedge (T0–T6).
**Scope:** RAGFlow already speaks Postgres natively (`api/db/db_models.py` `DATABASE_TYPE` switch +
`RetryingPooledPostgresqlDatabase`; a commented `postgres:` block in `conf/service_conf.yaml`). So this is a
**configuration + one-time provisioning** task — RAGFlow creates and migrates its own tables via peewee. No
application code is rewritten.

> ✅ **Applied 2026-06-22.** The DB role + managed HBA render + config edits below were executed and verified
> (see Status). The §5 runbook is retained as the authoritative record of *what was done* (and how to redo/rollback).
> The one thing NOT done is booting RAGFlow itself — it is not running; on next boot with `DB_TYPE=postgres` it
> creates its tables in the `ragflow` schema (fresh-pilot path, §6 — no MySQL data to migrate).

---

## 0. Scope caveat — what actually moves to Supabase (READ FIRST)

"Supabase for everything" means **only the relational metadata database** — RAGFlow's tenants, users,
knowledgebases, documents, dialogs, API tokens, task records, etc. (the peewee models in
`ragflow/api/db/db_models.py`). It does **NOT** replace RAGFlow's other infra:

| RAGFlow backing store | What it holds | After T7 |
|---|---|---|
| **Relational metadata DB** (MySQL today) | tenants, KBs, docs, dialogs, tokens, tasks | → **Supabase Postgres, `ragflow` schema** (this doc) |
| **Vector store** (Elasticsearch / Infinity / OpenSearch) | chunk embeddings, full-text index | **unchanged — stays RAGFlow's own infra** |
| **Object store** (MinIO / S3) | uploaded source files, parsed blobs | **unchanged — stays RAGFlow's own infra** |
| **Redis** | task queue, cache, locks | **unchanged — stays RAGFlow's own infra** |

Postgres is **not** a relational replacement for ES/Infinity/MinIO/Redis. Only the rows that today live in the
`rag_flow` MySQL schema move. The vector/object/cache planes are untouched.

---

## 1. How RAGFlow selects Postgres (the two seams)

There are **two independent switches** and **both** must be set — a common foot-gun is setting only one.

**Seam 1 — the `DB_TYPE` env var picks the engine (NOT the YAML).**
`ragflow/api/settings.py:51`:
```python
DATABASE_TYPE = os.getenv("DB_TYPE", "mysql")
DATABASE      = decrypt_database_config(name=DATABASE_TYPE)   # reads the YAML section named by DB_TYPE
```
- `DB_TYPE` defaults to `mysql`. To use Postgres you **must export `DB_TYPE=postgres`** in the RAGFlow
  backend's environment. This is read at import time and drives:
  - which `PooledDatabase` subclass is built — `RetryingPooledPostgresqlDatabase` (`db_models.py:386,405`),
  - the migrator (`PostgresqlMigrator`, `db_models.py:391,1051`),
  - the DB-lock impl (`PostgresDatabaseLock`, `db_models.py:547,553`),
  - the `TEXT` vs `LONGTEXT` column type (`db_models.py:57–63`).
- `decrypt_database_config(name="postgres")` then loads the **YAML section literally named `postgres`** and
  passes its keys (minus `name`, with `password` decrypted) straight into the Postgres pool:
  `PooledPostgresqlDatabase(db_name, user=…, password=…, host=…, port=…, max_connections=…, stale_timeout=…)`
  (`db_models.py:397–407`).

**Seam 2 — the YAML `postgres:` section supplies the connection params.**
That section is **currently commented out** in `conf/service_conf.yaml`, so it must be uncommented (and have
its real values injected the same way every other secret is — see §3).

> Because `decrypt_database_config` reads the section by **name** and `BaseDataBase` unpacks it with `**`,
> only keys peewee/psycopg2 accept may appear. Supported here: `name, user, password, host, port,
> max_connections, stale_timeout`, plus an optional `options` string (psycopg2 passes `options` through to
> the server — this is the *connection-level* search_path lever; see §4).

---

## 2. The config diff (exact edits)

### 2.1 `ragflow/conf/service_conf.yaml` — uncomment + fill the `postgres:` base section

The renderer (`scripts/render_ragflow_conf.py`) builds `local.service_conf.yaml` by **copying the whole base
section** from `service_conf.yaml` and overriding a single secret leaf (the password). RAGFlow then
**shallow-merges** `local.` over the base (`api/utils/configs.py:52`, `global_config.update(local_config)`),
so the emitted section must be **complete**. Today there is **no base `postgres:` section to inherit** (it's
commented), which the renderer reports as `WARNING … sections have no base to inherit and were skipped`.

**Fix:** replace the commented `postgres:` block with a live one (keep `name: 'postgres'` — the single shared
Supabase database; the **`ragflow` schema** is selected via search_path, see §4, **not** via `name`).

```diff
-# postgres:
-#   name: 'rag_flow'
-#   user: 'rag_flow'
-#   password: '<redacted-known-ragflow-default>'
-#   host: 'postgres'
-#   port: 5432
-#   max_connections: 100
-#   stale_timeout: 30
+postgres:
+  name: 'postgres'                 # the single shared Supabase database (NOT the schema)
+  user: 'ragflow'                  # dedicated login role provisioned in §5
+  password: 'CHANGEME-ragflow-pg-password-here'   # overridden by the renderer from RAGFLOW_PG_PASSWORD
+  host: '127.0.0.1'                # Pigsty Supabase Postgres, loopback
+  port: 5432
+  max_connections: 100
+  stale_timeout: 30
+  # Connection-level schema pin (belt-and-suspenders; the role-level pin in §5 is the primary).
+  # psycopg2 forwards `options` to the server. Keep BOTH so a stray connection can never touch public.
+  options: '-c search_path=ragflow'
```

> The `password` value here is a **CHANGEME placeholder on purpose** — it matches the security notice at the
> top of `service_conf.yaml`. The real password is injected at render time (§3), never committed.

### 2.2 `scripts/render_ragflow_conf.py` — add the postgres password mapping

Add one entry to the existing single-leaf `_MAPPINGS` list so the renderer copies the whole `postgres:` base
section and overrides only the password from `RAGFLOW_PG_PASSWORD`:

```diff
 _MAPPINGS = [
     ("ragflow", "secret_key", "RAGFLOW_SECRET_KEY", False),
     ("mysql", "password", "MYSQL_PASSWORD", False),
+    ("postgres", "password", "RAGFLOW_PG_PASSWORD", False),
     ("minio", "password", "MINIO_PASSWORD", False),
     ("es", "password", "ELASTIC_PASSWORD", False),
     ("os", "password", "OPENSEARCH_PASSWORD", False),
     ("redis", "password", "REDIS_PASSWORD", False),
 ]
```

No other renderer change is needed: it already copies the whole base section (now present after §2.1), so
`name/user/host/port/options/max_connections/stale_timeout` survive the shallow merge; only `password` is
overridden. `options` rides along verbatim from the base.

### 2.3 `secrets.env` — add the password var (and document `DB_TYPE`)

`secrets.env` is git-ignored and is the single source of injected values (`scripts/secrets.sh` bulk-exports it
with `set -a`). Add:

```ini
# RAGFlow relational metadata DB → Supabase `ragflow` schema (T7). Postgres login-role password.
RAGFLOW_PG_PASSWORD=CHANGEME-generate-a-strong-password
# Selects the Postgres engine in RAGFlow (settings.py reads os.getenv("DB_TYPE","mysql")).
DB_TYPE=postgres
```

Mirror these in `secrets.env.example` (tracked) as CHANGEME placeholders, so the scanner
(`scripts/security/scan_secrets.py`) keeps treating them as must-fill.

> **Why `DB_TYPE` lives in `secrets.env`:** `set -a; . secrets.env; set +a` exports every line into the
> environment, and RAGFlow's backend (`docker/launch_backend_service.sh`, launched after
> `source scripts/secrets.sh`) inherits it. Adding it here is the lowest-friction way to make the engine
> switch travel with the rest of the config. (`DB_TYPE` is plain config, not a secret — it just rides the
> same file. If you prefer, export it in `docker/launch_backend_service.sh` instead; either works as long as
> it is set in the process that imports `api/settings.py`.)

### 2.4 `scripts/secrets.sh` — include the new var in the placeholder warning (optional, recommended)

Add `RAGFLOW_PG_PASSWORD` to the `for _v in …` list in `_secrets_warn_placeholders` so a forgotten password
is flagged by name (never value), consistent with the other RAGFlow secrets.

### Net rendered result

After `source scripts/secrets.sh`, `ragflow/conf/local.service_conf.yaml` contains a complete, shallow-merge-safe
`postgres:` section with the real password and `options: '-c search_path=ragflow'`. With `DB_TYPE=postgres`
exported and RAGFlow restarted, peewee creates RAGFlow's tables inside the `ragflow` schema and runs all DML
there. **No RAGFlow Python source is edited.**

---

## 3. How the render carries through (single-secret-file model)

```
secrets.env (git-ignored)
  RAGFLOW_PG_PASSWORD=…        ──┐
  DB_TYPE=postgres              │  set -a; . secrets.env; set +a   (scripts/secrets.sh)
                                │
  scripts/render_ragflow_conf.py│  copies base `postgres:` section from conf/service_conf.yaml,
                                │  overrides password leaf from RAGFLOW_PG_PASSWORD, writes:
                                ▼
  ragflow/conf/local.service_conf.yaml   (GENERATED, git-ignored, never committed)
                                │  RAGFlow read_config(): global_config.update(local_config)  ← shallow merge
                                ▼
  api/settings.py: DATABASE_TYPE=os.getenv("DB_TYPE")=="postgres"
                   DATABASE = the merged `postgres:` section
                                ▼
  RetryingPooledPostgresqlDatabase("postgres", user=ragflow, …, options='-c search_path=ragflow')
```

This reuses the **existing** RAGFlow render path verbatim — the only new pieces are one `_MAPPINGS` row, one
uncommented YAML block, and two `secrets.env` lines.

---

## 4. Schema pinning — two layers, both kept

The `ragflow` schema (never `public`) is enforced at **two** levels for defence-in-depth, exactly as `am_app`
pins `agents_memory`:

1. **Role-level (primary, durable):** `ALTER ROLE ragflow SET search_path = ragflow;` — every connection by
   that role starts in `ragflow`. This is the same mechanism used for `am_app` (`search_path=agents_memory`).
2. **Connection-level (belt-and-suspenders):** `options: '-c search_path=ragflow'` in the YAML → psycopg2
   passes it to the server on connect. Survives even if the role default is ever cleared.

Keeping both means a RAGFlow `CREATE TABLE` (no schema qualifier) lands in `ragflow`, and a stray connection
can never silently fall back to `public`. `search_path` is a *convenience*, not a security boundary — the hard
boundary is that the `ragflow` role has **no privileges on `public` / `agents_memory` / `auth` / `storage`**
(see §5). Do **not** grant the `ragflow` role any Pigsty role group (e.g. `dbrole_readonly`) — that over-grants
cross-schema SELECT on `auth.users`, exactly the trap proven and reverted for `am_app`.

---

## 5. Provisioning runbook (DOCUMENTED ONLY — do NOT apply here)

Mirrors the `am_app` provisioning (loopback `127.0.0.1:5432`, scram, schema-scoped, REVOKEd from `public`,
no Pigsty role group). Run on the Pigsty admin node. **This is a recipe, not an instruction to execute now.**

### 5.1 Current live state (verified read-only, 2026-06-22)
- Schema `ragflow` **already exists**, owned by `postgres`.
- **No `ragflow` login role exists yet** (only `am_app`, `am_migrate`).
- So provisioning = create the role, hand it the schema, pin search_path, add the HBA loopback rule.

### 5.2 DB role + schema ownership (run as a superuser / `postgres`, against the `postgres` database)

```sql
-- 1. Dedicated login role for RAGFlow's relational metadata DB.
--    Use the SAME password placed in secrets.env as RAGFLOW_PG_PASSWORD.
CREATE ROLE ragflow LOGIN PASSWORD 'REPLACE-WITH-RAGFLOW_PG_PASSWORD';

-- 2. Give it ownership of the existing `ragflow` schema so peewee can CREATE/ALTER/DROP its own tables.
ALTER SCHEMA ragflow OWNER TO ragflow;
GRANT  USAGE, CREATE ON SCHEMA ragflow TO ragflow;

-- 3. Pin search_path at the role level (primary schema pin; mirrors am_app=agents_memory).
ALTER ROLE ragflow SET search_path = ragflow;

-- 4. Hard isolation: the ragflow role must NOT touch public, agents_memory, or supabase internals.
REVOKE ALL ON SCHEMA public        FROM ragflow;
REVOKE ALL ON SCHEMA agents_memory  FROM ragflow;   -- never cross into the memory wedge's schema
-- (auth/storage are already inaccessible to non-privileged roles; do NOT grant any pigsty
--  role group such as dbrole_readonly, which would over-grant SELECT on auth.users.)

-- 5. Default privileges so future objects ragflow creates stay owned by ragflow within its schema
--    (it owns the schema, so this is mostly belt-and-suspenders).
ALTER DEFAULT PRIVILEGES FOR ROLE ragflow IN SCHEMA ragflow
  GRANT ALL ON TABLES TO ragflow;
```

> RAGFlow runs its own migrations (`PostgresqlMigrator`, `db_models.py:1051`) and creates tables on first boot,
> so the role needs `CREATE` on the schema — unlike `am_app` (DML-only, with `am_migrate` owning DDL). RAGFlow
> has no separate migrate role in its design, so a single owning `ragflow` role is correct here. (If you want
> the same migrate/runtime split as `agents_memory`, that is a future hardening, not required for T7.)

### 5.3 HBA loopback rule (mirror the `am_app` grant)

`am_app`/`am_migrate` were granted via a **managed Pigsty HBA rule** rendered through the reconstructed live
inventory and committed with `pg_reload_conf()`. Add `ragflow` the same way — append the role to the existing
loopback scram rule (or add a sibling rule):

```
# pg_hba — loopback, scram, schema-scoped service roles
host   postgres   am_app,am_migrate,ragflow   127.0.0.1/32   scram-sha-256
```

Apply via the same managed-inventory + reload path used for `am_app` (do **not** hand-edit `pg_hba.conf` on a
Pigsty node; render through the inventory then `SELECT pg_reload_conf();`). This is a `~/pigsty` operation and
is **out of scope for this repo / this task** — it is documented here only so the owner can run it.

### 5.4 DSN (optional, for verification/tooling only)

RAGFlow itself does **not** use a DSN — it builds the connection from the YAML keys. A DSN is only useful for
`psql` verification or future tooling. If desired, store it in `secrets.env` (git-ignored) following the
`AGENTS_MEMORY_DSN` pattern, e.g. `RAGFLOW_DSN=postgresql://ragflow:<pw>@127.0.0.1:5432/postgres?options=-c%20search_path%3Dragflow`.
**Never commit it; never print the full value.**

### 5.5 Verification (read-only, after provisioning)

```bash
# role exists + search_path pinned
/usr/pgsql/bin/psql "$RAGFLOW_DSN" -tAc "SHOW search_path;"            # -> ragflow
# can create in its schema
/usr/pgsql/bin/psql "$RAGFLOW_DSN" -tAc "CREATE TABLE _t7_probe(x int); DROP TABLE _t7_probe;"   # ok
# CANNOT cross into other schemas (must error 'permission denied')
/usr/pgsql/bin/psql "$RAGFLOW_DSN" -tAc "SELECT 1 FROM agents_memory.investigation_events LIMIT 1;"  # permission denied
/usr/pgsql/bin/psql "$RAGFLOW_DSN" -tAc "SELECT 1 FROM auth.users LIMIT 1;"                          # permission denied
```

---

## 6. One-time MySQL → Postgres data migration (only if existing data must be kept)

If the current MySQL `rag_flow` DB holds rows worth keeping (existing tenants/KBs/docs), migrate **after** the
role/schema exist and **before** first Postgres boot creates fresh empty tables:

1. Stop RAGFlow.
2. Dump MySQL data only (RAGFlow will recreate schema in Postgres on boot, so prefer a data-only,
   FK-aware transfer — e.g. `pgloader mysql://… postgresql://ragflow@127.0.0.1/postgres` targeting
   `search_path=ragflow`, or per-table CSV export/import).
3. Set `DB_TYPE=postgres`, render conf, boot RAGFlow once so peewee migrations reconcile the schema.
4. Verify row counts per table against the MySQL source.

For a **fresh pilot with no production RAGFlow data, skip §6 entirely** — just flip `DB_TYPE=postgres`, render,
and let RAGFlow create empty tables in `ragflow`. This is the expected path for the wedge.

---

## 7. Rollback

T7 is fully reversible and isolated from the memory wedge:
- Set `DB_TYPE=mysql` (or unset it) in `secrets.env`, re-source, restart RAGFlow → back on MySQL instantly.
- The `postgres:` YAML block and the renderer mapping are inert when `DB_TYPE!=postgres`.
- The `ragflow` role/schema can be left in place (harmless) or dropped: `DROP SCHEMA ragflow CASCADE;
  DROP ROLE ragflow;` (only if no other consumer uses them).

---

## 8. Files this T7 touches (config + provisioning only — no RAGFlow source)

| File | Change | Tracked? |
|---|---|---|
| `ragflow/conf/service_conf.yaml` | uncomment + fill `postgres:` base section (placeholder password + `options` search_path) | yes |
| `scripts/render_ragflow_conf.py` | add `("postgres","password","RAGFLOW_PG_PASSWORD",False)` to `_MAPPINGS` | yes |
| `scripts/secrets.sh` | add `RAGFLOW_PG_PASSWORD` to placeholder-warning list (optional) | yes |
| `secrets.env` | add `RAGFLOW_PG_PASSWORD`, `DB_TYPE=postgres` | **no (git-ignored)** |
| `secrets.env.example` | mirror both as CHANGEME placeholders | yes |
| `ragflow/conf/local.service_conf.yaml` | **generated** by the renderer | **no (git-ignored)** |
| Pigsty inventory / `pg_hba` | add `ragflow` to loopback scram rule (in `~/pigsty`, out of this repo) | — |

**No edits to** `ragflow/api/db/db_models.py` or any RAGFlow Python — the engine, migrator, lock, and column
types all branch on `DATABASE_TYPE` automatically.
