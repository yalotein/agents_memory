# 2026-09-27 — Corpus live integration: files travel the full RAGFlow path

Umbrella plan: [`../plans/2026-09-27-embedding-corpus-parity-fixes.md`](../plans/2026-09-27-embedding-corpus-parity-fixes.md).
This is the lead integration record for the same day's three streams:
[embedding-blocker fix](2026-09-27-embedding-blocker-fix.md),
[corpus file-ingest tools](2026-09-27-corpus-file-ingest-tools.md),
[four-surface parity](2026-09-27-four-surface-parity.md).

## What was verified live

A real stdio MCP session (`python -m extensions.memory`, official `mcp` SDK client)
against the live loopback RAGFlow (`:9380`, tenant default embedding
`qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`):

| Step | Tool | Observed |
|---|---|---|
| upload fixture `am_corpus_fixture.md` | `corpus_upload` | `run: UNSTART`, correct dataset |
| trigger + bounded poll | `corpus_parse` | `run: DONE`, `chunk_count: 1`, parser log attached |
| semantic retrieval | `search_corpus` | `source: ragflow_corpus`, 1 hit, score 0.37, `source_ref: am_corpus_fixture.md` |
| operator view | `corpus_documents` | fixture listed `run: DONE` |

Server reported **19 tools** with all three corpus tools registered and `search_corpus`
last. One check in the probe was over-strict on first run (it searched the returned
*snippet* for the fixture's tail marker; `search_corpus` truncates snippets to ~400
chars by design) — the hit itself was the correct document, confirmed by dumping the
raw result. No code change needed.

## Cleanup (residue 0)

- Scratch dataset `am-integration-probe-20260927` deleted via RAGFlow REST
  (`success_count: 1`; documents/chunks/vectors go with it).
- Throwaway `sk_am_` key (`lead-corpus-integration`) deleted from `agents_memory.api_keys`.
- Verified: 0 key rows, 0 zephyr-probe events, 0 integration labels platform-side.
- `/tmp` probe scripts and key files removed.

## Suite state after integration

- Gates (`extensions/memory` + `extensions/auth` + `extensions/claude-code-skills`):
  **240 passed**.
- `tests/extensions/test_ragflow_index_live.py`: **3 passed unskipped** with
  `RAGFLOW_API_KEY` (invocation: [`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md)).
- Full default suite (`-m "not e2e"`): **207 passed, 10 skipped**.
- `ruff check extensions tests`: clean.

## Follow-ups recorded (not done here)

- `scripts/ci/smoke_live_stdio.py` now covers the corpus tools: it asserts the 19-tool
  `tool_order` and, without `RAGFLOW_API_KEY`, the honest degraded envelopes; an opt-in
  live round-trip (`SMOKE_LIVE_CORPUS=1`) was added the same day — see
  [`2026-09-27-ci-smoke-corpus.md`](2026-09-27-ci-smoke-corpus.md).
- CLI record-verbs (`record-finding`/`record-ruled-out`/`record-provenance`) + `provenance`
  stay deferred — ledger: [`../architecture/four-surface-parity.md`](../architecture/four-surface-parity.md),
  note in [`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md).
- The tenant model registry (the embedding fix) lives in RAGFlow's Postgres — a DB reset
  re-requires the bootstrap in [`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md).
- `scripts/render_ragflow_conf.py` (owner's file) was NOT modified: in v0.27.2 its
  `user_default_llm.default_models` output no longer seeds tenant model defaults, so it
  could not have fixed this blocker. Flagged in
  [`../changelogs/2026-09-27-embedding-blocker-fix.md`](2026-09-27-embedding-blocker-fix.md)
  and `ragflow/UPSTREAM.md`.
