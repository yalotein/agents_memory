# Security

**Verdict:** The repo-authored security engineering is genuinely good — arguably the strongest
dimension of this codebase — but it is undermined by one unfinished job: the git history still
carries a live provider API key and valid JWTs. **Score: 7/10.**

The working tree is clean: `python scripts/security/scan_secrets.py --tracked --fail-on-defaults`
returns rc=0, every committed secret found in the 2026-06-17 review has been removed from tracked
files (the hosted-project URL/publishable key/test JWT in `scripts/`, `.env.a2a`, and the
`supabase-project/` tree are all gone from this checkout), and the two upheld Criticals from that
review (`ragflow/conf/private.pem` with passphrase `Welcome`, and the MCP `paths` arbitrary
host-file read) are **fixed in the tree** — `private.pem` no longer exists, and the MCP server now
has opt-in, root-confined file reads (`_confine_file_path`) plus a uniform destructive-tool gate.
The auth seam (`extensions/custom_services/langchain_agent/auth/`), the shared API-key module
(`extensions/auth/apikey.py`), the key-minting path (`extensions/memory/keymint.py`), and the CI
hard-gates are real, tested, and well-designed. What holds the score back: (1) the P0b
history-scrub was **not completed** — a live 73-char OpenRouter key and valid JWTs remain reachable
from `HEAD`; (2) the production Pigsty Supabase still runs the **demo JWT secret**, which the
remote-verify auth model trusts completely; and (3) the orchestrator binds `0.0.0.0` over
plaintext HTTP while minting and returning API keys.

Scope note: per the review charter, `ragflow/` is assessed only at integration level; residual
vendored issues (ExeSQL, sandbox, crawler SSRF) are inherited upstream and covered by the June
review, not re-litigated here.

## Strengths

- **Single-source secrets model, actually enforced.** `secrets.env` is the one git-ignored file;
  `.gitignore:147-159` covers `secrets.env`, `secrets.*.env`, `secrets.env.bak`, `.env.a2a`,
  `.env.old`, `*.pem`, and the rendered `ragflow/conf/local.service_conf.yaml` (with
  `!secrets.env.example` kept tracked). `scripts/gen_secrets.sh` mints CSPRNG values only into
  still-placeholder slots, never echoes values, and backs up before overwriting. `SECRETS.md`
  documents the model accurately, including the rule that anything ever committed is compromised.
- **A canonical secret scanner with real design.** `scripts/security/scan_secrets.py` separates
  *curated known-default* sentinels (scope-limited, context-suppressed in comments/examples) from
  *live-secret shape* patterns (`sk-or-v1-`, `sk-`, `sb_*`, JWTs) that are flagged everywhere
  including the vendored tree (lines 89-246, 311-461). It is consumed three ways — CI gate
  (`.github/workflows/ci.yml:38`), boot preflight (`preflight_secrets.py`), and history
  verification (`--refs`) — and has its own test suite (`tests/security/test_scan_secrets.py`)
  plus fixtures.
- **Auth seam is fail-closed and holds minimal trust material.** `auth/jwt_verify.py:80-130`
  verifies tokens *remotely* via `GET {SUPABASE_URL}/auth/v1/user` — the app never holds
  `JWT_SECRET` or a service-role key. Missing token → 401 with no network call; GoTrue non-200 →
  401; GoTrue unreachable → 502; resolved user without `sub` or wrong `aud` → 401. Bounded
  timeouts (`_TIMEOUT = httpx.Timeout(10.0, connect=5.0)`), no token echo, clean error envelope.
  `auth/provisioning.py:1-12` explicitly refuses the service-role write path rather than smuggling
  one in.
- **API keys done right.** `extensions/auth/apikey.py` uses `hmac.compare_digest` (one audited
  comparator for both fleets, `apikey.py:115-126`), sha256-hashed at-rest keys (`hash_key`,
  justified for high-entropy material at `apikey.py:129-136`), 32-byte CSPRNG key bodies
  (`generate_key`, `apikey.py:139-149`), fail-closed verification with stable reason codes
  (`verify_key`, `apikey.py:152-199`). `keymint.py` is the *only* INSERT path, scopes revokes and
  lists by the owner's `sub`, caps active keys at 10 per user (`keymint.py:29`), and caps listings
  at 500 rows.
