# Plan: create RAGFlow's relational tables in the Supabase `ragflow` schema (T7 final step)

> Status: **complete** as of 2026-06-23. DB-side prep is done & verified; the real upstream
> `ragflow/rag/` tree is vendored, and RAGFlow's relational tables now exist in Supabase's
> `ragflow` schema.
> Companion: [`2026-06-22-ragflow-ragflow-schema-config.md`](2026-06-22-ragflow-ragflow-schema-config.md) (T7 runbook).

## Goal
RAGFlow creates its 23 relational metadata tables in the `ragflow` schema of the
external Pigsty Supabase Postgres — completing T7's final verification (config →
real tables), confirming the schema/role/search_path plumbing works end to end.

## DB-side prerequisites — DONE & verified (via supabase-local MCP)
- `ragflow` schema exists, **0 tables** (baseline; `public`=3, `agents_memory`=8).
- Role `ragflow`: `search_path=ragflow` (role-level) + `options: '-c search_path=ragflow'`
  (connection-level in `local.service_conf.yaml`); `CREATE` on `ragflow` only,
  **no CREATE on `public`/`agents_memory`** (a stray unqualified DDL errors, never leaks).
- `secrets.env`: `DB_TYPE=postgres` + `RAGFLOW_PG_PASSWORD` present; config renders via `source scripts/secrets.sh`.

## The create path (lightweight by itself)
`ragflow/api/db/db_models.py:569 init_database_tables()` — `@DB.connection_context()`
+ `@DB.lock`, iterates `DataBaseModel` subclasses, `create_table(safe=True)` for the
23 tables, then idempotent `migrate_db()`. **Needs only Postgres** — does NOT call
the ES-gated `settings.init_settings()`, so ES/Infinity/MinIO/Redis are not required.
Unqualified `CREATE TABLE` lands in `ragflow` via search_path.

## Original blockers (resolved for table init)
1. **`ragflow/rag/` tree was absent** — `api/db/db_models.py` → `from api import settings`
   → `api/settings.py` imports `rag.utils.es_conn`/`infinity_conn`/`opensearch_conn`/
   `rag.nlp.search` at module load → `ModuleNotFoundError: rag` before any DB code runs. Resolved
   for table init by vendoring upstream RAGFlow v0.21.1 `rag/`.
2. **Deps were not installed in a suitable env** — peewee==3.17.1, psycopg2, beartype, flask_login,
   itsdangerous, flask, werkzeug, ruamel.yaml, and the import-only vector/parser deps were missing.
   Resolved by the dedicated Python 3.11 `ragflow` conda env and import-loop installs.
3. **No `ragflow` conda env existed** — `base`=3.13 (out of `>=3.10,<3.13`), `hermes`=3.11
   (in-range, bare). Resolved by `conda create -y -n ragflow python=3.11`.

## Caveat on value
RAGFlow end-to-end retrieval is still blocked by the embedding-bind bug
(`docs/architecture/component-status.md`), so these tables are **unused** until that
is fixed — this is a plumbing-verification milestone, not a functional one.

## Execution options

### Option A — Lighter standalone proof (recommended if we want T7 closure now)
Make the imports resolve with **minimal effort**, then run the 2-line init:
1. In a Python 3.11 env (reuse `hermes` or make `ragflow`), install the **relational**
   deps only: `peewee==3.17.1 psycopg2-binary beartype flask flask_login werkzeug itsdangerous ruamel.yaml` (+ whatever `api/__init__.py`→`api/settings.py` import chain demands, iteratively).
2. **Stub `rag.*`** so imports resolve (no connections needed): create empty modules
   `rag/__init__.py`, `rag/utils/__init__.py`, `rag/utils/es_conn.py`, `infinity_conn.py`,
   `opensearch_conn.py`, `rag/nlp/__init__.py`, `rag/nlp/search.py` exposing only the
   names `api/settings.py` references at import time. **Document as a local mod.**
3. `source scripts/secrets.sh`; assert `DB_TYPE=postgres` and `grep search_path` in `local.service_conf.yaml`.
4. `cd ragflow && DB_TYPE=postgres PYTHONPATH=. python -c "from api.db.db_models import init_database_tables; init_database_tables(); print('OK')"` — connecting as the **`ragflow` role**.
- Footprint: a few stub files + a scoped dep install. Creates the real 23 tables; proves the plumbing.

