# Practice: consolidate RAGFlow's stores onto the Pigsty stack

**Date:** 2026-06-23 · **Branch:** `new-update` · **Outcome:** RAGFlow's relational
metadata + object store + Redis + vector store all run on the existing Pigsty box,
connections verified green, the co-hosted app stack untouched. End-to-end retrieval still blocked
by the embedding-bind bug.

This is a reusable runbook for moving a RAGFlow deployment onto an external
Pigsty-managed Postgres/MinIO host. Companion plans:
[`../plans/2026-06-22-ragflow-ragflow-schema-config.md`](../plans/2026-06-22-ragflow-ragflow-schema-config.md)
(relational), [`../plans/2026-06-23-ragflow-table-init.md`](../plans/2026-06-23-ragflow-table-init.md)
(table creation), [`../plans/2026-06-23-ragflow-infra-on-pigsty.md`](../plans/2026-06-23-ragflow-infra-on-pigsty.md)
(infra).

## Layout that worked
| RAGFlow dependency | Where it lives | Note |
|---|---|---|
| Relational metadata (peewee, 23 tables) | Pigsty Postgres `ragflow` schema (`pg-meta`, pg18) | `DB_TYPE=postgres`, role `ragflow`, `search_path=ragflow` |
| Object store | **existing** Pigsty MinIO (`sss.pigsty:9000`), additive `ragflow` user | scoped policy denies the co-hosted app's `data`/`pgsql`/`meta` |
| Vector/doc store | **Infinity** container, Pigsty app, `127.0.0.1:23817` | loopback (no auth), buffer capped 2 GB |
| Redis | **Valkey** container, Pigsty app, `127.0.0.1:6379` db 1 | net-new |

## Step 1 — Relational tables (T7 completion)
1. Vendor the real upstream `rag/` tree (the partial snapshot lacked it): clone
   `infiniflow/ragflow` at tag **`v0.21.1`** (match `ragflow/pyproject.toml` version),
   `rsync -a --ignore-existing --exclude='*.pem' --exclude='.env*'` the `rag/` (and missing `common/`) subtrees into `ragflow/`.
2. Python 3.11 env (`conda create -n ragflow python=3.11`) + install the import-chain deps.
3. `source scripts/secrets.sh` (sets `DB_TYPE=postgres`, renders `local.service_conf.yaml`).
4. Create tables standalone (no ES needed — does NOT call `init_settings()`):
   ```
   cd ragflow && DB_TYPE=postgres PYTHONPATH=. conda run -n ragflow \
     python -c "from api.db.db_models import init_database_tables; init_database_tables()"
   ```
5. Verify via the local Postgres MCP: `ragflow` schema has **23** tables, `public`/`agents_memory` unchanged.

## Step 2 — Infinity + Valkey as a co-located Pigsty app
Create `~/pigsty/app/ragflow/` (`docker-compose.yml` + `Makefile` + capped `infinity_conf.toml`):
- Infinity `infiniflow/infinity:v0.6.1`, publish **`127.0.0.1:23817`** only (its internal 5432
  would clash with Postgres — never publish it), `buffer_manager_size` 8 GB→**2 GB**, `mem_limit 3g`.
- Valkey `valkey/valkey:8`, `127.0.0.1:6379`, `--requirepass`, `--maxmemory 256mb`.
- `cd ~/pigsty/app/ragflow && docker compose up -d`. Verify loopback listeners + `redis-cli ping`.

## Step 3 — MinIO: additive, scoped, no role re-run
Honor "don't disrupt the shared MinIO" — use direct `mcli`, never `./minio.yml`:
```
mcli admin policy create sss ragflow <policy.json>   # Allow s3:* ; Deny data/pgsql/meta
mcli admin user   add    sss ragflow <secret>
mcli admin policy attach sss ragflow --user=ragflow
```
Verify the ragflow user can create a bucket but is **denied on `data`**; then confirm the co-hosted storage service is still healthy.

## Step 4 — Wire RAGFlow + pinned clients
- `ragflow/conf/service_conf.yaml` minio block → `user: ragflow`, `host: sss.pigsty:9000`, `secure: true`.
  (infinity/redis defaults `localhost:23817`/`localhost:6379` already match the loopback containers.)
- **Local mod** `ragflow/rag/utils/minio_conn.py`: honor `secure`/`skip_cert_verify` (HTTPS to the
  self-signed cert) instead of hardcoded `secure=False`.
- **Local mod** `ragflow/rag/nlp/search.py` (`retrieval()`): always call `self.rerank()` — drop the
  Infinity special case that reused the min-max-normalized fusion `_score` for all similarity axes
  (made unique perfect matches score 0.0). Recomputes true per-axis cosine/token similarity. See
  `docs/learning/2026-06-23-ragflow-pigsty.md` for the full root-cause.
- `secrets.env` (git-ignored): `MINIO_PASSWORD=<ragflow key>`, `DOC_ENGINE=infinity`, `STORAGE_IMPL=MINIO`.
- Install RAGFlow's **pinned** clients into the env: `infinity-sdk==0.6.1` (MUST match the server),
  `minio==7.2.4`, `valkey==6.0.2`.
- Re-render: `source scripts/secrets.sh`.

## Step 5 — Verify (the real proof)
Connection smoke in the `ragflow` env: `RAGFlowMinio().conn.list_buckets()`,
`REDIS_CONN.health()`, `InfinityConnection().health()` → all OK / `status: green`.
Confirm the co-hosted app containers still healthy and node RAM has headroom.

## Rollback
- App: `cd ~/pigsty/app/ragflow && docker compose down [-v]`.
- MinIO: `mcli admin user remove sss ragflow ; mcli admin policy remove sss ragflow`.
- RAGFlow: revert the three vendored local mods (`minio_conn.py`, `search.py`, `service_conf.yaml`)
  + `DB_TYPE=mysql` to leave Postgres.
- `agents_memory` schema + the co-hosted app's buckets are never touched by any of the above.
