# Phase 4 Review — One-tap login + shared memory

**Reviewed branch:** `new-update`
**Reviewed commits:** Phase 4 implementation (keymint, login/logout CLI,
`/provision-key`, `/magic-link`, `/keys`, 0003 migration)
**Date:** 2026-06-23
**Review style:** gstack `/review` — 5 specialist subagents (testing,
maintainability, security, api-contract, data-migration) + Claude adversarial
pass. Codex structured review was unavailable (sandbox blocked).

## Verdict

**APPROVE with AUTO-FIXes applied.** All critical/high findings from the
specialist + adversarial pass have been fixed in this review round. Remaining
design decisions are deferred to follow-ups (documented in
[`security.md`](security.md) and [`correctness.md`](correctness.md)).

## Metrics

- Tests: 130 passed in the Phase 4 tree; 140 passed / 13 skipped across the
  full repo. Ruff clean.
- Fixes applied during review: 9 (see list below).
- New tests added during review: 3 (keymint cap × 2, `/provision-key` 409 × 1).

## AUTO-FIXes applied in this review

| # | Finding | File | Fix |
|---|---|---|---|
| 1 | `GET /keys` `include_revoked` was a plain `bool` — FastAPI ignored the query param; CLI `--include-revoked` silently did nothing | `app.py` | Convert to `Query(False, ...)` |
| 2 | Migration had a redundant `UPDATE` for a column added with `NOT NULL DEFAULT 'legacy'` (PG11+ fast-default already backfills) | `0003_apikey_identity.sql` | Drop UPDATE; add comment explaining |
| 3 | `list_keys` had no row cap — a runaway provisioner could force unbounded reads | `keymint.py` | Add `LIMIT 500` default |
| 4 | `ProvisionKeyRequest.label/host` had no length cap — unbounded TEXT insert | `app.py` | Add `max_length=256` |
| 5 | `_db_engine` had no `pool_recycle` — long-running agents drop idle TCP behind Kong | `app.py` | Add `pool_recycle=1800` |
| 6 | `am login --password` accepted silently; passwords on argv leak via `ps` / shell history | `cli.py` | Print stderr warning when `--password` is used |
| 7 | `_save_credentials` non-atomic — crash mid-write left a truncated blob | `cli.py` | Write to `.tmp` + `os.replace()` + `fsync` (best-effort) |
| 8 | `am login` unlabeled-key cleanup and `am logout` silently swallowed revoke failures | `cli.py` | Print stderr warning with remediation hint |
| 9 | No per-user key cap — attacker with a stolen session could mint unbounded rows | `keymint.py` + `app.py` | Add `MAX_ACTIVE_KEYS_PER_SUB = 10` + map to HTTP 409 |

## Decision log (user-answered during review)

- **/magic-link rate limit:** defer to existing in-process `rate_limit` middleware.
  Already wired in `app.py`; token-bucket per-IP covers `/magic-link` today. No
  new code.
- **Per-user key cap:** hard cap of 10 active provisioned keys per `sub`, mapped
  to HTTP 409. Applied in this review.

## Deferred (documented in individual aspect files)

- Idempotency-Key on `/provision-key` — nice-to-have; documented in `correctness.md`
- RLS on `api_keys` — defense-in-depth; documented in `security.md`
- Per-tenant configurable cap — follow-up when multi-tenant governance lands
- Error-envelope consistency (HTTPException `detail` vs `{error:...}`) — polish; documented in `correctness.md`
- API versioning (`/v1/...`) — defer until we have external clients
- Credentials file mode check on read — hardening; documented in `security.md`
- `key_id` UUID validation in Path — hardening; documented in `correctness.md`

## Aspect files

- [`correctness.md`](correctness.md) — contract, error-envelope, query-param bugs
- [`security.md`](security.md) — auth surface, credentials, input validation
- [`reliability.md`](reliability.md) — connection pooling, atomic writes, revoke-failure handling
- [`data-migration.md`](data-migration.md) — the 0003 migration change
- [`testing.md`](testing.md) — coverage notes
