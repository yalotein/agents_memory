# Security Findings

Part of the [2026-06-17 production-readiness review](README.md). 30 security findings
(3 Critical as filed → **2 upheld Critical** after verification, 14 High, 12 Medium, 1 Low).
The supply-chain "single PyPI mirror" item lives in [`dependencies.md`](dependencies.md).

Each finding was confirmed by reading the code; High/Critical ones additionally passed two
adversarial verifiers. Severity is the finder's rating with `→ verified: X` where verification changed it.

> **Cross-cutting theme — committed secrets.** The biggest security problem is not any single bug but
> that the repo **ships real, live, and forgeable secrets in version control**: a private key, a
> Postgres password, a non-expired JWT, signing secrets, and forgeable Supabase keys. Treat every
> value listed here as **compromised** and rotate it; removal must include a git-history scrub.

---

## Critical

### 1. RSA private key with hardcoded passphrase `Welcome` (login-password decryption)
`ragflow/conf/private.pem` (used by `ragflow/api/utils/crypt.py:38-39,53-55`) — **upheld Critical**
- **What:** A committed `BEGIN RSA PRIVATE KEY` (DES-EDE3-CBC encrypted) whose passphrase is the string literal `"Welcome"` in `crypt.py`. The DES encryption protects nothing. This is RAGFlow's login keypair — the frontend RSA-encrypts the user password with `public.pem`, the backend decrypts with `private.pem`.
- **Impact:** Anyone with the repo can recover the cleartext key and **decrypt every login password** sent to a deployment shipping this key. It's vendored from upstream, so the passphrase is publicly known.
- **Fix:** Generate a fresh keypair per deployment at provisioning, load the passphrase from a secret, remove `conf/*.pem` from VCS + `.gitignore` + history scrub, and rotate (treat as compromised).

### 2. MCP `paths` argument = unrestricted host file read
`ragflow/mcp/server/server.py:1419-1426` (dispatch 2706-2713 / 2916-2922) — **upheld Critical**
- **What:** The locally-added `ragflow_upload_documents` (and `web_upload_documents_json`) accept a caller/LLM-controlled `paths: list[str]` and, in self-host mode, `read_bytes()` **any** host path — no allowlist, no base-dir confinement, no `ALLOW_DESTRUCTIVE_TOOLS` gate.
- **Impact:** A reachable MCP caller can read arbitrary host files (`/etc/passwd`, `conf/service_conf.yaml` with its signing secret + DB/MinIO/ES passwords, SSH keys) by uploading then downloading them. Direct secret exfiltration.
- **Fix:** Confine `paths` to a configured root (`resolve()` + `is_relative_to`), reject symlinks, gate behind an explicit opt-in env flag, and disable `paths` entirely in `host` mode. Prefer `files_base64`.

### 3. A2A auth is a static `sk_a2a_` prefix check
`extensions/testing/demo_agent/main.py:315` — filed Critical, **→ verified: Medium** (it currently exists only in the *demo/test* agent and exposure is unconfirmed; treat as High the moment this pattern is copied into a real agent)
- **What:** `/a2a/call` authenticates with `if not key.startswith("sk_a2a_"): 401`. No per-caller verification; `X-Caller-Agent` is attacker-controlled and never bound to the key. Any string `sk_a2a_*` authenticates against every agent and can impersonate any caller.
- **Impact:** If the A2A port is reachable, full auth bypass + agent impersonation + unauthorized action invocation. This is the pattern real agents are meant to copy.
- **Fix:** Constant-time compare the presented key against the *specific* caller's configured `api_key` (looked up by `X-Caller-Agent`); reject unknown callers and prefix-only keys.

---

## High

### 4. Most destructive MCP tools bypass the `ALLOW_DESTRUCTIVE_TOOLS` gate
`ragflow/mcp/server/server.py:2759-2772, 2902-3086`
- The gate covers only 4 SDK delete tools. `web_rm_kb`, `web_rm_documents`, `web_delete_chunks`, `web_rm_dialog`, `web_delete_annotation` delete **immediately** with no flag and no confirm token. An LLM/caller can irreversibly delete KBs/docs/chunks even when the operator thinks destructive ops are disabled.
- **Fix:** Apply the gate + confirm-token uniformly to every delete/rm tool; centralize so new tools can't forget it.

### 5. ExeSQL runs agent-supplied SQL verbatim (no read-only enforcement)
`ragflow/agent/tools/exesql.py:95-249`
- Splits the agent string on `;` and executes every statement (DROP/DELETE/UPDATE included) with stored DB creds. The only guard refuses the literal name `rag_flow` — any other DB is fully writable. Prompt-injected query content reaches the SQL string.
- **Fix:** Open read-only transactions / reject non-`SELECT`/`WITH` statements; use a least-privilege per-config DB user.

