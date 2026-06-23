# Fix & Improve Roadmap — agents_memory (`new-update`)

| | |
|---|---|
| **Date started** | 2026-06-17 |
| **Owner** | Delivery DRI + Security DRI + Release DRI (assign named people before P0 starts) + Claude dynamic workflows |
| **Status** | `Executed` (2026-06-21, Claude dynamic workflows) — P0·P1·P2·P3·P5 + ruff **done & committed locally** (`new-update`, not pushed); P0b history scrub done locally (owner runs the force-push). **Remaining owner items:** force-push + stale-branch deletion, OpenRouter-key rotation, P4 (exposure-gated), P6 (plan-only), `crypt.py` keypair env-sourcing |
| **Source** | [code review](../review/2026-06-17-production-readiness/README.md) (78 findings) + [structure-and-style](../review/2026-06-17-production-readiness/structure-and-style.md) (40) + [roadmap plan review](../review/2026-06-21-roadmap-plan-review/README.md) |
| **Related** | [review plan](2026-06-17-production-readiness-code-review.md) · [architecture](../architecture/README.md) · [dev-team roadmap update](2026-06-21-update-roadmap-for-dev-team.md) |

Turns the 118 verified review findings into one dependency-ordered, **acceptance-criterion-gated**
roadmap. Built with a dynamic workflow (7 workstream planners → sequencer → 2 adversarial critics),
then revised for a professional development team after a 2026-06-21 subagent plan review. This file
is the durable execution record and the handoff artifact for later Claude dynamic workflows.

## Goal & scope

Make `agents_memory` safe to share, then safe to deploy, and finally runnable/maintainable — across
security, correctness, reliability, packaging/style, and targeted improvements.

- **In scope:** our code (`extensions/`, `scripts/`, `tests/`, `config/`, compose files) + the documented
  LOCAL RAGFlow mods (`mcp/server/server.py`, `api/frontend.py`, `conf/service_conf.yaml`, timeout files)
  + Supabase *config/secrets/ports* (not upstream service code) + git history.
- **Out of scope:** upstream RAGFlow/Supabase internals; building the absent orchestrator core
  (`ragflow/langchain_agent/`) — we plan *around* it and never stub it to satisfy tests.

## Guiding principles

