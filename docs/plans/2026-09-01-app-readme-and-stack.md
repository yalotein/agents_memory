# Plan: Bring Up the Full Backend + Inventory Web Features + App-Style README (2026-09-01)

*Translated to English 2026-09-27 per the English-only docs rule; content otherwise unchanged.*

> **Historical context (added 2026-10-03):** executed on the Pigsty admin node as user
> `xiaozhou` (repo at `/home/xiaozhou/Projects/agents_memory`, branch `master`). Those
> absolute paths and ports are not portable — per the repo rule, ignore absolute paths in
> docs and derive locations from the repo root. Current bring-up truth:
> [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md).
> The log below is an honest execution record; do not follow its paths/ports literally.

> Goals (as stated by the user):
> 1. Bring up the `agents_memory` backend so the user can test all RAGFlow features from the frontend, and deliver a **feature list**.
> 2. Rewrite the engineering-style `README.md` into an **app-type** README (modeled on RAGFlow and similar repos: detailed, many images, with video).
>    I will complete everything I can; items that require the user (screenshots/screen recording/logo) are listed explicitly.

## Current State (Measured 2026-09-01)

- Most of the stack was already running: RAGFlow API 9380, MCP 9382, orchestrator 8009, umi dev 9222, task_executor.
- **Problem:** the `ragflow-infinity` container was Exited(132), and `/v1/system/healthz` reported `doc_engine: nok`.
- Crash point: SIGILL (Illegal instruction) on the `I8IPAVX` SIMD instruction while recovering the HNSW index at startup —
  the Infinity v0.6.1 binary is incompatible with the CPU/data state on the AVX path (or the persisted data is corrupted).
  Oddity: the CPU actually supports the full avx512 family, so SIGILL should not occur in theory; more likely the persisted data/index is corrupted.
- The `infiniflow/infinity:v0.6.15` and `elasticsearch:8.11.3` images were also available locally.

## Steps

- [x] 1. Fix Infinity: the data volume was essentially empty (persistence had only 1 file, WAL 88KB; the 316MB was all
      catalog metadata left by the crash loop), so there was no real risk of data loss. Plan: move the old data into an
      in-volume `_broken_20260901/` backup subdirectory → rebuild the container with empty data (configuration exactly
      the same as the original container: v0.6.1, 23817 bound only to 127.0.0.1, mem 4g). Startup recovery has no WAL to
      replay → SIGILL no longer triggered.
- [x] 2. `/v1/system/healthz` all green (db/doc_engine/redis/storage all ok).
      Wrap-up: parse progress for the 44 documents in PG reset to 0 (old vectors were cleaned with the volume; the UI can re-parse).
- [x] 3. Inventoried `ragflow/web` routes/pages → feature list delivered to the user (see session).
- [x] 4. New README written to `README.md` (app style, following the structure of the official RAGFlow README).
      Images/videos are placeholders via `TODO(you)` comments; the asset directory `docs/assets/` has been created.
- [x] 5. The "things the user needs to do" list was delivered to the user (see session).
- [x] 6. **Real screenshots + demo GIF (added 2026-09-02)**: headless Chrome (Playwright,
      system chrome channel) to register a demo account (demo@agents-memory.dev) → create data
      (KB "Product Handbook" + 3 md documents + parsing + a "Product Assistant" assistant +
      one real conversation with citations) → captured 13 feature-page screenshots (docs/assets/screenshots/) →
      used ffmpeg to assemble a 5-page carousel demo.gif (783KB) → embedded in the README (hero GIF + screenshot table).
      Scripts: `scripts/capture_screenshots.py`, `scripts/seed_demo_data.py`,
      `scripts/ragflow_page_api.py`.

## Additional Findings and Fixes (2026-09-02)

- **The Infinity v0.6.1 binary is unusable on this machine**: after fixing the startup crash, real vector insertion
  SIGILLed again (HNSW InsertVecs/LVQCosDist AVX path). The v0.6.15 server is protocol-incompatible with the highest
  SDK on PyPI, 0.6.10 (server said expected 0.6.15, connecting 0.6.10). **Final solution: switch the doc engine to
  Elasticsearch 8.11.3** (container ragflow-elasticsearch, 127.0.0.1:1200, ES_JAVA_OPTS=1g heap, volume ragflow_es_data),
  `DOC_ENGINE=elasticsearch` (secrets.env updated); parsing/retrieval/conversation all verified working. The ragflow-infinity
  container was stopped (kept).
- **2 vendored-code bug fixes** (ragflow/api/apps/document_app.py run() route):
  1) `_scheduler_submit_document_job` undefined (NameError) → changed to
     `DocumentService._scheduler_submit_document_job` (the staticmethod is actually defined at
     api/db/services/document_service.py:744);
  2) `task_type=req["run"]` passed an int, failing beartype validation → `str(req["run"])`.
  Both fixes required restarting task_executor + ragflow_server to take effect (both restarted).
- **Web API authentication**: the frontend localStorage `Authorization` is an itsdangerous-signed
  token (`Serializer(SECRET_KEY)`); requests must carry the header `Authorization: <that signed value>`;
  the Flask session cookie is only used for the login redirect. An api() helper encapsulates this (ragflow_page_api.py).
- **Gotchas**: conversation/set must carry `is_new: true` to create a session, and the owning dialog's
  prompt_config must contain `prologue`; kb/create must pass `embd_id` (taken from tenant_info);
  document/list and kb/list are POSTs.
- **Memory**: on a 16GB machine, the full stack + headless Chrome screenshots maxed out memory (load 116).
  Freed: stopped the supabase-analytics container (622MB, an optional logging service), ES heap 2g→1g.
  For screenshots, chrome ran with `--js-flags=--max-old-space-size=512 --disable-dev-shm-usage`.

## Execution Log

- 2026-09-01: Created the plan; confirmed stack state; reproduced the infinity crash (docker start → Exited 132,
  SIGILL at I8IPAVX during HNSW build/recovery).
- 2026-09-01: Infinity fix complete (see Step 1), healthz all green; document progress reset.
- 2026-09-01: Feature-list inventory (routes.ts, Operator enum, DocumentParserType,
  api/apps modules, memory server tool names); README rewrite complete.
- 2026-09-02: Infinity crashed again (SIGILL on real vector insertion) → switched to ES 8.11.3, all green.
  Fixed 2 vendored bugs; created demo data; 13 screenshots + demo.gif; README images embedded.
