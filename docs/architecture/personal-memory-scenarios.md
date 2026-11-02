# Personal-memory scenario evaluation (audit 2026-09-27)

**Question:** is the *personal* agent-memory design complete and sufficient for typical use
cases — before any team/shared-memory work? Evaluated against three personas via a 3-agent
code-read (plan:
[`../plans/2026-09-27-personal-memory-scenario-audit.md`](../plans/2026-09-27-personal-memory-scenario-audit.md)).
Companion to [`shared-memory-fit.md`](shared-memory-fit.md) (platform-level fit).

**Verdict first:** the investigation wedge (decisions, ruled-out, provenance, four-axis
compressed recall) is genuinely usable solo today — strongest for evidence-heavy work.
But **nothing file-shaped reaches memory** (ingest tools lost in the v0.27.2 sync + the
embedding-bind bug), and three wedge-local defects undermine the design's own promises:
redaction of citation quotes is unreachable, investigations are undiscoverable over MCP,
and `search_corpus` can return fabricated mock results without a `degraded` flag.

> **Status update (2026-09-27, same day):** the wedge-local defects above are **fixed** by
> [`../changelogs/2026-09-27-personal-memory-wedge-fixes.md`](../changelogs/2026-09-27-personal-memory-wedge-fixes.md)
> — `redact_quote` (citation redaction), honest `degraded` `search_corpus`, MCP
> `list_investigations`, `since`/`until` windows + `created_at` on provenance, opt-in
> `cross_scope` recall, and `status` validation all landed with TDD coverage. Remaining open:
> the file-ingest blocker (platform-level), semantic-search metadata, and recall budgets.
> The workflow tables below are kept as the audit snapshot; treat 🔴 items marked in the
> issue file as resolved where indicated.

## Persona fit summary

| Persona | Core loop | Verdict | Sharpest pains |
|---|---|---|---|
| **Software engineer** (multi-repo) | Decisions + ruled-out + resume compression | 🟡 usable today for W1/W2/W6 | No time-range queries; no cross-scope recall; investigations invisible to MCP agents; semantic search blocked |
| **Office worker** (docs/PPTs/reports) | Note-and-recall (decisions, meeting notes) | 🟡 notebook works; corpus impossible | File ingest impossible end-to-end; `search_corpus` mock hazard; no LLM drafting stage |
| **Pharma specialist** (literature/patents) | Provenance + ruled-out + resumption briefs | 🟡 closest fit — 4/6 workflows work | **Redactable-quote promise unimplemented**; contradiction surfacing is heuristic and timing-blind |

## Software engineer (multiple GitHub repos)

| Workflow | Status | Notes (evidence) |
|---|---|---|
| Resume an investigation after days | 🟡 | Compression works LLM-free (`recall.py:307-440`), but no MCP tool lists investigations — `list_investigations` is CLI-only (`repo.py:714-797` vs `server.py:247-262`); no "what changed since" delta query |
| Remember a decision and *why* | 🟢 | Best-fit workflow: `record_finding(status='decided')` + `record_ruled_out` + `record_claim_provenance`; citations ride the `why` axis (max 4/claim) |
| "What did I rule out for repo Y" | 🟡 | Per-investigation works (`what_have_we_ruled_out`); cross-repo needs `search_memory`, which is blocked and drops namespace/thread metadata from hits (`ragflow_index.py:262-270`) |
| Semantic search over my memory | 🔴 | Degraded without `RAGFLOW_API_KEY`; blocked by the embedding bug when configured; only working search is single-scope ILIKE (`repo.py:1155-1157`) |
| Episodic recall ("last week on repo X") | 🔴 | **No time-range filter exists anywhere** (grep-verified); no cross-scope aggregation; `/agent` writes namespace `agent` while MCP defaults to `default` — invisible across surfaces |
| Preferences / cross-repo context | 🟢 | `kind='preference'` + kind-filtered recall; one `sub` spans all repos. No dedup/supersede — stale preferences accumulate |

## Office worker (documents, PPTs, reports)

