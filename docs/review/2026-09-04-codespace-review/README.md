# CodeSpace (agents_memory) Comprehensive Review — 2026-09-04

A multi-role review of the `agents_memory` repository ("CodeSpace") conducted from five
perspectives: **top-tier architect**, **AI software developer**, **project manager**,
**end user**, and **experienced full-stack developer**. The repository was evaluated across
**15 dimensions** — each one reviewed by a dedicated reviewer, verified against the actual
code, and reported individually below.

- **Review date:** 2026-09-04
- **Reviewed snapshot:** `main` @ `33d327c`
- **Method:** each reviewer read `AGENTS.md`, `docs/architecture/`, and the code relevant to its
  dimension, then verified claims empirically (fresh `pip install -e .[dev]` in a throwaway
  venv, test-suite runs, import-graph checks, port/endpoint probes, git-history forensics).
  Vendored `ragflow/` was reviewed at integration level only.

## Index

| # | File | Dimension | Primary role | Score |
|---|------|-----------|--------------|-------|
| 1 | [framework-design.md](framework-design.md) | Framework / system architecture | Architect | 4/10 |
| 2 | [module-architecture.md](module-architecture.md) | Internal module structure & packaging | Architect | 6.5/10 |
| 3 | [feature-design.md](feature-design.md) | Feature completeness of the design | PM / product | 5/10 |
| 4 | [feature-implementation.md](feature-implementation.md) | Implementation fidelity vs claims | Full-stack | 6/10 |
| 5 | [code-quality.md](code-quality.md) | Code quality of repo-authored Python | Full-stack | 7/10 |
| 6 | [testing-reliability.md](testing-reliability.md) | Test suite quality & CI wiring | Full-stack / PM | 6/10 |
| 7 | [security.md](security.md) | Secrets, auth, network posture | Architect / security | 7/10 |
| 8 | [documentation.md](documentation.md) | Doc truthfulness & onboarding | PM | 5/10 |
| 9 | [devops-deployment.md](devops-deployment.md) | Operability & bring-up | Full-stack | 5.5/10 |
| 10 | [data-layer.md](data-layer.md) | Postgres/Supabase schema & ownership | Architect | 7/10 |
| 11 | [ai-agent-design.md](ai-agent-design.md) | Agent/LLM engineering | AI developer | 5.5/10 |
| 12 | [usage-patterns.md](usage-patterns.md) | Day-to-day developer usage | Full-stack / user | 5/10 |
| 13 | [user-logic.md](user-logic.md) | End-user journeys & flows | End user | 4/10 |
| 14 | [performance-scalability.md](performance-scalability.md) | Multi-user performance posture | Architect | 4/10 |
| 15 | [project-management.md](project-management.md) | Repo hygiene & process | PM | 6/10 |

**Mean score: 5.6/10** — strong engineering craft inside the shipped wedge; the central vision
is not yet built, and the front door is broken.

## Low findings disposition (2026-09-29)

Every LOW-severity finding from the fifteen dimension files was re-audited against the
tree on 2026-09-29 (file reads + `grep` verification + a unit-suite run). The
High/Critical items were not re-litigated; they were spot-verified as fixed by the
milestone rounds — M1–M3 (front door, gates, error paths,
[`../../changelogs/2026-09-04-review-and-fix-m1-m3.md`](../../changelogs/2026-09-04-review-and-fix-m1-m3.md)),
M4 (identity), M5 (history ruling + advisory refs gate), M6 (orchestrator slice), M7
(deployment validation), and the 2026-09-26/27 rounds (`main`-is-current, v0.27.2 sync,
embedding-blocker fix).

Outcome codes: **(a)** already fixed by later work (evidence cited) · **(b)** fixed now,
in this 2026-09-29 sweep (docs-level only) · **(c)** still valid — converted to a dated
issue in [`../../issues/`](../../issues/README.md) (already-tracked items point at their
existing issue instead of duplicating).

