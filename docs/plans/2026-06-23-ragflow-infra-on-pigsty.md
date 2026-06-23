# Plan: host RAGFlow's non-Postgres infra on the existing Pigsty stack

> Status: **planned, NOT executed** (2026-06-23). Read-only investigation done
> (workflow `wf_1381fb1f-643`, verified against the live admin node). **Touches
> the live Supabase-backing Pigsty cluster when implemented — additive only for
> MinIO; Redis + vector store are net-new.** Do not execute without explicit
> approval + a maintenance window.
>
> **Decisions locked (owner, 2026-06-23):** vector engine = **Infinity**;
> placement = **co-located on the admin node `100.77.136.33`**; scope = **plan
> only** (no live changes yet). The no-auth risk of Infinity is mitigated by
> binding it to **loopback (`127.0.0.1:23817`) only** — RAGFlow runs on the same
> node — and its 8 GB buffer is **capped** to protect the Supabase stack.

## Goal
Make Pigsty manage RAGFlow's three non-Postgres dependencies — object store,
Redis, vector/doc store — so RAGFlow can run end-to-end on the consolidated
Pigsty/Supabase stack. (Postgres relational metadata already lives in the Pigsty
Supabase `ragflow` schema with 23 tables created.)

## HARD GUARDRAIL (owner directive)
**The existing MinIO and Redis are Supabase components — do NOT destroy, redeploy,
re-init, or reconfigure them.** Any RAGFlow use must be purely additive. (Verified
live: MinIO backs Supabase Storage + pgBackRest; Redis is in fact NOT deployed at
all — see below — so there is nothing to disrupt there.)

## Live state (verified on the admin node `100.77.136.33`, `ansible_connection: local`)
- **MinIO: RUNNING** — native Pigsty `minio` module, `minio` process (PID 981),
  `:9000` (S3 API) + `:9001` (console), data `/data/minio`, endpoint
  `https://sss.pigsty:9000` (self-signed). Serves Supabase Storage (bucket `data`,
  user `s3user_data`) + pgBackRest (bucket `pgsql`, user `pgbackrest`). Inventory:
  `~/pigsty/pigsty-dev/pigsty.reconstructed-live.yml:47-55`.
