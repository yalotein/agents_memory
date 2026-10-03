# Shared-memory fit: RAGFlow as the team+personal memory middle platform (audit 2026-09-27)

**Verdict first:** `agents_memory` today is a **real, working per-individual memory platform**
with RAGFlow positioned as its retrieval/corpus capability layer, but it is **not yet** a
middle platform for *team + individual shared memory*, and two of the four requirements
below are only partially met. The audit behind this doc was a 6-agent code read on
2026-09-27 (plan: [`../plans/2026-09-27-ragflow-shared-memory-audit.md`](../plans/2026-09-27-ragflow-shared-memory-audit.md));
every claim cites code that was re-verified during the write-up.

Question under audit: *can agents_memory today serve as a RAGFlow-backed middle platform for
team + individual shared memory during agent use, with files as first-class information
carriers, and context compression?*

## Fit matrix

| # | Requirement | Verdict | Evidence (file:line) |
|---|-------------|---------|----------------------|
| 1 | Individual agent memory | ✅ **REAL** | Event-sourced wedge in Postgres `agents_memory` schema — append-only `investigation_events` + projections, scope enforced in SQL on every read/write; 16-tool MCP surface (14 at audit time, +`redact_quote`/`list_investigations` in the same-day wedge fixes), `am` CLI, `/agent` orchestrator slice. Detail below. |
| 2 | Team / shared memory | ❌ **ABSENT** | Identity is pinned to `tenant == user == sub` at three sites; no membership table or ACL anywhere in `extensions/`; the RAGFlow-native team model that could fill the gap is vendored but completely unwired. Detail below. |
| 3 | Files as first-class carriers | 🟡 **PARTIAL** | Provenance model with redactable quotes + locators is real; best-effort write-through of memory events into per-tenant RAGFlow datasets is real but fake-tested and live-gated; agent-facing file ingest/retrieval tools were lost in the v0.27.2 sync; no structural provenance. Detail below. |
| 4 | Context compression | 🟡 **PARTIAL** | `recall_investigation` ships a genuine four-axis deterministic compression; everything else on the agent path returns verbatim rows, and no token/char budget or session compaction exists anywhere in the app seam. Detail below. |

## 1. Individual agent memory — REAL

- **Event-sourced core.** Postgres schema `agents_memory` from three migrations:
  `extensions/memory/migrations/0001_initial.sql` (append-only `investigation_events` at
  `:20`, projections `findings` `:52`, `ruled_out` `:70`, `sources` `:86-101`,
  redactable `claim_content` `:105-116`, `claim_provenance` `:121-146`, hashed `api_keys`),
  `0002_general_memory.sql:13` (agent-agnostic `memories`), and
  `0003_apikey_identity.sql:1-19` (api-key identity columns/index).
- **Scope is the contract.** Every memory row is scoped `(tenant, user_id, namespace,
  thread_id)` — the scope index is declared in SQL
  (`migrations/0002_general_memory.sql:31-32`) and every repo query re-asserts the full
  scope in its WHERE clause (e.g. `extensions/memory/repo.py:826-867`). A cross-user or
  cross-tenant read collapses to NOT_FOUND via the ownership guard
  `MemoryRepo._assert_exists` (`repo.py:692-709`), so user B cannot even probe whether user
  A's investigation exists. This behavior is CI-gated
  (`extensions/memory/test_repo.py:852-858`).
- **Three real surfaces.** A 16-tool FastMCP server (`extensions/memory/server.py`,
  `TOOL_ORDER`; 14 at audit time, +`redact_quote`/`list_investigations` later that day), the `am` CLI (`extensions/memory/cli.py`), and the `POST /agent`
  orchestrator slice — deterministic recall → compose → persist
  (`extensions/custom_services/langchain_agent/orchestrator.py:48-96`, recall capped at
  `RECALL_LIMIT = 10` `:37`).
- **Provenance with redaction.** Claims carry citations whose quotes live in the separately
  redactable `claim_content` table, so *forget* removes the PII while the structural
  provenance row survives (`repo.py` stores content there; recall suppresses
  redacted quotes). **Fixed same-day:** citation quotes are now actually redactable via the
  `redact_quote` tool (at audit time the write path did not exist).

