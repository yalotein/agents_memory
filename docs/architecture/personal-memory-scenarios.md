# Personal-memory scenario audit (2026-09-27)

This page is the record of an audit that asked whether *personal* agent memory was good
enough for everyday work, before any team memory was built. Read it to see which real
workflows shaped the memory tools. Every gap it found has since been fixed; the first
section says how.

The audit walked three personas (a software engineer, an office worker and a pharma
specialist) through their typical workflows, as a code read by three agents (plan:
[`../plans/2026-09-27-personal-memory-scenario-audit.md`](../plans/2026-09-27-personal-memory-scenario-audit.md)).
The platform-level companion audit is [`shared-memory-fit.md`](shared-memory-fit.md).

## Where things stand today

The audit's verdict was that investigations (decisions, ruled-out ideas, provenance and the
four-part compressed recall) already worked for one person, strongest for evidence-heavy
work. But no file could reach memory, and three defects broke the design's own promises:
citation quotes could not be redacted, investigations could not be found over MCP, and
document search could return made-up mock results without saying so.

All of the ranked gaps below are closed
([issue](../issues/2026-09-27-personal-memory-scenario-gaps.md)):

| Gap at the audit | How it was closed |
|---|---|
| Citation quotes could not be redacted | The `redact_quote` tool ([changelog](../changelogs/2026-09-27-personal-memory-wedge-fixes.md)) |
| No file could reach memory | Agent document tools (`upload_document`, `parse_document`, `list_documents`, `search_documents`) and the embedding fix ([Document tools for agents](../usage/corpus-file-ingest.md)) |
| Document search returned mock results silently | `search_documents` returns an honest `degraded` envelope instead |
| Investigations not discoverable over MCP | The `list_investigations` tool |
| No time-range filtering | `since`/`until` windows on recall and list tools |
| No recall across threads | `recall_memory` with `all_threads=true` |
| Search hits lost their scope | Hits carry a `metadata` block (`namespace`, `thread_id`, `event_id`); document hits carry `document_id` and `dataset_id` |
| Integrity gaps (unchecked `status`, duplicate `sources` rows, unbounded `confidence`) | Validation and an upsert ([changelog](../changelogs/2026-09-27-recall-budgets-integrity.md)) |
| Recall had count caps only | A `budget_chars` budget (default 6000) and capped database reads |

## What the audit found

The rest of this page is the audit as written on 2026-09-27. Tool names, file and line
references are as of that date: for example `search_corpus` is now `search_documents`,
`recall` is now `recall_memory`, and `list_my_memory` is now `list_memory_threads`. Status
words: **Works** means the workflow worked, **Partly** means it worked with gaps, and
**Missing** means it could not be done.

### Persona fit summary

| Persona | Core loop | Verdict | Sharpest pains |
|---|---|---|---|
| **Software engineer** (multi-repo) | Decisions + ruled-out + resume compression | Partly: works for resuming, decisions and preferences | No time-range queries; no cross-scope recall; investigations invisible to MCP agents; semantic search blocked |
| **Office worker** (docs/PPTs/reports) | Note-and-recall (decisions, meeting notes) | Partly: notes work; documents impossible | File ingest impossible end-to-end; `search_corpus` mock hazard; no LLM drafting stage |
| **Pharma specialist** (literature/patents) | Provenance + ruled-out + resumption briefs | Partly: closest fit, 4 of 6 workflows work | **Redactable-quote promise unimplemented**; contradiction surfacing is heuristic and timing-blind |

### Software engineer (multiple GitHub repos)

| Workflow | Status | Notes (evidence) |
|---|---|---|
| Resume an investigation after days | Partly | Compression works LLM-free (`recall.py:307-440`), but no MCP tool lists investigations — `list_investigations` is CLI-only (`repo.py:714-797` vs `server.py:247-262`); no "what changed since" delta query |
| Remember a decision and *why* | Works | Best-fit workflow: `record_finding(status='decided')` + `record_ruled_out` + `record_claim_provenance`; citations ride the `why` axis (max 4/claim) |
| "What did I rule out for repo Y" | Partly | Per-investigation works (`what_have_we_ruled_out`); cross-repo needs `search_memory`, which is blocked and drops namespace/thread metadata from hits (`ragflow_index.py:262-270`) |
| Semantic search over my memory | Missing | Degraded without `RAGFLOW_API_KEY`; blocked by the embedding bug when configured; only working search is single-scope ILIKE (`repo.py:1155-1157`) |
| Episodic recall ("last week on repo X") | Missing | **No time-range filter exists anywhere** (grep-verified); no cross-scope aggregation; `/agent` writes namespace `agent` while MCP defaults to `default` — invisible across surfaces |
| Preferences / cross-repo context | Works | `kind='preference'` + kind-filtered recall; one `sub` spans all repos. No dedup/supersede — stale preferences accumulate |

