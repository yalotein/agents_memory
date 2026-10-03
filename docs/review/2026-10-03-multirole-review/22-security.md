# security — score 7.8

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

# Security review — agents_memory (branch `main` @ a859ed4 + working tree)

## Verdict

The authentication and isolation core of this product is genuinely strong, and the
gaps that remain are mostly deployment hygiene around that core plus one live,
external secret-exposure item that predates this review arc. Score: 7.8/10.

## What I verified directly

- Re-ran `python3 scripts/security/scan_secrets.py --tracked --fail-on-defaults`
  myself: exit 0, "OK: no known insecure default secrets found." The tracked tree
  is clean; `secrets.env` is git-ignored (`.gitignore:151`) with only the
  all-placeholder example tracked.
- Read every auth-bearing surface: `extensions/auth/apikey.py`,
  `principal.py`, `extensions/memory/server.py` (all 20 MCP tools),
  `extensions/custom_services/langchain_agent/app.py` (all 16 routes),
  `auth/jwt_verify.py`, `auth/gotrue.py`, `rate_limit.py`, `keymint.py`,
  `keyring.py`, `teams.py`, `scopes.py`, the 0005/0006 migrations, and the repo
  seam's owner-override paths.
- The full-history refs scan is documented at 73 findings with an unchanged
live-secret profile (OpenRouter key in 3 blobs, live JWTs in a plan doc); the
scan is too slow to re-run in-review, and two scout leads corroborate the count.

## Strengths

1. **One audited comparator, hashed at rest** (`extensions/auth/apikey.py:115-200`):
   `hmac.compare_digest` is the single comparison primitive for both fleets; keys
   are sha256-hashed (with a sound entropy rationale), verified fail-closed at
   five gates, and error reasons never echo the presented key.
2. **A single resolver with an explicit team-key split** (`app.py:154-235`):
   management routes reject shared-scope keys with 403; only `/agent` admits them;
   the optional Supabase-JWT plane fails closed with 503 (not a crash) when
   unprovisioned. Both planes resolve to one canonical Principal.
3. **DB-level backstops and audit** (`migrations/0005_team_shared_memory.sql:66-85`,
   `teams.py:115-127`): a trigger makes team keys unmintable without a membership
   row even for out-of-band inserts; the 0006 trigger writes exactly one audit row
   per membership mutation with the actor stamped via a transaction-local GUC.
4. **Honest network posture for the test fleet** (`docker-compose.test.yml:10-18`):
   loopback-bound publishes, no host Postgres/Redis, plaintext shared-secret keys
   explicitly scoped as a one-machine rig.
5. **CI as a security floor** (`.github/workflows/ci.yml`): tracked secret scan is
   a hard gate; the memory-gates job provisions a real Postgres so a cross-tenant
   leak fails red instead of skipping green; the history scan is advisory with its
   owner ruling recorded in-line.

## Findings (worst first)

**SEC-01 (High) — the orchestrator binds `0.0.0.0` by default on plaintext HTTP.**
`extensions/custom_services/langchain_agent/__main__.py:21` —
`DEFAULT_HOST = "0.0.0.0"`. This front door brokers `/login` passwords,
`/magic-link`, and `/provision-key` (which returns a **plaintext `sk_am_` key`).
The 2026-09-04 codespace review filed exactly this as High
(`docs/review/2026-09-04-codespace-review/security.md:118); the compose fleet was
loopback-hardened 2026-10-03, but this bind was never dispositioned. On any LAN,
every peer can brute-force login (no lockout; per-IP limiting is defeatable via
SEC-02) and, with one valid JWT or key, mint durable memory credentials. Fix is
~3 lines: default `127.0.0.1`, opt-in with a warning for network binds.

**SEC-02 (Medium) — XFF trusted unconditionally; IP-limiter table never evicts;
full table denies new clients forever.** `rate_limit.py:596-598` takes
`X-Forwarded-For` at face value with no trusted-proxy gate; `rate_limit.py:613-616`
returns False for any NEW IP once 10k entries exist, and entries are never
removed. Recorded owner-gated on 2026-10-03, but with the SEC-01 default bind the
exposure is larger than the record assumes: direct clients rotate spoofed XFF
values to bypass the 50 req/min per-IP layer, and 10k spoofed IPs permanently
429 every legitimate new client until restart. Fix: honor XFF only behind a
configured proxy, evict idle entries, evict-oldest at the cap.

