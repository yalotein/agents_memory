# Testing

## Coverage

- `test_keymint.py` — 9 tests, all passing. Covers: row-shape, agent_id
  fallback, revoke scoping, revoke-other-sub returns False, revoke-legacy
  returns False, list isolation by sub, list honors include_revoked, **per-user
  cap raises KeyLimitExceeded**, **cap counts only active keys**. (New tests
  added during this review.)
- `test_provision_key.py` — 15 tests, all passing. Covers: happy path, auth
  required, invalid token, list_keys, list_keys include_revoked, revoke
  success, revoke not-owned (404), magic-link success, magic-link failure,
  DSN unset (provision + list), DB integration end-to-end, **/provision-key
  409 on per-user cap hit**. (New test added during this review.)
- `test_cli_login.py` — 11 tests, all passing. Covers: credentials file shape
  (0600 mode, no SUPABASE_URL/ANON_KEY/"anon"), bearer propagation, prompt
  fallback, 401 envelope (updated during this review to tolerate the new
  --password warning prefix on stderr), logout revokes+removes, logout
  without creds → UNAUTHORIZED, logout idempotent even if revoke fails,
  keys list with bearer, include_revoked query param, revoke specific key-id,
  revoke --all lists then deletes.

## T1 — `am login` unlabeled-key cleanup has no happy-path test

**Severity:** LOW · **Confidence:** 75%

The `am login --host ...` flow re-provisions a labeled key and then tries to
revoke the unlabeled one. We test the success path implicitly (the
credentials file ends up with the new key_id), but don't test that the stderr
warning actually fires when the revoke fails.

**Decision:** Defer. The happy path works; the warning is low-risk cosmetic.
Add a test if a regression surfaces.

## T2 — No test for the `--password` argv warning

**Severity:** INFORMATIONAL

The new stderr warning fires when `--password` is passed on argv, but no
test asserts that it fires. Most tests pass `--password` for convenience;
they implicitly exercise the warning path. A dedicated test would pin the
behavior.

**Decision:** Defer. The warning is a UX nicety, not a contract.