1. **Smallest change that meets an objective acceptance criterion.** Every task has a "done when".
2. **Security first, and treat committed secrets as compromised** — rotate + history-scrub, not just delete.
3. **Rotation strictly precedes history rewrite.** Packaging precedes test fixes. Ruff auto-fix comes
   *after* import rewrites (so it doesn't churn them).
4. **Don't touch vendored code** beyond the documented local mods.
5. **Phase = milestone, not necessarily one PR.** Use the PR/runbook boundaries below and track
   execution in this file.
6. **Evidence before sign-off.** Every task must attach command output or a review artifact proving
   its "Done when" condition.
7. **No new secrets in docs.** Use redacted labels in this roadmap; put exact secret scanner patterns
   in the single scanner source created by `sec-secret-sentinel-source`.

## Professional execution model

This roadmap is intended for a real dev team using Claude dynamic workflows later. Treat each phase
as a milestone with one or more PRs plus explicit review gates.

### Required roles

| Role | Owns |
|------|------|
| Delivery DRI | phase sequencing, issue/PR slicing, execution log hygiene, final phase readiness |
| Security DRI | P0/P0b/P3/P4 gates, secret scanner, rotation checklist, destructive-tool review |
| Release DRI | branch/ref disposition, force-push approvals, rollback readiness, CI/release gates |
| Infra DRI | Supabase/RAGFlow compose changes, port exposure, live-container rotation handoff |
| QA DRI | pytest/compose evidence, skip-vs-pass discipline, e2e evidence review |
| Docs DRI | architecture status updates and operator runbooks in the same PR as behavior changes |

### Decision log

| Decision | DRI | Due | Default if unanswered | Blocks |
|----------|-----|-----|-----------------------|--------|
| Are committed secrets live? | Security DRI | before P0 starts | treat as compromised | P0/P0b urgency and rotation scope |
| `crypt.py` local-mod approval | Security DRI | before P0 exit | P0 blocked for shared/deployed targets | P0 |
| P0b ref disposition | Release DRI | before P0b starts | scrub target branch and archive/delete every other leaking retained ref | P0b |
| Integration target branch | Delivery DRI | before P1 starts | `new-update` remains target | P1+ |
| Runtime exposure matrix | Infra DRI | before P3/P4 scheduling | uncertain surfaces count as exposed | P3/P4 |
| Vendored RAGFlow security exception | Security DRI + Release DRI | before any P4 code patch | do config/network disablement only | P4 |

### PR and runbook boundaries

| Work package | Type | Scope |
|--------------|------|-------|
| P0-A | PR | gitignore, untrack, examples, scanner source, no runtime behavior change |
| P0-B | PR | RAGFlow key/service config env-source + preflight |
| P0-C | PR | Supabase defaults, internal secrets, ports, MinIO, preflight |
| P0-D | PR | A2A key injection and examples |
| P0b | Release runbook | history rewrite, remote ref disposition, protected force-push, rollback |
| P1 | PR series | packaging/tooling foundation; keep path rename separate from pyproject if review load is high |
| P2 | PR series | runnable test collection, compose build, correctness defects |
| P3 | PR series | minimum runtime deployment hardening |
| P4 | PR or upstream patch series | per-surface RAGFlow exec lockdown only after exposure and vendored-exception gates |
| P5 | PR series | reliability/ops, CI, attribution, style conventions |
| P6 | Plan-only | deferred contracts for absent core |

### Dynamic workflow handoff contract

For each work package, start a Claude dynamic workflow with:

1. **Planner:** expands the package into bite-sized checklist steps in this file, with exact files,
   commands, expected output, rollback notes, and docs touched.
2. **Implementer(s):** work on disjoint file scopes; no worker edits another worker's owned files
   without coordination in the execution log.
3. **Verifier:** reruns the package evidence commands and checks no unrelated vendored churn landed.
4. **Adversarial reviewer:** reviews the package against the relevant source findings and this
   roadmap's hard dependency rules.
5. **Delivery DRI:** merges evidence into the execution log and marks only completed tasks checked.

### Parallel lanes and conflict map

| Lane | Primary phases | File ownership / conflict notes |
|------|----------------|---------------------------------|
| Security | P0-B, P0-D, P0b, P3 MCP/A2A | owns scanner/preflight and security tests; coordinates with Infra on compose/env files |
| Infra | P0-C, P3 Supabase, P4 exposure | owns `supabase-project/`, compose files, port exposure, live-rotation checklist |
| Packaging/QA | P1, P2, CI pieces of P5 | owns `pyproject.toml`, pytest config, test collection, compose build gates |
| Runtime hardening | P2 correctness, P3 MCP/A2A | owns minimal runtime fixes after P1 importability exists |
| Docs/release | all phases | owns architecture docs, NOTICE/CONTRIBUTING, release/runbook evidence |

### Phase exit evidence

| Phase | Required sign-off evidence |
|-------|----------------------------|
| P0 | Security + Release DRI approval; scanner/preflight output; rotation checklist updated |
| P0b | Release DRI approval; ref topology audit; backup ref/mirror proof; restore command recorded; post-rewrite scan |
| P1 | Packaging reviewer approval; editable install evidence; import smoke; ruff starts and reports actionable output |
| P2 | QA approval; scoped collect-only; targeted pass/skip evidence; compose config/build evidence |
| P3 | Security approval; runtime hardening tests; compose config proof; docs-sync proof |
| P4 | Security + Infra approval; per-surface exposure evidence; vendored exception or upstream path recorded |
| P5 | CI evidence; reliability tests; attribution/docs proof |
| P6 | docs-only readiness proof; no implementation of absent core unless code lands |

## Phase overview

| Phase | Theme | Tasks | Gate |
|------|-------|:----:|------|
| **P0** | Emergency secret containment (rotate + env-source + gitignore + preflight) | 14 | **before any push/share** |
| **P0b** | Git-history scrub + remote-ref disposition | 5 | P0 done + Release DRI sign-off |
| **P1** | Packaging & tooling foundation | 6 | unblocks tests/lint |
| **P2** | Make-it-run: test collection, Docker build, correctness defects | 12 | P1 done |
| **P3** | Minimum runtime deployment hardening (MCP/RAGFlow local mods + Supabase config + A2A auth) | 12 | P0/P0b done; **mandatory before any shared or network-exposed runtime** |
| **P4** | **Per-surface exposure-gated** RAGFlow exec-surface lockdown | 7 | per-surface exposure matrix + vendored exception |
| **P5** | Reliability/ops + CI floor + honest conventions | 13 | after P1/P2; P3 before deploy CI is trusted |
| **P6** | Tier-2 / deferred (plan-only) | 3 | Tier-1 done + core lands |

**Do first:** `sec-preflight-tooling` — install `git-filter-repo` and take a backup mirror clone
*before touching anything*; nothing in P0/P0b is safe without it.

**Critical path:** `sec-preflight-tooling → sec-secret-sentinel-source → sec-untrack-files →
sec-rotate-* → sec-startup-preflight → sec-ref-topology-audit → sec-history-scrub →
pkg-rename-custom-services → pkg-init-files → pkg-pyproject → pytest-collect-vector-benchmark →
pytest-demo-agent-unknown-action → invalidate-pattern-real-match → imp-ci-workflow`.

---

## P0 — Emergency secret containment

> Stop shipping live/forgeable secrets in the working tree; refuse to boot on defaults. **Lands before
> any push/share and before P0b.** P0 makes the repo safer to share; it does **not** make a runtime
> safe to expose. P3 is the minimum deploy gate.

Minimum P0 evidence:

```bash
python scripts/security/scan_secrets.py --tracked --fail-on-defaults
python scripts/security/preflight_secrets.py --env-file "$FRESH_ENV_FILE"
git ls-files | rg '(^|/)(private|public)\.pem$|(^|/)\.env(\.old|\.a2a)$' || true
```

Expected: scanner/preflight fail on known defaults in a controlled negative test, pass on fresh
values, and no private env/key files are tracked. Exact sentinel patterns live in the scanner source,
not in this roadmap.

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| sec-preflight-tooling | Install `git-filter-repo`; mirror-clone backup; seed checklist | S/low | `git filter-repo --version` ok + `/tmp/agents_memory-backup.git` exists |
| sec-secret-sentinel-source | Create one scanner source used by P0 preflight, P0b pre-scrub, and CI; use redacted labels in docs | M/low | `scripts/security/scan_secrets.py --tracked --fail-on-defaults` exists, has tests/fixtures, and no secret literals are added to this plan |
| sec-gitignore | Add ignore rules for all secret-bearing paths (keep `*.example`) | S/low | `git check-ignore` lists the 3 secret files; `.env.example` stays tracked |
| sec-untrack-files | `git rm --cached` private/public.pem, `.env.old`, `.env.a2a`; add `.env.a2a.example` | S/low | `git ls-files` shows none of them |
| sec-rotate-ragflow-keypair | Fresh per-deploy RSA keypair; passphrase from env; `ragflow/api/utils/crypt.py` is a required local-mod security exception | M/med | no `conf/*.pem` tracked; code reads passphrase from env; current hard-coded passphrase is absent; regen command in checklist |
| sec-rotate-ragflow-serviceconf | `secret_key` + DB/MinIO/ES/Redis passwords → env; placeholders only | M/med | scanner finds no `<RAGFLOW_SERVICE_CONF_DEFAULTS>` in `conf/`; service config template documents required env vars |
| sec-rotate-provisioning-jwt-and-host | Env-source the live JWT + hosted-Supabase URL/key out of scripts | M/med | scanner finds no hosted-project URL/key/JWT sentinels in `scripts/` or historical runbooks |
| sec-rotate-a2a-keys | Remove plaintext `sk_a2a_*` from config/compose/tests; env-inject | M/med | grep for `sk_a2a_*_(test\|dev)` outside `*.example` → empty |
| sec-supabase-default-keys | Force JWT_SECRET/ANON/SERVICE_ROLE regen; fix `reset.sh` backup target | M/med | scanner finds no `<SUPABASE_DEFAULT_JWT_SECRET>` or demo JWT keys in `.env.example`; `reset.sh` no longer writes `.env.old` |
| sb-env-example-placeholders | Replace forgeable demo ANON/SERVICE_ROLE keys with placeholders | S/low | no `^(ANON\|SERVICE_ROLE)_KEY=eyJ` in `.env.example` |
| sb-db-enc-key-to-env | Realtime `DB_ENC_KEY` → generated env var | S/low | no `<SUPABASE_REALTIME_DB_ENC_KEY_DEFAULT>` in compose |
| sb-minio-loopback-and-creds | Parameterize MinIO root creds; bind 9000/9001 to loopback | S/low | scanner finds no `<MINIO_DEFAULTS>`; no `0.0.0.0` MinIO publish |
| sb-rotate-dashboard-internal-secrets | Generate/env-source Supabase dashboard password and internal encryption/signing/token defaults | M/med | scanner rejects known Supabase dashboard/internal defaults; `.env.example` has placeholders/generation notes only |
| sec-startup-preflight | One preflight entrypoint refuses to boot on default secrets using `sec-secret-sentinel-source` | M/low | preflight exits nonzero on fixture default env, exits 0 on fresh fixture env |

**[critic] Dropped from P0:** `sec-pypi-mirror-fallback` — the lockfile is sha256-pinned (integrity already
enforced) and editing the vendored index buys ~no containment value; handled in P5 (`imp-pypi-fallback`).

---

## P0b — Git-history scrub + force-push  ⚠ owner sign-off required

> Do not execute from stale branch assumptions. Verify ref topology immediately before rewriting.
> Local inspection on 2026-06-21 showed shared roots and an extra remote feature branch, so stale
> root-count assumptions are unsafe.

Minimum P0b evidence:

```bash
git for-each-ref --format='%(refname:short) %(objectname) %(subject)' refs/heads refs/remotes refs/tags
for r in $(git for-each-ref --format='%(refname:short)' refs/heads refs/remotes refs/tags); do
  printf '%s ' "$r"; git rev-list --max-parents=0 "$r";
done
python scripts/security/scan_secrets.py --refs "$RETAINED_REF_LIST"
```

Use `--force-with-lease`, never plain force. Record restore commands in this file before pushing.

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| sec-ref-topology-audit | Enumerate every local/remote head and tag, group by root commit, and include `feature/english-translation-and-project-structure` if present | S/high | execution log records each ref, root, disposition, and reviewer approval |
| sec-pre-scrub-gate | Run the scanner on the cleaned working tree before rewriting | S/low | no unrotated sentinel can be frozen into the rewritten target tree |
| sec-remote-ref-disposition | Decide scrub/delete/quarantine for every secret-bearing remote ref | M/high | every retained ref is assigned and approved by Release DRI; deleted/archived refs are listed |
| sec-history-scrub | `filter-repo` the in-scope ref set; force-push with lease; verify | L/high | rewritten retained refs carry no secret blob/sentinel; backup retained; restore commands recorded |
| sb-scrub-env-old | Ensure `.env.old` purged from the rewritten retained history | M/med | `git log <retained-refs> --oneline -- supabase-project/.env.old` → empty |

---

## P1 — Packaging & tooling foundation (unblocks tests + lint)

> The load-bearing fix. DoD: `pip install -e .[dev]` works, `python -c "import
> extensions.custom_services.langchain_agent.unified_cache"` works, `ruff check .` runs, no
> a previous developer's machine-specific paths in executable scripts/tests, and pytest collection is scoped away from vendored
> live-network tests.

Minimum P1 evidence:

```bash
python -m pip install -e '.[dev]'
python -c "import extensions.custom_services.langchain_agent.unified_cache"
ruff check .
pytest --collect-only tests extensions/testing
```

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| pkg-rename-custom-services | `git mv extensions/custom-services → custom_services` | S/med | no `extensions/custom-services` ref outside docs |
| pkg-init-files | Add the `__init__.py` set (incl. **`extensions/a2a/__init__.py`** — needed for P2 importorskip [critic]) | S/low | all target `__init__.py` exist |
| pkg-pyproject | Root `pyproject.toml` (PEP621 + setuptools find + `[tool.ruff]` + `[tool.pytest.ini_options]`); deps limited to grep-confirmed imports; pytest `testpaths=["tests","extensions/testing"]`, `norecursedirs=["ragflow","supabase-project"]`, `asyncio_mode=auto`, and e2e marker | M/low | editable install + import smoke + `ruff check .` + scoped collect-only all run |
| tool-dehardcode-runtime-paths | `REPO_ROOT` via `git rev-parse`; env-configurable conda/ragflow dir; remove executable a previous developer's machine-specific paths and 8008 assumptions from start/stop scripts, `tests/test_real_a2a.py`, `ragflow/configure_timeout.sh`, and active tests | M/med | `rg 'a previous developer's machine-specific paths|8008' scripts tests extensions/testing ragflow/configure_timeout.sh` has only historical docs/expected fixtures; `bash -n` ok |
| tool-env-config-cache-ratelimit | Single env-overridable Redis URL + tunables; **+ unset-env regression check** [critic] | M/med | `CACHE_REDIS_URL` override works **and** unset → original default preserved |
| docs-sync-packaging | Update architecture/docs for package rename, runtime paths, and pytest scope | S/low | `component-status.md`, `repository-layout.md`, `agent-services.md`, and `testing-and-development.md` reflect the new paths/scope |

---

## P2 — Make-it-run (test collection, Docker build, correctness defects)

> DoD: scoped collection has zero errors; targeted tests pass or **skip** for absent core via real
> skip mechanics, not comments or stubs; compose config/build succeeds through the available Compose
> command; named correctness bugs are fixed minimally.

Minimum P2 evidence:

```bash
pytest --collect-only tests extensions/testing
pytest -q tests extensions/testing -m "not e2e"
COMPOSE="${COMPOSE:-docker compose}"; $COMPOSE version || COMPOSE=docker-compose
$COMPOSE -f docker-compose.test.yml config
$COMPOSE -f docker-compose.test.yml build agent-alpha
```

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| dockerfile-build-break | Fix `COPY` paths vs repo-root build context; drop/align the now-redundant `:ro` source mount; document `docker compose`/`docker-compose` fallback | S/low | `$COMPOSE -f docker-compose.test.yml config` and `$COMPOSE -f docker-compose.test.yml build agent-alpha` exit 0 |
| init-sql-postgres | MySQL inline `INDEX` → `CREATE INDEX IF NOT EXISTS` | S/low | fresh `postgres` init shows no `syntax error … INDEX` |
| pytest-collect-vector-benchmark | Repoint **only** `unified_cache` imports (lines 414/462/550/658); mark `vector_cache_v2`-dependent fixtures/tests with `pytest.importorskip` or explicit skip for absent core; add `benchmark_runner` fixture and `pytest-asyncio` config | M/med | collect-only clean; `unified_cache` tests PASS; `vector_cache_v2` tests SKIP with explicit reason |
| pytest-collect-a2a-integration | Top-level `importorskip('extensions.a2a.server')` (no stubs); needs `a2a/__init__.py` | S/low | suite SKIPs cleanly, zero ERROR |
| pytest-demo-agent-unknown-action | Add a runtime test against the live demo implementation at `extensions/testing/demo_agent/main.py` | S/low | `POST /a2a/call action=does_not_exist` → HTTP 400, body `status="failed"` |
| invalidate-pattern-real-match | Real namespace+pattern matching (stop full flush) | M/med | unit test: pattern invalidates matched keys only, returns count |
| memory-cache-lru-or-rename | True LRU (`OrderedDict.move_to_end`) or rename policy | S/low | LRU unit test passes |
| l3-stub-default-off | `l3_enabled=False` by default (L3 is a no-op) | S/low | default config → `self.l3 is None` |
| rate-limiter-docstring-truth | Correct the "distributed/Redis" docstring to in-process reality | S/low | no `分布式限流支持`; per-process caveat present |
| auto-commit-porcelain-parse | Parse fixed-width `XY` status, not `line.strip()` | M/low | unit test on mixed porcelain lines yields correct paths/buckets |
| rel-init-db-mount-or-doc | Mount `scripts/init-db.sql` **or** fix its "auto-run" comment | S/low | comment matches reality, or it's mounted |
| rel-image-pinning | Pin `redis:7-alpine`/`pgvector:pg16`; align test/prod PostgREST major | S/low | no floating tags in compose; PostgREST majors match or divergence documented |

---

## P3 — Minimum runtime deployment hardening

> MCP/RAGFlow local mods + Supabase config + the A2A auth enforcement. **P3 is mandatory before any
> shared, network-exposed, or production-like runtime.** P0/P0b are shareability gates; P3 is the
> minimum deployment gate. DoD: the Critical file-read and ungated-delete holes are closed at both
> read sites; data ports loopback-bound; functions JWT-verified; A2A auth is per-caller.

Minimum P3 evidence:

```bash
pytest -q tests extensions/testing -m "not e2e"
$COMPOSE -f supabase-project/docker-compose.yml config
python scripts/security/scan_destructive_mcp_tools.py
```

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| mcp-paths-confine | Allowlist-root confinement + opt-in env flag + host-mode disable — **cover BOTH read sites: `read_bytes()` :1425 AND `p.open('rb')` :1042** [critic] | M/med | every path-read preceded by confinement; `/etc/passwd` upload rejected |
| mcp-destructive-gate-uniform | `ALLOW_DESTRUCTIVE_TOOLS` + confirm-token on **all** delete/rm incl. `web_*` | M/low | registry/static test enumerates all delete/rm/destructive tools and proves flag+confirm are required |
| mcp-starlette-debug-env | `debug` from env, default False | S/low | no `debug=True` |
| mcp-web-timeouts | `timeout=` on all `requests.*` | S/low | scanner finds no timeout-less call |
| mcp-hostmode-none-guard | None-safe `experimental` access | S/low | host-mode with `experimental=None` raises 401, not AttributeError |
| sb-bind-data-ports-loopback | Bind analytics :4000 + pooler :5432/:6543 to 127.0.0.1 | S/low | no `0.0.0.0` publish of data ports; compose config parses |
| sb-functions-verify-jwt-default | `FUNCTIONS_VERIFY_JWT=true` default | S/med | `.env.example` has `=true`, no `=false` |
| sb-provisioning-rls-policy | **[critic moved P2→P3]** Add `FOR SELECT TO authenticated` policy (or fix comment) | S/low | policy references `auth.jwt()->>'sub'` |
| sb-hardening-checklist | Repo-specific hardening checklist in README | S/low | references generate-keys/verify-jwt/loopback/preflight |
| imp-a2a-auth-acl | **[critic pulled P5→P3]** harden the live demo implementation (`extensions/testing/demo_agent/main.py`) with per-caller `hmac.compare_digest` + ACL enforcement | M/med | no prefix-only auth; 401-unknown/401-wrongkey/403-acl/200-ok tests pass against live demo endpoint |
| imp-a2a-skills-single-source | One `/a2a/skills` source (wire or retire — **keep `a2a/__init__.py`** [critic]); drift-guard test | M/med | exactly one source; subset test passes; if real `extensions/a2a/server.py` lands, component-status flips |
| docs-sync-runtime-hardening | Update architecture docs for MCP/A2A/Supabase hardening | S/low | `multi-agent-a2a.md`, `supabase-stack.md`, and `ragflow-capability-layer.md` reflect P3 behavior |

---

## P4 — Exposure-gated RAGFlow exec-surface lockdown

> Schedule or defer **per surface**, not wholesale. Each surface is skipped only when that exact
> feature is absent/disabled/unregistered and the execution log records probe evidence. Uncertainty
> defaults to fixing or disabling. Any code patch under vendored RAGFlow internals requires a
> vendored-security exception.

Minimum P4 exposure matrix:

| Surface | Present in checkout | Enabled by config | Reachable in target runtime | Probe/evidence | Action |
|---------|---------------------|-------------------|-----------------------------|----------------|--------|
| sandbox `/run` | | | | | fix / disable / skip |
| ExeSQL | | | | | fix / disable / skip |
| crawler | | | | | fix / disable / skip |
| `code_exec` | | | | | fix / disable / skip |

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| exec-exposure-matrix | Fill the per-surface exposure matrix with probes and target-runtime evidence | S/high | each P4 task has fix/disable/skip disposition approved by Security + Infra DRI |
| exec-vendored-security-exception | Approve and document any RAGFlow internal code patch before editing vendored surfaces | S/high | touched files listed; `ragflow-capability-layer.md` updated; upstream issue/patch path recorded; NOTICE impact checked |
| exec-sandbox-run-auth | Authenticate `/run` (token/compare_digest) + bind 9385 internal-only | L/high | `/run` without token → 401; no `0.0.0.0:9385` |
| exec-sandbox-network-none | `--network none` on leaf containers | S/med | `--network none` in built argv |
| exec-exesql-readonly | Reject non-`SELECT`/`WITH` before connecting | M/med | `DROP TABLE` raises pre-connect |
| exec-crawler-redirect-revalidate | Re-validate SSRF on each redirect hop + block metadata/reserved | M/med | 302→`169.254.169.254` blocked |
| exec-code-exec-no-eval | `eval(stdout)` → `json.loads`/`literal_eval` | S/med | no bare `eval(` in `code_exec.py` |

---

## P5 — Reliability/ops + CI floor + honest conventions

> Forward-looking improvements + the reliability fixes (the reliability workstream timed out in the
> workflow; these are reconstructed from [reliability-ops.md](../review/2026-06-17-production-readiness/reliability-ops.md)).
> **[critic] order: ruff broad auto-fix here (after P2 import rewrites); enable tracing only after the
> tracer-leak fix.**

Minimum P5 evidence:

```bash
python -m pip install -e '.[dev]'
ruff check .
pytest --collect-only tests extensions/testing
pytest -q tests extensions/testing -m "not e2e"
$COMPOSE -f docker-compose.test.yml config
$COMPOSE -f docker-compose.test.yml build agent-alpha
python scripts/security/scan_secrets.py --tracked --fail-on-defaults
```

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| rel-tracer-context-leak | Self-cleaning/bounded `Tracer._context` (**prereq for observability** [critic]) | M/med | leak test: N decorated calls don't grow `_context` unbounded |
| rel-cache-locks-leak | Bound/weakref `_locks` map | M/med | high-cardinality test doesn't grow `_locks` unbounded |
| rel-redis-error-visibility | Log + metric + reset connection on Redis errors (optional breaker) | M/med | injected Redis error logs/raises, not silent miss |
| rel-tracing-export-or-doc | Structured-log export, or correct the OTel-claim docstring | S/low | finished spans emitted, or docstring honest |
| rel-demo-memory-doc | Document demo memory as ephemeral (or back with wired Redis/PG) | S/low | docstring/README states ephemerality |
| rel-dead-code | Remove dead `ErrorHandlerMiddleware`; decide wire-vs-mark for unwired helpers | S/low | dead path removed; status documented |
| imp-ruff-mechanical-cleanup | Run broad safe ruff auto-fix/format after P2 import rewrites, as its own reviewable change | S/low | `ruff check .` passes or remaining findings are explicitly documented |
| imp-module-loggers | Replace library-body `print()` with module loggers in importable hardening modules only | S/low | no bare `print(` in `extensions/custom_services/langchain_agent/*.py`; CLI/test/demo output remains allowed |
| imp-ci-workflow | Minimal CI with install, ruff, scoped collect-only, non-e2e pytest, secret scan, and compose config/build | M/low | `.github/workflows/ci.yml` parses and runs the minimum P5 evidence commands |
| imp-notice-attribution | `NOTICE` crediting RAGFlow v0.21.1 + stating modifications (Apache-2.0 §4(b)) | S/low | `NOTICE` exists, mentions RAGFlow + modifications |
| imp-bilingual-policy | One-line bilingual policy in CONTRIBUTING (consolidate doc-only tasks [critic]) | S/low | policy documented; AGENTS.md references it |
| imp-bump-anthropic-pipaudit | Run pip-audit; **recommend** anthropic bump (don't edit vendored pins) | M/low | results in dependencies.md; vendored `pyproject.toml` unchanged |
| imp-pypi-fallback | CI uses public PyPI; document env-based mirror fallback (absorbs dropped P0 task) | S/low | no `tuna` in CI; fallback documented |

---

## P6 — Tier-2 / deferred (plan-only, do NOT execute now)

| ID | Task | E/R | Done when |
|----|------|:--:|-----------|
| imp-orchestrator-contract | `docs/architecture/orchestrator-readiness.md` naming required symbols (`supabase_memory`, `ragflow_mcp`, `create_app`) + the importorskip flips | S/low | doc exists + references importorskip |
| imp-app-factory-observability-contract | Document how `create_app` must wire tracing/error/rate-limit when the orchestrator core exists; do not create stubs now | S/low | contract references `rel-tracer-context-leak`; no absent-core implementation added |
| imp-tier2-rename-move | Record the `langchain_agent→agent_hardening` rename + `demo_agent→extensions/a2a/agent` move as gated decisions | S/low | repo-layout doc has a "Tier-2 / deferred" subsection with preconditions |

---

## Hard dependency rules (must not be violated)

1. **Rotation (P0) before history scrub (P0b).** You can't scrub then rotate — the rewrite finalizes the tree.
2. **P0b topology audit before history rewrite.** Do not rely on this file's branch list; enumerate refs at execution time.
3. **P0/P0b before sharing; P3 before runtime exposure.** P0/P0b do not make a deployment safe by themselves.
4. **Packaging (P1) before every P2 import rewrite + the P2 importorskip target.**
5. **Ruff config in P1; ruff broad auto-fix in P5** (after P2's import edits) — else they fight.
6. **`service_conf.yaml` is edited once** (owned by `sec-rotate-ragflow-serviceconf`).
7. **No absent-core stubs.** `imp-app-factory-observability-contract` stays docs-only until the orchestrator core lands.
8. **Frozen dependency installs until mirror fallback lands.** No `uv lock`, package bump, or vendored dependency edit before `imp-pypi-fallback` without explicit Release DRI approval and fresh dependency verification.
9. **Running-infra rotation is out-of-repo:** rotated `service_conf`/Supabase passwords must also change in the live MySQL/MinIO/ES/Redis/Postgres containers and the hosted Supabase project — config edits here don't revoke live creds.

## Open questions (block / re-rank work — owner decisions)

1. **Are the committed secrets live?** If yes, P0+P0b are urgent and `imp-a2a-auth-acl` (P3) matters more.
2. **P0b ref disposition:** after the live topology audit, which refs are scrubbed, deleted, archived, or quarantined?
3. **Per-surface deployment exposure:** for sandbox `/run`, ExeSQL, crawler, and `code_exec`, which are present, enabled, and reachable in the target runtime?
4. **`crypt.py` allowlist:** may we add `ragflow/api/utils/crypt.py` to the local-mods allowlist to env-source the keypair passphrase? If not, P0 remains blocked for shared/deployed targets.
5. **Integration target branch:** is `new-update` the branch to fix, or `copilot/reorganize-repository-structure`?
6. **DRI assignment:** who are the named Delivery, Security, Release, Infra, QA, and Docs DRIs for execution?

## Execution log

- **2026-06-17** — Roadmap generated via dynamic workflow (7 workstream planners → sequencer → 2 critics;
  10 agents, ~1.05M tokens). `ws-reliability` timed out (transient 524) → its tasks reconstructed from
  reliability-ops.md and slotted into P2/P5. Critics returned `needs-adjustment` and their corrections are
  folded in (scrub-scope fix, dual mcp-paths read sites, A2A-auth pulled to P3, provisioning-RLS to P3,
  PyPI-mirror dropped from P0, runtime test for unknown-action, unset-env regression check, task folding).
  **Status: Planned — awaiting owner sign-off on P0/P0b + the open questions before execution.**
- **2026-06-21** — Revised for professional dev-team execution after
  [roadmap plan review](../review/2026-06-21-roadmap-plan-review/README.md): added DRI roles,
  decision log, PR/runbook boundaries, dynamic workflow handoff contract, phase exit evidence, P3 as
  the minimum deployment gate, live P0b ref-topology audit, per-surface P4 exposure matrix, scoped
  pytest/Compose evidence, docs-sync tasks, and scanner-source requirements. **Status remains
  Planned — implementation has not started.**

## Execution (2026-06-21, Claude dynamic workflows)

> Live execution by Claude dynamic workflows on `new-update`. Local commits only — **nothing pushed**;
> no remote refs touched. Decision-log defaults applied where owner input was unavailable.

### Preflight — DONE
- `git-filter-repo` 2.47.0 installed; backup mirror at `/tmp/agents_memory-backup.git`.
- **Ref topology (audit, not rewrite):** `new-update` is a **single orphan commit** (root = HEAD =
  `de79aad`) with no shared history with `main`. Deep secret-bearing history lives on *other* remote
  branches: `origin/feature/a2a-integration`, `origin/feature/english-translation-and-project-structure`
  (shared root `6791505`), `origin/sync-ragflow-agent-content`, `origin/copilot/reorganize-repository-structure`.
  This is the P0b input — **rewrite/force-push deferred to Release DRI**.

### P0 — Emergency secret containment — DONE (repo-side)
Workflow `p0-secret-containment` (7 agents) + `p0-adjust` (5 agents) + 1 finalizer. Evidence:
`scripts/security/scan_secrets.py --tracked --fail-on-defaults` → **rc=0**; `pytest tests/security/`
→ **26 passed**; preflight refuses `insecure.env`, passes `fresh.env`.
- **Done:** scanner source + preflight (`scripts/security/`, `tests/security/`); root `.gitignore`
  + untrack of `.env.a2a`, `ragflow/conf/{private,public}.pem`, `supabase-project/.env.old`;
  RAGFlow `service_conf.yaml` secrets → `CHANGEME` placeholders + `SERVICE_CONF_ENV.md`; Supabase
  `.env.example`/compose/`reset.sh` placeholders, `DB_ENC_KEY`/MinIO env + loopback; A2A keys removed
  from compose/config/tests + `.env.a2a.example`; provisioning scripts env-sourced; docs/plans
  runbooks scrubbed of hosted URL/JWT; **3 LIVE OpenRouter keys neutralized** (template + 2
  `ragflow/test/` files — these must also be **rotated at the provider**, out of repo).
- **Scanner scope policy:** live-key regexes scan all tracked files; curated known-default sentinels
  apply only to in-scope config (non-vendored paths + `ragflow/conf/service_conf.yaml` and
  `ragflow/docker/service_conf.yaml.template`) — upstream RAGFlow's own published defaults in its
  docs/helm/scripts are out of scope (plan rule #4).
- **Deferred / owner-gated (decision-log defaults):**
  - `sec-rotate-ragflow-keypair` (`crypt.py` passphrase-from-env): **not done** — needs Security DRI
    local-mod approval; could break existing encrypted data. `.pem` files untracked+gitignored only.
  - **Live-infra rotation** (hard rule #9): config edits here do **not** revoke live MySQL/MinIO/ES/
    Redis/Postgres or hosted-Supabase creds, or the leaked OpenRouter key — operator action required.

### P0b — Git-history scrub — LOCAL REWRITE DONE; force-push is the owner's to run
Owner approved the scrub (2026-06-21). Fresh backup taken, then `git filter-repo --refs new-update`
purged the secret **files** (`.env.a2a`, `ragflow/conf/{private,public}.pem`, `supabase-project/.env.old`
— the real RSA private key, real A2A dev key, and real Postgres password) and `--replace-text`
removed the two real live API-key literals (the OpenRouter key + the real `<A2A_DEV_KEY>`).
- **Verified:** 0 commits reference the secret files; scanner `--refs new-update` finds no
  real-key/private-key sentinels; the 6 phase commits survive (rewritten SHAs, content identical);
  tip still green (install/import, 79 pass, secret/destructive/ruff rc=0); `main` untouched.
- **Scope note (intentional):** PUBLIC published demo-defaults (`<RAGFLOW_SHARED_PASSWORD_DEFAULT>`,
  the Supabase self-host demo JWTs, `<SUPABASE_REALTIME_DB_ENC_KEY_DEFAULT>`, the hosted project
  subdomain) remain in deep history
  (`353e5e8`, the rewritten import commit). They were **not** `--replace-text`'d because those exact
  literals also live in the secret-scanner's own ruleset, and a global replace would corrupt it.
  Nothing is deployed, so these published defaults are low-risk. A 100%-literal-clean history would
  need an orphan-squash (loses phase-commit granularity) or a scanner-excluding blob callback —
  offered to the owner as an option.
- **Backups / restore:** `/tmp/agents_memory-backup-prescrub.git` (post-P5) and
  `/tmp/agents_memory-backup.git` (pre-work). Restore the pre-scrub local branch with:
  `git fetch /tmp/agents_memory-backup-prescrub.git new-update:nu-restore && git reset --hard nu-restore`.
- **Force-push runbook (OWNER runs — not executed here; nothing pushed):**
  1. Revoke the leaked OpenRouter key at openrouter.ai first (it is in already-pushed history until this lands).
  2. `git push --force-with-lease origin new-update` (rewrites the remote branch; `behind 1 / ahead 7`).
  3. Delete the stale leaking remote branches (superseded by `new-update`):
     `git push origin --delete feature/a2a-integration feature/english-translation-and-project-structure sync-ragflow-agent-content copilot/reorganize-repository-structure`
  4. Old blobs may persist on GitHub until GC / in forks & PRs — treat all previously-pushed secrets as compromised and rotate.

### P1 — Packaging & tooling foundation — DONE
Workflow `p1-packaging` (5 agents). Evidence (verifier `overall_pass: true`): `pip install -e '.[dev]'`
→ rc=0 (`agents-memory 0.1.0`); `import extensions.custom_services.langchain_agent.unified_cache`
→ import-ok (stays stdlib-only); `ruff check .` runs (50 findings, broad fix deferred to P5);
`pytest --collect-only` → 71 collected, **0 errors**; `pytest tests/test_cache_config.py tests/security`
→ 34 passed; `rg 'a previous developer's machine-specific paths|8008'` and `rg 'custom-services'` (non-doc) → clean; `bash -n` ok.
- **Done:** `git mv custom-services→custom_services`; `__init__.py` set incl. `extensions/a2a/__init__.py`;
  root `pyproject.toml` (PEP621 + setuptools find `extensions*` + `[tool.ruff]` excl. vendored +
  `[tool.pytest.ini_options]` testpaths/norecursedirs/asyncio_mode/e2e marker); REPO_ROOT via
  `git rev-parse` + env-configurable RAGFLOW_DIR/conda + port 8009 across start/stop/configure_timeout/
  tests; `CACHE_REDIS_URL` + L1/rate-limit tunables env-overridable with unset-preserves-default
  regression test; docs-sync of `component-status`, `repository-layout`, `agent-services`,
  `testing-and-development`, `AGENTS.md`, `CLAUDE.md`.

### P2 — Make-it-run (test collection, Docker build, correctness) — DONE
Workflow `p2-make-it-run` (6 agents) + orchestrator fixups. Evidence: `pytest --collect-only` → 74
collected, **0 errors**; `pytest -m "not e2e"` → **58 passed, 10 skipped, 0 failures**; `docker-compose
-f docker-compose.test.yml config` → rc=0 and `build agent-alpha` → rc=0 (image bakes `/app/main.py`).
- **Done:** Dockerfile COPY paths fixed for repo-root context + dropped redundant `:ro` mount + compose
  fallback note; MySQL inline `INDEX`→`CREATE INDEX` in demo `sql/init.sql`; `scripts/init-db.sql`
  "auto-run" comment corrected (reference-only); image pins (`redis:7.4.5-alpine`,
  `pgvector:0.8.0-pg16`, test PostgREST aligned to prod `v14.3`); `invalidate_pattern` real
  namespace+fnmatch matching (returns count, no full flush); true LRU (`OrderedDict.move_to_end` +
  `popitem(last=False)`); `l3_enabled=False` default; rate-limiter docstring truthful (per-process);
  benchmark `unified_cache` imports repointed + `vector_cache_v2` `importorskip` + `benchmark_runner`
  fixture; `test_a2a_integration` top-level `importorskip('extensions.a2a.server')`; demo `/a2a/call`
  unknown action → **HTTP 400 / status="failed"** + live `TestClient` test; `auto_commit.py` porcelain
  parser reads fixed-width `XY` (rename-aware) + test; `test_real_a2a.py` marked `e2e` + unknown-agent
  guard. New tests: `test_cache_correctness`, `test_demo_agent`, `test_auto_commit_porcelain`.
- **Note:** `compose config` needs `A2A_*_KEY` interpolation vars at parse time; the file is valid (rc=0
  with them set). Local `.env.a2a` is stale vs. the updated example — operator refreshes it from
  `.env.a2a.example` (or I generate it on request).

### P3 — Minimum runtime deployment hardening — DONE
Workflow `p3-runtime-hardening` (7 agents: Implement→Verify→**adversarial Review**) + orchestrator
hardening tweak. Reviewer verdict **pass** (security_intent_met=true; 3 LOW dev-mode findings,
fail-safe in the real fleet). Evidence: `pytest -m "not e2e"` → **66 passed, 10 skipped, 0 failed**;
`scan_destructive_mcp_tools.py` → rc=0 (all 10 destructive tools gated); supabase compose YAML ok;
secret gate rc=0.
- **MCP (`ragflow/mcp/server/server.py`):** opt-in allowlist file-read confinement at BOTH read sites
  (`.open('rb')` ~1131 + `read_bytes()` ~1513, symlink-safe, host-mode-disabled); uniform
  `ALLOW_DESTRUCTIVE_TOOLS` + confirm-token on all 10 delete/rm tools incl. `web_*` + static auditor
  `scripts/security/scan_destructive_mcp_tools.py`; `debug` from env (default off); `timeout=` on all
  26 `requests.*` calls; None-safe host-mode auth (401 not AttributeError).
- **Supabase:** data ports (analytics 4000, pooler 5432/6543) loopback-bound (Kong stays public);
  `FUNCTIONS_VERIFY_JWT=true` default; README hardening checklist; provisioning RLS `FOR SELECT TO
  authenticated USING (sub = auth.jwt()->>'sub')`.
- **A2A (`demo_agent/main.py`):** prefix-only auth replaced with per-caller `hmac.compare_digest` +
  ACL (401 unknown/wrong-key, 403 ACL, 400 unknown-action, 200 ok); hardened to **fail closed** when
  any peer key/ACL is configured (prefix path only for the zero-config single-agent demo); `/a2a/skills`
  single source in `extensions/a2a/skills.py` + drift-guard test (`test_demo_agent_auth.py`).
- **Scanner fix (P0 follow-up):** `scan_secrets.py` now excludes its own ruleset + `tests/security/`
  fixtures from `--tracked` (false-positive-by-definition; surfaced once those files became tracked).
- **Docs-sync:** `multi-agent-a2a.md`, `supabase-stack.md`, `ragflow-capability-layer.md` (P4 marked DEFERRED).

### P4 — Exposure-gated RAGFlow exec-surface lockdown — DEFERRED (owner-gated)
Not executed: requires the per-surface exposure matrix (sandbox `/run`, ExeSQL, crawler, `code_exec`)
+ a vendored-RAGFlow security exception sign-off. User confirmed nothing is deployed, so it is not
urgent; documented as deferred in `ragflow-capability-layer.md`.

### P5 — Reliability/ops + CI floor + honest conventions — DONE
Workflow `p5-reliability-ci` (6 agents) + orchestrator secret-fix + `ruff` cleanup. Evidence:
`pytest -m "not e2e"` → **79 passed, 10 skipped, 0 failed**; leak tests (`test_cache_reliability`,
`test_tracing_leak`) → 13 passed; secret gate rc=0.
- **Reliability:** `_locks` → `WeakValueDictionary` (bounded, anti-stampede preserved); Redis errors
  now logged + counted + connection-reset (no silent miss); `_context` bounded LRU + `@traced`
  finishes traces it created (leak fixed); tracing OTel claim made honest (structured-log emit);
  library `print()` → module logger; dead `ErrorHandlerMiddleware` removed, unwired helpers marked
  intentional-but-unwired; demo memory documented ephemeral.
- **CI/ops:** `.github/workflows/ci.yml` (install, ruff, secret scan, scoped collect-only, non-e2e
  pytest, compose config/build with dummy keys; public PyPI, `PIP_INDEX_URL` fallback documented);
  `NOTICE` (RAGFlow v0.21.1 Apache-2.0 §4(b) + local-mods); `CONTRIBUTING.md` bilingual policy;
  `docs/architecture/dependencies.md` (pip-audit report — flagged `anthropic==0.34.1` for a bump,
  **not** applied per frozen-pins rule #8).
- **Secret-fix (orchestrator):** redacted a real dev A2A key that docs-sync had copied into
  `multi-agent-a2a.md`; aligned auth-test fixtures to the `placeholder` convention; excluded the
  scanner's own ruleset/fixtures from `--tracked`.

### Ruff mechanical cleanup (`imp-ruff-mechanical-cleanup`) — DONE
Ran `ruff check --fix` + `ruff format` on `extensions/ scripts/ tests/` (vendored excluded) as the
final, separate reviewable change (hard rule #5: after P2 import rewrites). See its own commit.

## Outcome

**Executed via Claude dynamic workflows on `new-update` (local commits `8ec44ec`→`bc43b25`; nothing
pushed).** P0 (secret containment), P1 (packaging), P2 (make-it-run), P3 (runtime hardening), and P5
(reliability/CI + ruff) are done and gate-green: `pip install -e .[dev]` ok, import smoke ok,
`ruff check .` clean, `pytest -m "not e2e"` = 79 passed / 10 skipped / 0 failed, secret-scan and
destructive-tool scan rc=0, compose `config` + `build agent-alpha` ok. P0b history scrub ran locally
(secret files + real keys purged from `new-update`; backups retained).

**Owner action items (not done here):** (1) force-push the scrubbed `new-update` + delete the stale
leaking remote branches (runbook in the P0b section); (2) **rotate the leaked OpenRouter key** at the
provider; (3) P4 exposure-gated RAGFlow exec-surface lockdown (needs the per-surface exposure matrix +
vendored-security exception); (4) P6 deferred items (plan-only); (5) optional `crypt.py` keypair
passphrase-from-env (needs Security DRI local-mod approval); (6) runtime secrets to actually run the
stack (`.env.a2a`, `supabase-project/.env`, RAGFlow `service_conf` values) — note a local Supabase
stack is already running and will need a real `.env` on its next restart.
