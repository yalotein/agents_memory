# Plan: RAGFlow real ingest → retrieve (the "embedding-bind bug")

> Status: **in progress** (2026-06-23). Stores co-located on Pigsty + relational
> tables in Supabase already done. Companion:
> [`2026-06-23-ragflow-infra-on-pigsty.md`](2026-06-23-ragflow-infra-on-pigsty.md).
> Investigation: workflow `wf_e3f6b945-da5`.

## Root cause (the "embedding-bind bug" is a misnomer)
Binding does NOT fail. Local mods rewrite the embedding factory OpenRouter→OpenAI,
so `LLMBundle` resolves to a valid `OpenAIEmbed`. The crash is a runtime API-response
failure at `ragflow/rag/llm/embedding_model.py:151` — `[d.embedding for d in res.data]`
with **`res.data is None`** — because the configured model `qwen/qwen3-embedding-4b`
isn't served on the embeddings route. `task_executor.py:798-802` re-labels it as a
"bind failure". **OpenRouter now DOES expose an OpenAI-compatible `/v1/embeddings`**
(newer than the vendored code) — so the fix is the **model ID**, not the endpoint.

## Plan
1. ✅ **Verify embeddings:** `POST https://openrouter.ai/api/v1/embeddings` with
   `openai/text-embedding-3-small` → 200, **1536-dim**. Key has embeddings access.