## 2. Team / shared memory — ABSENT

- **Identity = tenant = user everywhere.** Verified pins:
  `extensions/custom_services/langchain_agent/auth/provisioning.py:30-35`
  (`tenant_id == sub`), `extensions/auth/principal.py:87-92`
  (`principal_from_claims` sets `tenant_id == user_id == sub`), and
  `extensions/custom_services/langchain_agent/app.py:343-353` (`/provision-key` mints keys
  with `tenant == user == sub`). "Shared memory" in the git history means *one account used
  across hosts*, never *many accounts in one memory space*.
- **No membership or ACL layer.** A case-insensitive grep for `team|group|shared|membership`
  across `extensions/` finds only incidental words ("shared helper", test fixtures) — no
  table, no service, no check.
- **The seam is structurally capable, though.** `Scope` is plain strings, and
  `principal_from_identity` already preserves `tenant != user`
  (`extensions/auth/principal.py:95-113`: `user_id = str(identity.user)`), so a membership
  layer could ride the existing vocabulary without a schema revolution.
- **The substrate exists in vendored RAGFlow — unwired.** v0.27.2 ships a native team model:
  `UserTenantRole` + `TenantPermission.ME/TEAM` (`ragflow/api/db/__init__.py:22-32`), team
  KB visibility via `_visibility_and_status_filter`
  (`ragflow/api/db/services/knowledgebase_service.py:118-128`), and a native Memory API —
  12 routes (`ragflow/api/apps/restful_apis/memory_api.py:30-331`) with me/team access
  checks (`ragflow/api/apps/services/memory_api_service.py:51-61`, `_joined_tenant_ids` +
  `TenantPermission.TEAM`). Nothing under `extensions/` calls any of it; the Supabase
  GoTrue seam and RAGFlow's `user_tenant` world never meet.

## 3. Files as first-class information carriers — PARTIAL

**Real:**

- **Provenance model treats files as pointers.** `sources` stores `source_ref` /
  `source_version` / `title` / `metadata` — never file content
  (`migrations/0001_initial.sql:86-101`); `claim_provenance` carries a `locator` jsonb
  (page/figure/table) while the raw quote sits in redactable `claim_content`
  (`:105-146`).
- **Best-effort write-through into RAGFlow.** `RagflowIndex.upsert_memory` stores each
  memory event as a small text document in a per-tenant dataset
  (`extensions/memory/ragflow_index.py:320-418`), keyed by `event_id` with a
  `wedge_tenant` metadata filter enforced on search (`:224-279`). It is fake-tested (stub
  index in `extensions/memory/test_ragflow_write_through.py`) and live-gated: with no
  `RAGFLOW_API_KEY` the index degrades to a no-op (`ragflow_index.py:81`).
- **Corpus retrieval proxy.** `search_corpus` proxies to RAGFlow's
  `/api/v1/retrieval` with a stable mock fallback when unconfigured
  (`extensions/memory/server.py:704-771`).

**Missing:**

- **No agent-facing file upload/ingest tool.** The 2026-09-26 v0.27.2 sync (commit
  `7afd3f2`) replaced the locally-extended 49-tool RAGFlow MCP server — 25 `ragflow_*` SDK
  tools + 24 `ragflow_web_*` tools including the PDF-annotation set — with upstream's
  3-tool server (`ragflow_retrieval`, `ragflow_list_datasets`, `ragflow_list_chats`).
  The memory server's own 16 tools store *memory text*, not user files. Files cannot
  currently reach the corpus through any agent-facing tool.
- **No structural provenance.** Neither `sources` nor `claim_provenance` records
  `dataset_id` / `document_id` / `chunk_id` (`migrations/0001_initial.sql:86-146`), so a
  citation cannot be structurally resolved back into the RAGFlow corpus.
- **Datasets are private by construction.** Minted with `permission: "me"`
  (`ragflow_index.py:210-214`), so even the write-through is per-user, not per-team.

**Blocked:**