| Workflow | Status | Notes (evidence) |
|---|---|---|
| Drop a folder of PPTs, ask questions | 🔴 | Vendored REST ingest exists (`document_api.py:152-178`) but no agent-facing path post-sync (3-tool MCP), and parse dies on the embedding-bind bug (`ragflow/todo.md:230-240`) |
| "What did we decide about Q3?" | 🟢 | `remember(kind='decision')` + `recall(query=...)` — keyword-only; nothing captures automatically |
| "Which report discussed supplier pricing?" | 🔴 | `search_corpus` returns **fabricated `MOCK-DOC-n` results without a `degraded` flag** when unconfigured (`server.py:715-733`) — the worst trust hazard in the product |
| Meeting-note follow-ups | 🟢 | Works via `remember`/`list_my_memory`/`recall_latest`; capture is manual copy-paste; `forget` never purges the RAGFlow write-through copy |
| Draft assistance grounded in my docs | 🟡 | Optional LangGraph mode combines scoped memory and tenant-bound corpus evidence and can request read-only RAGFlow MCP retrieval; live model/RAGFlow acceptance and full Agent workflow remain unverified. Default `/agent` mode is deterministic. |
| Reuse prior work product | 🟡 | Keyword recall only; designed artifact-writeback path unwired |

## Pharma / evidence-heavy specialist

| Workflow | Status | Notes (evidence) |
|---|---|---|
| Open/resume a long investigation | 🟢 | Idempotent, fail-closed; but UUIDs must be kept out-of-band (no MCP discovery) |
| Record a claim + quote + locator | 🟢 | Stance/confidence validated; quote isolated to redactable `claim_content`. Caveats: every citation mints a duplicate `sources` row (`repo.py:614-637`); `sources.title`/`metadata` never written; quote never verified against the source |
| Evidence for/against claim X | 🟡 | `provenance_for` needs the **exact** claim string (`repo.py:945`); contradiction surfacing depends on text-match citation attachment (`recall.py:226-253`) and provenance carries **no `created_at`** — timing of contradicting evidence is invisible |
| Weekly resumption brief | 🟢 | Strongest workflow. Caveats: no since/delta filter; `decided`/`still_open` axes uncapped; no SQL LIMIT; no token budget; `record_finding.status` unvalidated (typo silently mis-files a conclusion) |
| Redact a confidential quote | 🔴 | **Impossible for citations** — the only redaction writer is `forget_memory` on the `memories` table (`repo.py:1264-1274`); no tool/method redacts `claim_content` pinned by `claim_provenance`, despite the tool description promising it (`server.py:401-403`) |
| Semantic search / corpus retrieval | 🟡 | Honest `degraded` on `search_memory`; mock hazard on `search_corpus`; no structural chunk-level citation link |

### Pharma-shaped design notes (generality cost)

- First-class `patent_claim_no` / `jurisdiction` columns and patent-analyst vocabulary in tool
  descriptions (`server.py:291,364,396-399`) stamp the core surface; the general need is
  already served by `locator` jsonb. The "PII" framing (vs. confidentiality) plausibly caused
  the redaction gap: redaction was built for "forget a note", never for "redact this citation's
  quote".

## Cross-persona gap list (ranked by aggregate pain)

| # | Gap | Class | Hits |
|---|---|---|---|
| 1 | **Citation-quote redaction unreachable** (promise broken) | design-missing, wedge-local | pharma (blocker), office privacy |
| 2 | **File ingest → memory path absent end-to-end** (lost MCP tools + embedding bug) | blocked + missing | office (blocker), pharma lit, engineer docs |
| 3 | **`search_corpus` mock lacks `degraded` flag** — fabricated results | design-missing, one-line-class hazard | office, pharma (trust) |
| 4 | **No investigation discovery on MCP** (`list_investigations` CLI-only) | design-missing | engineer, pharma |
| 5 | **No time-range / delta filtering** on any recall surface | design-missing | engineer (#1 pain), pharma briefs |
| 6 | **No cross-scope recall** (exact namespace+thread required; namespace silo `agent` vs `default`) | design-missing | engineer, office |
| 7 | Semantic hits drop provenance metadata; no tenant↔dataset binding on corpus | design-missing | engineer, office |
| 8 | Integrity polish: unvalidated `record_finding.status`, duplicate `sources` rows, no quote verification, `confidence` unbounded | design-missing | pharma |
| 9 | Recall budgets: count caps only, unbounded SELECTs, uncapped `decided`/`still_open` | design-missing | all, at scale |

Gaps overlapping the earlier audit's [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md)
(forget/index purge, token budgets, corpus authz) are not re-filed; the new consolidated
follow-up is [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md).

**Implication for sequencing:** personal memory is *not yet sufficient* — but the top fixes
(#1, #3, #4, #5) are wedge-local and small; #2 is the platform-level blocker already tracked.
Team/shared-memory design can start once these land.