2. ✅ **Fix the model IDs** in `ragflow/conf/service_conf.yaml` `default_models`:
   embedding → `openai/text-embedding-3-small`; chat → `openai/gpt-5.4-mini`
   (qwen/* 404 on this account). (LOCAL MODs.)
3. ✅ **No reconciliation needed** — `ragflow` schema tenant/tenant_llm/kb/document
   all empty; `init_web_data` (LLM catalog) not yet run → boot seeds it; a freshly
   registered tenant inherits the fixed `embd_id`.
4. **Install the parse stack** into conda `ragflow` (blocks even a `.txt` ingest —
   `rag/app/naive.py` + `deepdoc/parser` import these at module top):
   `torch` (CPU), `python-docx`, `tika`, `xgboost`, `opencv-python-headless`,
   `onnxruntime`, `pypdf`, `markdown`, `networkx`. (NOT FlagEmbedding/fastembed —
   the API embedding path avoids the local embedder.)
5. **Boot BOTH processes** (foot-gun: docs never parse without the executor):
   `python api/ragflow_server.py` (API :9380) **and**
   `python rag/svr/task_executor.py 0` (separate, consumes the Valkey queue).
   Boot infra all up (Infinity/Valkey/MinIO/Postgres); ES not needed under DOC_ENGINE=infinity.
6. **Smoke test:** register a tenant → create a dataset → upload a small `.txt` →
   trigger parse → executor binds embedding (`encode(["ok"])` now returns a real
   1536-vector) → chunk → embed → write vectors to Infinity + blob to MinIO →
   issue a retrieval query → confirm chunks come back.

## Risks (from the investigation)
- Parser dep install friction (xgboost/onnxruntime/opencv/torch wheels are large;
  deepdoc may pull transitive `shapely`/`pyclipper` at actual-parse time).
- Embedding dim must be consistent — use a fresh dataset (Infinity keys the vector
  column to the model's dim; text-embedding-3-small = 1536).
- `settings.LIGHTEN` is missing from this vendored `api/settings.py` — harmless on
  the API embedding path; would AttributeError only if a local embedder is used.
- Two-process requirement: if only the API runs, uploads enqueue but never parse
  (silent "stuck at parsing").
- Optional hardening: guard `res.data` at `embedding_model.py:151` for actionable errors.

## Execution log
- (appended as steps complete)

## Execution log — 2026-06-23
- ✅ Embedding fix verified end-to-end: registered a tenant, created a dataset,
  uploaded a `.txt`, auto-parsed → **chunked → embedded (openai/text-embedding-3-small,
  1536-dim) → indexed into Infinity** (`run=DONE progress=1.0 chunks=1`, "Indexing done").
  The "embedding-bind bug" is RESOLVED (was just the wrong model ID).
- ✅ Full RAGFlow boot working: both `api/ragflow_server.py` (:9380) and
  `rag/svr/task_executor.py 0` running; task_executor reporting heartbeats and
  consuming the Valkey queue. Resolved ~50 missing deps (provider SDKs, parse stack,
  NLTK data) into the conda `ragflow` env.
- ❌ **BLOCKER — Infinity search crashes on this host (CPU/VM incompatibility).**
  The retrieval query throws `TTransportException` because the `infiniflow/infinity:v0.6.1`
  server **SIGILLs (invalid opcode)** on its ANN-search path. Host CPU = AMD EPYC-Genoa
  under a hypervisor, exposing `avx512_bf16` but **NOT `avx512_fp16`**; the Infinity
  binary uses AVX-512-FP16 on vector search. `OOMKilled=false`, mem ~168MiB/3GiB — not memory.
  Write path is unaffected (ingest works); only search crashes (auto-restarts via `restart: on-failure`).
- **Fix = switch the vector store to OpenSearch 2.19.x** (JVM — no native SIMD issue,
  runs on any CPU; the investigation's recommended alternative for this environment).
  Requires: stand up OpenSearch (Pigsty docker app, loopback, heap-capped), set
  `DOC_ENGINE=opensearch` + the `os:` block creds, re-ingest, re-retrieve.

## RESOLVED — 2026-06-23 (ingest→retrieve works)
- **Infinity v0.6.1 → v0.6.15.** v0.6.1's prebuilt binary SIGILLs on AVX-512-FP16
  (this AMD-Genoa VM lacks fp16); **v0.6.15 fixes it** (isolated HNSW knn test passed,
  no crash). All 0.6.x client patches are on PyPI, so the client matches the server
  and RAGFlow v0.21.1's infinity_conn stays compatible. Pinned in `~/pigsty/app/ragflow/docker-compose.yml`
  + `infinity-sdk==0.6.15` in the conda env. (Recreated the infinity container fresh — v0.6.1 data format differs.)
- **Embedding model** set to `openai/text-embedding-3-small` (chat `openai/gpt-5.4-mini`)
  in `ragflow/conf/service_conf.yaml`; `source scripts/secrets.sh` re-renders
  `local.service_conf.yaml`. NOTE: a tenant's `embd_id` is baked at registration from
  `settings.EMBEDDING_MDL` (boot-time) — change the config + RESTART, then register a
  FRESH tenant (existing tenants keep the old embd_id).
- **Verified end-to-end** via `/v1/user/register` → `/v1/user/login` → `/v1/system/new_token`
  → `/api/v1/datasets` → upload (`run=1` auto-parse) → poll `run=DONE` → `/api/v1/retrieval`:
  the correct chunk is returned. Both processes (`api/ragflow_server.py` :9380 + `rag/svr/task_executor.py 0`) run from the conda `ragflow` env.
- **Open tuning item:** retrieval `similarity` shows ~0 on the 1-chunk toy corpus (no rerank
  model set; hybrid weighting). Validate scoring/threshold on a real multi-document corpus.

## Retrieval validation — 2026-06-23 (multi-doc)
- Built a 5-doc corpus (Eiffel/Paris, Great Wall/China, Mount Fuji/Japan, Colosseum/Rome,
  Statue of Liberty/NY), each a focused fact. All parsed + embedded (text-embedding-3-small;
  task_executor log: "Embedding chunks").
- **Retrieval returns the correct document for EVERY query** (eiffel↔Eiffel, fuji↔Japan-mountain,
  colosseum↔Colosseum) — ranking is correct.
- **Real semantic similarity demonstrated:** the Eiffel query returns eiffel.txt at
  `similarity=0.95` (vector match working).
- **Open anomaly (not root-caused):** only the Eiffel query reports a non-zero score; Fuji/Colosseum
  queries return the right doc but with `similarity=0.0` (matched via the sparse/keyword path; dense
  score 0). Deterministic per-query (not order- or rate-limit-dependent); doc + query embeddings both
  succeed per logs. Likely a RAGFlow hybrid-fusion/score-normalization detail (dense match floor 0.1 in
  `rag/nlp/search.py:get_vector`, no rerank model). Functionally retrieval works; the score reporting is
  inconsistent. Worth deeper tracing (query Infinity directly + trace `Dealer.retrieval` scoring) before
  relying on score thresholds in production.

## Scoring anomaly — ROOT-CAUSED + FIXED — 2026-06-23
- **Not the data.** Pulled the 5 stored vectors directly from Infinity and computed cosines by hand
  vs. the query embeddings: eiffel 0.689, fuji 0.648, colosseum 0.769 — correct doc tops every query.
  At the store layer every query returns all rows with a populated `q_1536_vec` (norm ~0.95) and
  `content_ltks`; Infinity's own fusion `score()` is high (0.95–1.0) for the right doc. Embeddings,
  index, ranking: all correct.
- **Root cause = `rag/nlp/search.py::retrieval()` lines 388–393.** For `DOC_ENGINE != elasticsearch`
  it skipped `rerank()` and set `similarity = vector_similarity = term_similarity = Infinity._score`.
  That `_score` is the `weighted_sum` fusion score, **min-max normalized across the candidate set**:
  best → 1.0, worst → 0.0, and a **single-result set is max==min → 0/0 → 0.0**. Eiffel returned 2
  chunks ("located" also matches greatwall) → spread → 0.95; Fuji/Colosseum returned 1 chunk each →
  collapse → 0.0. The tell was `vec == term == sim` *exactly* (impossible for a real cosine).
- **Confirmed** by reproducing RAGFlow's real `Dealer.retrieval()` offline (stub `encode_queries`,
  `settings.INFINITY` monkeypatched to `127.0.0.1:23817`): pre-fix fuji/colosseum = 0.0, eiffel-only
  non-zero — exact match to the API.
- **Fix:** drop the Infinity special case so `retrieval()` always calls `self.rerank()` (LOCAL MOD,
  documented in `search.py`). Infinity returns the vector field, so `rerank()` recomputes true cosine +
  token similarity per axis. **Verified end-to-end through the HTTP API** (fresh 5-doc corpus, server
  restarted to reload the patch):
  - Fuji → fuji `sim=0.494 vec=0.648 term=0.429` ✅
  - Colosseum → colosseum `sim=0.931 vec=0.769 term=1.000` ✅
  - Eiffel → eiffel `sim=0.557 vec=0.689 term=0.500` ✅ (greatwall `sim=0.165`)
  `vector_similarity` now equals the hand-computed cosine exactly; unique perfect matches score
  0.49–0.93 instead of 0.0, so `similarity_threshold` filtering is reliable. Rerank cost is negligible
  (~64 chunks). Detail in `docs/learning/2026-06-23-ragflow-pigsty.md`.
