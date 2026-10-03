# 2026-09-27 — CI smoke covers the corpus tools (degraded default, live opt-in)

Stream 4 of the umbrella plan
[`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md).
Owns `scripts/ci/smoke_live_stdio.py` plus this record (and the one stale
follow-up sentence in
[`2026-09-27-corpus-live-integration.md`](2026-09-27-corpus-live-integration.md)).
Updated the same day after stream 2 (tenant↔dataset binding) landed — the live
section now leans on the binding instead of a dataset env.

## What changed

The live stdio smoke grew a corpus section and a tool-surface assertion; every
pre-existing behavior (two-session memory round-trip, exit codes, env
pass-through, `_content_to_obj`) is unchanged.

1. **Tool list asserted.** SESSION 1 fails loudly unless the live surface is
   exactly the 19-tool `EXPECTED_TOOL_ORDER` (`search_corpus` last), mirroring
   `TOOL_ORDER` in `extensions/memory/server.py`. The tuple is hardcoded in the
   smoke (it deliberately never imports the server) so surface drift goes red
   instead of being auto-followed.
2. **Corpus section, degraded mode (default — the CI path, `RAGFLOW_API_KEY`
   unset).** `corpus_upload`, `corpus_parse`, `corpus_documents`, and
   `search_corpus` must each return the honest degraded envelope: `degraded:
   true`, a non-empty human `reason`, and no fabricated payload (`document` /
   `run` / `documents` / non-empty `results` are all forbidden on a degraded
   answer; a degraded search must carry `results: []`).
3. **Corpus section, live mode (opt-in).** `SMOKE_LIVE_CORPUS=1` +
   `RAGFLOW_API_KEY` runs a real upload → parse → search → documents
   round-trip against RAGFlow, then deletes the uploaded document via
   `DELETE /api/v1/datasets/{id}/documents` and verifies absence with a
   follow-up GET. No call passes `dataset_id` — the binding resolves the demo
   tenant's corpus dataset server-side (auto-created on first use, the
   `upsert_memory` convention); the resolved id is captured from the upload
   envelope for the REST cleanup. The smoke deletes only the uploaded
   document, never the dataset. The fixture is an inline markdown body with a
   per-run random nonce, so an aborted run's leftovers can never satisfy
   another run's search assertion.
4. **Binding guard (live mode only).** After the round-trip, the smoke calls
   `corpus_documents` with an explicit bogus `dataset_id` (random uuid hex)
   and asserts the closed NOT_FOUND-shaped envelope — the smoke now guards
   stream 2's contract too.
5. **Ambiguity is a hard fail, never a guess.** `RAGFLOW_API_KEY` set without
   `SMOKE_LIVE_CORPUS` exits 1 (the degraded assertions would be lies, and
   silently writing into a live corpus must not happen by accident); the same
   happens when the live gate is set without the key. Gate failures happen
   before any session touches Postgres or RAGFlow.

## Why shapes, not reason strings

Tenant↔dataset binding has landed (stream 2), so an explicit `dataset_id`
that is not the authenticated tenant's corpus dataset is a NOT_FOUND-shaped
envelope and a missing one resolves server-side. The corpus assertions
therefore check envelope **shapes** (degraded / NOT_FOUND-shaped / success)
and fabrication absence — never one exact reason string — and the live-mode
gate translates a NOT_FOUND-shaped answer into an explicit binding run
failure.

## Verification (degraded mode, real runs)

Run recipe both times: `source scripts/secrets.sh`, mint a throwaway `sk_am_`
key (`am keys mint --local --identity smoke-stream4`), run
`.venv/bin/python scripts/ci/smoke_live_stdio.py`, then revoke and delete the
key row.

- **Round 1 (pre-binding server): exit 0**, `corpus_mode: degraded`, all four
  corpus tools returned `ragflow_not_configured: …` degraded envelopes,
  `search_corpus` carried `results: []`, 19-tool `tool_order` matched.
- **Round 2 (post-binding server, same recipe): exit 0**, identical degraded
  assertions green against the landed `_corpus_bound_dataset` code path;
  19-tool `tool_order` still matches (binding did not change the surface).
- Gate paths verified both rounds: `RAGFLOW_API_KEY` set without the gate →
  exit 1 with the refusal message; `SMOKE_LIVE_CORPUS=1` without the key →
  exit 1 demanding the key.
- `.venv/bin/ruff check scripts/ci/smoke_live_stdio.py` → clean (both rounds).
- Residue zero (both rounds): the throwaway key was revoked via
  `am keys revoke --local --identity smoke-stream4 --key-id …`, then its row
  was deleted from `agents_memory.api_keys` and verified `COUNT(*) = 0` for
  both the key id and the identity (the table has no inbound FKs, so the
  delete is safe). No RAGFlow was contacted (`RAGFLOW_API_KEY` unset). The
  smoke's own investigation rows under investigation_ids
  `dd8a56fe-b373-4eea-80a0-40bcd77cade3` (round 1) and
  `ea8d25ed-cbec-40b9-bd2b-6590d859ced8` (round 2) are the script's pre-existing
  intended persistence, identical to every prior demo-key run.

## Live mode — lead integration commands

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=…        # the server-side corpus key
export SMOKE_LIVE_CORPUS=1
.venv/bin/python scripts/ci/smoke_live_stdio.py
```

No dataset env: the binding resolves (and, on first use, auto-creates) the
demo tenant's corpus dataset. Exit 0 requires: upload lands `run: "UNSTART"`
with a resolved `dataset_id`; parse observes `run: "DONE"` with
`chunk_count > 0`; `search_corpus` returns at least one hit carrying this
run's nonce; `corpus_documents` lists the fixture as DONE; the bogus
`dataset_id` probe returns the NOT_FOUND-shaped envelope; and the REST delete
verifies the document absent.
