# RAGFlow Workspace page audit and guide

**Date:** 2026-11-16  
**Plan:** [`../plans/2026-11-16-ragflow-workspace-page-audit-guide.md`](../plans/2026-11-16-ragflow-workspace-page-audit-guide.md)

> **Historical policy note:** on 2026-11-17 the gateway moved from its narrower allowlist to native RAGFlow pass-through after workspace authorization. See the [current route behavior](../architecture/ragflow-workspace-route-audit.md) and [capability repair](2026-11-17-ragflow-capability-repair.md).

## What changed

- Reviewed every route family in the RAGFlow web router against the workspace gateway policy and recent local gateway logs. Added [`../architecture/ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md) with per-page data boundaries and a distinction between source review and live acceptance.
- Added account-private RAGFlow saved Search behavior: records carry an agents-memory account marker; search dataset IDs must match the selected dataset; pinned document IDs must belong to that dataset; internal markers are stripped from UI responses.
- Replaced the blanket Dataset owner-filter denial with a safe empty filter result so it cannot enumerate service-tenant datasets.
- Required an active agents-memory workspace session for RAGFlow API requests. Page navigation without a workspace returns to the Workbench chooser.
- Formatted gateway API errors with RAGFlow's `message` field so the UI can display the access reason instead of `undefined`.
- Preserved the native RAGFlow layout and navigation; added a small Workspace guide link and changed the Workbench navigation label to Workspace / 工作空间. Updated direct membership instructions and personal/team sharing boundaries in the guide.
- Added a 6 GiB memory limit to the RAGFlow CPU container configuration. Its observed prior peak was about 5.2 GiB; Elasticsearch already has a 5 GiB limit.

## Why

The gateway correctly rejected tenant-wide APIs such as Agents, RAGFlow Memories, global Files, and user/provider settings because those objects do not map to an agents-memory workspace. The UI still exposed those pages, and FastAPI's default error body used `detail` while RAGFlow expects `message`, producing an unhelpful `undefined` toast. Search and Dataset filter reads were also denied wholesale even though they can be safely constrained.

## Evidence and limits

- `python -m py_compile extensions/custom_services/langchain_agent/web_gateway.py` — passed.
- `node --check extensions/memory/web/app.js` — passed.
- `git diff --check` — passed.
- `npm run build` under `ragflow/web` — passed (Vite production build, 54.99s; existing large-chunk advisory only).
- No test suites were run. Search create/completion, cross-account Search isolation, Chat create/inference, and every dataset subpage still need live acceptance. Source review does not prove end-to-end behavior.
- The local services were briefly stopped during resource cleanup, then restored. New platform/gateway images are deployed and healthy. `GET /workbench` and `/workbench/guide.html` return 200; a RAGFlow API request without a selected workspace returns 401 with a readable `message`. The RAGFlow CPU container currently has a 6 GiB memory limit; capacity monitoring after restart observed about 4.4 GiB available and no container exit.
- The two previously shared invitation-test keys had been minted into the host Postgres database, while the running platform uses the Docker `agents_memory` database. Both bad test rows were deleted by their exact hashes; replacement owner/member keys were minted in the platform database and each returned HTTP 200 from `/tenant`. No key values are recorded in this changelog.
- Follow-up 429 diagnosis: every RAGFlow API request performed a fresh `list_accessible_workspaces` call. Parallel page startup requests hit the platform's 50/minute per-IP limit because they all originate from one gateway IP. A bounded three-second membership-directory cache now coalesces these checks; explicit entry/refresh bypass it, and successful team/invite mutations invalidate the current key's entry. Membership revoked elsewhere may take up to three seconds to reach an already-open session.
- The follow-up gateway image is deployed and healthy. `/workbench` returns 200, unauthenticated RAGFlow API returns 401 with a readable message, and available host memory remained about 4.4 GiB. No authenticated page-load burst was run; the cache fix still needs the user's normal browser check.

## Security notes

The original RAGFlow navigation remains unchanged. Features without a workspace ownership mapping remain denied and are described in the guide. Do not remove those denials to silence a toast; connect the feature's data model to agents-memory membership first.

## Correction — 2026-11-17

The rule above was too broad for the product contract. Agents-memory is the login/workspace entry;
after a valid workspace session, native RAGFlow API operations now pass through by default. Explicit
dataset, personal Chat, and personal Search boundaries remain enforced. The native Chat attachment
route `/api/v1/documents/upload` was incorrectly classified as dataset ingestion and now passes
through. See [`../architecture/ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md).