**SEC-03 (Medium) — the 0005 trigger backstop message has drifted; the uniform-404
mapping is dead code and its test mocks a string the DB never raises.**
`app.py:392-395` matches `"shared-scope key requires membership"` / `"shared-scope
key tenant must be a team id"`, but the live trigger raises
`'shared-scope key rejected'` (`migrations/0005_team_shared_memory.sql:74,77`), and
`test_provision_key.py:632` builds its mock from the stale text (the migration test
at `test_migration_0005.py:62` has the right one). When the backstop fires — a
membership removed in the race window, an out-of-band insert — `/provision-key`
returns a 500 instead of the T2-promised indistinguishable 404, and the green test
proves nothing about reality. Fix: match one stable substring; source the message
from the migration file in the test.

**SEC-04 (Medium) — `gen_secrets.sh` writes the single source of truth for every
secret world-readable.** `scripts/gen_secrets.sh:36,86-88` (cp to `.bak`, sed to
temp, mv) never chmods; under a typical umask `secrets.env` and `secrets.env.bak`
land 0644 in the repo root with A2A keys, the fleet Postgres password, provider
keys, and both DSN passwords. The repo's own CLI
(`extensions/memory/cli.py:1002-1023`) already demonstrates the house standard:
atomic 0600. Fix: `umask 077` create + `chmod 600` target and backup.

**SEC-05 (Medium) — the login helper persists the access token and the long-lived
refresh token world-readable.** `scripts/supabase_login.py:168-175` uses plain
`open()` with no chmod and no atomic write for `~/.supabase_jwt` and the refresh
file — and this is the documented runtime login path. Mirror `_save_credentials`.

**SEC-06 (Low) — `GET /_internal/rate_limit_stats` is unauthenticated and returns
the first 10 per-IP limiter keys (real client IPs) plus breaker state**
(`rate_limit.py:663-666,631-634`). Recorded as known
(`docs/architecture/orchestrator.md:166`) but never closed; it answers on whatever
interface the app binds. Authenticate it or loopback-bind it.

**SEC-07 (Low) — the MCP choke point returns raw exception text to any
authenticated tenant** (`server.py:297`): driver errors can carry hostnames, role
names, or query fragments across the trust boundary. Log server-side; return a
stable code with a correlation id.

**SEC-08 (Low) — `gotrue.py` reports "backend not provisioned" as 500 where
`jwt_verify.py` reports the identical condition as 503** (`gotrue.py:29` vs
`jwt_verify.py:68`). On a Postgres-native deployment `/login` 500s with a
config-detail message instead of the clean 503 the auth plane defines.

**SEC-09 (Low) — the P0 boot-time preflight guard is never called.**
`scripts/security/preflight_secrets.py:10-11` says "Call this at process
startup…", but no entrypoint imports it. The protection is opt-in knowledge, not
behavior. Wire it into both `__main__` mains.

Items checked and **not** filed (to avoid re-litigating recorded decisions):
XFF-trust as a class (filed once as SEC-02 with the exhaustion path); the
unauthenticated internals as a class (filed once as SEC-06); the plaintext A2A
demo keys (explicitly scoped test rig, loopback-bound); remote GoTrue JWT
verification instead of local HS256 (documented trade-off — anon key only, gain
server-side revocation checks); the `sk_am_`-key-mints-siblings design (namespace-
scoped, capped at 10, list/revoke exists — noted in recommendations as rotation
hygiene); the env-key fallback on the MCP server (documented local/dev posture —
flagged in recommendations for hosted use).

## Rotate today / keep off localhost

**Rotate today:** the OpenRouter key reachable from three git-history blobs —
the one unchecked owner action since 2026-09-04
(`docs/issues/2026-09-04-git-history-secrets.md:29`); then refresh
`RAGFLOW_LLM_API_KEY` on every machine and confirm with a provider call. Treat
every value that was ever committed as compromised. The hosted-Supabase anon key
is publishable by design (no rotation needed); the leaked USER JWTs identify
expired sessions but rotate the sessions if any are still live.

**Never expose past loopback:** the orchestrator `:8009` (credential endpoints),
RAGFlow `:9380` (its bearer key grants the whole corpus), the RAGFlow MCP `:9382`,
the A2A fleet `:8010-8012` (already loopback-bound), and Postgres/Redis (already
unpublished). Nothing in the product fails closed when these are bound off-
loopback — the defaults simply follow — so the operator posture is the control.

## First move

Rotate the OpenRouter key (the only exposure that is live, external, and outside
the repo's control), and land the one-line bind default in the same sweep. The
remaining items are a single focused hygiene pass: permissions (two scripts),
one message string, one stats endpoint, one envelope string, one guard call.


## What this role would do first

Rotate the OpenRouter key at the provider (recommendation 1) — it is the one exposure that is live, external, and already outside the repo's control; the bind fix is one line and should land in the same sweep.

