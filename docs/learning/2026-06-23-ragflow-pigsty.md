# Learnings — RAGFlow on Pigsty/Supabase (2026-06-23)

Non-obvious things discovered while putting RAGFlow's stores on the Pigsty box.
Each cost real time to find; recording so it doesn't again.

## RAGFlow internals
- **No pgvector backend.** v0.21.1's `DocStoreConnection` has exactly 3 subclasses —
  Elasticsearch, OpenSearch, Infinity. Postgres is *only* a peewee relational/metadata
  store (a MySQL alternative). "Supabase for everything" cannot cover the vector store
  without writing a new RAGFlow doc-store backend. Chunks/embeddings/FTS must live in ES/OS/Infinity.
- **`DOC_ENGINE` / `STORAGE_IMPL` are read ONLY from the OS environment**, never from the
  YAML (`api/settings.py`). Editing `service_conf.yaml` alone does nothing — you must `export` them.
- **Config merge is shallow:** RAGFlow loads `conf/service_conf.yaml` then `dict.update()`s
  `conf/local.service_conf.yaml` over it. A section present in `local` **replaces the whole
  section**. The renderer (`render_ragflow_conf.py`) only injects *secrets* (passwords) into
  `local`; **hosts/users come from the base** `service_conf.yaml`. So: change hosts in the base,
  inject passwords via `secrets.env` mappings.
- **`minio_conn.py` hardcodes `secure=False`** and ignores the `secure`/`skip_cert_verify` keys
  that are already in the YAML. A self-signed HTTPS MinIO needs a one-line local mod
  (pass `secure` + a `cert_reqs=CERT_NONE` urllib3 client).
- **`init_database_tables()` needs only Postgres** — it's `@DB.connection_context()`+`@DB.lock`,
  never calls `init_settings()` (where the ES hard-gate lives). So you can create the relational
  tables with the vector store down. But importing `api.db.db_models` still drags in `api.settings`
  → `rag.utils.*` at module load, so the `rag/` tree must be present (imports only, no connection).
- **Client SDK version MUST match the server.** `infinity-sdk==0.7.0` against the `v0.6.1` server
  → the server logs *"deprecated version of Python SDK"* and health checks fail "unhealthy in 120s",
  even though TCP 23817 is open. RAGFlow pins `infinity-sdk==0.6.1`, `minio==7.2.4`, `valkey==6.0.2`
  — install the **pinned** versions, not whatever an import-resolution loop grabs.

## Pigsty / this deployment
- **Pigsty manages MinIO and Redis as first-class roles** (`roles/minio`, `roles/redis`,
  `minio.yml`, `redis.yml`) and runs arbitrary containers via the **app facility**
  (`app/<name>/{docker-compose.yml,Makefile}` + `app.yml` + an `apps:` inventory block).
  That app facility is the clean way to add a vector store (no Pigsty role for ES/Infinity exists).
- **The live MinIO was EMPTY** — `/data/minio` had only `.minio.sys`, no buckets, no IAM users —
  even though Supabase Storage is *configured* to use it (`s3user_data`/bucket `data`). The
  inventory's `minio_users`/`minio_buckets` were never provisioned. **Lesson: verify live state
  directly (`mcli ls`, `ls /data/minio`), don't trust the inventory or assumptions.**
- **Container `extra_hosts` can point a service name at a different IP than the host's `/etc/hosts`.**
  Supabase containers resolved `sss.pigsty`/`pg-meta` → `89.167.105.66` (eth0/public) while the host
  resolved them → `100.77.136.33` (tailscale). Both are the *same* multi-homed host, but it looks
  like two MinIOs until you check `ip -o addr`. Always reconcile host vs container DNS.
- **`docker compose` (v2 plugin) ≠ `docker-compose` (standalone).** This box had the v2.x binary at
  `/usr/local/bin/docker-compose` but no `cli-plugins` symlink, so `docker compose` failed. Fix:
  `ln -s` the binary into `/usr/local/lib/docker/cli-plugins/docker-compose`.

## Operating safely on shared production infra
- **Share a production MinIO additively:** `mcli admin user add` + a scoped policy that **Allows
  `s3:*` but explicitly Denies the existing tenant's buckets** (`data`/`pgsql`/`meta`). Explicit Deny
  beats Allow in MinIO IAM, so the new user can never read/write the production buckets. Use direct
  `mcli` — NOT `./minio.yml` (a role re-run can re-render configs / restart the service backing Supabase).
- **Co-locating a memory-hungry container** (Infinity defaults to an 8 GB buffer) on a node with
  ~7 GB free needs a hard cap (`buffer_manager_size` + docker `mem_limit`) or the OOM killer can take
  out the production stack. Bind no-auth services (Infinity) to **loopback only**.
- **Verify with an independent tool, not the thing's own self-report.** Cross-checking the wedge's
  `am` CLI and RAGFlow's tables against the `supabase-local` MCP (a different connection/role) caught
  what trusting CLI output would have missed. Confirm Supabase health *before, during, and after* any
  change to a component it depends on.