- **SQL is parameterized and schema-pinned.** Every query I read in repo-authored code
  (`extensions/memory/repo.py`, `keymint.py`) uses bound parameters via SQLAlchemy `text()`;
  f-strings appear only around the constant schema name. The memory store runs under a two-role
  model — `am_migrate` (DDL) vs `am_app` (DML-only, `search_path=agents_memory`) — with
  schema-qualified tables and CI hard-gates that must go red on a seeded cross-tenant leak
  (`.github/workflows/ci.yml:48-53`, `scripts/ci/run_memory_gates.sh`).
- **The June review's MCP Criticals are fixed in-tree (vendored local mods, documented).**
  `ragflow/mcp/server/server.py:89-108` confines `paths` reads to an opt-in allowlisted root
  (`RAGFLOW_MCP_ENABLE_FILE_READ` + `RAGFLOW_MCP_FILE_ROOT`), symlink-resolved, disabled entirely
  in host mode. Lines 120-147 gate all 10 destructive tools behind *both* an env flag and a
  per-tool confirm token, enforced by a static AST auditor (`scripts/security/scan_destructive_mcp_tools.py`)
  so future tools can't forget the gate.
- **A2A auth upgraded from the June "prefix check only" finding.** `demo_agent/main.py:251-283`
  now does per-caller constant-time comparison against configured keys, rejects unknown callers
  whenever any key or ACL is configured ("strict mode"), and enforces the `can_be_called_by` ACL
  (`caller_allowed`, lines 274-283). The legacy `startswith("sk_a2a_")` fallback survives only as a
  zero-config demo path that is unreachable once configuration exists.
- **Local credential hygiene.** `extensions/memory/cli.py:322-342` writes
  `~/.config/agents_memory/credentials.json` with `chmod 0600`; `supabase_login.py` brokers login
  through the backend and stores tokens under the home directory, reading config from env only —
  the hardcoded hosted-project URL, publishable key, and test JWT called out in June are gone.
- **No secrets in CI.** The `memory-gates` job uses explicitly throwaway Postgres credentials
  (`.github/workflows/ci.yml:69-79`); the compose job uses dummy keys for interpolation only.

## Findings

### 1. Critical — Git history still contains a live OpenRouter API key and valid JWTs (P0b unfinished)

**Evidence:** `python scripts/security/scan_secrets.py --refs HEAD` reports **65 findings** across
blobs reachable from `HEAD`, including:

- `live.openrouter.api_key` (a full 73-char `sk-or-v1-…` key) in three blobs:
  `9bfc5d4182e7:ragflow/docker/service_conf.yaml.template`,
  `1b9ac072f5a6:ragflow/test/compare_timeout_behavior.py`,
  `168ac00f7ae3:ragflow/test/test_embedding_api.py`
- `live.jwt.token` — two complete three-segment JWTs in
  `e7d64e4042ae:docs/plans/REAL_TESTING_SUMMARY.md:115,173`
- committed `sk_a2a_*` keys (`.env.a2a:12`, `config/test_agents.yaml`, `docker-compose.test.yml`,
  `scripts/interactive_test.py`) and the old `service_conf.yaml` default literals.

The working tree is clean and `supabase-project/.env.old` / `private.pem` no longer appear even in
history, but the scrub clearly stopped partway: the OpenRouter key is a **live, spendable provider
credential** and must be rotated at OpenRouter regardless of what happens to the repo. The
scanner supports `--refs` precisely to verify this (`scan_secrets.py:31-32`); nobody has run it to
green. Note the `--tracked` CI gate (ci.yml:38) cannot catch this — history is out of its scope by
design.

### 2. High — Production Pigsty Supabase runs the demo JWT secret, and the remote-verify design trusts it fully

**Evidence:** `docs/SUPABASE_PIGSTY_INTEGRATION.md:146-148` states the Pigsty stack "currently
uses the **demo** anon key (`iss: supabase-demo`) and a demo `JWT_SECRET` server-side."

