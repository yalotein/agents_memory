# RAGFlow capability repair — 2026-11-17

Corrected the 2026-11-16 route-audit policy: keeping RAGFlow's native menu while blanket-denying
operations outside a narrow API allowlist made the UI misleading. The chat upload failure was
`POST /api/v1/documents/upload` returning gateway 403, because the generic document guard treated a
RAGFlow chat attachment as dataset ingestion. After a valid agents-memory workspace session, native
RAGFlow API operations now pass through by default. Explicit workspace-dataset access and
account-private Chat/Search checks remain; provider/model settings and other native RAGFlow pages
are available to every authorized workspace member.

Evidence: gateway logs showed the native upload request returning 403 before this change. After
deployment, owner workspace entry and `GET /api/v1/agents` returned 200; an empty multipart upload
reached RAGFlow and returned its normal HTTP 200 / code 101 “Missing input” response. Provider model
discovery through the gateway returned 200 and included `openai/gpt-5.4-mini`. No model inference or
test-file upload was issued. `py_compile` and `git diff --check` passed. Only the
gateway was rebuilt/recreated, with the RAGFlow network override included. The platform, Postgres,
and RAGFlow remained running. Since all users share one RAGFlow service identity, non-dataset
RAGFlow resources use that service tenant's scope. See
[`../plans/2026-11-17-preserve-ragflow-capabilities.md`](../plans/2026-11-17-preserve-ragflow-capabilities.md).