- **Redis: NOT deployed** — no process, no container, nothing on `:6379`. The
  `redis` role exists (`~/pigsty/redis.yml`, `roles/redis/`) but was never
  instantiated. (This corrects the assumption that Redis is part of Supabase — it
  isn't, in this deployment.) RAGFlow hard-requires Redis/Valkey (db index 1).
- **Vector store: none** — Pigsty has no role/app/template; nothing on
  9200/9201/23817. `supabase-vector` = `timberio/vector` (a log shipper, NOT a
  vector DB). RAGFlow needs ES / OpenSearch / Infinity — **no pgvector backend
  exists** (`rag/utils/doc_store_conn.py` has exactly 3 subclasses), so Supabase
  Postgres cannot be the vector store without RAGFlow code changes.
- **Docker engine: active** on the node (runs the 12-container Supabase stack);
  `app.yml` app-deployment facility present (~23 templates under `~/pigsty/app/`).

## Recommended architecture
1. **MinIO — reuse additively.** Add one dedicated `ragflow` access key (+ optional
   `ragflow` bucket; RAGFlow auto-creates per-knowledgebase buckets at runtime).
   **Provision via direct `mcli`, NOT a role re-run**, to keep blast radius zero:
   ```
   mcli admin user add  sss ragflow <SECRET>
   mcli admin policy attach sss readwrite --user=ragflow   # or a scoped ragflow policy
   # (bucket optional) mcli mb --ignore-existing sss/ragflow
   ```
   Never reuse `s3user_data`/`s3user_meta`/`pgbackrest`.
2. **Redis — net-new, small, dedicated.** Either the native Pigsty `redis` role
   (add a `redis-ms` group: `redis_node:1`, `redis_instances:{6379:{}}`,
   `redis_password:<secret>`, `redis_max_memory:128MB`, `redis_mem_policy:allkeys-lru`;
   `./redis.yml -l redis-ms`) or a simple `valkey/valkey:8` container. Additive;
   nothing to disrupt.
3. **Vector store — net-new Pigsty docker app = Infinity (chosen).**
   **Infinity v0.6.1** (`infiniflow/infinity:v0.6.1`), single C++ process, Thrift
   port **23817**. Add `~/pigsty/app/infinity/` (`docker-compose.yml` + `Makefile`
   with `default:`→`docker compose up -d` + `.env`), register under the `app`
   group's `apps:` block, then `./docker.yml -l <node> && ./app.yml -e app=infinity`.
   **Co-location safeguards (required, since Infinity has no auth/TLS):**
   - Publish the port to **loopback only**: `ports: ["127.0.0.1:23817:23817"]` —
     never `0.0.0.0`. RAGFlow connects via `127.0.0.1:23817` on the same node.
   - **Cap memory:** set `buffer_manager_size` well below 8 GB (e.g. 2–4 GB) in
     `infinity_conf.toml`, and add a docker `mem_limit`, so it can't starve pg18 +
     the 11 Supabase containers + MinIO.

## RAGFlow wiring (after the services exist)
Edit `ragflow/conf/local.service_conf.yaml` (git-ignored, merged over global):
- `minio: { user: ragflow, password: <secret>, host: '<minio-host>:9000' }`
  — **TLS gotcha:** `rag/utils/minio_conn.py:44` hardcodes `secure=False` (plain
  HTTP) and ignores the `secure`/`skip_cert_verify` keys. So either (a) point at a
  plain-HTTP MinIO path, or (b) patch `minio_conn.py` to honor `secure=True` + the
  CA. Required.
- `redis: { db: 1, password: <secret>, host: '<redis-host>:6379' }` (must include `:port`).
- OpenSearch: `os: { hosts: 'https://<host>:9201', username: admin, password: <secret> }`
  (or `es:`/`infinity:` per engine).
- **Export selectors in the agent's launch env** (read ONLY from OS env, never YAML):
  `DOC_ENGINE=opensearch` (or `infinity`/`elasticsearch`) and `STORAGE_IMPL=MINIO`.

## Decisions
- ✅ **Vector engine:** Infinity (loopback-bound, memory-capped) — locked.
- ✅ **Placement:** co-located on `100.77.136.33` — locked.
- ✅ **Scope:** plan only; no live changes until explicitly approved — locked.

### Still to resolve at execution time
1. **MinIO TLS:** patch `minio_conn.py` (honor `secure`+CA) vs expose a plain-HTTP
   MinIO path for RAGFlow. (Co-located, RAGFlow can hit `127.0.0.1:9000` — confirm
   whether that listener is HTTP or HTTPS-only before choosing.)
2. **Change window:** the MinIO `mcli` add is additive, but it operates on the live
   Supabase-backing MinIO — run during a quiet window and verify Supabase Storage afterward.
3. **Infinity memory cap value** — pick the buffer size + `mem_limit` based on free RAM on the node.

## Risks
- Resource contention on the shared node (OpenSearch JVM / Infinity 8 GB buffer) vs the live Supabase stack — cap memory or isolate.
- MinIO is production-critical (Supabase Storage + backups) — only additive `mcli`, no role re-run; verify Storage health after.
- Infinity has no auth/TLS → do not expose on an untrusted network.
- RAGFlow end-to-end still blocked by the embedding-bind bug even once infra is up (separate issue).

## Execution log — 2026-06-23 (DONE, verified)
Applied per the locked decisions (Infinity / co-located / loopback+capped). Supabase
verified healthy before, during, and after.
- **Discovery:** the Pigsty MinIO (`sss.pigsty:9000`, PID 981) is **empty** — no buckets,
  no IAM users (`/data/minio` has only `.minio.sys`). Supabase Storage is *configured*
  for it (`s3user_data`/bucket `data`) but those were never provisioned. The host has two
  interfaces (`89.167.105.66` eth0 + `100.77.136.33` tailscale); both hit the same MinIO.
  So the ragflow add is purely additive to an empty store. **Redis was also not deployed**
  (not actually part of this Supabase) — so net-new, nothing to disrupt.
- **Infinity + Valkey:** new Pigsty app `~/pigsty/app/ragflow/` (docker-compose + Makefile +
  capped `infinity_conf.toml`). Both **loopback-only** (`127.0.0.1:23817`, `127.0.0.1:6379`),
  Infinity buffer capped 8GB→2GB + `mem_limit 3g`, Valkey 256mb. Verified Up; RAM stayed ~8GB free.
- **MinIO (additive, no role re-run):** `mcli admin policy create/user add/attach` → user
  `ragflow` with a scoped policy that **Allows s3:\*** but **Denies** `data`/`pgsql`/`meta`.
  Verified the ragflow user can create buckets but is **denied on `data`**; test bucket removed;
  MinIO left empty; Supabase Storage stayed healthy. Secret in git-ignored `secrets.env`
  (`RAGFLOW_MINIO_*`, `MINIO_PASSWORD`).
- **RAGFlow wiring:** `ragflow/conf/service_conf.yaml` minio block → `ragflow @ sss.pigsty:9000`,
  `secure: true`; `secrets.env` got `MINIO_PASSWORD` (ragflow key) + `DOC_ENGINE=infinity` +
  `STORAGE_IMPL=MINIO`. **Local mod** `ragflow/rag/utils/minio_conn.py` now honors
  `secure`/`skip_cert_verify` (HTTPS to the self-signed `sss.pigsty`) instead of hardcoding HTTP.
  Installed RAGFlow's **pinned clients** into the `ragflow` env: `infinity-sdk==0.6.1` (downgraded
  from an accidental 0.7.0 — the 0.6.1 server rejected the newer SDK), `minio==7.2.4`, `valkey==6.0.2`.
- **Verified — all three GREEN:** `RAGFlowMinio` connects as `ragflow`; `REDIS_CONN.health()` ping OK;
  `InfinityConnection().health()` → `status: green`. Supabase 9 containers healthy throughout.
- **Still pending for end-to-end retrieval:** the embedding-bind bug + an LLM/embedding key
  (OpenRouter) — infra is ready, retrieval is the next blocker.

## Source
Workflow `wf_1381fb1f-643` (4 agents): live Pigsty state · app/minio/redis facility · RAGFlow wiring + synthesis. Live claims re-verified directly (`docker ps`, `ps`, `ss`).
