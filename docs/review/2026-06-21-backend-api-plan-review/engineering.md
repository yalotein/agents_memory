# Engineering Review

## Verdict

**P0 is buildable; P1 needs sharper contracts before implementation.** The current auth seam is real and tested, but the plan deliberately changes several tested behaviors. Treat those as migrations, not small route additions.

Verified current seam:

- `pytest tests/test_auth_app.py` passes: 14 passed, 2 warnings.
- `/agent` currently returns `200` with `status: "accepted"` and an echo placeholder.
- `/health` currently returns `{"status":"ok","service":"langchain-agent"}`.

## Findings

### 1. `/agent` Contract Migration Needs One Atomic Change

Current code:

- `extensions/custom_services/langchain_agent/app.py:90` returns `status: "accepted"`.
- `extensions/custom_services/langchain_agent/app.py:216` mounts `POST /agent`.
- `tests/test_auth_app.py:119` asserts `200` and `status == "accepted"`.
- `scripts/chat_with_agent.py:76` treats only `200` as the successful path.

The plan wants `code:"agent_core_unwired"` and probably `501`. That is good honesty, but it touches app behavior, tests, scripts, and docs at once. P0 should explicitly define the error envelope and update all four surfaces in one commit.

### 2. Read-Only Tenant Resolution Requires a Resolver/Provisioner Split

Current code:

- `app.py:214` and `app.py:225` both call `provisioning.tenant_for(claims)`.
- `auth/provisioning.py:30` resolves the tenant and `auth/provisioning.py:57` calls `_maybe_upsert`.

So "make `GET /tenant` read-only" is not only a route edit. Introduce something like `resolve_tenant(claims)` and `provision_tenant(claims)`; then decide whether `/agent` should provision on first use or require a post-login/provisioning hook.

### 3. Health and Readiness Must Be Reconciled With Scripts

Current `start_all.sh:124` checks a running agent with `grep -q '"ok": true'`, but `/health` returns `status: "ok"`. The plan's `/v1/ready` addition should also repair the existing `/health` poll, or the script will restart/misreport a valid agent.

### 4. Idempotency Is a Data-Model Feature, Not a Header Decoration

P1 says to bake in `Idempotency-Key`, which is correct. Before model calls exist, define:

- uniqueness scope: `(tenant_id, user_id, route, idempotency_key)`;
- stored replay payload and status code;
- in-flight duplicate behavior: replay-on-completion vs immediate `409 idempotency_conflict`;
- TTL/cleanup;
- interaction with retries after provider timeouts.

Without this, duplicate turns can double-charge providers or duplicate memory writes.

### 5. Non-RLS Table Scoping Needs an Enforceable Pattern

Supabase guidance requires RLS for exposed schemas. If checkpointer/store/event tables live in an exposed schema, enable RLS with authenticated policies. If they live in private server-only schemas, still enforce scoping through a repository layer that requires `tenant_id` and `user_id` arguments for every read/write, generates thread IDs server-side, and has tests proving cross-tenant reads return 404/empty rather than foreign data.

## Suggested P0/P1 Test Plan

```mermaid
flowchart TD
  A["Auth tests"] --> B["/agent unwired error contract"]
  A --> C["/tenant read-only no upsert"]
  D["Script tests"] --> E["start_all health parser"]
  D --> F["chat client handles 501 envelope"]
  G["Memory tests"] --> H["same user recalls fact in new session"]
  G --> I["different tenant cannot recall fact"]
  G --> J["duplicate Idempotency-Key does not double-write"]
```

Minimum additions:

- App tests for `501 agent_core_unwired` and `/v1/agent` alias.
- Unit tests proving `GET /tenant` does not call the upsert seam.
- Script-level smoke for `/health` and `/v1/ready` parsing.
- P1 integration tests for same-user recall, cross-tenant isolation, and duplicate idempotency keys.