The entire auth seam's security reduces to GoTrue's signature check (`jwt_verify.py:93-106`). If
the Pigsty `JWT_SECRET` is the public Supabase demo default, **anyone can forge an `authenticated`
JWT that `verify_token` accepts**, gaining a `sub` and therefore a tenant — the orchestrator's
only trust root. The doc itself flags this as "rotate before anything beyond local/testing," but
the repo presents this stack as the deployed backing store. Compounding: the orchestrator reaches
it over **plain HTTP** — `SUPABASE_URL=http://127.0.0.1:8000` (doc line 26) or
`http://89.167.105.66:8000` (doc line 27, a public host IP written into the doc) — so user
passwords posted to `/login`, minted access/refresh tokens, and the anon key all traverse the
network unencrypted. The anon key is correctly treated as non-secret (`SECRETS.md:66-67`), but
the *user tokens and passwords* are not.

### 3. High — Orchestrator binds `0.0.0.0` on plaintext HTTP while brokering logins and minting API keys

**Evidence:** `extensions/custom_services/langchain_agent/__main__.py:21` —
`DEFAULT_HOST = "0.0.0.0"`. `create_app()` serves `POST /login` and `POST /magic-link`
(`app.py:234-290`) and `POST /provision-key`, which returns a **plaintext `sk_am_` key** in the
JSON body (`app.py:322-327`) — one Bearer token (any valid user JWT) away from minting durable
memory credentials. On any non-loopback host this exposes credential endpoints to the whole
network with no TLS. The only mitigation is in-process per-IP rate limiting
(`rate_limit.py:439-441`, 10 rps / 100 rpm global), which is per-worker, coarse for login brute
force, and offers no account lockout.

### 4. Medium — No TLS anywhere in the repo-owned transport path

**Evidence:** every documented endpoint is `http://`: orchestrator `:8009` (`__main__.py:21`),
RAGFlow `:9380`, MCP `:9382` (`scripts/start_all.sh:47-50`), Pigsty Kong `:8000`
(`SUPABASE_PIGSTY_INTEGRATION.md:26-27`). Defensible for a self-hosted loopback dev loop, but
nothing in code or config *fails closed* when these are bound off-loopback — the defaults simply
follow. Combined with Finding 3, key material and passwords are exposed in transit. The `/login`
response also forwards the full GoTrue session including `refresh_token`
(`app.py:384-396`, `gotrue.py:97-104`); over plaintext that is a long-lived credential on the wire.

### 5. Medium — `keymint.mint_key` trusts caller-supplied `tenant`/`user` at the seam

**Evidence:** `keymint.py:36-93` inserts whatever `tenant`/`user` it is handed; the HTTP seam
calls it with `tenant=sub, user=sub` (`app.py:300-310`) so the privilege boundary is currently
sound. But the function is exported, takes identity as free parameters, and nothing in the module
asserts `tenant == user == sub`. The whole cross-tenant isolation invariant of the memory store
(`repo.py:13-17`) funnels through this one call site; an assertion (or deriving `tenant`/`user`
from `sub` inside `mint_key`) would make the invariant structural instead of conventional. Today:
not exploitable; flagged as the seam most likely to break silently under future "multi-tenant"
refactors.

### 6. Low — A2A demo fleet: plaintext keys in config, `0.0.0.0` publishes, known-invalid Postgres DDL

**Evidence:** per-caller keys are compared as plaintext from env/config
(`demo_agent/main.py:151-176`, `apikey.py:8-12` — acknowledged in the docstring). Acceptable for a
test fleet fed by git-ignored `secrets.env`, but the fleet's compose file publishes
`8010-8012`, Postgres `5433` (`POSTGRES_PASSWORD: postgres`), and Redis `6380` on all interfaces
via short `ports:` syntax (`docker-compose.test.yml:27,71,115,166,185`), and
`extensions/testing/demo_agent/sql/init.sql` uses MySQL-style inline `INDEX` clauses that fail on
Postgres (known drift, `component-status.md:61-64`). None of this is production surface — it is
called out so nobody promotes the compose file as a deployment template.

### 7. Low — `scripts/init-db.sql` creates ungranted, un-RLS'd tables in `public`; reference-only

**Evidence:** `scripts/init-db.sql:28-119` creates six tables (including `document_vectors` with
full content) in `public` with no RLS and only commented-out grants (lines 165-169). The header
honestly states it is a reference schema not auto-mounted (lines 10-17), and the real memory
schema lives in the two-role `agents_memory` migrations — so this is hygiene, not exposure. If
anyone ever mounts it into the demo Postgres alongside the test fleet, its tables sit next to the
fleet DB with default permissions.

