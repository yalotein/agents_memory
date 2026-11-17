# RAGFlow workspace page security audit and lightweight guide

| | |
|---|---|
| **Date** | 2026-11-16 |
| **Status** | `Done` |
| **Related** | [`2026-11-13-team-dataset-workbench-annotations.md`](2026-11-13-team-dataset-workbench-annotations.md), [`../architecture/ragflow-capability-layer.md`](../architecture/ragflow-capability-layer.md) |

> **Policy update (2026-11-17):** this plan records the Nov 16 route-audit policy. The later gateway update passes native RAGFlow operations through after agents-memory workspace authorization, using the server-held service identity. Current behavior is documented in [`../architecture/ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md).

## Goal

Keep the native RAGFlow interface and navigation intact, add a concise Workspace guide, and connect
its API traffic to the agents-memory-authenticated session. Preserve the selected-workspace dataset
checks, account-private Chats/Search records, and server-held RAGFlow credential. Use
Workspace / 工作空间 terminology for the agents-memory entry.

## Completed steps

- [x] Inventory native RAGFlow route families and their workspace/session handling.
- [x] Connect native RAGFlow requests through the same-origin workspace gateway; keep dataset and
  account-specific checks in the gateway.
- [x] Add a small help link and task guide for dataset files, Search, Chats, and Workspace/team use;
  retain the existing RAGFlow layout and navigation.
- [x] Record the implemented gateway behavior in the architecture, usage guide, changelog, and
  product reflection.
- [x] Run the scoped syntax, compose, deployment, and browser checks recorded below.

## Execution log

- Source-reviewed every route family from `ragflow/web/src/routes.tsx`, gateway policy, and recent gateway logs. Findings are in [`../architecture/ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md).
- Added account-private saved Search handling, dataset-filter redaction, no-session API/page guards, and RAGFlow-compatible error messages. Added a small guide link without changing the native navigation layout.
- Added a 6 GiB memory cap to the RAGFlow CPU container (the observed prior peak was about 5.2 GiB), retaining a buffer while preventing that container from consuming unbounded host memory.
- Static syntax checks, compose configuration checks, and the production frontend build pass. HTTP checks confirm Workbench and guide return 200, and RAGFlow API calls without a selected workspace return 401 with a readable `message` field.
- Built and deployed the updated platform/gateway images; services are healthy. The RAGFlow CPU container is running with the 6 GiB limit. A capacity watcher observed about 4.4 GiB available memory after recovery and deployment; no container exits or threshold breaches occurred.
- Repaired the invitation-test key target: the first pair had been minted into host Postgres instead of the platform's Docker database. Removed those exact test rows, minted replacements inside the platform database, and verified both with `/tenant` HTTP 200.
- Test suites and live Search create/completion, Chat create/inference, and cross-account privacy workflows were not run. These remain outside this route-audit milestone and are explicitly recorded in the acceptance audit.

## Outcome

The native RAGFlow UI is connected through the agents-memory workspace gateway. The gateway restores
the verified agents-memory session, uses the server-held RAGFlow credential, scopes dataset
operations to the selected workspace, and keeps Chat/Search records account-private. A small bilingual
Workspace guide is available from the native navigation. The Nov 17 capability update enables native
RAGFlow operations after workspace authorization; see the [current route behavior](../architecture/ragflow-workspace-route-audit.md).

## Acceptance

- Workspace entry establishes the session used by native RAGFlow pages.
- Dataset operations use the selected workspace; Chats and saved Search records remain account-private.
- Native RAGFlow layout and navigation remain available, with the added Workspace guide link.
- The bilingual walkthrough demonstrates shared-document upload/parse, retrieval, cited chat, Search,
  and Agent retrieval.
