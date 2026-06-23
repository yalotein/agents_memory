# Security

## S1 — `/magic-link` was unauthenticated and unrate-limited (deferred to existing middleware)

**Severity:** MEDIUM · **Confidence:** 85% · **File:** `app.py:272`

`POST /magic-link` accepted any email with no auth, no CAPTCHA, and no
per-email rate limit. An attacker could spam OTP mails to any address, using
the orchestrator as an open relay.

**Decision:** User elected to **defer to the in-process `rate_limit` middleware**
already wired in `app.py` (token-bucket + sliding-window + per-IP). The
existing middleware covers `/magic-link` without any new code. The upstream GoTrue
upstream also rate-limits at the auth layer.

**Follow-up if evidence of abuse surfaces:** add per-email limit + simple
proof-of-work (or hCaptcha).

## S2 — `am login --password` accepted silently ✅ FIXED

**Severity:** MEDIUM · **Confidence:** 95% · **File:** `cli.py`

Passwords on argv leak via:
- `ps` output (world-readable on Linux)
- shell history (bash, zsh both default to recording)
- /proc on Linux (argv visible to anyone who can read the process)

**Fix:** Keep the flag (tests and scripted use depend on it), but print a
stderr warning when it's used, nudging users to the `getpass` prompt.

## S3 — `_save_credentials` non-atomic write ✅ FIXED

**Severity:** LOW · **Confidence:** 90% · **File:** `cli.py`

A crash mid-`write_text` left a truncated credentials file — the next
`am login` would fail to parse it. Low risk (the user just re-runs login),
but trivial to fix.

**Fix:** Write to `credentials.json.tmp` with mode 0600, `fsync` (best-effort),
then `os.replace()` to the final path. `replace()` is atomic on POSIX and
preserves the source file's mode; the explicit `chmod` is belt-and-braces.

## S4 — RLS on `api_keys` (deferred)

**Severity:** LOW · **Confidence:** 60%

The current model enforces sub-scoping in application code — `mint_key`,
`list_keys`, `revoke_key` all filter by `sub = :sub`. A bug in any of the
three could leak another user's rows. Row-Level Security on `api_keys` would
make the DB itself enforce the invariant.

**Decision:** Defer. No external clients yet; the app-code scoping is small
enough to review by eye. Revisit when we have multi-tenant governance
or when a third consumer of `api_keys` lands.

## S5 — Credentials file mode check on read (deferred)

**Severity:** LOW · **Confidence:** 50%

`_load_credentials` doesn't check that the file is mode 0600. If a user
accidentally `chmod 644`s their home dir, the creds file becomes world-readable
without warning.

**Decision:** Defer. The write path already sets 0600 correctly; the read-path
check adds noise for a threat model (local attacker with read access to the
user's home) that we aren't otherwise defending against.

## S6 — Magic-link error responses leaked upstream details (no issue found)

**Severity:** INFORMATIONAL

The `_auth_error_response` helper renders GoTrue's error as
`{error: {message, status}}`. We don't pass through the raw GoTrue body —
good. `gotrue.magic_link`'s 4xx handling maps upstream status to 401 with a
generic message. No leak found.
