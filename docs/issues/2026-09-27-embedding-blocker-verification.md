# 2026-09-27 — Embedding-bind failure blocks every real RAGFlow path

> **RESOLVED 2026-09-27 (Stream A).** Root cause found at the
> `get_tenant_default_model_by_type` site, fixed in the tenant model registry
> via RAGFlow's own REST API (zero vendored-code changes, no process restart).
> Green run + acceptance evidence attached below; see
> [`../changelogs/2026-09-27-embedding-blocker-fix.md`](../changelogs/2026-09-27-embedding-blocker-fix.md).

## What was wrong

All document parsing in the vendored engine fails at the embedding-bind step:

- `ragflow/rag/svr/task_executor.py:1483-1496` — the parse task resolves the tenant's
  embedding model (`resolve_model_config` / `get_tenant_default_model_by_type`), then
  `LLMBundle(...).encode(["ok"])` raises; the task dies with
  `Fail to bind embedding model: 'NoneType' object is not iterable`.
- Recorded as the Phase-1 blocker in `ragflow/todo.md:230-240`: parse FAIL and
  chunk-write/retrieval FAIL with the same `'NoneType' object is not iterable` signature.

## Root cause (verified live 2026-09-27)

The live deployment (`127.0.0.1:9380`, vendored v0.27.2 tree, started 2026-09-26)
had a **completely empty tenant model registry**: one registered user (created via
`POST /api/v1/users`), a tenant row with `embd_id = ''`, and no rows in
`tenant_model_provider` / `tenant_model_instance` / `tenant_model` /
`tenant_llm`. In this tree version:

- `user_default_llm.default_models` (what `scripts/render_ragflow_conf.py` renders)
  is consumed **only** by `settings.EMBEDDING_CFG` (the Builtin TEI path) and by
  `init_superuser` — which runs only under the `--init-superuser` CLI flag and was
  never run. Registration seeds tenants with **empty** model ids.
- `get_tenant_default_model_by_type` therefore raised
  `No default embedding model is set.` at `tenant_model_service.py:196` (the current
  message for the same bind site that produced `'NoneType' object is not iterable`
  under the older January tree).

So the failure was a **model-registry gap**, not a config-render bug and not
`rag/`↔`api/` version skew. `render_ragflow_conf.py` was left **unmodified**: it
renders a syntactically valid conf, but nothing on the parse path consumes it in
this version (flagged prominently in the changelog).

## Fix (applied through RAGFlow's own API; nothing committed to the vendored tree)

1. `PUT /api/v1/providers` → `Tongyi-Qianwen`.
2. `POST /api/v1/providers/Tongyi-Qianwen/instances` → instance `dashscope` with the
   DashScope-compatible endpoint; `model_info: [{model_name, model_type: ["embedding"]}]`.
   RAGFlow live-verified the key+model (`tenant_model.extra.verify = "success"`).
3. `PATCH /api/v1/models/default` → tenant default embedding
   `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`.

Two platform-seam defects sat behind the same symptom and are fixed in
`extensions/memory/ragflow_index.py` (with hermetic tests):

- `_upsert_memory_httpx` never triggered parsing — uploaded documents stayed
  `UNSTART` forever and the 30 s poll could never see `DONE`.
- `_search_httpx` sent `comparison_operator: "eq"`, which this tree does not
  normalize (`convert_conditions` only maps `is`/`not is`/`>=`/`<=`/`!=`), so the
  metadata push-down + in-memory filter silently dropped every chunk.

## Acceptance evidence (2026-09-27)

- Reproduction (before fix): fixture upload → parse →
  `run: FAIL`, `Fail to bind embedding model: No default embedding model is set.`,
  traceback at `task_executor_refactor/task_handler.py:381` →
  `tenant_model_service.py:196` (task executor log + document progress).
- Green run (after fix): scratch dataset (`chunk_method: one`, embedding resolved
  to `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`) → upload → parse
  **DONE in ~4.8 s** → 1 chunk → retrieval on "What is agents_memory?" returns the
  fixture chunk, **similarity 0.417**. Executor log: `Task done (4.78s)`,
  `Chunk doc(fixture.md), chunks(1)`.
- `RAGFLOW_API_KEY` was obtained from the running RAGFlow (register → login →
  `POST /api/v1/system/tokens`); never committed, never printed.
- **Tests**: `.venv/bin/python -m pytest -q extensions/memory tests/extensions/test_ragflow_index_live.py`
  → **218 passed** with `RAGFLOW_API_KEY` set (live file 3/3 unskipped; the
  env-gated skip remains for CI). Invocation documented in
  [`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md).
- **Platform seam**: `search_corpus` driven exactly like
  `extensions/memory/test_server.py` does (rolled-back DB transaction, minted
  `sk_am_` key, `build_server`) against the seeded dataset →
  `source: "ragflow_corpus"`, 1 result, score 0.417 — not the degraded envelope,
  no mock anywhere.
- RAGFlow processes (PIDs 7306/8488) were **not restarted** and are running.

## Risk

Every requirement that touches real RAGFlow behavior — files as carriers, corpus
retrieval, RAPTOR summarization, demo re-seeding — is unverifiable until this is fixed.
The longer it stays red, the more docs and scripts drift around a corpse path (see
[`2026-09-27-stale-demo-scripts.md`](2026-09-27-stale-demo-scripts.md)).

## Bounded fix prompt

1. Render a DashScope-native tenant config with `scripts/render_ragflow_conf.py` against a
   scratch RAGFlow deployment (bootstrap via `scripts/gen_secrets.sh`; never commit or
   quote the key file).
2. Reproduce the parse on one fixture document; trace where `resolve_model_config` /
   `get_tenant_default_model_by_type` returns None (task_executor.py:1485-1489) and fix at
   that site (config render vs. model registry vs. seam version skew).
3. Record the working config and the actual root cause in `ragflow/UPSTREAM.md` (local
   mods section) and close this issue with the run attached.

## Acceptance checks

- A real **upload → parse → chunk → retrieval** run is green and recorded (the
  `what_is_agents_memory.md` fixture, or equivalent), with the embedding model named and
  the versions pinned in the record.
- `tests/extensions/test_ragflow_index_live.py` passes **unskipped** in a live run
  (document how to invoke it in `docs/usage/`); keep the env-gated skip for CI.
- `search_corpus` returns real `ragflow_corpus` results (not `source: "mock"`) for a
  query against the seeded dataset.

## Why deferred

The 2026-09-27 audit was read-only (docs sync only, per
[`../plans/2026-09-27-ragflow-shared-memory-audit.md`](../plans/2026-09-27-ragflow-shared-memory-audit.md)),
and the fix needs a live RAGFlow + provider-key environment, which is an ops task, not a
docs task. Recorded so the blocker is visible and bounded instead of buried in
`ragflow/todo.md`.