| # | Low finding (source) | Outcome | Evidence |
|---|---|---|---|
| 1 | framework-design F8 — hardening modules façade-grade (L3 no-op stub, `invalidate_pattern`, eviction, tracing without exporter) | (c) | [`../../issues/2026-09-29-hardening-module-facade-gaps.md`](../../issues/2026-09-29-hardening-module-facade-gaps.md) — all items re-verified present (`unified_cache.py:354-382`, `:305-341`; `tracing.py:309-327`) |
| 2 | framework-design F9 — vendored-fork divergence unmanaged | (a) | [`ragflow/UPSTREAM.md`](../../../ragflow/UPSTREAM.md) now records the upstream tag/commit and a local-mods manifest ("None — byte-identical"); sync changelog [`../../changelogs/2026-09-26-ragflow-v0.27.2.md`](../../changelogs/2026-09-26-ragflow-v0.27.2.md). Residual: P4 exec-surface lockdown still deferred — acceptable while nothing production runs on the vendored stack |
| 3 | module-architecture #6 — `extensions/a2a/skills.py` placeholder wearing a real package's clothes | (c) | [`../../issues/2026-09-29-a2a-skills-registry-placeholder.md`](../../issues/2026-09-29-a2a-skills-registry-placeholder.md) — class-level global, canned skills, JSON-unsafe `Skill.handler` all still present |
| 4 | module-architecture #7 — `scripts/` grab-bag, undeclared deps | (a) + (c) residual | `requests` declared core ([`pyproject.toml`](../../../pyproject.toml)); media recorders retired 2026-09-29 lane A ([`../../issues/2026-09-27-stale-demo-scripts.md`](../../issues/2026-09-27-stale-demo-scripts.md) RESOLVED); `scripts/README.md` exists. Residual (Chinese-only scripts, import-time `input()`, bare taxonomy): [`../../issues/2026-09-29-scripts-language-and-hygiene.md`](../../issues/2026-09-29-scripts-language-and-hygiene.md) |
| 5 | feature-design #7 — `search_corpus` mock silently splits the roadmap | (a) | Embedding blocker fixed 2026-09-27 ([`../../changelogs/2026-09-27-embedding-blocker-fix.md`](../../changelogs/2026-09-27-embedding-blocker-fix.md); [`../../issues/2026-09-27-embedding-blocker-verification.md`](../../issues/2026-09-27-embedding-blocker-verification.md) RESOLVED); `search_corpus` is now a thin proxy over live RAGFlow retrieval (`extensions/memory/server.py:1242`, "thin proxy to RAGFlow artifact retrieval") |
| 6 | feature-design #8 — platform half under-governed (`provisioned` permanently False) | (c) | [`../../issues/2026-09-29-platform-half-governance.md`](../../issues/2026-09-29-platform-half-governance.md) — `auth/provisioning.py` still always-False; the finding's DDL example was already stale at review time |
| 7 | feature-implementation Low — `acl.can_call` dead config | (c) | [`../../issues/2026-09-29-a2a-can-call-dead-config.md`](../../issues/2026-09-29-a2a-can-call-dead-config.md) — keys still in `config/test_agents.yaml:53-61`, nothing reads them |
| 8 | feature-implementation Low — orphan SQL artifacts | (c) | [`../../issues/2026-09-29-orphan-sql-artifacts.md`](../../issues/2026-09-29-orphan-sql-artifacts.md) — both files still present, still unreferenced by code |
| 9 | feature-implementation Low — `SkillRegistry` disconnected | (c) | Same issue as #3 ([`../../issues/2026-09-29-a2a-skills-registry-placeholder.md`](../../issues/2026-09-29-a2a-skills-registry-placeholder.md)) |
| 10 | feature-implementation Info — compose fleet Postgres/Redis are set dressing | accepted | Verified still true and honestly documented (`demo_agent/main.py:143-148`, in-process memory); informational, no action |
| 11 | code-quality #5 — `keymint.mint_key` docstring lied about the return tuple | (a) | Docstring now documents `(plaintext, key_id)` and matches the code (`extensions/memory/keymint.py:47,98`) |
| 12 | code-quality #6 — deprecated `datetime.utcnow()` | (c) | [`../../issues/2026-09-29-hardening-module-facade-gaps.md`](../../issues/2026-09-29-hardening-module-facade-gaps.md) — still at `error_handlers.py:71` |
| 13 | code-quality #7 — `RedisCacheBackend.clear`/`delete_pattern` silent failures | (c) | Same issue as #12 — still swallow exceptions (`unified_cache.py:305-341`) |
| 14 | code-quality #8 — function-attribute engine singleton | (c) | Same issue as #12 — still `getattr(_db_engine, "_engine", …)` (`app.py:69-90`) |
| 15 | code-quality #9 — tests in three locations, co-located ones inside the shipped package | (c) residual | `testpaths` now includes the provision-key suite (M1); `extensions/memory/test_*.py` + `conftest.py` still ship in the wheel: [`../../issues/2026-09-29-test-suite-hygiene.md`](../../issues/2026-09-29-test-suite-hygiene.md) |
| 16 | code-quality #10 — `VectorCacheBackend` no-op placeholder | (c) | Same issue as #12 — still a documented no-op behind a default-off flag |
| 17 | code-quality #11 — script-tree quality below package quality | (a) + (c) residual | Lint gate green with `ruff==0.9.3` ([`../../changelogs/2026-09-04-review-and-fix-m1-m3.md`](../../changelogs/2026-09-04-review-and-fix-m1-m3.md)); recorders retired 2026-09-29 (issue in #4). Residual → scripts-language-and-hygiene issue |
| 18 | code-quality #12 — `skills.py` registry over placeholder skills | (c) | Same issue as #3 |
| 19 | testing-reliability Low — no coverage measurement | (c) | [`../../issues/2026-09-29-test-suite-hygiene.md`](../../issues/2026-09-29-test-suite-hygiene.md) |
| 20 | testing-reliability Low — token-only/zero coverage on `rate_limit`, `error_handlers`, `SkillRegistry` | (c) | Same issue as #19 |
| 21 | testing-reliability Low — 66 unfiltered deprecation warnings | (c) | Same issue as #19 — re-verified: `222 passed, 66 warnings` on 2026-09-29 |
| 22 | security #6 — A2A demo fleet: invalid Postgres DDL | (a) | Was already fixed before the review snapshot — `demo_agent/sql/init.sql` is valid Postgres (separate `CREATE INDEX` statements), as the feature-implementation and devops reviews themselves recorded |
| 23 | security #6 — A2A demo fleet: all-interface publishes, plaintext keys, `postgres:postgres` | (c) | [`../../issues/2026-09-29-a2a-test-fleet-network-posture.md`](../../issues/2026-09-29-a2a-test-fleet-network-posture.md) — short-form `ports:` and superuser still present in `docker-compose.test.yml` |
| 24 | security #7 — `init-db.sql` ungranted, un-RLS'd `public` tables | (c) | [`../../issues/2026-09-29-orphan-sql-artifacts.md`](../../issues/2026-09-29-orphan-sql-artifacts.md) |
| 25 | security #8 — memory MCP server silent env-key fallback | (c) | [`../../issues/2026-09-29-mcp-env-key-fallback-visibility.md`](../../issues/2026-09-29-mcp-env-key-fallback-visibility.md) — resolution order now documented in the docstring, but no startup source line |
| 26 | documentation L1 — `CLAUDE.md` rule 3's stale `.env.*` claim | (a) | Claim gone from the thinned router `CLAUDE.md` (repo-org round, commit `b4cdfd5`; `grep '\.env' CLAUDE.md` is empty) |
| 27 | documentation L2 — `SUPABASE_PIGSTY_INTEGRATION.md` launch command `python -m langchain_agent` | (b) | Fixed in this sweep — the runtime table now names `python -m extensions.custom_services.langchain_agent` |
| 28 | documentation L3 — umi :9222 bring-up knowledge trapped in a dated plan | (b) | Fixed in this sweep — promoted into `docs/architecture/testing-and-development.md` ("Web UI — the vendored RAGFlow front end": Node 20, keep-stdin-open, 9222, Infinity notes) |
| 29 | documentation L4 — gstack block duplicated across `AGENTS.md`/`CLAUDE.md`, no sync check | (c) | [`../../issues/2026-09-29-agents-claude-drift-insurance.md`](../../issues/2026-09-29-agents-claude-drift-insurance.md) — root-level files, recorded for the owning lane |
| 30 | devops-deployment #9 — CI compose build `continue-on-error` | (c) | [`../../issues/2026-09-29-ci-compose-build-advisory.md`](../../issues/2026-09-29-ci-compose-build-advisory.md) — still at `ci.yml:171` (the `:126` advisory refs-scan gate is intentional per the M5 ruling) |
| 31 | devops-deployment #10 — `start_all.sh` launch hygiene | (a) | M1 rewrite verified in-tree: repo-root install check, canonical module, `AGENT_PID_FILE` pidfile, `/health`-gated green banner, no `OPENROUTER_API_KEY` clobber ([`../../changelogs/2026-09-04-review-and-fix-m1-m3.md`](../../changelogs/2026-09-04-review-and-fix-m1-m3.md)). Residue: log still at `/tmp/agent.log` — cosmetic |
| 32 | devops-deployment #11 — `test_real_a2a.py` guaranteed-fail placeholder keys | (c) | [`../../issues/2026-09-29-e2e-fleet-placeholder-keys.md`](../../issues/2026-09-29-e2e-fleet-placeholder-keys.md) — `CHANGEME` defaults still at `tests/test_real_a2a.py:36-41` |
| 33 | data-layer F6 — `setup_provisioning.py` ghost reference | (b) | Fixed in this sweep — the security note in `docs/SUPABASE_PIGSTY_INTEGRATION.md` §8 now states the file was deleted |
| 34 | data-layer F6 — stale drift-item #4 (demo `init.sql` DDL) | deferred | `component-status.md` is owned by the closeout wave in this sweep; the underlying file is valid Postgres (see #22) |
| 35 | data-layer F6 — fleet Postgres superuser | (c) | [`../../issues/2026-09-29-a2a-test-fleet-network-posture.md`](../../issues/2026-09-29-a2a-test-fleet-network-posture.md) |
| 36 | data-layer F7 — `record_memory` replay leaks orphan PII row | (a) | Fixed in the 2026-09-27 gap-closure round ([`../../issues/2026-09-27-memory-wedge-gaps.md`](../../issues/2026-09-27-memory-wedge-gaps.md), gap 2 RESOLVED); re-verified — `claim_content` is now inserted only on the `created` path with an explanatory comment (`repo.py:1449-1462`) |
| 37 | data-layer F8 — retrieval blocked; RAG half unproven | (a) | Embedding-bind blocker fixed 2026-09-27 (same evidence as #5); root cause recorded in [`ragflow/UPSTREAM.md`](../../../ragflow/UPSTREAM.md); live gates re-prove parse/retrieval daily |
| 38 | ai-agent-design F9 — circuit breaker wraps `call_next`; `_transition_to` prints | (c) | [`../../issues/2026-09-29-rate-limit-circuit-breaker-scope.md`](../../issues/2026-09-29-rate-limit-circuit-breaker-scope.md) — all still present |
| 39 | ai-agent-design F10 — tracing in-memory only, no exporter | (c) | [`../../issues/2026-09-29-hardening-module-facade-gaps.md`](../../issues/2026-09-29-hardening-module-facade-gaps.md) |
| 40 | ai-agent-design F11 — MCP tools take the API key per-call | accepted | The finding itself rates this an accepted trade-off; since the review the docstring documents the explicit-key > alias > env resolution order (`server.py:19`). No issue; revisit if a session-level auth context lands in MCP |
| 41 | usage-patterns #8 — doc drift both ways (CLAUDE.md machine path; stale `stop_all.sh` "hardcoded") | (a) + (c) residual | Machine path gone from `CLAUDE.md`/`AGENTS.md` ([`../../changelogs/2026-09-26-main-is-current.md`](../../changelogs/2026-09-26-main-is-current.md) + path-sanitize `52e966a`); `testing-and-development.md` header now tells the truth. Residual half-stale "treat `stop_all.sh` as suspect" caution → [`../../issues/2026-09-29-agents-claude-drift-insurance.md`](../../issues/2026-09-29-agents-claude-drift-insurance.md) |
| 42 | usage-patterns #9 — test fleet `postgres:postgres` | (c) | Same issue as #23 |
| 43 | usage-patterns #10 — gstack block duplicated | (c) | Same issue as #29 |
| 44 | user-logic L1 — `chat_with_agent.py` sessions don't persist | (c) | [`../../issues/2026-09-29-chat-client-session-persistence.md`](../../issues/2026-09-29-chat-client-session-persistence.md) — fresh UUID still minted per run (`chat_with_agent.py:47`) |
| 45 | user-logic L2 — `am login --host` provisions twice, revokes once | (c) | [`../../issues/2026-09-29-cli-login-double-provision.md`](../../issues/2026-09-29-cli-login-double-provision.md) — re-provision path still at `cli.py:1066-1102` |
| 46 | user-logic L3 — user-facing scripts Chinese-only | (c) | [`../../issues/2026-09-29-scripts-language-and-hygiene.md`](../../issues/2026-09-29-scripts-language-and-hygiene.md) |
| 47 | performance #8 — small leaks/hot-path nits (breaker history, `print`, unlocked stats/token reads, second engine) | (c) | [`../../issues/2026-09-29-rate-limit-circuit-breaker-scope.md`](../../issues/2026-09-29-rate-limit-circuit-breaker-scope.md) + [`../../issues/2026-09-29-hardening-module-facade-gaps.md`](../../issues/2026-09-29-hardening-module-facade-gaps.md) |
| 48 | project-management Low — binary churn / LFS | (c) | [`../../issues/2026-09-29-git-lfs-media-policy.md`](../../issues/2026-09-29-git-lfs-media-policy.md) |
| 49 | project-management Low — velocity bursty, single maintainer | accepted | Re-confirmed (commit histogram: June burst, silent Jul–Aug, September burst). Observational, not a repo defect; no fix prompt applies — noted for the record |
| 50 | project-management Low — recent plans encode a third machine/branch reality | (c) | [`../../issues/2026-09-29-plan-docs-machine-reality.md`](../../issues/2026-09-29-plan-docs-machine-reality.md) — `/home/xiaozhou` + `master` still at `2026-08-26-bring-up-backend-for-web.md:13`; recorded rather than edited because a parallel lane was rewriting that plan doc during this sweep |

Docs-level fixes made in this sweep: `docs/SUPABASE_PIGSTY_INTEGRATION.md` (L2 launch
command; F6 ghost-reference) and `docs/architecture/testing-and-development.md` (L3
bring-up knowledge). No code, tests, scripts, CI, changelogs, `HANDOFF.md`, or
`component-status.md` were touched in this lane.

## Executive summary

### What the reviewers agree on

The repo contains **two genuinely excellent, verified-working subsystems** and **one missing
center**. The memory/provenance MCP wedge (`extensions/memory/`, `extensions/auth/`) and the
auth seam (`extensions/custom_services/langchain_agent/`) are real, well-tested, and
disciplined: event-sourced store, structural tenant isolation, constant-time hashed API keys,
idempotent migrations under a two-role Postgres posture, and CI hard-gates that must go red
on a seeded cross-tenant leak. The single-file secrets toolchain (`gen_secrets.sh` /
`secrets.sh` / scanner) is exemplary. The conceptual architecture (capability layer via MCP,
orchestrator owning memory, hard Memory ≠ Artifact split) is strong on paper, and the
docs' honesty about what is design-only earns real trust.

Against that: **the LangGraph orchestrator that owns memory — the platform's reason to exist
— is entirely design-only in this snapshot.** `POST /agent` returns an echo placeholder, no
code path connects any chat surface to the memory store, and "chat assistants with memory"
(the headline differentiator vs Mem0/Zep/Letta) is unreachable from every user-facing entry
point. Reviewers independently reproduced the same cluster of breakages.

### Cross-cutting findings (agreed by ≥3 independent reviewers, all verified empirically)

1. **Critical — Orchestrator absent; vision unbuilt.** The memory-owning LangGraph core does
   not exist in this checkout; `/agent` is an authenticated echo (`app.py:141-148`). Both
   roadmaps disagree on phase status and no plan reconciles them.
2. **Critical — The catch-all error handler crashes when it fires.**
   `error_handlers.py:202,233,377` imports absent `langchain_agent.{supabase_memory,ragflow_mcp}`
   via an absolute path wrong even after the orchestrator lands; a real 500 yields an
   empty-body response. Confirmed by 5 reviewers (framework, module, implementation, quality,
   AI-agent).
3. **Critical — Unpinned `mcp>=1.2` breaks the flagship feature on any fresh install.**
   mcp 2.x removed `mcp.server.fastmcp`; `extensions/memory/server.py:247` fails at import,
   making the CI `memory-gates` job red today. Pinning `<2` clears it. Also: `requests` is
   an undeclared dependency of both primary user CLIs.
4. **Critical — README quickstart cannot be followed from a fresh clone.** `start_all.sh`
   precondition-checks RAGFlow/MCP then `exit 1`s (contradicting its own README comment),
   nothing starts the :9222 web UI, and the script is further broken (runs `pip install -e .`
   from a dir with no `pyproject.toml`, clobbers `OPENROUTER_API_KEY`, launches a
   non-existent module, health-greps a payload the app never returns).
5. **Critical — Secrets remain in git history.** `scan_secrets.py --refs HEAD` finds 65 items
   (a live OpenRouter key in three blobs, valid JWTs in `docs/plans/REAL_TESTING_SUMMARY.md`).
   Tree is clean; history is not. Rotate + scrub before any sharing.
6. **High — Two unreconciled identity planes.** GoTrue-JWT (`sub`) vs hashed `sk_am_` API keys
   as separate trust boundaries, plus `thread_id` vs `investigation_id` scoping — no single
   source of truth for "who is this request." The working memory path bypasses the
   orchestrator design entirely.
7. **High — The repo misdirects every AI agent that reads it.** `AGENTS.md`/`CLAUDE.md` claim
   "main is empty, target new-update" — false: `main` is canonical and ~9 commits *ahead*;
   `new-update` is merged. Stale `/home/frankji` paths persist. The drift ledger
   (`component-status.md`) is itself drifted in both directions.
8. **High — Lint gate red on the committed tree; hardest tests never run in CI.**
   `ruff check .` (the CI command) reports 18 errors; the only tests of the
   credential-issuance endpoints (410 lines) sit outside `testpaths` and outside both CI
   invocations.
9. **High — No bring-up/teardown symmetry or reproducible deploy.** `stop_all.sh` does broad
   `pkill -f` and tears down a compose file nothing starts; all rate limiting/circuit
   breaking is per-process; the auth critical path makes an unpooled remote GoTrue call per
   request; zero RLS anywhere (isolation rests on DSN secrecy alone).
10. **Medium — Demand gate bypassed.** The approved 2026-06-22 plan required watching one real
    analyst before any build ("no build past here until this shows pull"); T0 is still open
    while T1–T7 shipped — the strategy's central question is unanswered with the sunk cost
    spent.

### Scorecard summary

| Area | Score | One-line verdict |
|------|-------|------------------|
| Code quality (authored) | 7/10 | New wedge is genuinely high-grade; old scripts unlinted; gate is red |
| Security (authored) | 7/10 | Strongest dimension; held back by history secrets + plaintext HTTP posture |
| Data layer | 7/10 | Event-sourced core earns 8–9; orphans, no RLS, "via Kong" misdescribes topology |
| Module architecture | 6.5/10 | Acyclic, installable, boots; one broken seam, packaging hygiene nits |
| Testing / implementation / PM | 6/10 | Craft above average; wiring broken (mcp pin, split test layout) |
| Design / docs / devops / usage / AI-agent | 5–5.5/10 | Honest docs, broken front door; vision not in code |
| Framework / user logic / performance | 4/10 | Concept strong, center missing; multi-user story unbuilt |

### What each role would fix first

- **Architect:** land the smallest real orchestrator slice behind `_run_agent` + unify
  identity (`sub` ↔ `sk_am_`) before any more surface area.
- **AI developer:** pin `mcp<2`, fix the error-handler imports (top-3 finding across five
  reports), collapse the three divergent skill vocabularies into one drift-guarded source.
- **Full-stack developer:** make `start_all.sh`/`stop_all.sh` truthful and pidfile-based;
  declare `requests`; get the lint gate green and keep it green.
- **PM:** fix `AGENTS.md`/`CLAUDE.md` branch truth immediately (every agent is misdirected);
  resolve the secrets-in-history question; rerun or formally close the T0 demand gate.
- **User:** make the README quickstart executable end-to-end (or downgrade the promise);
  document the `sk_am_` setup path (missing from `SECRETS.md`/`gen_secrets.sh` entirely).

### Strengths worth protecting (do not regress)

- `extensions/memory/` + `extensions/auth/`: event sourcing, idempotency, structural tenant
  isolation, single-writer key minting, fail-closed error envelopes.
- The Postgres CI hard-gate that seeds a cross-tenant leak and must go red.
- The secrets.env single-file model and the secret-scan CI gate.
- `component-status.md` as a practice — keep it, fix its staleness (it is currently the
  most-read *and* most-drifted doc).
- Plan discipline in `docs/plans/` (dated, execution-logged, superseded banners).

### Bottom line

**A well-run construction site with an excellent foundation and no building yet at the
address on the sign.** The wedge proves the team can ship to a high bar; the next unit of
value is not more hardening — it is the smallest real orchestrator slice wired to the memory
store, a truthful quickstart, and one identity model. Fix items 1–4 above before any new
feature work; they are cheap and each was reproduced independently.
