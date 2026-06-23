# Reliability

## R1 — `_db_engine` had no `pool_recycle` ✅ FIXED

**Severity:** MEDIUM · **Confidence:** 80% · **File:** `app.py`

Long-running agents with idle DB connections get silently dropped by NAT /
load balancers / the external auth gateway. Without `pool_recycle`, SQLAlchemy
reuses those dead sockets; the next query hangs or errors out with a confusing
"server closed the connection unexpectedly".

**Fix:** `pool_recycle=1800` (30 min). Combined with `pool_pre_ping=True`
(already set), SQLAlchemy now pings each connection before use and recycles
anything older than 30 min.

## R2 — Revoke failures silently swallowed in `am login` + `am logout` ✅ FIXED

**Severity:** MEDIUM · **Confidence:** 90% · **File:** `cli.py`

The unlabeled-key cleanup in `am login` (when re-provisioning with a host
label) and `am logout` both had bare `except Exception: pass`. When the
server-side revoke failed (network blip, server down, key already gone), the
CLI printed "Logged in." / "Logged out." as if everything had worked. The user
never knew they had an orphaned active key sitting on the server.

**Fix:** Print a stderr warning with the exception type and a remediation
hint (`am keys revoke --key-id <id>` for the login path; manual retry via
`am login` then `am keys revoke` for logout). The primary flow still succeeds
— we don't block login/logout on a failed cleanup.

## R3 — Migration UPDATE was redundant ✅ FIXED

**Severity:** INFORMATIONAL · **Confidence:** 95% · **File:**
`0003_apikey_identity.sql`

The migration added `tenant_origin text NOT NULL DEFAULT 'legacy'` (PG11+
fast-default — already backfills existing rows in the `ALTER TABLE` itself),
then ran `UPDATE ... SET tenant_origin = 'legacy' WHERE tenant_origin IS NULL`.
The UPDATE was a no-op because `IS NULL` never matched.

**Fix:** Drop the UPDATE; add a comment explaining why the backfill is
unnecessary. Saves a table scan on every apply.
