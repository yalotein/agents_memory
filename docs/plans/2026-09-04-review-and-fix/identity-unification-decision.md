# M4 — Identity unification decision record

**Date:** 2026-09-04 · **Owner:** dev worker D · **Status:** DECIDED + implemented
**Input:** review finding F2 (`docs/review/2026-09-04-codespace-review/framework-design.md`),
plan milestone M4 (`2026-09-04-review-and-fix.md`).

## The problem

Two unreconciled identity planes serve the same platform:

- **Plane A — platform auth seam** (`extensions/custom_services/langchain_agent/app.py` +
  `auth/jwt_verify.py` + `auth/provisioning.py`): authenticates remote-verified Supabase
  GoTrue user JWTs; identity = `sub`; `tenant_id == user_id == sub`
  (`provisioning.tenant_for`). Scoping vocabulary: `session_id` (request body) / `thread_id`
  (orchestrator design doc).
- **Plane B — memory wedge** (`extensions/memory/server.py` + `extensions/auth/apikey.py`):
  authenticates `sk_am_` API keys, hashed at rest in `agents_memory.api_keys`; identity =
  `Identity(tenant, user)`; scoping vocabulary: `investigation_id` (UUID, namespace
  `"investigation"`), physically stored as `Scope.thread_id`.

Nothing defined how a GoTrue-authenticated caller maps onto memory rows keyed by API-key
identities, or how `thread_id`/`session_id`/`investigation_id` relate.

## Options considered

### A — Platform principal canonical; `sk_am_` keys resolve into it

One canonical principal = the GoTrue `sub`. API keys are *credentials that resolve into*
that principal, not a parallel identity. The app seam and the memory wedge both resolve any
authenticated credential to the same `principal_id` namespace via one helper.

### B — Separate trust boundaries with an explicit bridge/mapping table

Keep both planes sovereign; add a mapping table (e.g. `principal_map`) joining JWT `sub` to
key identities. Rejected: needs a schema migration (M4 forbids it), a new write path and
sync semantics, and solves a problem the data does not have — see below.

### C — Keep both, document the boundary and its invariants

Zero code; write the invariant doc only. Rejected: F2's P0 recommendation is to decide
*before* writing more memory features, and M6 (orchestrator slice) needs a callable
identity seam, not a prose boundary.

## Decision: **Option A** — platform principal canonical

**Rationale, grounded in the code as it exists today:**

1. **The mapping already exists in the data model.** `keymint.mint_key` is called by the
   app's `/provision-key` route with `sub=sub, tenant=sub, user=sub`
   (`app.py:300-310`), and `api_keys` carries a `sub` column (migration
   `0003_apikey_identity.sql`). Every provisioned key already resolves to exactly the GoTrue
   `sub` namespace. Option A formalizes what the provisioning path already does; it needs no
   migration and no new table.
2. **The memory store is already keyed by that namespace.** `Scope(tenant, user_id, ...)`
   is the isolation boundary of every repo method; with `tenant == user == sub`, a
   JWT-resolved principal and a key-resolved principal address the *same* rows. A bridge
   table (B) would duplicate information that already converges.
3. **The trust boundaries stay as they are.** The memory MCP server still authenticates
   only `sk_am_` keys; the app seam still authenticates only JWTs. Option A unifies
   *resolution*, not *verification* — each plane keeps its own verified credential path and
   fails closed as today (`apikey.verify_key`, `jwt_verify.verify_token`). This is the
   smallest seam consistent with "no behavior breaks for existing `sk_am_` clients."

## Canonical contracts

### Principal-id mapping

```
canonical principal_id  :=  GoTrue sub  (a UUID string)
JWT path:    principal_id = claims["sub"];  tenant_id = user_id = claims["sub"]
Key path:    principal_id = Identity.tenant; tenant_id = Identity.tenant;
             user_id      = Identity.user
```

