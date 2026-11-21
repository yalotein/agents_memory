# 2026-09-29 — Gap closure: skill-CLI team verbs + team corpus retention

Plan: [`../plans/2026-09-29-close-2026-09-29-gaps.md`](../plans/2026-09-29-close-2026-09-29-gaps.md)
(T1–T3 all ticked). Both 2026-09-29 issues closed the same day they were
recorded; no commit — code and docs live in the working tree.

## Lane A — skill-CLI team-discovery verb (`list-my-teams`)

[`../issues/2026-09-29-skill-cli-team-verbs-gap.md`](../issues/2026-09-29-skill-cli-team-verbs-gap.md)
**RESOLVED**. `list-my-teams` added to
`extensions/claude-code-skills/memory/memory_client.py` (`_VERBS` entry +
argparse subparser, last position — mirroring the MCP server's tool-#20
ordering), documented in SKILL.md under the two-key pattern (the Limits
bullet flips from "MCP-only" to the skill surface). The skill `selftest`
gained the step. `scripts/ci/realuser/scenario_team.py`'s team-discovery leg
now drives `skill_cli("list-my-teams")` with the same assertion (alex's team
listed with his member role) instead of raw MCP plumbing.

Evidence: skill selftest live **SELFTEST: PASS (23/23 steps)**; full
real-user gate re-run live on `:8009` — **86/86 passed, residue 0**;
`pytest extensions/claude-code-skills` 26 passed; `ruff check
extensions/claude-code-skills scripts/ci` clean.

## Lane B — corpus retention closes the compliance gap

[`../issues/2026-09-29-corpus-retention-deferred.md`](../issues/2026-09-29-corpus-retention-deferred.md)
**RESOLVED**. `enforce_team_retention` (`extensions/memory/retention.py`)
now covers the team corpus, not just the `memories` projection:

- Per expired corpus document: **RAGFlow REST delete FIRST**, then one
  `corpus_retention_purged` audit event (tenant = team; idempotency key
  `retention:<dataset_id>:<document_id>`). A per-document failure skips that
  document, counts it, and retries next run — never blocking the batch.
- The `memory_retention_enforced` summary gains `corpus_purged` /
  `corpus_failures` (existing keys unchanged). Ledger rows are never
  deleted; the dataset itself always survives.
- A team **without** a policy is a pure no-op that makes **zero**
  enumeration calls — no dataset is minted as a side effect.
- New client surface in `extensions/memory/ragflow_index.py`:
  `list_corpus_documents` (paginating; lookup-only `_find_dataset_httpx` —
  never creates) and `delete_corpus_document` (already-gone = True).
- **Age basis = RAGFlow document `create_time`** — the wedge holds no
  corpus-document table, so RAGFlow's ingest timestamp is the only truthful
  basis (caveat: it is ingest time, not source-document time). Live
  discovery: v0.27.2 returns `create_time` in **epoch milliseconds**; the
  client normalizes ms→s, pinned by hermetic tests.

### The `reference_time` design note

`enforce_team_retention(..., reference_time=None)` is a deterministic-clock
seam. RAGFlow's `create_time` is server-set and not writable (the v0.27.2
update endpoint accepts only name/parser_config/chunk_method/enabled/
meta_fields/pipeline_id), and no wedge-side corpus timestamp exists to
backdate — so the persisted live gate
(`scripts/ci/gate_team_corpus_retention.py`) injects the clock **at the
enforce call**: document A, uploaded at real time T0 with a genuine
`create_time`, is purged by an enforce run referenced at T0 + 40 days —
honestly 40 days old relative to that reference, past the 30-day window.
Document B then survives a **real-clock** enforce through the production
CLI. Every RAGFlow interaction stays real; only the clock is injected. The
**CLI never exposes `reference_time`** — retention is a compliance verb and
an operator must not be able to backdate the comparison; the seam exists
solely so live gates can construct honest ages (documented in the gate
header).

Evidence: TDD red-first — 9 tests in
`extensions/memory/test_retention_corpus.py` + 7 hermetic client tests in
`tests/extensions/test_ragflow_index_corpus.py`; persisted gate
`scripts/ci/gate_team_corpus_retention.py` live **25/25 checks ×2 runs,
residue 0** (incl. `ragflow_datasets_left` 0; rerun no-op proven; SKIP
semantics when DSN/token absent). Suites: `extensions/memory` 533 passed;
`extensions/memory` + `tests/extensions` sweep 564 passed, 3 skipped; ruff
clean. Operator recipe: [`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md#team-corpus-and-retention-live-checks).
