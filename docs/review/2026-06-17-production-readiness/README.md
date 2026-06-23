# Production-Readiness Code Review — 2026-06-17

Full-scope review of `agents_memory` (`new-update`), including the vendored RAGFlow v0.21.1 and the
self-hosted Supabase stack. Driven by the plan in
[`docs/plans/2026-06-17-production-readiness-code-review.md`](../../plans/2026-06-17-production-readiness-code-review.md).

> **Bottom line:** the platform is **not production-ready**. The dominant problem is **security** —
> the repo ships live, forgeable, and committed secrets (an RSA private key with a known passphrase,
> a Postgres superuser password, a non-expired JWT, token-signing secrets, forgeable Supabase keys),
> plus an arbitrary-host-file-read via an MCP tool. Separately, the custom hardening modules and test
> suites **cannot run as checked in** (absent imports, no package wiring), so existing "tests pass"
> signals are illusory. None of this blocks local experimentation, but **every secret here must be
> rotated and history-scrubbed before any shared/exposed deployment.**

## Findings at a glance

**78 findings** (as filed): **3 Critical · 28 High · 32 Medium · 15 Low**.

| Aspect | Findings | Highlights |
|--------|:--------:|-----------|
| [security.md](security.md) | 30 (3C/14H/12M/1L) | committed private key, MCP arbitrary file read, forgeable Supabase keys, ungated deletes, SQL/RCE/SSRF exec surface |
| [correctness.md](correctness.md) | 17 (10H/5M/2L) | test suites & hardening modules can't import/run; cache `invalidate_pattern` flushes everything; invalid Postgres DDL breaks the test stack |
| [reliability-ops.md](reliability-ops.md) | 11 (1H/7M/3L) | unbounded tracer/lock memory leaks; Redis errors swallowed; non-reproducible image tags; unsafe `stop_all.sh` |
| [maintainability.md](maintainability.md) | 6 (1H/2M/3L) | `langchain_agent` not an importable package; tracing/error/skills wiring is dead code |
| [doc-config.md](doc-config.md) | 9 (1H/5M/3L) | hardcoded a previous developer's machine-specific paths paths; `init-db.sql` claims auto-run but is mounted nowhere; test↔prod PostgREST major mismatch |
| [dependencies.md](dependencies.md) | 5 (2M/3L) | single PyPI mirror; ancient `anthropic` pin; stale RAGFlow pins; Apache-2.0 attribution |
| [structure-and-style.md](structure-and-style.md) † | 40 (14H/17M/9L) | **addendum** — repo not an importable package; misfiled A2A server; name collisions; no tooling baseline; **test Docker image can't build**; + a tiered, critique-hardened target layout |

† **Structure & style** was added as a dedicated later pass. Its 40 findings overlap with
maintainability/doc-config (hardcoded paths, the `.env.a2a` key, committed creds) and are **not** summed
into the 78 above — that file is the holistic structural verdict + the fix plan.

*(The supply-chain "single PyPI mirror" item was filed by the security reviewer but reclassified to
[dependencies.md](dependencies.md) on verification, so security shows 30 here vs. 31 in the raw data.)*

```
By dimension:  security 31 ████████████████  correctness 17 █████████
               reliability 11 █████            doc-config 9 ████
               maintainability 6 ███            dependencies 4 ██
```

## Methodology

- **Phase B — review:** 11 reviewers fanned out across subsystem × dimension, plus dedicated agents
  for committed-secret scanning, the RAGFlow code-exec/SSRF surface, Supabase config hardening, and
  the dependency/CVE audit. Every finding cites `file:line` evidence.
- **Phase C — adversarial verification:** all 31 High/Critical findings were each re-checked by **2
  independent skeptics** (refute-by-default; lenses = "is it real?" and "is it reachable?"). **All 31
  survived** (confirmed ≥ refuted, 0 refutations). The pass also **adjusted severities**: it upheld 2
  of 3 Criticals, downgraded the A2A prefix-auth Critical→Medium (it lives only in the demo/test
  agent today), and reclassified a few High items (e.g. the PyPI-mirror to dependencies/Medium).
- **Total:** 73 agents, ~5M tokens, 461 tool calls, ~22 min.
- **Exposure assumption:** deployment exposure was unconfirmed, so reachable surfaces were treated
  worst-case and committed secrets flagged High+ / private keys Critical (see Open Questions).

Medium/Low findings carry the reviewer's rating (not independently re-verified) and should be
sanity-checked before acting.

## The 2 confirmed Criticals

1. **RSA private key with hardcoded passphrase `Welcome`** (`ragflow/conf/private.pem`) — decrypts every
   user login password; passphrase is in source and publicly known (vendored). → [security.md #1](security.md)
2. **MCP `paths` arg = unrestricted host file read** (`ragflow/mcp/server/server.py:1419`) — a reachable
   MCP caller reads any host file (incl. the secrets config). → [security.md #2](security.md)

## Recommended remediation order

1. **Secrets: rotate + purge from git history, gitignore, env-source.** Covers the 2 Criticals and
   most security Highs — `private.pem`/`public.pem`, `service_conf.yaml` `secret_key`, Supabase
   `.env.old` (`POSTGRES_PASSWORD`) + demo keys + default `JWT_SECRET`, the committed live JWT, and
   the hosted-Supabase publishable key. Treat all as compromised. *(Confirm with the owner whether
   these are live before history rewrite — see Open Questions.)*
2. **Lock down the MCP surface:** confine/disable the `paths` upload; apply `ALLOW_DESTRUCTIVE_TOOLS`
   + confirm-token uniformly to every delete/rm tool; set Starlette `debug=False`.
3. **Supabase hardening:** regenerate `JWT_SECRET` + keys, set `FUNCTIONS_VERIFY_JWT=true`, bind the
   pooler/analytics/MinIO ports to loopback, rotate dashboard/encryption keys; add a preflight that
   refuses to start on default secrets.
4. **Exec surface (if you intend to enable RAGFlow sandbox/tools):** authenticate the sandbox `/run`,
   run inner containers `--network none`, make ExeSQL read-only, replace `code_exec`'s `eval()` with
   `json.loads`. (All gated on whether these are reachable in your deployment.)
5. **Make the code runnable & honest:** fix the import-path/package wiring and missing fixtures so the
   test suites actually run; fix `demo_agent/sql/init.sql` (invalid Postgres DDL) so the test stack
   boots; fix `invalidate_pattern` and the in-process "distributed" rate limiter (or correct the docs).
6. **Portability & config:** de-hardcode a previous developer's machine-specific paths paths and the 8008↔8009 port, env-source
   cache/limit config, and either mount or re-document `scripts/init-db.sql`.

## Open questions (answers may re-rank severity)

- **Are the committed `.pem`/`.env.old`/JWT/keys live?** If yes, rotation + history scrub is urgent
  and precedes everything. If they're throwaway, the criticals drop but the *pattern* must still change.
- **What is actually exposed in the target deployment** (which ports are public; is RAGFlow `host`
  mode or the sandbox enabled)? This decides whether the exec surface is Critical or N/A.
- **Is `new-update` the integration target**, or should fixes land on
  `copilot/reorganize-repository-structure`?

## Status

Phases B–D complete (review → verify → report). **Phase E (applying fixes) is not started** and
requires your go-ahead. See the plan's execution log.

➡ A dependency-sequenced remediation roadmap derived from these findings lives at
**[`docs/plans/2026-06-17-fix-and-improve-roadmap.md`](../../plans/2026-06-17-fix-and-improve-roadmap.md)**
(phases P0–P6, acceptance-gated).
