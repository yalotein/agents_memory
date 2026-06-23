# Phase 4: One-tap login + shared memory across hosts

> Part of `docs/plans/2026-06-23-agents-memory-optimization.md`  
> Goal: a user logs in once on any host and gets a scoped `sk_am_` key that resolves to `tenant=user=sub`, so the same Supabase account sees the same memory namespace everywhere.  
> Approach: focused TDD slices, review, merge.

## Decisions

- **Our backend owns the user-facing login**, wrapping Supabase GoTrue internally. The user/agent host never sees Supabase URL or keys.
- **Phase 4 ships password login first** (`am login` email/password) because it is the fastest, most reliable CLI path to shared memory. A backend `/magic-link` endpoint is built at the same time so web/mobile clients can use magic-link later.
- **`/provision-key` lives on the existing `:8009` orchestrator seam** (`extensions/custom_services/langchain_agent/app.py`), reusing its `require_user` dependency and remote Supabase JWT verification. The orchestrator imports `resolve_dsn` + `keymint` only for this endpoint — the only place outside the memory wedge that touches `api_keys`.

## Deliverables

1. **Schema migration `0003_apikey_identity.sql`** (additive, follows 0001/0002): ✅ done
   - Add to `agents_memory.api_keys`: `sub text`, `label text`, `host text`, `revoked_at timestamptz`, `tenant_origin text NOT NULL DEFAULT 'legacy'`.
   - Index on `(sub)`.
   - `CHECK (sub IS NOT NULL OR tenant_origin = 'legacy')`.
   - *Numbered 0003 because 0002 is the existing `general_memory` migration.*

2. **New module `extensions/memory/keymint.py`**: ✅ done
   - `mint_key(conn, *, sub, tenant, user, label=None, host=None, agent_id=None)` — inserts a new `sk_am_` key row, returns `(plaintext, key_id)`.
   - `revoke_key(conn, key_id, sub)` — scopes revoke to the user's keys.
   - `list_keys(conn, sub, *, include_revoked=False)` — metadata-only list for the owner.

3. **Orchestrator auth seam** (`extensions/custom_services/langchain_agent/app.py`): ✅ done
   - `POST /magic-link` — sends OTP/magic-link via Supabase GoTrue (`/auth/v1/otp`). Implemented in `auth/gotrue.py::magic_link`.
   - `POST /provision-key` — gated by `require_user`, mints key via `keymint.mint_key`, returns plaintext ONCE.
   - `GET /keys` — list provisioned keys for the caller.
   - `DELETE /keys/{key_id}` — revoke a provisioned key (404 if not owned).
   - Reads `AGENTS_MEMORY_DSN` from env for the DB path; lazy singleton engine, clearable for tests.

4. **CLI** (`extensions/memory/cli.py`): ✅ done
   - `am login` — prompt email/password (or `--email` / `--password`), call orchestrator `/login` then `/provision-key`, save `~/.config/agents_memory/credentials.json` (mode 0600, overridable via `AGENTS_MEMORY_CREDENTIALS`), print MCP config.
   - `am logout` — revoke current key via `DELETE /keys/{key_id}`, then remove credentials file (idempotent on network failure).
   - `am keys list [--include-revoked] [--json]` — list keys for current user.
   - `am keys revoke --all|--key-id ID` — revoke keys.
   - Orchestrator URL via `AGENTS_MEMORY_ORCHESTRATOR_URL` (default `http://127.0.0.1:8009`).

5. **Tests**: ✅ done — 127 tests pass, ruff clean.
   - `extensions/memory/test_keymint.py`: 7 tests — mint, agent_id fallback, revoke scoping, legacy/missing, list isolation, list include_revoked.
   - `extensions/custom_services/langchain_agent/test_provision_key.py`: 14 tests — happy path, auth gating, list, revoke, magic-link, DSN misconfig, full DB integration.
   - `extensions/memory/test_cli_login.py`: 11 tests — credentials file shape + 0600 mode, no Supabase secrets in file, bearer propagation, prompt fallback, logout cleanup, keys list/revoke.

## TDD order

1. Migration + schema tests. ✅
2. `keymint.py` + tests. ✅
3. `/provision-key` endpoint + tests. ✅
4. `am login` CLI + tests. ✅
5. Run `ruff`, `pytest`, CI gates. ✅ (`ruff check` clean, 130 passed after review AUTO-FIXes)
6. gstack review + merge. ✅ review done — see [`docs/review/2026-06-23-phase-4/`](../review/2026-06-23-phase-4/README.md); APPROVED, 9 AUTO-FIXes applied (per-user key cap, `include_revoked` Query fix, atomic credentials write, revoke-failure warnings, `pool_recycle`, `max_length`, migration cleanup, `--password` warning, LIMIT on list_keys). Merge pending.

## Exit criteria

- Same Supabase account `am login` on two conceptual hosts returns two different `sk_am_` keys that both resolve to `Identity(tenant=sub, user=sub)`. ✅ covered by `test_provision_key_integration_creates_verifiable_key` (real DB round-trip) and the CLI tests.
- `am logout` revokes the current host's key. ✅ covered by `test_logout_revokes_key_and_removes_credentials`.
- No Supabase URL/key is written to the client-side credential file. ✅ covered by `test_login_writes_credentials_with_0600_perms` (asserts no `SUPABASE_URL` / `SUPABASE_ANON_KEY` / "anon" in the file).
- All tests pass; review approved; branch merged. ✅ tests + review done; merge pending.

## Notes / deviations from original plan

- Migration is `0003_apikey_identity.sql`, not `0002_*` (the `0002` slot is already taken by `general_memory`).
- `mint_key` returns `(plaintext, key_id)` not `(plaintext, key_hash)` — the id is what the CLI/API needs for revoke, and the hash is an internal detail of the `api_keys` row.
- `mint_key` accepts an `agent_id` kwarg that falls back to `label` for the audit column.
- `list_keys` added (plan listed it implicitly under CLI `am keys list`).
- CLI stores `access_token` + `refresh_token` + `api_key` + `key_id` in the credentials file. The user's own JWT is not a Supabase service secret; the test enforces the exit criterion by asserting no `SUPABASE_URL`/`SUPABASE_ANON_KEY` material lands in the file.
