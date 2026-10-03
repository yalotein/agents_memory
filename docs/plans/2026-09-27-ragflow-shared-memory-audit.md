# 2026-09-27 — RAGFlow-as-middle-platform shared-memory audit & docs sync

**Status:** done (2026-09-27)
**Owner:** kimi-code
**Trigger:** User question — does `agents_memory` today functionally support RAGFlow as the
middle platform for **team + individual shared memory** during agent use, with **files as
first-class information carriers**, and **context compression**? Swarm-read the code, sync
docs to the real implementation, and produce a follow-up list.

## Scope

Read-only code audit → doc updates. No behavior changes.

Questions to answer from code (not from design docs):

1. **Shared memory model** — what memory exists (investigation events, provenance, recall),
   how it is scoped (`tenant`/`user`/`thread_id`), and whether *team-shared* memory (multiple
   users reading/writing one memory space) is implemented or only per-user.
2. **RAGFlow as capability layer** — which RAGFlow surfaces are actually usable from this
   checkout (REST API, 49-tool MCP server, vendored `rag/`), and what is blocked
   (embedding-bind failure per `ragflow/todo.md`).
3. **Files as carriers** — real document/file ingest paths (RAGFlow dataset/document APIs,
   PDF annotation tools, any extension file flows) and their wiring status.
4. **Context compression** — what compression exists today (`recall.py` salience selection,
   optional LLM narrative) vs. session/context-window compression (design-only?).
5. **A2A / multi-agent sharing** — what the demo fleet and `skills.py` actually do for
   cross-agent memory.

## Execution log

- [x] Re-read `docs/architecture/component-status.md` + `docs/HANDOFF.md` (baseline truth).
- [x] Swarm: 6 parallel explore agents over memory ext / RAGFlow surface / orchestrator+auth /
      file flows / compression / A2A+doc-claims.
- [x] Synthesize verdict: requirement-by-requirement fit matrix →
      [`../architecture/shared-memory-fit.md`](../architecture/shared-memory-fit.md).
- [x] Update docs to match code reality (component-status, ragflow-capability-layer,
      orchestrator, agent-services, overview, multi-agent-a2a, architecture README + index).
- [x] Changelog entry:
      [`../changelogs/2026-09-27-shared-memory-audit-docs-sync.md`](../changelogs/2026-09-27-shared-memory-audit-docs-sync.md).
- [x] Five follow-up issue files + `docs/issues/README.md` table.
- [x] Update `docs/plans/README.md` task board; close this plan.

## Outcome

Verdict on the audit question: **individual agent memory ✅ real; team/shared memory ❌ absent
(schema-compatible, code-absent); files as carriers 🟡 partial (provenance real, ingest blocked
+ agent-facing upload tools lost in the v0.27.2 sync); context compression 🟡 partial
(investigation recall real; session compression absent).** Full matrix and evidence in
[`../architecture/shared-memory-fit.md`](../architecture/shared-memory-fit.md). Headline
discovery: the v0.27.2 sync (`7afd3f2`) silently replaced the 49-tool MCP server with
upstream's 3-tool server.

## Acceptance evidence

- Every claim in touched docs cites a real file path verified by a swarm agent or by me.
- Follow-up list lands in the doc the user reads first (conclusion + `docs/issues/` entries
  for deferred gaps if any).