### Option B — Full upstream vendoring (heaviest; closest to a real RAGFlow)
Check out upstream RAGFlow **v0.21.1** with the real `rag/` tree (and install all 133
deps) into a 3.11 env, point it at this `conf/`, run the same init (or a full
`api/ragflow_server.py` boot — which additionally needs ES healthy + Redis, and seeds
LLM-catalog/template rows). Large vendored-tree change; do only if we actually intend to run RAGFlow.

## Verification (both options) — via supabase-local MCP
- `SELECT count(*)` of tables in `ragflow` (expect **+23**), `public` (**+0**), `agents_memory` (**+0**).
- Spot-check a few expected tables exist in `ragflow` (e.g. `user`, `tenant`, `knowledgebase`, `document`).
- Confirm `am_app`/`am_migrate` still have no access to `ragflow` (isolation intact).

## Rollback (T7 is reversible)
- `DROP SCHEMA ragflow CASCADE; CREATE SCHEMA ragflow AUTHORIZATION ragflow;`
  then re-apply `ALTER ROLE ragflow SET search_path = ragflow;`. `agents_memory` untouched.
- Or flip `DB_TYPE=mysql` to take RAGFlow off Postgres entirely.

## Source (workflow `wf_290b9f76-c07`)
4-lens investigation (runbook/config · code path · env readiness · risks) + synthesis.


## Execution log

- **2026-06-23** — Option B selected by directive: vendor the real upstream RAGFlow v0.21.1 `rag/`
  tree, add only missing files, create/use a Python 3.11 `ragflow` conda env, run
  `init_database_tables()`, verify table counts, scanner, ruff, and tests.
- **2026-06-23** — Wrote and ran `/tmp/do_ragflow.sh` as the idempotent driver (`set -x`, logging
  through `/tmp/do_ragflow.log`). It clones/checkouts upstream tag `v0.21.1` into
  `/tmp/ragflow-upstream`, copies upstream `rag/` into `ragflow/rag/` with
  `rsync -a --ignore-existing`, and attempts an additive upstream `common/` sync. RAGFlow v0.21.1
  has no top-level upstream `common/` directory, so no `ragflow/common/` files were added.
- **2026-06-23** — Made `ragflow/rag/` trackable by removing the stale ignore rule, then committed
  the vendor slice separately. Vendored top-level `rag/` directories: `app`, `flow`, `llm`, `nlp`,
  `prompts`, `res`, `svr`, `utils`; generated `__pycache__` files stayed ignored.
- **2026-06-23** — Created/reused the dedicated Python 3.11 conda env `ragflow`. Base deps installed:
  `beartype`, `peewee==3.17.1`, `psycopg2-binary`, `flask`, `flask_login`, `werkzeug`,
  `itsdangerous`, `ruamel.yaml`, `numpy`. Import-loop deps installed as needed included
  `strenum`, `tiktoken`, `olefile`, `pdfplumber`, `cachetools`, `elasticsearch`,
  `elasticsearch_dsl`, `filelock`, `datrie`, `hanziconv`, `nltk`, `roman_numbers`, `word2number`,
  `cn2an`, `chardet`, `infinity-sdk`, `opensearch-py`, `json_repair`, and `trio`.
- **2026-06-23** — Rendered `ragflow/conf/local.service_conf.yaml` via `source scripts/secrets.sh`
  and verified `DB_TYPE=postgres` plus `search_path=ragflow`; the script connected as the
  `ragflow` role and did not use a superuser path.
- **2026-06-23** — Ran the standalone table init:
  `from api.db.db_models import init_database_tables; init_database_tables()`. Result:
  `init_database_tables OK`.
- **2026-06-23** — Verified counts as the `ragflow` role: `ragflow` schema = **23** tables,
  `public` = **0**, `agents_memory` = **0**. Expected spot-check tables present:
  `document`, `knowledgebase`, `llm`, `tenant`, `user`.
- **2026-06-23** — Gates from the script: secret scanner rc 0 (`OK: no known insecure default
  secrets found.`), `ruff check` passed, `pytest extensions/memory extensions/auth` passed
  (`72 passed`), and `pytest tests extensions/testing -m "not e2e"` passed
  (`124 passed, 10 skipped, 7 deselected`; warnings are existing FastAPI/Pydantic deprecations).