### Office worker (documents, PPTs, reports)

| Workflow | Status | Notes (evidence) |
|---|---|---|
| Drop a folder of PPTs, ask questions | Missing | Vendored REST ingest exists (`document_api.py:152-178`) but no agent-facing path post-sync (3-tool MCP), and parse dies on the embedding-bind bug (`ragflow/todo.md:230-240`) |
| "What did we decide about Q3?" | Works | `remember(kind='decision')` + `recall(query=...)` — keyword-only; nothing captures automatically |
| "Which report discussed supplier pricing?" | Missing | `search_corpus` returns **fabricated `MOCK-DOC-n` results without a `degraded` flag** when unconfigured (`server.py:715-733`) — the worst trust hazard in the product |
| Meeting-note follow-ups | Works | Works via `remember`/`list_my_memory`/`recall_latest`; capture is manual copy-paste; `forget` never purges the RAGFlow write-through copy |
| Draft assistance grounded in my docs | Partly | Optional LangGraph mode combines scoped memory and tenant-bound corpus evidence and can request read-only RAGFlow MCP retrieval; live model/RAGFlow acceptance and full Agent workflow remain unverified. Default `/agent` mode is deterministic. |
| Reuse prior work product | Partly | Keyword recall only; designed artifact-writeback path unwired |

### Pharma and evidence-heavy specialist

| Workflow | Status | Notes (evidence) |
|---|---|---|
| Open/resume a long investigation | Works | Idempotent, fail-closed; but UUIDs must be kept out-of-band (no MCP discovery) |
| Record a claim + quote + locator | Works | Stance/confidence validated; quote isolated to redactable `claim_content`. Caveats: every citation mints a duplicate `sources` row (`repo.py:614-637`); `sources.title`/`metadata` never written; quote never verified against the source |
| Evidence for/against claim X | Partly | `provenance_for` needs the **exact** claim string (`repo.py:945`); contradiction surfacing depends on text-match citation attachment (`recall.py:226-253`) and provenance carries **no `created_at`** — timing of contradicting evidence is invisible |
| Weekly resumption brief | Works | Strongest workflow. Caveats: no since/delta filter; `decided`/`still_open` axes uncapped; no SQL LIMIT; no token budget; `record_finding.status` unvalidated (typo silently mis-files a conclusion) |
| Redact a confidential quote | Missing | **Impossible for citations** — the only redaction writer is `forget_memory` on the `memories` table (`repo.py:1264-1274`); no tool/method redacts `claim_content` pinned by `claim_provenance`, despite the tool description promising it (`server.py:401-403`) |
| Semantic search / corpus retrieval | Partly | Honest `degraded` on `search_memory`; mock hazard on `search_corpus`; no structural chunk-level citation link |

#### Pharma-shaped design notes (generality cost)

- First-class `patent_claim_no` / `jurisdiction` columns and patent-analyst vocabulary in tool
  descriptions (`server.py:291,364,396-399`) stamp the core surface; the general need is
  already served by `locator` jsonb. The "PII" framing (vs. confidentiality) plausibly caused
  the redaction gap: redaction was built for "forget a note", never for "redact this citation's
  quote".

### Cross-persona gap list (ranked by aggregate pain)

| # | Gap | Class | Hits |
|---|---|---|---|
| 1 | **Citation-quote redaction unreachable** (promise broken) | design-missing, memory-service-local | pharma (blocker), office privacy |
| 2 | **File ingest → memory path absent end-to-end** (lost MCP tools + embedding bug) | blocked + missing | office (blocker), pharma lit, engineer docs |
| 3 | **`search_corpus` mock lacks `degraded` flag** — fabricated results | design-missing, one-line-class hazard | office, pharma (trust) |
| 4 | **No investigation discovery on MCP** (`list_investigations` CLI-only) | design-missing | engineer, pharma |
| 5 | **No time-range / delta filtering** on any recall surface | design-missing | engineer (#1 pain), pharma briefs |
| 6 | **No cross-scope recall** (exact namespace+thread required; namespace silo `agent` vs `default`) | design-missing | engineer, office |
| 7 | Semantic hits drop provenance metadata; no tenant↔dataset binding on corpus | design-missing | engineer, office |
| 8 | Integrity polish: unvalidated `record_finding.status`, duplicate `sources` rows, no quote verification, `confidence` unbounded | design-missing | pharma |
| 9 | Recall budgets: count caps only, unbounded SELECTs, uncapped `decided`/`still_open` | design-missing | all, at scale |

Gaps that overlap the earlier audit's [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md)
(forget/index purge, token budgets, corpus authz) are not re-filed; the new consolidated
follow-up is [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md).

**Implication for sequencing:** personal memory is *not yet sufficient* — but the top fixes
(#1, #3, #4, #5) are local to the memory service and small; #2 is the platform-level blocker already tracked.
Team/shared-memory design can start once these land.