For provisioned keys `tenant == user == sub` (enforced by `/provision-key`), so a key
principal and a JWT principal for the same Supabase account are the **same** principal in
the **same** memory namespace. Legacy keys (`tenant_origin='legacy'`) may carry
`tenant != user`; they still resolve canonically (`principal_id = tenant`) and remain
isolated by their own `Scope` — no migration needed. Keys minted outside `/provision-key`
(e.g. admin `am keys mint`) should pass `tenant=user=<sub>` to join the canonical
namespace; a key that does not simply lives in its own (tenant, user) namespace, exactly as
it does today.

### Canonical scoping term: `thread_id`

**Canonical: `thread_id`.** Aliases, all resolving to the one canonical term:

| Alias | Where used | Meaning |
|---|---|---|
| `investigation_id` | memory MCP tool surface (`start_investigation`, …) | `thread_id` when `namespace == "investigation"` (must be a UUID) |
| `session_id` | app seam `AgentRequest`, `POST /agent` | the caller-supplied conversation id; maps 1:1 onto `thread_id` for the agent's memory scope |

`Scope` already stores the dimension physically as `thread_id` and already exposes
`Scope.investigation_id` as a backward-compatibility alias (`repo.py:124-131`) — so the
repo generalization anticipated this decision. The rule for new code: accept any alias at
the edge, resolve to `thread_id` immediately (helper
`extensions/auth/principal.resolve_thread_id`), and let `Scope(thread_id=…)` be the only
form that crosses into the repo. An `investigation_id` is therefore *a namespaced
`thread_id`* (namespace `"investigation"`, UUID), not a separate dimension.

## The seam

`extensions/auth/principal.py` — one identity-resolution helper consumed by both planes:

- `Principal` — frozen dataclass: `principal_id`, `tenant_id`, `user_id`, `auth_method`
  (`"jwt"` | `"api_key"`).
- `principal_from_claims(claims)` — JWT path; fail-closed (`AuthError`, reason
  `"missing_sub"`) when `sub` is absent/empty.
- `principal_from_identity(identity)` — API-key path (`Identity` from `verify_key`).
- `resolve_thread_id(thread_id=…, investigation_id=…, session_id=…)` — alias resolution to
  the canonical scoping term; rejects conflicting non-empty aliases; fail-closed
  (`AuthError`, reason `"missing_scope"`) when all are empty.
- `CANONICAL_SCOPE_TERM` / `SCOPE_ALIASES` — the documented vocabulary constants.

Wiring (behavior-preserving):

- `extensions/auth/__init__.py` re-exports the helper.
- App seam `app.py`: `/agent` resolves `Principal` from the verified claims and passes it
  to `_run_agent`; the response gains `principal_id` (existing keys unchanged).
- Memory wedge `server.py`: `KeyResolver.resolve_principal()` wraps the existing
  `resolve()` + `principal_from_identity`; `_scope`/`_ns_scope` route the investigation
  alias through `resolve_thread_id` (byte-identical outcomes).

## Migration path

- **No schema migration.** The current `api_keys` (with `sub`) and `Scope` model already
  implement the mapping.
- **Code:** adopt `principal_from_*` / `resolve_thread_id` at every new auth/seam touch
  point (M6 orchestrator slice consumes `Principal` directly). Do not introduce new
  identity terms.
- **Legacy `tenant != user` keys:** left untouched; they keep their existing namespace.
  If a legacy key must join a user's canonical namespace, re-mint via `/provision-key` and
  revoke the old key — rotation, already the supported path (`apikey.py` rotation notes).
- **Future (post-M4, if needed):** an RLS-backed `user_provisioning` upsert under the
  caller's own JWT (`provisioning.py` docstring, Option B) — only if multi-tenant
  `tenant != user` becomes a real requirement.

## Invariants (the boundary, now documented)

1. Every authenticated request — JWT or `sk_am_` key — resolves to exactly one
   `principal_id` before touching memory.
2. `principal_id == tenant_id == user_id == sub` on both paths for provisioned identities;
   the memory namespace is therefore shared between a user's JWT session and their
   provisioned keys.
3. Verification stays plane-local and fails closed; the helper only *resolves* verified
   credentials, it never verifies.
4. `thread_id` is the only scoping term inside the repo; `investigation_id` and
   `session_id` are edge aliases resolved at the boundary.
