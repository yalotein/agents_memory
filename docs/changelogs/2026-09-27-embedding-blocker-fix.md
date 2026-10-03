# 2026-09-27 Embedding-blocker fix — Stream A

Kills the RAGFlow embedding-bind failure (Phase-1 blocker): real
**upload → parse → chunk → retrieval** is green end to end. Closes
[`../issues/2026-09-27-embedding-blocker-verification.md`](../issues/2026-09-27-embedding-blocker-verification.md).

## Root cause (one paragraph)

The parse task resolves the tenant's embedding model via
`get_tenant_default_model_by_type` (`ragflow/api/db/joint_services/tenant_model_service.py:165`),
and on the live loopback deployment that resolution came up empty because the **tenant
model registry was empty**: the single registered user's tenant row had `embd_id = ''`
and there were no `tenant_model_provider` / `tenant_model_instance` / `tenant_model`
rows. In the vendored v0.27.2-generation tree, `user_default_llm.default_models` (what
`scripts/render_ragflow_conf.py` renders) no longer seeds tenant defaults — it only feeds
`settings.EMBEDDING_CFG` for the Builtin TEI path and `init_superuser`, which runs only
under `--init-superuser` and was never run; `POST /api/v1/users` seeds tenants with empty
model ids. So the bind failure was a **model-registry gap**, not a config-render bug and
not `rag/`↔`api/` version skew (both are v0.27.2; resolution fails in DB lookups, not
imports). Current-tree message: `Fail to bind embedding model: No default embedding model
is set.` — the same bind site as the January `'NoneType' object is not iterable` record.

## The fix

**Deployment-local, via RAGFlow's own REST API — zero vendored-code changes, no process
restart** (the vendored tree stays byte-identical to upstream v0.27.2, recorded in
[`../../ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md)):

1. `PUT /api/v1/providers` → `Tongyi-Qianwen`.
2. `POST /api/v1/providers/Tongyi-Qianwen/instances` → instance `dashscope`
   (`api_key`/`base_url` from `DASHSCOPE_*`), `model_info` = the embedding model;
   RAGFlow live-verified it (`tenant_model.extra.verify = "success"`).
3. `PATCH /api/v1/models/default` → tenant default embedding
   `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`.

`RAGFLOW_API_KEY` for the live test was minted through RAGFlow's own flow
(register → login → `POST /api/v1/system/tokens`); it is not in `secrets.env` and was
never printed or committed. Bootstrap recipe:
[`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md).

**`scripts/render_ragflow_conf.py` — prominently flagged: NOT modified.** It is the
owner's parallel-work file, and it is not broken as a config renderer — but in this
vendored version nothing on the parse path consumes `user_default_llm.default_models`, so
it cannot by itself fix (or have fixed) the embedding bind. The render stays useful for
the Builtin TEI path and for a future `--init-superuser` seeding, but tenant model
registration (above) is the supported fix.

## Platform seam fixes (code changed)

`extensions/memory/ragflow_index.py` — two defects that sat behind the same symptom and
would have kept the corpus path red even with the registry fixed:

- `_upsert_memory_httpx` now **triggers parsing** (`POST .../documents/parse`) after
  setting meta_fields, mirroring the SDK path's `parse_documents`. Previously uploaded
  documents stayed `UNSTART` forever, so the 30 s poll could never see `run == "DONE"`
  and nothing became searchable. The meta PUT response code is now checked too.
- `_search_httpx` now sends `comparison_operator: "="` instead of the legacy `"eq"`.
  This tree's `convert_conditions` does not normalize `eq` (`common/metadata_utils.py`),
  so the document-metadata push-down and the in-memory filter silently dropped every
  chunk for any `metadata_condition` — cross-tenant isolation filtered itself to nothing.

Tests: hermetic coverage added in `tests/extensions/test_ragflow_index.py`
(`TestUpsertMemoryHttpx` — parse triggered with the right payload; parse-trigger
rejection degrades to `False`).

## Evidence (2026-09-27, loopback RAGFlow on 127.0.0.1:9380)

- **Reproduction (before fix)**: fixture markdown → parse →
  `run: FAIL`, `Fail to bind embedding model: No default embedding model is set.`,
  traceback `task_executor_refactor/task_handler.py:381` → `tenant_model_service.py:196`
  (executor log `ragflow/logs/task_executor_common_0.log` + document progress_msg).
- **Green run (after fix)**: dataset `agent-memory::stream-a-green`
  (embedding resolved to `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`) →
  upload → parse **DONE ~4.8 s** (`Task done (4.78s)`, `Chunk doc(fixture.md), chunks(1)`)
  → 1 chunk → retrieval ("What is agents_memory?") returns the fixture chunk,
  **similarity 0.417**.
- **Tests**: `.venv/bin/python -m pytest -q extensions/memory tests/extensions/test_ragflow_index_live.py`
  with `RAGFLOW_API_KEY` set → **218 passed**; the live file is 3/3 **unskipped**
  (env-gated skip kept for CI).
- **Platform seam**: `search_corpus` driven exactly like
  `extensions/memory/test_server.py` (rolled-back `agents_memory` transaction, minted
  `sk_am_` key, `build_server`) against the seeded dataset → `source: "ragflow_corpus"`,
  1 result, score 0.417 — not the degraded envelope, no mock.
- RAGFlow processes (`api/ragflow_server.py` PID 7306, `rag/svr/task_executor.py -i 0`
  PID 8488) were **not restarted** and remain running for the owner's parallel work.
- Versions pinned: RAGFlow vendored v0.27.2 (tree unchanged); embedding model
  `qwen3.7-text-embedding` via DashScope-compatible endpoint; platform venv Python 3.13.

## Files changed

- `extensions/memory/ragflow_index.py` — parse trigger + `=` operator (seam fixes above).
- `tests/extensions/test_ragflow_index.py` — `TestUpsertMemoryHttpx` hermetic coverage.
- `ragflow/UPSTREAM.md` — local-mods section: no vendored changes; root cause + working
  config + named model.
- `ragflow/todo.md` — both Phase-1 embedding blockers marked resolved with the run attached.
- `docs/issues/2026-09-27-embedding-blocker-verification.md` — closed with evidence.
- `docs/architecture/component-status.md` — drift item 8 only.
- `docs/usage/ragflow-live-tests.md` — how to obtain a key and run the live test unskipped.
- This changelog.