### 6. Sandbox executor-manager runs `privileged: true` with the host Docker socket
`ragflow/sandbox/docker-compose.yml:7-12`, `ragflow/docker/docker-compose-base.yml:103-108`
- gVisor (`runsc`) isolates the *inner* leaf containers, but the broker that exposes the unauthenticated `POST /run` (port 9385, 5/s rate-limit, no auth) runs privileged with `/var/run/docker.sock` mounted (and `runtime: runc` in standalone). Reaching 9385 ⇒ control of the host Docker daemon ⇒ host takeover, outside gVisor.
- **Fix:** Authenticate `/run` (token/mTLS), bind 9385 to the internal network only, and proxy `docker.sock` through a restricted socket-proxy.

### 7. `private.pem`'s sibling — pinned token-signing `secret_key` committed
`ragflow/conf/service_conf.yaml:8` — `secret_key: '<redacted-known-ragflow-default>'`
- Signs RAGFlow user auth tokens; committed in git. Anyone with the repo can **forge session tokens** for any deployment shipping this config. Same file pins MySQL/MinIO/ES/Redis default passwords.
- **Fix:** Move `secret_key` + all service passwords to env/secret store; commit only placeholders; rotate.

### 8. `supabase-project/.env.old` commits a real Postgres password + demo JWT secrets
`supabase-project/.env.old:6-16` (introduced in `de79aad`)
- `reset.sh` does `mv .env .env.old`, so `.env.old` is a **snapshot of a formerly-live `.env`**, not a template — and `.gitignore` only ignores `.env`, not `.env.old`. It carries `POSTGRES_PASSWORD=<redacted-former-env-old-password>` (the superuser password used by *every* privileged role) plus the well-known Supabase demo `JWT_SECRET`/`ANON_KEY`/`SERVICE_ROLE_KEY`.
- **Impact:** Repo/history readers obtain the DB superuser password; if the pooler port is reachable (finding 11), that's full DB compromise. The demo keys allow minting a `service_role` JWT that bypasses all RLS.
- **Fix:** `git rm --cached` it, gitignore `*.env.old`, history-scrub, rotate everything; make `reset.sh` back up to a gitignored path.

### 9. Default `JWT_SECRET` makes the committed ANON/SERVICE_ROLE keys forgeable
`supabase-project/.env.example:7-9` and `.env.old:7-9`
- `JWT_SECRET` is the literal Supabase default in both files; the shipped ANON/SERVICE_ROLE keys are the public `supabase-demo` tokens signed by it. Verifiers cryptographically confirmed both tokens validate against the default secret. If Kong (`:8000/:8443`) is reachable, anyone forges a `service_role` JWT and bypasses all RLS.
- **Fix:** Generate a fresh `JWT_SECRET` and regenerate keys (`utils/generate-keys.sh`) before any non-local deploy; never commit real keys; fail startup on default values.

### 10. `FUNCTIONS_VERIFY_JWT=false` exposes all Edge Functions unauthenticated
`.env.example:112`, `docker-compose.yml:345`, `volumes/api/kong.yml:188-197`
- Default `false`, and the Kong `functions-v1` route has only the `cors` plugin (no key-auth/acl). `/functions/v1/*` runs for fully unauthenticated callers, and functions get `SUPABASE_SERVICE_ROLE_KEY` + `SUPABASE_DB_URL` injected. (Only demo functions ship today, so impact is latent until a privileged function is added.)
- **Fix:** Default `VERIFY_JWT=true`, opt specific functions out; or add key-auth+acl to the route.

### 11. Analytics (`:4000`) and Supavisor pooler (`:5432/:6543`) published on all interfaces, bypassing Kong
`supabase-project/docker-compose.yml:357-358, 493-497`
- Compose short `ports:` syntax binds `0.0.0.0`. Logflare `:4000` is exposed with no Kong auth; the Postgres pooler `:5432/:6543` is exposed and accepts the (leaked) `supabase_admin`/`POSTGRES_PASSWORD`. On a non-isolated host = direct network path to full DB access.
- **Fix:** Bind operational/data ports to `127.0.0.1` (or drop host publish), firewall, expose only Kong HTTP/HTTPS.

### 12. Live signed test JWT committed (valid until 2026-07-05)
`scripts/setup_provisioning.py:19`
- A complete HS256 JWT (`sub=test-user-001`, `role=authenticated`, `exp=1783234880`) is hardcoded. **Currently valid** as of the review date — any repo reader can act as that authenticated user against the referenced project.
- **Fix:** Load from env, rotate the project JWT secret to revoke, purge from history.

### 13. Hosted-Supabase project URL + publishable key committed (and used instead of the local stack)
`scripts/setup_provisioning.py:15-16`, `scripts/supabase_login.py:14-15`
- Both scripts hardcode `https://<redacted-hosted-supabase-project>.supabase.co` + a real `sb_publishable_…` key (also referenced in `docs/plans/QUICK_START.md`). This is **both** a security exposure (live cloud project identified, anon access granted, account-linked) **and** a correctness bug (they target the cloud, not the self-hosted stack on `:8000`, so local provisioning verification is meaningless).
- **Fix:** Read URL/key from env (default to local), delete the literals, rotate the publishable key.

