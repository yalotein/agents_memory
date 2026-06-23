# Correctness

## C1 — `GET /keys` `include_revoked` was silently ignored ✅ FIXED

**Severity:** HIGH · **Confidence:** 95% · **File:** `app.py:321`

The handler declared `include_revoked: bool = False` as a bare Python default.
FastAPI requires `Query(...)` to bind query parameters — without it, the CLI's
`?include_revoked=true` was parsed by FastAPI as "no param, use default False",
so `am keys list --include-revoked` printed only active keys. Users couldn't
see revoked rows, defeating the flag's purpose.

**Fix:** Convert to `Query(False, description="...")`. Verified by re-running
the existing `test_list_keys_can_include_revoked` test, which now passes with
the query param actually reaching the handler.

## C2 — `list_keys` had no row cap ✅ FIXED

**Severity:** MEDIUM · **Confidence:** 90% · **File:** `keymint.py`

Without a LIMIT, a runaway provisioner (or attacker with a stolen session)
could mint millions of rows and force `GET /keys` to materialize them all in
memory. Even the `LIMIT 500` default is generous; legitimate rotation across
hosts/agents tops out at a handful.

**Fix:** Add `limit: int = 500` kwarg with `LIMIT :limit` in the SQL.
Callers can page by passing a larger limit if they need more.

## C3 — `ProvisionKeyRequest.label/host` had no length cap ✅ FIXED

**Severity:** LOW · **Confidence:** 95% · **File:** `app.py`

`label` and `host` accepted arbitrary-length strings. Pydantic now enforces
`max_length=256` via the Field metadata, which also propagates to the OpenAPI
schema.

## C4 — No per-user key cap ✅ FIXED

**Severity:** HIGH · **Confidence:** 95% · **Files:** `keymint.py`, `app.py`

Without a cap, a stolen session could mint unbounded api_keys rows. Combined
with the missing list LIMIT (C2), this was a small amplification vector.

**Fix:** `MAX_ACTIVE_KEYS_PER_SUB = 10`. `mint_key` checks active count before
inserting, raises `KeyLimitExceeded`. The `/provision-key` endpoint maps that
to HTTP 409 with a message telling the caller to revoke one first. Tests cover
both the unit (mint raises) and app (409 mapping) layers.

## C5 — Error envelope inconsistency (deferred)

**Severity:** LOW · **Confidence:** 70%

The auth routes return `{error: {message, status}}` via `_auth_error_response`,
but the new `/provision-key`, `/keys`, `/keys/{id}` routes raise
`HTTPException(detail=...)` which FastAPI renders as `{"detail": "..."}`. Two
different error shapes on the same API.

**Decision:** Defer. The consumers today are the `am` CLI (which handles both
in `_extract_error`) and future MCP clients (which we haven't designed yet).
Revisit when we have external HTTP clients; at that point add a `/v1/` prefix
and unify on `{error: {code, message, details}}` everywhere.

## C6 — `key_id` not validated as UUID in Path (deferred)

**Severity:** LOW · **Confidence:** 80%

`Path(..., description="...")` accepts any string. Passing `key_id="abc"` goes
all the way to `WHERE id = :key_id` — no row matches, returns 404. Harmless
but wasteful; a UUID regex would give a 422 earlier.

**Decision:** Defer. The 404 outcome is correct; the only cost is an
unnecessary round-trip. Revisit when we have concrete evidence it matters.
