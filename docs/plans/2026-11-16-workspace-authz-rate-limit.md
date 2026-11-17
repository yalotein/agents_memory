# Coalesce workspace authorization checks

| | |
|---|---|
| **Date** | 2026-11-16 |
| **Status** | `Done` |
| **Related** | [`2026-11-16-ragflow-workspace-page-audit-guide.md`](2026-11-16-ragflow-workspace-page-audit-guide.md), [`../architecture/ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md) |

## Goal

Prevent native RAGFlow page-load bursts from exhausting the platform's per-IP rate limit while preserving agents-memory membership checks on workspace requests.

## Plan

- [x] Trace the surfaced 429 to gateway/platform logs and identify the repeated membership-directory calls.
- [x] Add a bounded, short-lived directory cache that coalesces parallel requests; bypass it for workspace entry/explicit refresh and invalidate after team membership mutations.
- [x] Deploy gateway and verify service health, error behavior, and capacity; record the bounded membership-revocation freshness window.

## Execution log

- Platform logs show `POST /memory/tools/list_accessible_workspaces` returning 429 from the gateway source IP. The gateway calls it once in `current_workspace_session` for every RAGFlow API request; a page loads many APIs in parallel. Platform's default per-IP limit is 50 requests/minute, and all proxied requests share the gateway IP. The gateway correctly translated the resulting 429 into the explicit “Workspace authorization is rate limited” message.
- Added a three-second cache keyed by SHA-256 of the presented key, protected by a lock and capped at 256 entries. Every RAGFlow request still resolves its selected workspace against the returned agents-memory directory; entry and explicit Workbench refresh force a fresh query. Successful team/invite mutations invalidate the current account's cache. A membership revoked by another owner can therefore remain in an already-open gateway session for at most three seconds.
- Deployed the gateway only; platform and RAGFlow containers were left running. Gateway/platform/Postgres and RAGFlow dependencies are healthy after the restart. HTTP smoke confirms `/workbench` returns 200 and an API request without a Workspace returns 401 with the expected message. Capacity stayed around 4.4 GiB available; no service restart/exit observed. No authenticated request burst was generated because it would require creating a test workspace dataset; user acceptance remains the next check.

## Outcome

The surfaced hint was caused by repeated membership-directory checks exhausting the platform's 50/minute per-IP limit. The gateway now coalesces those checks for three seconds per key while still rechecking workspace membership for every RAGFlow request. Direct entry and explicit refresh are fresh, and owner membership/invite mutations invalidate the caller's cached directory.