### 8. Low — Memory MCP server auth model on stdio; silent env-key fallback

**Evidence:** `extensions/memory/server.py:282` (and siblings) resolve the key as
`api_key or os.environ.get(API_KEY_ENV)` — a key exported in the environment is used silently,
never announced, and there is no way to run the server *without* an env key accidentally applying.
On stdio the transport itself is the trust boundary (local process), so this is mostly ergonomic,
but the fallback means a shared shell profile key can authenticate sessions the user didn't
intend. A log line at startup naming the key *source* (arg vs env) would close the ambiguity.

## Recommendations

Prioritized, each tied to a finding:

1. **(Critical, do first)** Rotate the OpenRouter key at the provider — it is live and was
   committed. Then either finish the P0b history scrub (BFG/git-filter-repo) or make an explicit,
   documented decision to keep history and rely solely on rotation; add
   `python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults` to CI so the scrub
   can't silently regress. The tooling already exists — it just isn't gated.
2. **(High)** Rotate the Pigsty Supabase `JWT_SECRET` and re-issue anon/service keys before any
   non-local use; fail orchestrator startup when `SUPABASE_URL` is non-loopback **and** the
   resolved key validates against the known demo issuer (or at minimum warn loudly). Put Kong
   behind TLS (or an internal network) so `/login` passwords and GoTrue sessions are not cleartext.
3. **(High)** Change `DEFAULT_HOST` in `__main__.py:21` to `127.0.0.1` with an explicit
   `AGENT_HOST` override; document that exposing `:8009` requires a TLS-terminating reverse proxy.
   Add a per-route stricter limiter for `/login`, `/magic-link`, `/refresh` (e.g. 5/min/IP) with
   the in-process limiter kept as backstop.
4. **(Medium)** Make `mint_key` derive `tenant`/`user` from `sub` internally (or assert equality)
   so the isolation invariant can't be violated by a future call site; keep the parameters only on
   the admin CLI path if genuinely needed.
5. **(Medium)** Bind the A2A test fleet and its Postgres/Redis to `127.0.0.1:` in
   `docker-compose.test.yml` (or drop the host publishes — the tests can reach services over the
   compose network), and fix or delete the invalid `demo_agent/sql/init.sql`.
6. **(Low)** Log the API-key *source* (per-call arg vs `AGENTS_MEMORY_API_KEY` env) at memory
   server startup; delete or RLS-guard `init-db.sql` if it is ever auto-mounted.
7. **(Process)** Keep the June-review discipline: every new vendored RAGFlow local mod that
   touches auth, file access, or destructive ops should come with a scanner/gate in
   `scripts/security/`, as `scan_destructive_mcp_tools.py` did. That pattern — static auditor +
   CI gate — is the strongest thing in this repo and should be the template.

## Summary

- **Working-tree secret hygiene is excellent and verified**: the tracked-file scan passes
  (rc=0), the secrets.env single-file model is real and enforced, and every committed secret from
  the June review is gone from tracked files. The scanner/preflight/CI-gate toolchain is genuinely
  well engineered.
- **The blocking issue is history, not the tree**: a live OpenRouter key and valid JWTs remain
  reachable from `HEAD` (65 `--refs` findings) — rotate the key and either scrub or CI-gate
  history. The June Criticals (`private.pem`, MCP arbitrary file read) are fixed in-tree.
- **The auth architecture is sound and minimal-trust**: remote GoTrue verification (no JWT
  secret held), constant-time hashed API keys, single mint path with per-sub scoping and caps,
  parameterized schema-pinned SQL, two-role DB model with red-on-leak CI gates.
- **Deployment posture lags the code**: Pigsty runs the demo JWT secret that the whole trust
  model depends on; the orchestrator binds `0.0.0.0` on plaintext HTTP while brokering logins and
  minting keys; nothing fails closed when these leave loopback.
- **Notable residual lows**: A2A demo fleet publishes plaintext-key services on all interfaces,
  `init-db.sql` is an ungranted `public`-schema reference, and the memory server's silent env-key
  fallback deserves a startup log line.
