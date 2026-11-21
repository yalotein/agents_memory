# Changelogs

Human-readable change records. Future maintainers should be able to understand what changed
and why **without reading the full diff**.

## Convention

- **Ordinary change** → one dated file: `YYYY-MM-DD-<clear-title>.md` (a few lines to a page).
- **Large change** → a dated folder `YYYY-MM-DD-<clear-title>/` with focused child files
  (summary, migration notes, per-area details) plus a `README.md` index.
- Every entry states: what changed, why, evidence (tests/commands run), and links to the
  plan ([`../plans/`](../plans/README.md)) that authorized it.
- Never fabricate an entry; a change with no durable user-visible effect needs no record.

## Entries

- [2026-11-21 Tidy repository root](2026-11-21-root-layout.md): `.github/` deleted so GitHub shows the root README; Docker files in `deploy/` with fixed Compose project names; `README_zh.md` and `CONTRIBUTING.md` in `docs/`, `SECRETS.md` is `docs/usage/secrets.md`, the settings template is `config/secrets.env.example`; root `conftest.py` is the plugin `tests/_support/agents_memory_policy.py`; `.env.a2a.example` and `environment.yml` deleted; root allowlist test; full `scripts/gate_local.sh` PASS on `2ce25fd`; **upgrade**: use the `deploy/` Compose paths; independent check: fresh clone, A2A demo 14/14, acceptance `20261121T070221Z-cacd72f0018c` PASS 10/10 residue 0 after one chat-model timeout, A2A reports moved out of the root (`38ff0f8`)
- [2026-11-21 Release 0.3.1](2026-11-21-release-0.3.1.md): post-release closure of 0.3.0 (R1-R8): projection marker in the document migration, local retention run over the maintenance DSN, Search 403 documented, member-mode dataset settings, one retry of a transient model-profile failure, `am_maint` role, Docker chat model and README, combined coverage gate; gate fixes `aa1692f`; full `scripts/gate_local.sh` PASS on `aa1692f`, acceptance runs 1-3 failed on provider timeouts, runs 4-5 passed 10/10 at residue 0 (`20261121T050353Z-1a77f93f5182`, `20261121T050905Z-9ad57df30a9f`), local tag `v0.3.1`; **upgrade**: [from 0.3.0 to 0.3.1](../usage/upgrading-to-0.3.md#from-030-to-031)
- [2026-11-21 Dedicated `am_maint` maintenance role (rescue R6)](2026-11-21-am-maint-role.md): provisioning creates an optional `am_maint` role (`BYPASSRLS`, DML and EXECUTE, no DDL) from `AM_MAINT_PASSWORD`; maintenance jobs, the compose `retention`/`ragflow-tenants` services and the acceptance cleanup use `AGENTS_MEMORY_MAINT_DSN` (fallback: the owner DSN); memory gates 1105 + rehearsal 12 over `am_maint`; **upgrade**: re-run `platform_deploy.py init`
- [2026-11-21 Rescue Phase 13 closed (alias removal, platform rename, in 0.3.0)](2026-11-20-rescue-p13.md): Phase 13 exit run on the main QA database at 0019. Exit items 1-4 pass: no alias markers, `test_aliases_removed.py` 65 passed, no live `custom_services`, routes/tools (26)/`am --help` identical, `am 0.3.0`, `pytest -m "not e2e"` 2156 passed 0 failed, memory suite 1096, e2e 14 passed, memory gates 1103 + rehearsal, full `scripts/gate_local.sh` PASS on `35d84a6`. Fixes: e2e suites on `/am/v1` and the owner DSN, DB-free selftest and scanner-clean fixtures (`a9d374a`), `COV_FLOOR` re-baselined to 56 ([issue](../issues/2026-11-21-db-free-coverage-floor.md), `44f8afa`), a retired workspace's binding no longer counts as `legacy` (`35d84a6`). Live P13-1..P13-3 checks on :8009/:18081 pass. No two-pass acceptance, gate-block ticks or tag (decision 23)
- [2026-11-21 Rescue Phase 12 closed (row-level security, in 0.3.0)](2026-11-20-rescue-p12.md): Phase 12 exit run on the main QA database with 0019 applied. Exit items 1-5 pass: catalog and roles as specified, kill switch round trip 18 -> 0 -> 18 tables, RLS suites 67 passed, full `pytest -m "not e2e"` 2156 passed 0 failed (env skips only), memory gates PASS with the kill-switch rehearsal, 0 vendored files. Fixes: team memory index projections run as the writing member (`0441f13`, resolves [rls-index-projection-context](../issues/2026-11-21-rls-index-projection-context.md)) and the RLS test debt of earlier phases (`d74c1e6`). Live checks for P12-2..P12-8 on :8009/:18081, acceptance preflight ok, compose upgrade from a pre-RLS stack healthy. No rc3 items (decision 23)
- [2026-11-21 Rescue Phase 11 closed (several datasets per workspace, in 0.3.0)](2026-11-20-rescue-p11.md): Phase 11 exit run on the main QA database. Phase suites 240 passed 0 skipped after RLS test fixes (`f6b433c`), live second-dataset test 1 passed after `f04c728`, Workbench datasets UI 6 passed, `--only datasets` acceptance `20261120T230609Z-43683eae4952` PASS residue 0, task live checks on :8009/:18081 (owner-only routes, selector `NOT_FOUND` across teams, agent cites the named dataset in `llm` mode, gateway names `General,P11 gw`, native create/delete 403). Open: full pytest (54 failed 50 errors) and memory gates (29 failed 3 errors) on RLS test debt outside P11; new issue [memory index projections without an RLS context](../issues/2026-11-21-rls-index-projection-context.md); no rc2 items (decision 23)
- [2026-11-21 Rescue Phase 10 closed (per-workspace RAGFlow tenants, in 0.3.0)](2026-11-20-rescue-p10.md): Phase 10 exit run on the main QA database. Targeted suites 175 passed 0 skipped, live suites 13 passed, `status --json` legacy/failed/migrating 0 after migrating and purging 25 residue scopes, admin on 127.0.0.1:9381, no gateway service key, gateway deny/families/removal codes as specified. Fixes: named datasets no longer count as legacy (`6a920ca`), a model-profile failure parks the tenant in `failed` (`1d1d312`), acceptance preflight and tenancy scenario run maintenance over the owner DSN (`6aa2aaa`, `1baed31`), and P10 tests under RLS. Open: full pytest and memory gates still fail on the RLS test debt of other phases (0.3.0 release exit); no rc1 items (decision 23)
- [2026-11-21 Rescue Phase 9 closed (viewer annotations, in 0.3.0)](2026-11-20-rescue-p9.md): Phase 9 exit run on the main QA database (migrated 0016-0019 first). Jest 42 passed, oxlint and tsc clean, web-stage image has `amAnnotations` (4 JS files), targeted pytest 37 passed 0 skipped, previewer diff 17, `conf.json` `/workbench`, viewer UI suite 4 passed. Fix `9d07b36`: the chunk page no longer shows "File error" for a PDF (highlights wait for the highlighter's viewer) and the highlight layer stays above the text. Fix `47adf29`: viewer-flag tests run under RLS, `how_to_start.md` ledger row. Live: chunk page and search result preview list notes; a removed member sees "Could not load annotations". No 0.2.3 items (decision 23)
- [2026-11-20 Release 0.3.0](2026-11-20-release-0.3.0.md): Phases 9-13 shipped as one release (owner decision 23); Phase 9 viewer annotations in the RAGFlow PDF, text and Markdown previewers (FEAT-07), 16 previewer lines, jest 42/42, browser spec 4 passed; Phase 10 per-workspace RAGFlow tenants, shared tenant retired (ARCH-02), Agents, Memories and Files reopened to members (P10-13); Phase 11 several datasets per workspace (ARCH-09, migration 0017, limit 20, `datasets` acceptance scenario); Phase 12 row-level security (SECU-10, migrations 0018/0019, kill-switch rehearsal in the memory gates, RLS role preflight, [runbook](../usage/operations.md#row-level-security)); Phase 13 0.2 aliases removed (D-10) and the platform package moved to `extensions/platform/` (CODE-10); **release 0.3.0** (P13-4): version 0.3.0, `### 0.3.0` gate block, rescue plan closed; **release exit** 2026-11-21: full `scripts/gate_local.sh` PASS on `89b3d9b`, two consecutive acceptance passes 10/10 at residue 0 (`20261121T031321Z-4010c8f06f2a`, `20261121T032054Z-bcaf6911f274`), redaction ok, tenant status `legacy 0`, acceptance-suite fixes `c494bd5`, `bbde66d`, `929e6d8`, `89b3d9b`, local tag `v0.3.0`; **upgrade**: [upgrading to 0.3.0](../usage/upgrading-to-0.3.md)
- [2026-11-20 Rescue Phase 8 closed (0.2.2)](2026-11-20-rescue-p8.md): Phase 8 exit run on the main QA database: exit items 1-7 pass (targeted 110/0 skipped, dry run `[8,false]`, bootstrap ready with no mint, two consecutive 8/8 passes `20261120T100938Z-1ca4bd29fe6f` and `20261120T101200Z-1088f354b0c5` residue 0, budget bite rc 1, `redaction ok`, stale gates gone); review fix `1e9970d` (cleanup refuses non-team ids); live `:8009`/`:18081` checks incl. `NARRATIVE_FALLBACK` over remote MCP; default pytest 1726 passed, memory gates 846, full `scripts/gate_local.sh` PASS on `6287e79`, `v0.2.2` tagged locally
- [2026-11-20 Live acceptance suite (0.2.2)](2026-11-20-live-acceptance-0.2.2.md): `scripts/acceptance/run.sh` is the release oracle (eight scenarios, four personas, every surface, budget, redacted evidence, residue 0); O5-F1..F17 fixed; the superseded live gates retired; suite platform per-IP limit lifted and gateway dead-platform 503; two consecutive 8/8 passes `20261120T094225Z-08c922192382` and `20261120T094605Z-19d613308dad`, full `scripts/gate_local.sh` PASS on `814dd34`; **behavior changes**: 409 on key reuse, native sign-in errors, 256 KiB peer cap, `search_documents` bounds, agent deadline
- [2026-11-20 Rescue Phase 7 closed (0.2.1)](2026-11-20-rescue-p7.md): Phase 7 exit run: exit checks 1-5 pass (39 passed 0 skipped, parity doc no diff), review fixes `e74c869` (RAGFlow logout revokes the `ams_` token after workspace removal; live 200 then 401) and `d98ad4c` (test splits), version `0.2.1` (`2bf7366`), default pytest 1652 passed, memory gates 828, full `scripts/gate_local.sh` PASS on `2bf7366`, `v0.2.1` tagged locally
- [2026-11-20 Release rescue 0.2.1 closure (Phase 7)](2026-11-20-release-rescue-closure.md): Phase 7 folder hygiene, 500-line size guard, parity matrix generated from the verb registry and `am` examples doc-tested; links to every earlier phase record; the 0.3.0 [alias-removal ticket](../issues/2026-11-20-remove-0.2-aliases.md) and phases 8-13; SUITE 1647 passed, exit checks 1-5 pass, full `scripts/gate_local.sh` PASS on `71c0bb3`
- [2026-11-20 Rescue Phase 6 closed (0.2.0)](2026-11-20-rescue-p6.md): Phase 6 exit run: exit checks 1-9 pass on a compose stack from a fresh clone (preflight 1 on Compose 2.15.1 and 0 on 5.0.2, targeted suites 72/0 skipped, RAGFlow ports 0 on `0.0.0.0`, MCP `tools/list` 26 and 401 without a bearer, retention `failed: []`, no media under `docs/`, ledger complete, README tiers (a) 14/0 and (d) end to end), gateway decision logs credential-free, default pytest 1627 passed, memory gates 828, full `scripts/gate_local.sh` PASS on `1ed13e4`, `v0.2.0` tagged locally
- [2026-11-20 Interface contract 0.2.0](2026-11-20-interface-contract-0.2.0.md): release changelog and Phase 6 entry; what shipped in 0.2.0 phase by phase, the Phase 6 ops items (one env vocabulary, deploy preflight, loopback RAGFlow, vendored ledger, compose retention job, MCP over HTTP, gateway decision logs, onboarding, demo media out of git), and the release gate; **upgrade**: [upgrading to 0.2.0](../usage/upgrading-to-0.2.md)
- [2026-11-20 Rescue Phase 5 closed (0.2.0-rc2)](2026-11-20-rescue-p5.md): Phase 5 exit run: exit checks 1-7 pass on the main QA database and the local stack (UI and session suites 63/0 skipped, `node --check` 13 files, jest 9/9 and build, key count 1 to 1 on email sign-in, session survives a gateway restart, 0 `sk_am_` in sealed credentials, browser suite 16/16 EN/ZH light/dark), platform rate limits made env-tunable, `/workbench/` fixed, full `scripts/gate_local.sh` PASS on `4ca71fa`, `v0.2.0-rc2` tagged locally
- [2026-11-20 Human surfaces (rescue Phase 5, 0.2.0-rc2)](2026-11-20-human-surfaces.md): gateway sessions in Postgres without key minting, GoTrue removed, six bilingual Workbench task screens, one guide, two-way language sync, and the RAGFlow workspace chip with `<account> · <workspace>` nickname
- [2026-11-20 Rescue Phase 4 closed (0.2.0-rc1)](2026-11-20-rescue-p4.md): Phase 4 exit run: exit-check items 1-7 pass on the main QA database and the local stack (zh 401 envelope, root alias headers, 26 MCP tools with 0 credential args, CLI confirmation exit 3, Skill 721 words), memory gates 823/0, pytest 1510/0, full `scripts/gate_local.sh` PASS on `e1d92b1`, `v0.2.0-rc1` tagged locally
- [2026-11-20 Interface v1 with aliases (0.2.0-rc1)](2026-11-20-interface-v1-rc1.md): release changelog; verb registry, bilingual error catalog, 26 MCP tools with 12 hidden aliases, `/am/v1` with deprecated root aliases, `am` noun-verb CLI with profiles, Skill renamed `agents-memory`; **upgrade**: MCP configs add `mcp serve`, root retention enforce is a dry run
- [2026-11-20 Rescue Phase 3 closed (0.1.3)](2026-11-20-rescue-p3.md): Phase 3 exit run: exit-check items 1-9 pass on the main QA database and the local stack (dataset rename keeps the binding, annotations work with RAGFlow stopped, retention gate 30/30, native login 200/401, provisioning idempotent); `move_projections` converged; full `scripts/gate_local.sh` PASS on `c13faf3` (unit 621, memory gates 806, platform-db 528, e2e 11, image built); `v0.1.3` tagged locally.
- [2026-11-20 Phase 3 domain and data (0.1.3)](2026-11-20-0.1.3-domain-data.md): phase changelog; **behavior change**: team retention keeps documents unless `document_retention_days` is set; retention is a dry run by default in the library; annotations purge with their document, by age and as orphans (P3-7).
- [2026-11-20 Rescue Phase 2 closed (structure splits, internal)](2026-11-20-rescue-p2.md): `server.py`, `repo.py`, `cli.py`, `rate_limit.py` and `tracing.py` split under 500 lines as pure moves, one membership check, repo engine via `db.create_engine`; identical tools/list and `am --help`; full `scripts/gate_local.sh` PASS on `d8aae43` (unit 604, memory gates 669, platform-db 514, e2e 11, image built); no tag (internal phase).
- [2026-11-20 Rescue Phase 1 closed (0.1.2, not tagged)](2026-11-20-rescue-p1.md): Phase 1 exit run: full `scripts/gate_local.sh` PASS on `f4535eb` (unit 597 cov 64%, memory gates 660, platform-db 516, e2e 11, image built), `REQUIRE_DB` without a DSN exits 4, live Workbench chooser checks and `run_workbench_browser_e2e.py` pass; `v0.1.2` waits for the owner gate-record ticks.
- [2026-11-19 Local gate and honest gates (rescue Phase 1, 0.1.2)](2026-11-19-ci-green-and-test-honesty.md): hosted CI retired, `scripts/gate_local.sh` is the gate, DB skips fail it, dead console and hardening code gone, image builds on a fresh clone, status docs honest, release gate record added; full gate on `9a98099` FAIL on `secrets` (plan-doc literals) and `image` (local Compose 2.15.1), so the phase exit is open.
- [2026-11-20 Rescue Phase 0 closed (0.1.1)](2026-11-20-rescue-p0.md): Phase 0 exit run on `36158e9`: local gates green (memory gates 603/0, 29/29 removed-member), live reproductions 1-4 refused (403/401), `v0.1.1` tagged locally; host key rotation is the owner's pre-deploy action.
- [2026-11-19 Gateway deny-by-default hotfix (0.1.1)](2026-11-19-gateway-deny-by-default.md): Phase 0 isolation hotfix: RAGFlow routes outside the workspace allowlist return 403, live membership on every platform HTTP route, removed members' team keys revoked (0011), service key rotation runbook.
- [2026-11-21 Publish to main, demo release and cleanup](2026-11-21-publish-and-cleanup.md): records ticked, demo release, PRs #3-#13 merged, history-secrets waiver, branch cleanup.
- [2026-11-21 README and docs in plain language](2026-11-21-plain-language-docs.md): onboarding README, writing rule, 70 reader-facing pages rewritten, four facts corrected.
- [2026-11-19 Release rescue plan](2026-11-19-release-rescue-plan.md): 14-phase plan (0.1.1 → 0.3.0) closing all 204 review, reproduction and interface-design findings.
- [2026-11-19 secrets.env.example annotated by goal](2026-11-19-secrets-template-annotations.md): goal table, per-variable tags, 17 missing vars, shell-safe placeholder fix.
- [2026-11-19 Release-candidate review](2026-11-19-release-candidate-review.md): review + live reproduction of the 2026-11-17 release branch; not pilot-ready.
- [2026-11-17-ragflow-capability-repair.md](2026-11-17-ragflow-capability-repair.md) — restore workspace-owner access to shared RAGFlow model configuration
- [2026-11-16-team-management-personal-chats-locale.md](2026-11-16-team-management-personal-chats-locale.md) — owner-managed team membership, personal RAGFlow chats, restored server session, locale handoff
- [2026-11-16-ragflow-workspace-page-audit-guide.md](2026-11-16-ragflow-workspace-page-audit-guide.md) — workspace-scoped Search, clearer API denial messages, fail-closed entry, and a small Workspace guide link
- [2026-11-13-workspaces-and-annotations.md](2026-11-13-workspaces-and-annotations.md) — workspace selection and persistent annotation slice

## Also in this folder

- [2026-10-13-deep-test-baseline.md](2026-10-13-deep-test-baseline.md)
- [2026-10-13-deep-test-readiness-plan.md](2026-10-13-deep-test-readiness-plan.md)
- [2026-10-12-docs-index-cleanup.md](2026-10-12-docs-index-cleanup.md)
- [2026-10-04-mineru-retired.md](2026-10-04-mineru-retired.md)
- [2026-10-04-gap-closure-g1-g3.md](2026-10-04-gap-closure-g1-g3.md)
- [2026-10-03-wave4-owner-rulings.md](2026-10-03-wave4-owner-rulings.md)
- [2026-10-03-review-wave3-fixes.md](2026-10-03-review-wave3-fixes.md)
- [2026-10-03-review-wave2-fixes.md](2026-10-03-review-wave2-fixes.md)
- [2026-10-03-review-wave1-fixes.md](2026-10-03-review-wave1-fixes.md)
- [2026-10-03-multirole-review.md](2026-10-03-multirole-review.md)
- [2026-09-29-issue-register-sweep.md](2026-09-29-issue-register-sweep.md)
- [2026-10-03-review-lows-closure.md](2026-10-03-review-lows-closure.md)
- [2026-09-29-gap-closure-skill-teams-corpus-retention.md](2026-09-29-gap-closure-skill-teams-corpus-retention.md)
- [2026-09-29-real-user-acceptance.md](2026-09-29-real-user-acceptance.md)
- [2026-09-29-team-followups.md](2026-09-29-team-followups.md)
- [2026-09-29-m8-ci-lead-gates.md](2026-09-29-m8-ci-lead-gates.md)
- [2026-09-28-team-shared-memory.md](2026-09-28-team-shared-memory.md)
- [2026-09-27-team-shared-memory-design.md](2026-09-27-team-shared-memory-design.md)
- [2026-09-27-wedge-gap-closure-live.md](2026-09-27-wedge-gap-closure-live.md)
- [2026-09-27-forget-index-purge.md](2026-09-27-forget-index-purge.md)
- [2026-09-27-corpus-tenant-binding.md](2026-09-27-corpus-tenant-binding.md)
- [2026-09-27-recall-budgets-integrity.md](2026-09-27-recall-budgets-integrity.md)
- [2026-09-27-ci-smoke-corpus.md](2026-09-27-ci-smoke-corpus.md)
- [2026-09-27-corpus-live-integration.md](2026-09-27-corpus-live-integration.md)
- [2026-09-27-corpus-file-ingest-tools.md](2026-09-27-corpus-file-ingest-tools.md)
- [2026-09-27-embedding-blocker-fix.md](2026-09-27-embedding-blocker-fix.md)
- [2026-09-27-four-surface-parity.md](2026-09-27-four-surface-parity.md)
- [2026-09-27-pg-native-four-surfaces.md](2026-09-27-pg-native-four-surfaces.md)
- [2026-09-27-personal-memory-wedge-fixes.md](2026-09-27-personal-memory-wedge-fixes.md)
- [2026-09-27-personal-memory-scenario-audit.md](2026-09-27-personal-memory-scenario-audit.md)
- [2026-09-27-shared-memory-audit-docs-sync.md](2026-09-27-shared-memory-audit-docs-sync.md)
- [2026-09-27-mineru-test.md](2026-09-27-mineru-test.md)
- [2026-09-27-dashscope-test.md](2026-09-27-dashscope-test.md)
- [2026-09-27-native-model-config.md](2026-09-27-native-model-config.md)
- [2026-09-26-python-313-runtime.md](2026-09-26-python-313-runtime.md)
- [2026-09-26-main-is-current.md](2026-09-26-main-is-current.md)
- [2026-09-26-ragflow-uv-sync.md](2026-09-26-ragflow-uv-sync.md)
- [2026-09-26-demo-psycopg2-python-313.md](2026-09-26-demo-psycopg2-python-313.md)
- [2026-09-26-docs-folder-indexes.md](2026-09-26-docs-folder-indexes.md)
- [2026-09-26-ragflow-v0.27.2.md](2026-09-26-ragflow-v0.27.2.md)

- [2026-09-04-deployment-validation-m7.md](2026-09-04-deployment-validation-m7.md)
- [2026-09-04-identity-unification-m4.md](2026-09-04-identity-unification-m4.md)
- [2026-09-04-m5-ruling-and-history-scan-gate.md](2026-09-04-m5-ruling-and-history-scan-gate.md)
- [2026-09-04-orchestrator-slice-m6.md](2026-09-04-orchestrator-slice-m6.md)
- [2026-09-04-review-and-fix-m1-m3.md](2026-09-04-review-and-fix-m1-m3.md)
- [2026-09-04-wrap-up-live-run-fixes.md](2026-09-04-wrap-up-live-run-fixes.md)
