# 2026-09-27 — Embedding blocker + corpus file-ingest + four-surface parity

Live checklist. Three parallel work streams, then an integration pass by the lead.

## Goal

1. Kill the embedding-bind failure so real RAGFlow **upload → parse → chunk → retrieval**
   works end to end (closes `docs/issues/2026-09-27-embedding-blocker-verification.md`).
2. Restore an agent-facing **file ingest** path (option (b): thin local tool layer over
   `/api/v1` REST in `extensions/memory`, no vendored-server surgery, no `frontend.py`)
   (closes `docs/issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`).
3. Make the four surfaces (API / MCP / CLI / Skill) honestly **matched**: parity matrix
   grounded in code, skill at full MCP-verb parity, intentional surface scopes documented.

## Environment (verified 2026-09-27)

- RAGFlow live on `127.0.0.1:9380` (`api/ragflow_server.py` + `rag/svr/task_executor.py`,
  conda env `ragflow` at `~/Softwares/Anaconda/arm64/envs/ragflow`).
- Secrets: `source scripts/secrets.sh` → `AGENTS_MEMORY_DSN` (PG 18.4), `DASHSCOPE_*`,
  `RAGFLOW_LLM_*`, `RAGFLOW_PG_*`. Never quote values.
- Do NOT touch the owner's parallel work: `secrets.env`,
  `scripts/render_ragflow_conf.py` (may be *used*; if it must change, keep minimal and flag
  prominently in the changelog), `ragflow/deepdoc/parser/mineru_online.py`.

## Streams

- [x] **A — embedding blocker** (coder): DONE 2026-09-27. Root cause: tenant model
  registry empty (v0.27.2 no longer seeds tenant defaults from
  `user_default_llm.default_models`); fixed deployment-local via RAGFlow REST
  (provider → instance → default `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`),
  zero vendored-code changes, no restarts; plus two platform-seam fixes in
  `ragflow_index.py` (httpx path now triggers parse; metadata operator `eq` → `=`).
  Live parse DONE ~4.8 s, retrieval similarity 0.417; `test_ragflow_index_live.py`
  3/3 unskipped. Changelog `../changelogs/2026-09-27-embedding-blocker-fix.md`.
- [x] **B — corpus file-ingest MCP tools** (coder): DONE 2026-09-27. Option (b) as
  specified — `corpus_upload` / `corpus_parse` / `corpus_documents` in
  `extensions/memory/server.py` (16 → 19 tools, `search_corpus` still LAST), honest
  degraded envelopes, 38 new tests. Changelog
  `../changelogs/2026-09-27-corpus-file-ingest-tools.md`.
- [x] **C — four-surface parity** (coder): DONE 2026-09-27. Matrix at
  `docs/architecture/four-surface-parity.md`; skill at full MCP-verb parity
  (`_VERBS` 9 → 16, selftest 22/22); CLI gained `am start` / `am ruled-out` /
  `am remember` / `am forget` (DSN-direct seam); remaining CLI record-verbs deferred
  (ledgered in the matrix + `docs/issues/2026-09-27-cli-parity-gap.md`). Changelog
  `../changelogs/2026-09-27-four-surface-parity.md`.
- [x] **Integration (lead)**: DONE 2026-09-27. Live stdio MCP run: corpus_upload →
  UNSTART, corpus_parse → DONE (1 chunk), search_corpus → real `ragflow_corpus` hit
  (score 0.37, correct source_ref), corpus_documents → DONE; cleanup residue 0.
  Gates 240 passed; live index tests 3/3 unskipped; full suite 207 passed/10 skipped;
  ruff clean. Issues closed: embedding-blocker (by A), mcp-tools-lost (live-stamped),
  cli-parity-gap (follow-up ledgered). Changelog
  `../changelogs/2026-09-27-corpus-live-integration.md`.

## Known remaining debt (out of scope, stays in `docs/issues/`)

- forget → vector-index purge; corpus tenant↔dataset binding; recall token budgets;
  pharma contradiction surfacing heuristics.