### 14. ACL in `test_agents.yaml` is never enforced
`config/test_agents.yaml:44-56`
- The `can_call`/`can_be_called_by` ACL is read by **no** running code (`demo_agent` ignores the `acl` block; only a unit-test fixture references it). Every prefix-authenticated caller can invoke any action — the documented access control is illusory.
- **Fix:** Enforce in `/a2a/call` (403 on disallowed caller/callee), or remove the block so it doesn't misrepresent policy.

### 15. Plaintext shared A2A keys committed across config/env/tests
`config/test_agents.yaml:17,29,41`, `.env.a2a:12`, `docker-compose.test.yml:32,68,104`, `tests/test_real_a2a.py:30-34`
- The only credential the (prefix) auth relies on is committed in plaintext in five places, including `.env.a2a` which describes itself as the live A2A config.
- **Fix:** Env-inject per-agent random secrets; never commit; validate by exact match; gitignore `.env.a2a`.

> Findings 12 & 13 overlap with the `secret-scan` agent's `committed-live-jwt` / `hosted-supabase-creds` — same root cause, consolidated here.

---

## Medium

- **Starlette `debug=True`** (`ragflow/mcp/server/server.py:3258`) — unhandled MCP errors leak full tracebacks/host paths; compounds the arbitrary-file-read. → set `debug=False` for non-local.
- **`service_conf.yaml` dev secret + default DB passwords** (`:8,15,23,30,34,40`) — known `secret_key` enables session-token forgery; default infiniflow/MinIO/ES passwords allow datastore access if exposed. (Same root as finding 7.) → override from env before deploy.
- **Crawler SSRF** (`ragflow/agent/tools/crawler.py:40-68`) — single pre-resolve `is_private_ip` check; no redirect re-validation (TOCTOU/redirect to `169.254.169.254`/loopback), no IPv6/allowlist, DNS-rebinding-prone. → re-validate each hop, block metadata/reserved ranges, allowlist hosts.
- **`code_exec` eval()s sandbox stdout in the trusted process** (`ragflow/agent/tools/code_exec.py:170`) — `rt = eval(stdout)` runs in the privileged RAGFlow API process — a sandbox-escape primitive. → use `json.loads`/`ast.literal_eval`, emit JSON from the runner.
- **Sandbox containers lack `--network none`** (`ragflow/sandbox/executor_manager/core/container.py:82-121`) — inner containers join the bridge network ⇒ SSRF/exfil to internal services/metadata. → add `--network none` (or egress allowlist).
- **Default dashboard creds + default encryption keys** (`.env.example:10-14,122-123`) — `DASHBOARD_PASSWORD`, `VAULT_ENC_KEY`, `PG_META_CRYPTO_KEY`, `SECRET_KEY_BASE`, Logflare tokens shipped as deploy defaults; Studio (full DB admin UI) reachable with public default basic-auth. → force-generate at provisioning, fail on defaults, restrict dashboard to VPN/loopback.
- **Realtime `DB_ENC_KEY` hardcoded** to `<redacted-known-supabase-realtime-default>` (`docker-compose.yml:231`) — globally-known key encrypts realtime secrets; not rotatable via `.env`. → move to a generated env var.
- **MinIO root creds hardcoded** in the S3 overlay (`docker-compose.s3.yml:9-11,71-72`) — `supa-storage`/`secret1234`, console/API published on all interfaces. → parameterize via `.env`, bind to loopback.
- **`user_provisioning` RLS has no `authenticated` policy** (`scripts/create_provisioning_table.sql:15-23`) — comment promises user read access; with RLS on and no SELECT policy, authenticated reads return empty (silent feature breakage), not an exposure. → add a scoped `FOR SELECT TO authenticated USING (sub = auth.jwt()->>'sub')` policy or fix the comment.
- **`interactive_test.py` / `setup_provisioning.py` committed keys** (`scripts/interactive_test.py:50-54`, `setup_provisioning.py:15-19`) — more committed A2A/Supabase keys & the test JWT (same roots as 12/13/15). → env-source, rotate.
- **Predictable A2A keys normalize a weak scheme** (`.env.a2a:13`, etc.) — dev placeholders, but flow straight into the prefix-only auth and would be live if shipped. → treat `sk_a2a_*` as non-secret examples; require secret-store injection.

---

## Low

- **Sandbox AST denylist is bypassable** (`ragflow/sandbox/executor_manager/services/security.py:28-152`) — name-based denylist (no analysis at all for Node.js) is cosmetic; the real boundary is gVisor + read-only + no-network. Low because the container controls remain — but don't advertise the AST check as a security layer, and do add `--network none`.
