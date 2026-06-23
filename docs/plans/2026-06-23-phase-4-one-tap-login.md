# Phase 4: One-tap login + shared memory across hosts

> Part of `docs/plans/2026-06-23-agents-memory-optimization.md`  
> Goal: a user logs in once on any host and gets a scoped `sk_am_` key that resolves to `tenant=user=sub`, so the same Supabase account sees the same memory namespace everywhere.  
> Approach: focused TDD slices, review, merge.

## Decisions

- **Our backend owns the user-facing login**, wrapping Supabase GoTrue internally. The user/agent host never sees Supabase URL or keys.
- **Phase 4 ships password login first** (`am login` email/password) because it is the fastest, most reliable CLI path to shared memory. A backend `/magic-link` endpoint is built at the same time so web/mobile clients can use magic-link later.
- **`/provision-key` lives on the existing `:8009` orchestrator seam** (`extensions/custom_services/langchain_agent/app.py`), reusing its `require_user` dependency and remote Supabase JWT verification. The orchestrator imports `resolve_dsn` + `MemoryRepo` only for this endpoint — the only place outside the memory wedge that touches `api_keys`.

## Deliverables

1. **Schema migration `0002_apikey_identity.sql`** (additive, part of the same 0002 wave):
   - Add to `agents_memory.api_keys`: `sub text`, `label text`, `host text`, `revoked_at timestamptz`, `tenant_origin text NOT NULL DEFAULT 'legacy'`.
   - Index on `(sub)`.
   - `CHECK (sub IS NOT NULL OR tenant_origin = 'legacy')`.

2. **New module `extensions/memory/keymint.py`**:
   - `mint_key(conn, *, sub, tenant, user, label=None, host=None)` — inserts a new `sk_am_` key row, returns `(plaintext, key_hash)`.
   - `revoke_key(conn, key_id, sub)` — scopes revoke to the user's keys.

3. **Extend orchestrator auth seam** (`extensions/custom_services/langchain_agent/app.py`):
   - `POST /magic-link` — sends OTP/magic-link via Supabase GoTrue (`/auth/v1/otp`).
   - `POST /provision-key` — gated by `require_user`, calls `provisioning.tenant_for(claims)`, mints key via `keymint.mint_key`, returns plaintext ONCE.
   - `DELETE /keys/{key_id}` — revoke a provisioned key.
   - Reads `AGENTS_MEMORY_DSN` from env for the mint path.

4. **CLI** (`extensions/memory/cli.py`):
   - `am login` — prompt email/password, call orchestrator `/login`, then `/provision-key`, save `~/.config/agents_memory/credentials.json` (0600), print MCP config.
   - `am logout` — revoke current key via `DELETE /keys/{key_id}`.
   - `am keys list` — list keys for current user.
   - `am keys revoke --all|--key-id ID` — revoke keys.

5. **Tests**:
   - `extensions/memory/test_keymint.py`: mint/revoke/isolation.
   - `extensions/custom_services/langchain_agent/test_provision_key.py`: `/provision-key` happy path, unauthenticated, revoked JWT.
   - `extensions/memory/test_cli_login.py`: credential file shape, key scoped correctly.

## TDD order

1. Migration + schema tests.
2. `keymint.py` + tests.
3. `/provision-key` endpoint + tests.
4. `am login` CLI + tests.
5. Run `ruff`, `pytest`, CI gates.
6. gstack review + merge.

## Exit criteria

- Same Supabase account `am login` on two conceptual hosts returns two different `sk_am_` keys that both resolve to `Identity(tenant=sub, user=sub)`.
- `am logout` revokes the current host's key.
- No Supabase URL/key is written to the client-side credential file.
- All tests pass; review approved; branch merged.