- **Vendored-engine parse fails on the embedding-bind error**
  (`ragflow/todo.md:230-240`; bind site `ragflow/rag/svr/task_executor.py:1483-1496`,
  `Fail to bind embedding model`), so nothing actually parses end-to-end today; the
  DashScope-native config rendered by `scripts/render_ragflow_conf.py` is unproven, the
  parse-time model-resolution seam is unverified against the served v0.27.2 API (the tree
  matches upstream v0.27.2 per `ragflow/UPSTREAM.md`, yet the bind still fails), and the
  live test
  `tests/extensions/test_ragflow_index_live.py` self-skips without a key (`:60-63`).

## 4. Context compression — PARTIAL

**Real:**

- **`recall_investigation` is a genuine compression.** `select_salient`
  (`extensions/memory/recall.py:307-440`) deterministically folds scoped projection rows
  into four distinct axes — `what_matters_now` (ranked, top-7 via `DEFAULT_TOP_N = 7`,
  `recall.py:49`), `decided`, `still_open` (evidence gaps), and `why` (real citations, max
  4 per claim via `_MAX_CITES_PER_CLAIM = 4`, `recall.py:52`, each claim attached to its
  single best-matching finding via `_assign_citations`, `recall.py:261-294`). An optional
  LLM narrative exists but is dormant (no key configured); the deterministic heuristic
  fallback preserves the same four-axis envelope (`repo.py:814-821,893`).

**Partial / missing:**

- **Count caps only — no token/char budget** anywhere in the envelope or quotes.
- **No SQL LIMIT on the recall SELECTs** feeding the compressor: `repo.py:826-867` reads
  *all* scoped findings / ruled-out / provenance rows into memory before selecting.
- **General `recall` and the `/agent` path return verbatim rows** (LIMIT 10,
  `repo.py:1127-1169`; the orchestrator passes contents through unchanged,
  `orchestrator.py:68-70`) — no compression on those paths at all.
- **No session / context-window compaction** exists on the agent path. Vendored RAGFlow
  chat does truncate (`rag/prompts/generator.py:69-137`, `message_fit_in`), and a Go
  session-compaction middleware ships in the harness
  (`ragflow/internal/harness/core/middlewares/summarization/`), but neither is wired into
  `extensions/`. RAPTOR index-time summarization is real
  (`ragflow/rag/svr/task_executor.py:1504`) but blocked by the embedding bug above.

## Gaps at a glance

1. Team/shared memory: identity pins + no ACL; RAGFlow team model vendored but unwired.
2. File ingest: agent-facing upload/parse tools lost in the v0.27.2 sync; no structural
   provenance; datasets minted `permission: "me"`.
3. Embedding-bind failure blocks every real parse/verify path.
4. Memory-wedge hygiene: `forget` never purges the RAGFlow index; `search_corpus` lacks
   tenant↔dataset binding; recall caps are count-only with unlimited SQL reads. *(The replay
   orphaning of duplicate `claim_content` rows noted at audit time was fixed same-day.)*
5. Demo/asset scripts target pre-v0.27.2 routes and another machine's paths.

## Follow-up roadmap

Recorded as bounded issues (see [`../issues/README.md`](../issues/README.md)):

| Order | Issue | Unblocks |
|-------|-------|----------|
| 1 | [`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md) | File ingest + retrieval as MCP tools (req 3) |
| 2 | [`../issues/2026-09-27-embedding-blocker-verification.md`](../issues/2026-09-27-embedding-blocker-verification.md) | Every real RAGFlow path (reqs 3–4) |
| 3 | [`../issues/2026-09-27-team-shared-memory-design.md`](../issues/2026-09-27-team-shared-memory-design.md) | Team shared memory (req 2) |
| 4 | [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md) | Trust + hygiene of the wedge (reqs 1, 3) |
| 5 | [`../issues/2026-09-27-stale-demo-scripts.md`](../issues/2026-09-27-stale-demo-scripts.md) | Demo/verification tooling |

Ordering rationale: the tool surface and the embedding fix are prerequisites for *any*
file-based flow; team memory is a design decision that should land on top of a working
RAGFlow seam; the wedge gaps are independent hygiene work; the demo scripts are needed to
*show* any of it.