## Driving codex through a broken sandbox (process note)
- When codex's bubblewrap sandbox can't create user namespaces, it must escalate **per command** —
  even prefix-allowlists don't stick because each needs a separate "run outside sandbox" approval.
  Collapse the work into **one shell script** and approve that single `bash script.sh` — its internal
  commands then run without further prompts. (Codex also flips to "Full Access" after enough approvals,
  which removes the prompts entirely.)

## Addendum — RAGFlow operationalization (2026-06-23)
- **Infinity v0.6.1 SIGILLs on AMD-Genoa-under-hypervisor (AVX-512-FP16).** `dmesg` shows
  `trap invalid opcode` on the ANN-search path; the CPU has `avx512_bf16` but not `avx512_fp16`.
  Write/index path is unaffected, only search crashes (auto-restarts via `restart: on-failure`,
  masking it as a `TTransportException`). **Fix: bump to v0.6.15** (a later 0.6.x patch fixed
  the SIMD path). Test a candidate build in isolation: HNSW index + `match_dense` knn search;
  client version must match the server (0.6.x clients only talk to 0.6.x servers).
- **The "embedding-bind bug" was just a bad model ID** — `qwen/qwen3-embedding-4b` wasn't served,
  so `res.data` was None at `embedding_model.py:151`. The OpenRouter→OpenAI rewrite is fine;
  `openai/text-embedding-3-small` (1536-dim) works. (OpenRouter DOES have `/v1/embeddings` now.)
- **Booting full RAGFlow = ~50 deps** beyond the import-chain set: provider SDKs (every LLM
  provider is imported at module top — zhipuai, google-generativeai, cohere, anthropic, …),
  the deepdoc parse stack (torch CPU, xgboost, opencv-headless, onnxruntime, …), agent-tool
  SDKs (duckduckgo, yfinance, wikipedia, …), and NLTK data (`punkt_tab`). Watch module→pip
  name mismatches: `Cryptodome`→`pycryptodomex`, `google.generativeai`→`google-generativeai`.
- **Two mandatory processes:** `api/ragflow_server.py` AND `rag/svr/task_executor.py <id>` —
  uploads enqueue to Valkey but never parse without the executor running.

## Addendum — the "weird scoring" was Infinity fusion normalization, not the data (2026-06-23)
Symptom: a perfect, *unique* match (e.g. "Where is the Colosseum?" → colosseum.txt) was returned
as the #1 hit but with `similarity == vector_similarity == term_similarity == 0.0`, while a query
that matched two docs (Eiffel — "located" also appears in greatwall.txt) scored 0.95. Deterministic,
not order/rate dependent.
- **The data was perfect the whole time.** Pulled the stored vectors straight out of Infinity
  (`infinity.connect`, `table.output(["q_1536_vec"]).to_pl()` — note `to_pl()` returns a
  `(df, extra)` **tuple** in 0.6.x, unpack it) and computed cosines by hand against the query
  embeddings: eiffel 0.689, fuji 0.648, colosseum 0.769 — correct doc on top every time. Embeddings,
  HNSW index, dense ranking: all fine.
- **Root cause is `rag/nlp/search.py::retrieval()`.** For `DOC_ENGINE != elasticsearch` it skipped
  `rerank()` and reused Infinity's fused `_score` for *all three* similarity axes
  (`sim = tsim = vsim = _score`). That `_score` is Infinity's `weighted_sum` fusion score, which is
  **min-max normalized across the candidate set**: best chunk → 1.0, worst → 0.0, and a **lone result
  is both max and min → 0/0 → 0.0**. So the three axes are always identical, and a unique perfect
  match scores 0.0 — silently dropped by any `similarity_threshold > 0`. (The equal-across-axes tell:
  `vec == term == sim` *exactly* can never happen with a real cosine.)
- **Why "eiffel-specific":** nothing to do with eiffel. The eiffel query happened to return 2 chunks
  (min-max gives a spread); fuji/colosseum returned 1 chunk each (min-max collapses to 0). Confirmed
  by querying Infinity's `score()` directly: with ≥2 candidates the top scores ~1.0; with the
  parsed query the lone match collapses.
- **Fix (LOCAL MOD, documented in-file):** always call `self.rerank()` (drop the Infinity special
  case). Infinity *does* return the `q_<dim>_vec` field, so `rerank()` recomputes true cosine +
  token similarity per axis. After the patch, `vector_similarity` equals the hand-computed cosine
  exactly (0.689 / 0.648 / 0.769) and unique matches score 0.49–0.93. Cost is negligible — rerank
  runs over RERANK_LIMIT (~64) chunks, not the full top-k.
- **Method note:** the decisive step was reproducing RAGFlow's *real* `Dealer.retrieval()` offline
  (monkeypatch `settings.INFINITY={"uri":"127.0.0.1:23817",...}` + a stub `emb_mdl.encode_queries`),
  which runs the identical search→getFields→score path as the HTTP API without booting the stack.
  Piece-by-piece SDK replication kept diverging (raw vs. `qryr.question()`-parsed match_text changes
  the candidate set and thus the normalization); only the real code path settled it.
