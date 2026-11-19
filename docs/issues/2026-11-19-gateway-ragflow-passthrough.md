# Gateway forwards unscoped RAGFlow routes with the service key (release blocker)

**Status:** resolved in 0.1.1. See [the hotfix changelog](../changelogs/2026-11-19-gateway-deny-by-default.md).
Was: open, Critical. Found by review
[2026-11-19-release-candidate-review](../review/2026-11-19-release-candidate-review/README.md).
Register IDs: PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-02 (one defect), plus
USER-01/REPRO-01 (removed member's team key accepted on HTTP routes).

## What is wrong

On branch `codex/agents-memory-release-2026-11-17` (`0e8de3a`),
`extensions/custom_services/langchain_agent/web_gateway.py:862-878` scopes only `/datasets`,
`/chunks`, `/documents`, `/chats` and `/searches`. Every other RAGFlow route is forwarded with
`Authorization: Bearer <service RAGFlow key>`. Reproduced live: a member who was removed from a
team, holding only a personal workspace session, could:

- read the service token (`GET /api/v1/system/tokens`)
- mint a new one (`POST /api/v1/system/tokens`)
- download the team's documents (`GET /api/v1/files` → `.knowledgebase/agent-memory::team_…`)

Separately, `langchain_agent/app.py` routes `/prompt-templates*`, `/agent` and `/a2a/*` still
accept the removed member's team key. The MCP `_guard` correctly rejects the same key.

## Risk

Cross-team data disclosure, and full RAGFlow takeover by any account with a session. The
service key must be treated as exposed on any deployment that ran this branch.

## Fix

[Remediation plan, Wave 0](../review/2026-11-19-release-candidate-review/40-remediation-plan.md#wave-0-isolation-blockers-before-anyone-but-the-owner-uses-the-gateway):

1. Deny-by-default route table in the gateway.
2. Hide the denied navbar items.
3. One shared live-membership dependency for the HTTP routers.
4. Rotate the RAGFlow service key.

## Acceptance

- A gateway test with a real workspace cookie returns 403 for each denied family.
- A removed-member test returns NOT_FOUND on each HTTP router.
- Reproductions 1–4 in the review README fail.

## Why recorded, not fixed

This was a review-only task. No code was changed. Owner: platform / gateway maintainer.
Priority: P0 before any multi-account use.
