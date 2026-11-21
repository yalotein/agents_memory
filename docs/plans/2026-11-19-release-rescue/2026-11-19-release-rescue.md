# agents-memory Release Rescue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix every finding of the 2026-11-19 release-candidate review, harden the shipped features, and rebuild the UI, HTTP, MCP, CLI and Skill surfaces as one bilingual (EN/ZH) interface. Then, through 0.3.0, replace the shared RAGFlow tenant with native per-workspace RAGFlow isolation, allow several datasets per workspace, render annotations inside the RAGFlow document viewer, add Postgres row-level security as defense in depth, and gate every tag on one live acceptance suite.

**Architecture:** Phase 0 closes the reproduced isolation leaks on today's names and ships alone as 0.1.1. Phases 1-3 replace CI with one honest local gate (`scripts/gate_local.sh`), split oversized files by pure moves, and fix the data model. Phases 4-5 then rebuild every surface once, against one verb registry and one error catalog defined in the binding [interface contract](interface-contract.md). Old names remain as aliases for one release, and Phases 6-7 ship 0.2.0 and 0.2.1. Phases 8-13 are the 0.3.0 overhaul: P8 makes one live acceptance suite the release oracle (0.2.2), P9 adds annotations inside the RAGFlow viewer (0.2.3), P10 gives each workspace its own RAGFlow tenant and sealed token (0.3.0-rc1), P11 allows several datasets per workspace (0.3.0-rc2), P12 adds RLS (0.3.0-rc3), and P13 removes the 0.2 aliases, renames the platform package and ships 0.3.0.

**Tech Stack:** Python 3.13, FastAPI, FastMCP (`mcp==1.30.0`), SQLAlchemy on PostgreSQL 16, httpx, pytest (+ pytester, Playwright for `tests/ui`), vanilla ES-module JavaScript for the Workbench, vendored RAGFlow v0.27.2 (React/TypeScript, jest), Docker Compose >= 2.20, Apple Container for throwaway Postgres; no hosted CI (owner decision 4): `scripts/gate_local.sh` is the gate.

**Spec:** [review README](../../review/2026-11-19-release-candidate-review/README.md) (bottom line and reproduced bugs), [findings register](../../review/2026-11-19-release-candidate-review/01-findings-register.md), [interface contract](interface-contract.md). Phases 8-13 implement the overhaul designs O1 (per-workspace tenancy), O2 (datasets), O3 (viewer annotations), O4 (RLS) and O5 (live acceptance); their binding corrections are folded into the phase files and the [Overhaul alignments](#overhaul-alignments).

---

## Global Constraints

- Execute on a new branch cut from `0e8de3a` in a fresh worktree. Never modify `/Users/frankji/Projects/Yalotein/am-release`, never commit on `main`, and commit only at each task's commit step.
- The contract glossary, permission matrix, verb catalog and error model are binding. The only deviations are this plan's [Resolutions](#resolutions).
- `docs/` prose is English-only. Chinese appears only in exact quotes and in UI string tables: `locales/*.json`, `guide.html`, RAGFlow locale files, `cli/messages.py` and `error_catalog.py`.
- Every product file is 500 lines or fewer. The first substantive edit to an over-limit file starts with a pure-move split, proven by identical collected node ids. `ruff --fix` and import-only edits are exempt. Split timing follows the resolution "Split timing".
- Oversized test files are split only by the task that restructures them. `scripts/ci` harnesses slated for deletion are pruned; the rest become `KNOWN_EXCEPTIONS` with an issue record (P7-1).
- No TODO stubs. Delete dead code instead of restoring it. No speculative abstraction. Never weaken validation, security or data-loss protection.
- Tests use real Postgres via `AGENTS_MEMORY_TEST_QA_DSN` (loopback, database named `qa` or `test`) and never fake our own DB. RAGFlow, and platform HTTP in gateway policy tests, may be a recording `httpx.MockTransport`. Every runtime behavior also gets a live-check line.
- TDD per task: failing test, implementation, targeted run, live check, docs, commit. From P1-2 on, DB suites run with `AGENTS_MEMORY_REQUIRE_DB=1`.
- Migrations are applied forward-only and idempotently with `python -m extensions.memory.migrate`, and numbered 0011-0019 exactly as resolution (b) and the [Overhaul alignments](#overhaul-alignments) fix. Every migration 0011-0019 also ships a hand-run rollback, `extensions/memory/migrations/rollback/<name>.down.sql`, as package data outside `_discover`'s top-level glob; it is run by hand with the owner DSN and never applied automatically.
- Identity is native (owner decisions 7 and 21): accounts and tokens live in `agents_memory` (0014), passwords are hashed with stdlib `hashlib.scrypt`, sign-up is invite or operator only, and no auth dependency is added. After P5-2 no product code, config or non-historical doc mentions GoTrue, `SUPABASE_*`, `supabase_login.py` or `verify_supabase.sh` (secret-scanner patterns excepted).
- No hosted CI (owner decision 4). `bash scripts/gate_local.sh` (P1-2b) is the gate: ruff, tracked secret scan, collection, the default pytest run with the coverage floor, the real-Postgres memory gates plus the platform DB and e2e suites in a throwaway Apple Container Postgres (or `AGENTS_MEMORY_TEST_QA_DSN`), `node --input-type=module --check` for the Workbench JS, and the platform image build on a clean clone. Wherever a task or gate block says "CI green", read: the full-mode summary block (`mode: full`, `dirty=no`, `result: PASS`, `commit` = the exact sha) pasted into the phase or release changelog. Phase 0 predates the script and records its exit-check output instead. No task edits `.github/workflows/`; P1-6 deletes it. New DB-backed suites go under a testpaths root, so the gate picks them up with no script edit.
- From 0.2.2 on, every tag also needs two consecutive passes of `scripts/acceptance/run.sh --fleet up --require all` with residue 0, recorded in the tag's `### <version>` block in `docs/plans/2026-11-17-github-refresh.md` (owner decision 18).
- `ragflow/` is vendored: keep edits minimal and ledger each one in `ragflow/UPSTREAM.md` in the same commit (after P6-5, also a one-line notice in the file). After P1-4, `dist` is built through the Docker web stage.
- The gateway stays deny-by-default. Any newly allowed route needs a policy row, a test and a route-audit row in the same commit.
- Python and wire fields are snake_case; the frontend is camelCase. On 0.2.0 surfaces the wire uses `workspace_id`, `team_id` and `user_id`, never `tenant`, `sub` or `invitee_sub`.
- Aliases are added in 0.2.0 and removed in 0.3.0. Every alias emits a deprecation signal: HTTP `Deprecation` and `Link` headers, an MCP `DEPRECATED_NAME` warning, or a CLI/Skill stderr line.
- Human-facing text ships in EN and ZH together. JSON output, MCP schemas and Skill text are not localized.
- No secrets in docs, tests, logs, commits or live-check transcripts. Use env vars and placeholders (`<personal-key>`, `<qa dsn>`, `<project-ref>`). Never read or print `.env`, `.env.local` or `secrets.env`.
- Outgoing email goes only through `extensions/memory/mail.send_mail` (`MAIL_BACKEND=resend|smtp|none`). Unit tests use the recording backend; live checks send to `delivered@resend.dev` or the operator's own SMTP mailbox, and an unconfigured backend is recorded as skipped, never as a pass. One-time link tokens are stored hashed, travel only in the URL fragment, are never logged or returned over HTTP, and are redacted in transcripts.
- Every task updates `component-status.md` or `docs/usage` where behavior changes, plus the nearest index. Every phase ends with a dated changelog entry. The plan lives in `docs/plans/2026-11-19-release-rescue/`, with one file per phase.

## Review Focus

1. **Gateway path and query variants** (P0-4, with P0-3 for the denied families). Variants: trailing slash, repeated or bracketed query params (`?id=own&id=foreign`, `ids[]=`), dataset ids nested in JSON bodies (`search_config.kb_ids`, `meta`), HEAD/OPTIONS and case variants. One unpinned variant re-opens a cross-team read, so each needs a parametrized test.
2. **Membership change with warm state** (P0-3, re-run in P5-1). A removed member can keep access through the 3 s directory cache, the 60 s `dataset_document_cache`, or a stream opened before removal. P0-3 tests that the first request after removal is denied with warm caches, and documents that open streams end on their own. P5-1 re-runs that test against the Postgres session store.
3. **Upgrade on real data** (P3-3 and P3-7). After 0013, existing `team_policies` silently stop deleting documents. Legacy `<uuid>.txt` projections stay visible until `move_projections --apply` runs. A dataset renamed or squatted before deploy can bind the wrong scope. P3-3 adds an upgrade test on a seeded pre-0012 database: legacy name, squatted name, projections, and annotations without a dataset. P3-7 tests that a pre-0013 policy keeps documents.
4. **Human-text normalization** (P3-8, P3-9, P4-10, P5-7). Cases: `confirm_name` in NFC versus NFD or with full-width spaces (P3-8); mixed-case or Unicode emails (P3-9); CJK width in CLI tables (P4-10); `zh-Hant` and `ja` locales (P5-7).
5. **Credential transitions** (P4-3 and P5-2). An old Skill or CLI still sending `api_key` (now ignored) with no env key gets a bare `UNAUTHORIZED`. P4-3 asserts that the hint names `AGENTS_MEMORY_API_KEY`. Native session tokens have no refresh, so two tabs cannot race one; the session sweeper can still delete a row mid-request, and a platform 401 (expired, revoked or disabled account) must end the gateway session. P5-2 tests both.

## Owner decisions before execution

| # | Question | Recommended | Blocks |
| --- | --- | --- | --- |
| 1 | Accept the reduced member mode? Members lose RAGFlow Agents, Memories, Files, the API token and embed dialogs, provider settings, connectors, MCP servers and web-crawl upload. This reverses `docs/plans/2026-11-17-preserve-ragflow-capabilities.md` (present on the release branch only). | Accept. Reopen a family only with an ownership rule, a policy row and tests. (Agents, Memories and Files reopen in native mode under decision 14.) | P0-3, P0-4, P0-6 |
| 2 | Who rotates the RAGFlow service key and deletes unknown service-tenant tokens on every host that ran `0e8de3a`, and by when? | The owner, on every host, before the 0.1.1 deploy. No waiver for any host another person can reach. | P0-10 and the P1-6 release gate record |
| 3 | Deploy 0.1.1 as an emergency patch before branch protection and the release-gate record exist (P1-6)? | Yes, once the Phase 0 exit checks pass and CI on that commit is green. Record test results and live-repro codes in the changelog. The first fully gated tag is 0.1.2. | P0-10 deploy and tag step |
| 4 | Branch protection on the private repo needs GitHub Pro or Team, or a public repo. Which? | Enable the paid plan, or make the repo public after P6-10, and require the 3 CI checks on `main`. | P1-6 |
| 5 | Accept the retention behavior change? After 0013, existing policies stop deleting documents until `document_retention_days` is set. | Accept, with a changelog callout and an upgrade-notes line telling owners to set `document_retention_days`. | P3-7 |
| 6 | Team delete semantics: archive immediately, then fully purge on the next daily retention run (including both RAGFlow datasets), with no undo except restore from backup? | Yes. | P3-8, P4-6, P5-4 |
| 7 | Add-by-email needs the Supabase service-role key for the GoTrue admin lookup, which is unverified on Pigsty. Provide it? | Provide it through `secrets.env`. Until then, the UI and CLI fall back to `user_id` under Details. | P3-9, P5-4 |
| 8 | (Replaced by the overhaul.) Schedule ARCH-02 (per-workspace RAGFlow tenants), ARCH-09 (multiple datasets per workspace) and SECU-10 (RLS) in phases 10-12 instead of deferring them with issue records? | Yes. They close in P10-12, P11-5 and P12-7, and P7-3 files only the alias-removal ticket. | P7-3, P10-P12 |
| 9 | Demo media: publish it as draft release assets and squash-merge, or approve rewriting the origin branch history? | Release assets plus a squash merge. No history rewrite. | P6-10 |
| 10 | Commit the 2026-11-19 review folder and the passthrough issue, both untracked in the main checkout today, onto the execution branch? | Yes, in P0-10, so the hotfix changelog links resolve. | P0-10 |
| 11 | Accept the costs of per-workspace RAGFlow tenancy? About 4 Elasticsearch shards per tenant (roughly 250 tenants per node); every document re-embedded during migration; manual chunk edits and disabled-chunk flags lost; Markdown history exported to current members only, with past members' chats left unattributed; removed members' private chats stay invisible; chat and search embedding (beta) tokens stay off. | Accept. Run the migration dry run (`--json`) per workspace first and publish the counts in the rc1 changelog. | P10-2..P10-13 |
| 12 | On every deployment, enable the RAGFlow admin server bound to `127.0.0.1:9381`, create a dedicated provisioner superuser (not the bootstrap admin), and generate `AM_RAGFLOW_TOKEN_KEYS` and `AM_RAGFLOW_TENANT_SALT` in `secrets.env`? The salt can never be rotated, because tenant emails are derived from it. | Yes, once per deployment through `gen_secrets.sh`. Back up the salt together with the database backups. | P10-3, P10-5, P10-8 |
| 13 | Accept these migration and downtime windows: a per-workspace write freeze while documents migrate; table locks while 0016-0019 apply; a compose restart when RLS is enabled; retiring the legacy path only after `ragflow_tenants_cli status` shows legacy 0 on every deployment? | Announce one window per release candidate. Run P10-12 only when legacy is 0 everywhere. | P10-9 (apply step), P10-12, P11-1, P12-7 |
| 14 | Reopen RAGFlow Agents, Memories and Files to members in native mode, using decision 1's own clause? All members of a workspace share its tenant's agents and files, and an agent built by a removed member keeps running until an owner deletes it. | Accept. The API token and embed dialogs, provider settings, connectors and MCP servers stay closed. | P10-8 (policy rows), P10-13 |
| 15 | Accept these dataset rules: at most 20 document datasets per workspace; create, rename and delete are owner-only; names are stored in Postgres only, with no RAGFlow rename sync; no per-dataset retention override? | Accept all four. | P11-1, P11-3, P11-7, P11-9 |
| 16 | Run cross-tenant maintenance (retention, the projection mover, the tenant reconciler, the migrators) on the existing owner DSN (`AGENTS_MEMORY_MIGRATE_DSN`) instead of a new `am_maint` BYPASSRLS role? And before 0019, re-mint active legacy keys whose tenant is neither the user's personal scope nor a `team_` scope? | Accept. Record `am_maint` as an issue (P12-8); adopting it later is a DSN swap. Run the re-mint preflight inside the window. | P12-5, P12-7 |
| 17 | Keep the real-LLM leg in `run.sh --require all`? It needs a model key and GoTrue test-account secrets in `secrets.env`, and is capped at 20 calls and 80k tokens per run. | Keep it. Without it the assistant scenario only proves the memory-only path. | P8-8, P8-13 |
| 18 | Require two consecutive passes of `run.sh --fleet up --require all`, with residue 0, before every tag from 0.2.2 on? | Yes. Record both run ids in each tag's gate block. | P8-13, P9-6, P10-13, P11-10, P12-8, P13-4 |
| 19 | Retire the superseded live gates (`gate_*`, `realuser`, `strict_live_gate`, `smoke_live_stdio`, `run_gate.sh`) in 0.2.2 instead of keeping them alongside the acceptance suite? | Yes. They duplicate the suite and cannot survive 0.3.0 (O5-F13). | P8-13 |
| 20 | Rename the platform package to `extensions/platform/` in 0.3.0 without the re-export facade that the CODE-10 fix suggested? | Yes. A facade would add a new alias in the very release that removes aliases. The upgrade notes list the module-path change. | P13-3 |

## Owner answers (2026-11-19)

The owner answered every decision above. Where an answer differs from the recommendation,
the "Plan impact" column says what changes. A revision pass applies those changes to the
phase files.

| # | Answer | Plan impact |
| --- | --- | --- |
| 1 | Accept the reduced member mode | none |
| 2 | The owner rotates the RAGFlow service key on every host before the 0.1.1 deploy | none |
| 3 | Deploy 0.1.1 as an emergency patch once the Phase 0 exit checks pass | "CI green" becomes "the local gate is green" (see 4) |
| 4 | **No CI. Disable the GitHub workflows.** | **Changed.** Remove the CI jobs and branch protection (P1-6). One local gate command replaces every "CI green" gate: lint, unit tests, the real-Postgres memory gates in Apple Container, and the image build. Its output is recorded in each release changelog. The P8 acceptance suite (two passes) is the release gate. |
| 5 | Accept the separate `document_retention_days` | none |
| 6 | Team delete archives first, then purges on the next retention run | none |
| 7 | **No Supabase.** All identity lives in Postgres: a dedicated database, role and schema. This is a general option that also covers Supabase's Postgres used as plain Postgres. | **Changed.** Native accounts (email plus password hash) in the `agents_memory` schema. Sign-up is invite or admin only (see 21). Add-by-email is a lookup in our own table, with no admin key. The GoTrue and JWT code, the `SUPABASE_*` configuration, and the GoTrue test accounts in P8 are removed. Provisioning works against any Postgres, with database, role and schema created by one script. |
| 8 | Settled by the overhaul: ARCH-02, ARCH-09 and SECU-10 close in P10-P12 | none |
| 9 | Release assets plus a squash merge for the demo media | none |
| 10 | Commit the review folder and the new docs on the rescue branch in P0-10 | Also carry `secrets.env.example`, `docs/usage/keys/`, this plan, and the `_dsn.py` quote fix with its test |
| 11 | Accept the per-workspace tenancy costs | none |
| 12 | Admin server, provisioner superuser and tenant secrets generated by `gen_secrets.sh` | none |
| 13 | One maintenance window per release candidate | none |
| 14 | Reopen Agents, Memories and Files in native mode | none |
| 15 | Accept all four dataset rules | none |
| 16 | Use the migration DSN for maintenance; run the re-mint preflight | none |
| 17 | Keep the real-LLM leg in the required gate | Its GoTrue test-account secrets are replaced by native test accounts (see 7) |
| 18 | Two consecutive acceptance passes per tag from 0.2.2 | The release gate, given 4 |
| 19 | Retire the superseded live gates in 0.2.2 | none |
| 20 | No compatibility shim for the package rename | none |
| 21 | New: who can create an account? **Invite or admin only.** | An operator creates the first account with the CLI. Owners create accounts or invite by email, which creates a pending account. There is no public sign-up. |
| 22 | New: email delivery? **Resend or SMTP.** | **Changed.** A mail adapter with two backends selected in `secrets.env` (`MAIL_BACKEND=resend\|smtp\|none`). It sends invites, password reset and magic-link sign-in. With `none`, the operator uses CLI reset as the fallback. |
| 23 | 2026-11-20: release path after 0.2.2? **Finish 0.2.2, then ship Phases 9-13 together as one 0.3.0.** | **Changed.** No 0.2.3, 0.3.0-rc1, rc2 or rc3 version bumps, tags or per-release acceptance runs. P9-P13 run as one dependency graph (P9 alongside P10), with per-task tests, one review pass over the whole 0.3.0 diff, and one exit that runs every phase's exit checks, `gate_local.sh` and the two-pass acceptance once before tagging `v0.3.0`. |

## Phase map

| Phase | File | Release | Goal | Exit check summary | Tasks |
| --- | --- | --- | --- | --- | --- |
| P0 | [phase-0-isolation.md](phase-0-isolation.md) | 0.1.1 security hotfix | Close the reproduced isolation leaks on today's names; rotate the service key | ruff clean; pytest and memory gates 0 failed; 0011 applied; live curl loop: denied families 403, removed member's team key 401/404, old service token rejected | 10 |
| P1 | [phase-1-ci-honest-gates.md](phase-1-ci-honest-gates.md) | 0.1.2 (first gated release) | Local gate green and trustworthy; CI retired; dead console and dead hardening code gone | `bash scripts/gate_local.sh` result PASS in full mode; `REQUIRE_DB=1` without a DSN exits 4; image builds on a fresh clone; no stale counts in docs; `.github/workflows/` removed | 7 |
| P2 | [phase-2-structure.md](phase-2-structure.md) | none (ships inside 0.1.3) | Pure-move splits of server, repo, cli, rate_limit, tracing; one membership check | every listed file <= 500 lines; identical node ids, `tools/list` and `am --help`; live stdio smoke | 4 |
| P3 | [phase-3-domain-data.md](phase-3-domain-data.md) | 0.1.3 | Dataset binding by id, memory projections moved, Postgres-owned annotations, lifecycle, safe retention, team archive, invites; native accounts with invite-only sign-up, one provisioning script, mail adapter for invites, password reset and magic links | 0012, 0013 and 0014 applied; `move_projections` idempotent; renamed dataset still bound; annotations list with RAGFlow down; native sign-in and `am admin users` live; provisioning script idempotent; mail live check per backend (none exits 4 MAIL_NOT_CONFIGURED) | 12 |
| P4 | [phase-4-interface-v1.md](phase-4-interface-v1.md) | 0.2.0-rc1 | One registry and catalog drive MCP, `/am/v1`, CLI and Skill, with aliases | parity and schema suites pass; zh 401 envelope; Deprecation header on root routes; 26 canonical tools; CLI exit codes; SKILL.md <= 900 words | 12 |
| P5 | [phase-5-human-ui.md](phase-5-human-ui.md) | 0.2.0-rc2 | Postgres sessions without key minting; bilingual task-screen Workbench; language sync; RAGFlow chip | UI and session suites pass; key count unchanged on sign-in; session survives restart; no plaintext key in `gateway_sessions`; Playwright EN/ZH light/dark | 8 |
| P6 | [phase-6-ops-release.md](phase-6-ops-release.md) | 0.2.0 | Env vocabulary, preflight, bootable loopback RAGFlow, ledger, retention job, remote MCP, logging, onboarding, media, gate | preflight and compose checks; ops tests pass; remote MCP 26 tools with a key, 401 without; ledger loop empty; gate record ticked | 11 |
| P7 | [phase-7-structure-docs.md](phase-7-structure-docs.md) | 0.2.1; opens 0.3.0 alias removal | Folder hygiene, size guard, generated docs, alias-removal ticket; plan stays open with Next = P8 | layout, docs-CLI and parity tests pass; generated parity doc has no diff; modularity issue resolved; alias ticket indexed | 3 |
| P8 | [phase-8-live-acceptance.md](phase-8-live-acceptance.md) | 0.2.2 | One live acceptance suite (`scripts/acceptance/run.sh`) becomes the release oracle; the 17 O5 defects are fixed; superseded live gates and the realuser kit are retired | ruff clean; acceptance and P8 unit suites 0 failed; full pytest and memory gates green; `--dry-run` lists 8 scenarios offline; `ragflow_bootstrap.py --check` exits 0; two `--fleet up --require all` runs 8/8 PASS, residue 0, within 20 LLM calls and 80k tokens; forced over-budget run exits 1; evidence redaction scan clean; no `test_*` containers; `test_no_stale_gates.py` passes; v0.2.2 tagged with its gate block | 13 |
| P9 | [phase-9-viewer-annotations.md](phase-9-viewer-annotations.md) | 0.2.3 | Members read, create and delete workspace annotations inside RAGFlow's PDF, text and Markdown previewers through the 0.2.0 tool surface (FEAT-07 remainder) | ragflow/web jest, oxlint and `tsc --noEmit` pass; web-stage build contains `amAnnotations`; viewer-flag, identity and vendored tests 0 failed; previewer diff since v0.2.2 <= 24 lines, each touched file with notice and ledger row; Playwright viewer spec passes; two acceptance passes; v0.2.3 tagged | 6 |
| P10 | [phase-10-workspace-tenants.md](phase-10-workspace-tenants.md) | 0.3.0-rc1 | Every workspace gets its own RAGFlow tenant and sealed token; gateway and platform route by workspace; documents, chats and annotations migrate resumably; the shared-tenant pins and the gateway's service key retire (ARCH-02) | tenancy unit suites 0 failed; live cross-tenant, admin, tenants and migrate tests pass; `ragflow_tenants_cli status --json` legacy 0, failed 0; 9381 on loopback only; no `RAGFLOW_API_KEY` in the gateway env; curl: removed member 403 then 401, token mint and dataset create 403, members see Agents, Memories, Files; two acceptance passes with tenancy, residue 0; v0.3.0-rc1 tagged | 13 |
| P11 | [phase-11-workspace-datasets.md](phase-11-workspace-datasets.md) | 0.3.0-rc2 | A workspace owns one default and up to 20 named document datasets; owners manage them via `/am/v1` and the Workbench; MCP tools take an optional `dataset_id` and search every visible dataset (ARCH-09) | dataset unit suites 0 failed; full pytest and memory gates green; live `second_dataset` and Workbench datasets UI specs pass; two acceptance passes with datasets; product files <= 500 lines; no `ragflow/` diff since rc1; v0.3.0-rc2 tagged | 10 |
| P12 | [phase-12-rls.md](phase-12-rls.md) | 0.3.0-rc3 | Postgres enforces workspace isolation under the application role via policies on `am.tenant`/`am.user`, checked context on every connection path, definer lookups, and a rollback kill switch (SECU-10) | `relrowsecurity` true after 0019, false after its down file; `am_app` has no BYPASSRLS; no-context session sees 0 rows; legacy-key preflight 0; RLS suites 0 failed; full suite under 0019; memory gates with kill-switch rehearsal; no `ragflow/` diff; two acceptance passes under 0019; v0.3.0-rc3 tagged | 8 |
| P13 | [phase-13-release-0.3.0.md](phase-13-release-0.3.0.md) | 0.3.0 | Remove every 0.2 alias (D-10), move the platform package to `extensions/platform/` without a facade, ship 0.3.0 with upgrade notes | no `Deprecation`/`DEPRECATED_NAME`/`IGNORED_ARGUMENT` in `extensions/`; `test_aliases_removed.py` passes; no `custom_services` outside historical docs; node ids, route table, `tools/list` (26) and `am --help` identical across the move; `am --version` 0.3.0; CI and gates green; two acceptance passes; v0.3.0 tagged | 4 |

Total: 121 tasks (67 in P0-P7, 54 in P8-P13). Dependencies are listed per task in each phase file.

## Resolutions

Each line names the conflict between design streams (A-H, contract I-n) and the binding decision.

- **(a) Workbench MCP console:** E-2 restores it, but I-15 deletes it, and the contract wins. P0-1 deletes only the stale assertion at `tests/test_memory_web_api.py:135`. P1-1 deletes the dead console, the A2A carve-out, "More MCP tools", `#workspace-tools`, the assertion at `:136` and the console e2e steps. Task screens arrive in P5-4 and P5-5. There is no Tools button.
- **(b) Migration numbering:** the final numbers are 0011 `revoke_removed_member_keys` (P0-9, data-only backfill), 0012 `scope_datasets` (P3-2, with `purpose` and the annotation document index), 0013 `membership_lifecycle` (P3-6, absorbing B's `team_archive`), 0014 `native_accounts` (P3-10, accounts plus the one-time auth tokens for invite, reset and magic link) and 0015 `gateway_sessions` (P5-1). There is no teams `AFTER DELETE` trigger, and `test_migrate_packaging` asserts the numbering is contiguous. Numbering continues with 0016-0019 under [Overhaul alignments](#overhaul-alignments).
- **(c) Error localization:** there is one catalog, `extensions/memory/error_catalog.py` (P4-2): code -> http, exit, en, zh, hint_en, hint_zh. HTTP chooses the language by `Accept-Language`, then the `am_ui_language` cookie. MCP and the Skill carry `message_zh`. The UI keeps no client error dictionary. H's `gateway_messages.py` and `errors.<CODE>` keys are not created. P0-3 introduces `ROUTE_NOT_ALLOWED`, `OUTSIDE_WORKSPACE` and `NO_SESSION` under their final names.
- **(d) Current paths versus `/am/v1`:** Phase 0 fixes today's root paths, fields and error shapes. `/am/v1` arrives in P4-5..P4-7. Root routes stay as aliases with `Deprecation` and `Link` headers and are removed in 0.3.0 (ticket in P7-3). New capabilities exist only under `/am/v1`.
- **(e) Team keys in Phase 0:** team keys keep working on `/agent`, `/prompt-templates`, `/a2a/*` and `/memory/tools`, with a live membership check per request (P0-8), and management routes return 403 for them. `remove_member` revokes team keys in the same transaction, and 0011 backfills orphans (P0-9). The pinned-key vocabulary lands in P4-2, P4-5 and P4-9.
- **(f) Gateway sessions:** the contract's PUT/GET/DELETE `/workbench/session` interface is kept, with F's storage. The cookie carries only an opaque id. The credential is sealed in `gateway_sessions` (0015) with AES-GCM under HKDF(session id), AAD = session hash. Limits: 5 sessions per account, a 300 s sweeper, 503 with no DSN. The credential is a personal key or a native session token (`ams_`, 8 h, no refresh; owner decision 7), pinned keys cannot open sessions, and nothing mints a key. This overrides I-14's "cookie stores the JWT plus a refresh token".
- **(g) Gateway file order:** P0-1 applies the ruff edits. P0-2 then pure-moves `web_gateway.py` into `gateway/{app,sessions,ownership,datasets,proxy,policy}.py`, leaving shims of 10 lines or fewer that are never edited again. H-2 merges into P0-3, and H-4 is dropped.
- **(h) Verb registry, exit codes, CLI modules:** `extensions/memory/verbs.py` is the single registry, with hand-declared rows and argument specs derived from the live FastMCP schemas. Exit codes live in `error_catalog.py`. The CLI becomes the package `extensions/memory/cli/`, pure-moved in P2-3 and rewritten in P4-8..P4-10. G-5's interim generator, G-14's flat `cli_*.py` files and the `recall-memories` override are dropped.
- **(i) Workbench modules:** the module list is fixed: `app.js` (boot plus a hash router for `#/workspaces`, `#/teams/<team_id>`, `#/annotations`, `#/memory`, `#/keys` and sign-in), `api.js`, `i18n.js`, `theme.js`, `ui.js`, `screens/*.js`, `guide.html` plus `guide.js`, `locales/{en,zh}.json`, `style.css`, `favicon.svg` and `package.json`. Assets are served against a `WORKBENCH_ASSETS` frozenset. Hash routing keeps the gateway-absent 404/405 probe working.
- **(j) Naming:** the [contract glossary](interface-contract.md#3-glossary) binds the EN and ZH labels (Workspace, Dataset, Access key, Sign out, app name `agents-memory`). Every human-facing string that uses a deprecated synonym from that glossary, including "Team space" and corpus, is replaced. The RAGFlow chip reads `<kind> · <name>`.
- **(k) Memory projections:** D-4/D-5 are adopted. Projections live in a hidden per-workspace dataset bound as `scope_datasets(scope_id, purpose='memory')`, not under a `<scope>::memory` scope id. The gateway pins to the `purpose='documents'` dataset, and `move_projections` (P3-3) migrates legacy projections.
- **KeyResolver home:** it moves to `server_auth.py` with `KeyResolverProtocol` in P2-1. Phase 0 imports it from `extensions.memory.server`, and B's `key_resolver.py` is rejected.
- **app.py split names:** B-1's `app_routes_{auth,keys,agent,teams,invites}.py` are used (P0-7). There is no `api_v1.py`: P4-5 mounts the same modules under `/am/v1`, and `app_aliases.py` holds the root aliases.
- **RAGFlow member-mode flag:** the presence of `appConf.workbenchUrl` is the flag, and `restrictToWorkspace` is rejected.
- **Language sync:** the order is the `am_ui_language` cookie, then `localStorage.lng`, then `navigator.language`, then `en`, and every change writes both stores. The gateway answers `PATCH /api/v1/users/me` with exactly `{language}` locally (P0-3). `/workbench/language` becomes PUT 204 with POST as an alias. The Workbench boot POST and `amUiLanguage` go in P5-7.
- **CLI and Skill language:** the contract wins. CLI human output and errors are EN/ZH by `--lang`, then `AM_LANG`, then `LANG`, and `--json` is never localized. The Skill stays English, and its envelopes carry `message_zh`.
- **Membership flow in the UI:** contract D-5 applies. Owners add members by email through a lookup in `agents_memory.accounts`; an email with no account creates a pending account and an invite (owner decision 21). The `user_id` fallback under Details requires an existing, non-disabled account. Invites are HTTP and CLI only.
- **Assistant and A2A in the Workbench:** there are no agent, A2A or prompt screens. The `/agent` workspace fix happens in the API (P4-7), and chat lives in RAGFlow Chats.
- **Team delete:** the contract's DELETE interface (owner-only, `confirm_name`, 204, "Irreversible") is implemented as B-8's archive, and the next retention run fully purges the team, including both datasets and their bindings. There is no hard delete and no trigger.
- **Retention verbs and defaults:** P0-8 deletes `web_admin.py`, and the root POST stays. P3-7 adds `dry_run=True` and `document_retention_days`, with current callers passing `dry_run=False` until 0.2.0. In 0.2.0 PUT is the setter, POST `.../retention/runs` defaults to a dry run, and the root POST enforce aliases runs.
- **Retention CLI verb** (contract alignment): the CLI path is `am teams retention run <team-id>`, matching HTTP `runs` and P6-6. The current `enforce` becomes a hidden alias. A real run confirms (TTY prompt or `--yes`), and `--dry-run` previews.
- **Credentials in MCP arguments:** contract I-3 wins. Credentials come from the request contextvar (HTTP RPC and MCP-HTTP), then `AGENTS_MEMORY_API_KEY`, then the keyring alias env. During 0.2.x a sent `api_key`, `key_alias` or `dataset_id` is ignored with a warning.
- **Document role gating:** owner-only upload and delete is rejected. Members upload, parse, list and search documents.
- **UI test harness:** UI behavior is covered by Python Playwright specs under `tests/ui` (marker `e2e`, run as a live check) plus browser-free contract tests in the local gate. The old e2e script is pruned in P1-1 and deleted in P5-5.
- **Gateway test fakes:** one recording `httpx.MockTransport` fakes RAGFlow and the platform, for policy tests only. Membership and sessions are proven on the QA Postgres and by live checks.
- **Canonical noun in module names:** the noun is "documents": `server_tools_documents.py`, `repo_documents.py`, `ragflow_documents.py`, `retention_documents.py`.
- **Split timing:** Phase 0 splits `web_gateway.py` (P0-2), `app.py` (P0-7) and the `teams.py` invites (P0-9). Phase 2 splits `server.py`, `repo.py`, `cli.py`, `rate_limit.py` and `tracing.py`. `ragflow_index.py` (P3-1) and `retention.py` (P3-7) are split at the start of their tasks, and folder hygiene happens in Phase 7. Each split proves identical node ids, plus the route table, `tools/list` and `am --help` where relevant.
- **Phase 0 gate scope:** P0-1 runs first and makes ruff, pytest collection, the no-DB unit run and `run_memory_gates.sh` pass at `0e8de3a`, so the hotfix tasks land on a green local run, and Phase 0 exits with 0 failures. `scripts/gate_local.sh` arrives in P1-2b; Phase 0 evidence is its exit-check output under QA-PG.

### Overhaul alignments

Each line names the conflict between an overhaul design (O1-O5) and this plan, and the binding decision for phases 8-13. Phases 8+ assume phases 0-7 have landed and use the names those phases create.

- **Migration numbering:** O1, O2 and O4 each used 0014 or 0015, but resolution (b) fixes 0011-0015: P3-10 owns 0014 and P5-1 owns 0015. Numbering continues in phase order: 0016 `ragflow_tenants` (P10-2), 0017 `workspace_datasets` (P11-1), 0018 `rls_prepare` (P12-1), 0019 `rls_enable` (P12-7). `tests/test_migrate_packaging.py` keeps the contiguity check, and contract §8 gains the four rows.
- **Rollback files vs forward-only migrations:** migrations still apply forward-only and idempotently. Every migration 0011-0019 also ships `extensions/memory/migrations/rollback/<name>.down.sql` as package data, outside `_discover`'s top-level glob, run by hand with the owner DSN. 0011 down only deletes its `schema_migrations` row (re-activating revoked keys would be a security regression); 0013 down refuses while any team is archived; 0016 down refuses while any sealed token exists; 0017 down refuses while `::ds::` rows exist; 0019 down is the RLS kill switch.
- **`scope_datasets` purpose column (O2):** O2's generated `purpose` and `<ws>::memory` key clash with P3-2's real `purpose` column, PK `(scope_id, purpose)` and `(ws,'memory')` row. 0017 reuses them and adds generated `workspace_id = split_part(scope_id,'::',1)`, generated `is_default` (plain key and purpose `documents`), `name` (1..64, trimmed, no control characters) and `created_by`. Named datasets are rows `('<ws>::ds::<key>','documents',id)`; a CHECK allows only `<ws>` or `<ws>::ds::<key>`, and `::ds::` rows only with purpose `documents`. There is no `::memory` key; O2's memory-classification tests are rewritten against `purpose`.
- **O1 tenant table vs `scope_datasets`:** `ragflow_tenants` (scope_id PK, status, token_sealed, key id) and `ragflow_migration_items` stay separate; `scope_datasets` remains the only dataset binding. "Legacy" means a `(ws,'documents')` row whose tenant is not active. Cutover compare-and-sets only that row; the `(ws,'memory')` row stays on the service tenant (resolution k).
- **Dataset listing surface:** O1-7's `list_datasets` tool and `dataset_ids` argument are dropped in favour of O2's `list_workspaces[].datasets[]` and single optional `dataset_id`. MCP stays at 26 tools.
- **Gateway module placement:** native rules are rows in `gateway/policy.py` `RULES`; routing goes in `proxy.py` and `app.py`, ownership in `ownership.py`. `gateway/tenant_tokens.py` is the only new module (no `native_policy.py`). P10-12 deletes the shared-tenant pin helpers from `datasets.py`, which keeps the P0-4 PUT strip and later gains the P11-8 name rewrite.
- **O2 shared-tenant gateway work:** O2 runs after O1 and is native-only, so its shared-tenant hardening (I-1..I-6, `type=filter`, the chat allowlist union, the old-platform fallback) is dropped. Dataset deletes use the workspace token through `RagflowIndex.for_scope`.
- **Native dataset create and delete:** from P10-8, `POST /datasets` and `DELETE /datasets*` return 403 `ROUTE_NOT_ALLOWED`. Create, rename and delete exist only on the owner `/am/v1` routes (P11-4). There is no `DATASET_PROTECTED` code and no `dataset_delete` scope.
- **RAGFlow member-mode flag:** no `nativeWorkspace` or `restrictToWorkspace` flag. O3 gates on `appConf.workbenchUrl` (injected by P0-6, survives a dist rebuild). O1's re-enabling of Agents, Memories and Files lands in P10-13 by deleting P0-6's filter for those families. Settings stays Profile-only because P0-3 answers `PATCH /users/me` locally (language only), which also closes O1-H3; `PATCH /users/me/models` is denied.
- **New error codes and warnings:** all go into `error_catalog.py` with EN/ZH text and hints, raised as `MemoryError(code=...)`: `WORKSPACE_PREPARING` (503, exit 4, `Retry-After`; a warning on degraded reads; P10-6), `MODEL_UNAVAILABLE` (503, exit 4, `details.reason`; P10-4), `DATASET_LIMIT_REACHED` (409, exit 7; P11-3), `AUTH_PROVIDER_UNAVAILABLE` (503, exit 4; P8-11), and the warnings `MIXED_EMBEDDINGS` (P11-2) and `NARRATIVE_FALLBACK` (P8-7). Idempotency reuse is `CONFLICT` with `details.object='idempotency_key'`; a foreign `dataset_id` is `NOT_FOUND` with `details.object='dataset'`. Gateway errors on `/api` and `/v1` keep RAGFlow's `{code,message,data}` shape.
- **Operations, verbs and the catalog:** `datasets.list|create|update|delete` become control-plane rows in `verbs.py` (`mcp=None`) plus contract §5 rows, with CLI commands in the `cli/` package (resolution h); no `cli_datasets.py`. O1's operator tool stays `python -m extensions.memory.ragflow_tenants_cli`, like `move_projections` and `retention_job`, and is not an `am` verb. O3 and O5 add no verbs.
- **Contract versioning:** contract §1-§8 stay the 0.2.0 contract; new rows added by the overhaul are marked with their phase. A new §9 "Amendments after 0.2.0" lists each changed rule: `search_documents` `top_k` 1..20 (P8-4), `list_workspaces` `ragflow_status` (P10-6), the dataset routes and verbs (P11-4), the `dataset_id` input selector on six tools and `datasets[]` (P11-5), the new codes and warnings, and migrations 0016-0019.
- **Workbench modules and RAGFlow locale keys:** `screens/datasets.js` is a dialog module imported by `screens/workspaces.js`, with no hash route and no retention select; the dataset select lives in `screens/annotations.js`. O3's strings are static `amAnnotations` keys in `ragflow/web/src/locales/{en,zh,zh-traditional}.ts`, covered by P5-8's parity test (no `locales.ts`, no `addResourceBundle`). The panel reads P5-2's `GET /workbench/session` once per mount and `workspaceKind` from `conf.json`.
- **Viewer annotation transport and errors (O3):** `amTool` uses the P5-2 identity path (`IDENTITY_PATH_RE` `tools/[a-z_]+`) with `X-AM-Workbench: 1`, and one identity-test row pins the annotation tools. No new cookie-tool allowlist; the XSS residual risk stays documented from P5-2. Errors use the P4-2 envelope and show `message_zh` or `message` by the active language.
- **Annotation delete audit (O3):** no content snapshot in the audit event, because it would outlive retention and purge (P3-5, P3-8). Deletes stay irreversible and are audited by verb, actor and ids. `can_delete` uses `CAN_DELETE_SQL`, and `test_can_delete_matches_delete_outcome` pins it to P3-5's in-transaction role read.
- **Vendored ledger timing:** every vendored commit (P9-2..P9-5, P10-1, P10-13) adds its own `ragflow/UPSTREAM.md` row and notice line in the same commit, checked by P6-5's notice tests. There is no separate ledger test, and O1's checks are appended to the existing `tests/test_vendored_ragflow.py` (P6-3).
- **Browser and live test placement:** UI tests are `tests/ui/test_ragflow_viewer_annotations.py` and `tests/ui/test_workbench_datasets.py` (Python Playwright, `AM_UI_*` fixtures); no `scripts/ci` e2e script and no npx spec. Live checks become the acceptance scenarios tenancy (P10-11) and datasets (P11-10); the outsider viewer check joins the documents scenario. The component live pytest files under `tests/extensions/` stay.
- **Revocation lag assumptions:** O1, O2 and O5 assumed a 3 s directory cache, which P0-3 deleted. Tests assert denial on the first request: `/api/*` 403 `OUTSIDE_WORKSPACE` then 401 `NO_SESSION`; `GET /workbench/session` 404 `WORKSPACE_NOT_AVAILABLE`. O1's forced termination of open streams is not built; per P0-3, open streams end on their own.
- **Cutover re-entry (O1-F3):** no re-entry and no `ragflow_scope`/`ragflow_mode` session columns. The gateway re-validates membership by `workspace_id` and reads tenant status and dataset ids on every request, so cutover takes effect on the next request.
- **Tenant lifecycle hooks:** account deletion and team restore do not exist in the plan, so those hooks are dropped. Purge is `retention_documents.purge_archived_team` (P3-8), which calls `on_purge`. Personal tenants retire through `ragflow_tenants_cli retire`. In native mode retire removes the documents datasets; the memory dataset is deleted with the service key.
- **Agent retrieval path:** P10-7 moves agent retrieval to `repo.search_corpus` through the workspace index and deletes `ragflow_mcp.py` and its tests. P11-5 passes the list of visible datasets.
- **O5 findings already closed:** O5-F14 and the text-leak half of O5-F1 are closed by P3-1 (degraded flag, type-only logging) and P4-3. P8-4 adds regression tests and the input bounds inline in `server_tools_documents.py`; there is no `documents_bounds.py`.
- **O5 needs from earlier phases:** P0-3 exports `policy.DENIED_FAMILIES`, used by its test, the route audit and P8-12. The kit parses the `move_projections --json` dry run (`moved=0, deleted_stale=0, failures=0`); no `--check` flag. Cleanup uses `AGENTS_MEMORY_MIGRATE_DSN` (P8-3), and P12-8's preflight asserts that role bypasses RLS. `create_user: false` moves into P4-5 (O5-F17).
- **Retired harnesses vs the P7-1 size guard:** P8-13 removes the deleted files from `tests/test_repository_layout.py` `KNOWN_EXCEPTIONS` and from the modularity issue. No size issue is filed for `tests/test_real_a2a.py`, because test files are outside the guard.
- **O4 file references vs the post-plan layout:** `repo.py` maps to `repo_base.py` plus the `repo_*` mixins; `server.py` to `server_tools_*.py` plus `server_auth.py`; key lookups in `app.py`/`web_admin.py` to `auth/live_principal.py` (P0-8 deleted `web_admin.py`); `respond_invite` lives in `team_invites.py`, so the cross-tenant allowlist is `{teams.py, team_invites.py}`; `cli.py` to `cli/local.py` and `scripts/ci/memory_skill_selftest.py`. Added paths: `retention_documents.py`, `team_lifecycle.py`, `scope_datasets.py`, `workspace_datasets.py`, `idempotency.py`, `ragflow_tenants*.py`, `ragflow_migrate*.py`, `app_routes_datasets.py`, `mcp_http.py` and `gateway/tenant_tokens.py`. `gateway/sessions.py` is allowlisted because it touches only the exempt `gateway_sessions` table.
- **O4 policy matrix for the new tables:** `scope_datasets` policy on `workspace_id = am_tenant()`; `ragflow_tenants` and `ragflow_migration_items` on `scope_id = am_tenant()`. Column UPDATE grants: `api_keys(status, revoked_at, revoked_reason)`, `team_invites(status, responded_at)` and `memberships(role)`. `gateway_sessions` stays exempt, because it is read before any workspace context exists.
- **O4 removed-member rehearsal:** P0-8 and P0-9 already revoke and 404 a removed member's keys, so P12-7 deletes the membership row directly, bypassing revocation, and the kill-switch rehearsal tests RLS alone.
- **Maintenance credential under RLS:** P12-5 moves `retention_job`, `move_projections`, `ragflow_tenants_cli` and its reconciler, `ragflow_migrate*` and `memory_skill_selftest` to `AGENTS_MEMORY_MIGRATE_DSN` (owner decision 16). A dedicated `am_maint` BYPASSRLS role is recorded as an issue in P12-8; adopting it later is a DSN swap.
- **O2-0 annotation sweep fix:** P3-7's orphan sweep would delete annotations of every other dataset once a workspace has several. Fixed at the source by an earlier edit to P3-7: `sweep_annotations` takes `dataset_id` and adds `AND dataset_id = :dataset_id`. P11-7 adds the multi-dataset regression tests.
- **P3-2 create-body text:** the RAGFlow create body is `{name, chunk_method, permission:'me'}` (what `_ensure_dataset_httpx` sends), with no `embedding_model`. P10-4 sets each tenant's default model profile instead.
- **Per-dataset retention override (O2):** dropped (owner decision 15). The team's `document_retention_days` (P3-6) applies to every documents dataset of that team.
- **Reserved default dataset label:** the EN/ZH pair for the default dataset ("General" and its ZH label) lives in `error_catalog.py`, a sanctioned string table; `scope_datasets` and `workspace_datasets` import it from there.
- **Search bounds vs D-8:** `search_documents` `top_k` is 1..20, recorded in contract §9 as an exception to D-8's maximum of 200.
- **O5 assistant route shapes:** the replay and budget fixes target P4-7's `/am/v1/agent/messages` (`{thread_id, reply, citations, recalled, memory_id, engine, workspace_id}`), not the root `/agent`. Replay returns `memory_id`.
- **CODE-10 rename timing and facade:** P13-3 renames as a pure move with no facade and deletes any `web_gateway*` re-export shims (owner decision 20). P7-3 no longer files the issue.
- **Release gating after 0.2.1:** from 0.2.2 on, every tag also needs two passes of `run.sh --fleet up --require all` with residue 0 (owner decision 18), recorded in the tag's `### <version>` block in `docs/plans/2026-11-17-github-refresh.md`.
- **Tenancy env vocabulary:** each task that introduces a variable (`AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_PROVISIONER_*`, the admin URL) adds it to `secrets.env.example`, to `gen_secrets.sh` (secrets only) and to `tests/test_compose_env.py`. P10-12 removes `RAGFLOW_API_KEY` from the gateway and `/healthz` checks the key ring; the platform keeps the service key only for the memory dataset.
- **Owner decisions 1 and 8:** decision 1 is reopened through its own clause via decision 14: the ownership rule is the workspace tenant, the policy rows and tests are in P10-8, and the UI change is in P10-13. Decision 8 is replaced: the three ids are scheduled in P10-P12, and P7-3 files only the alias ticket.
- **O1 UI notices:** the former-member sentence goes on the Workbench team screen (`screens/team.js`, `locales/{en,zh}.json`) and in `guide.html`. The migration state surfaces only as the `WORKSPACE_PREPARING` message in RAGFlow's error shape, with no new chip state or banner. Navbar tests stay keyed on `workbenchUrl`.
- **Small renames from the overhaul:** use `_ragflow_test_fake.py` (P3-1), not `_ragflow_fake.py`, and `tests/_support/ragflow_qa_support.py` (P7-1). The compose `ragflow-tenants` service follows the P6-6 retention-service pattern. O1's warning about unpinned route variants is covered by P0-3/P0-4's parametrized variant tests and the P10-8 inventory test.
- **Acceptance cleanup of tenants:** P10-11 extends `cleanup.py` to retire the persona tenants, drop `ragflow_<tenant_id>` ES indexes only when `AM_ACCEPT_ES_URL` is set, and count residue in `ragflow_tenants`.
- **Alias checklist vs the `dataset_id` selector:** by an earlier edit to P7-3, the 0.3.0 checklist removes the ignored `dataset_id` only on the other tools; the six P11-5 tools keep it as a validated selector.
- **Plan closure:** P7-3 keeps the plan in progress with HANDOFF Next = P8 and files one issue (`remove-0.2-aliases`). P13-4 marks the plan Done.

## Coverage

Every finding id in the [findings register](../../review/2026-11-19-release-candidate-review/01-findings-register.md), the REPRO ids in the [completeness critic](../../review/2026-11-19-release-candidate-review/30-completeness-critic.md), and the IX ids from the six interface judgments is mapped below: 204 mapped to tasks, 0 deferred.

| Task | Finding ids |
| --- | --- |
| P0-1 | PROJ-03, CODE-01, CODE-02, TEST-02, TEST-05, TEST-06, REPRO-06 |
| P0-2 | CODE-05, FULL-12, ARCH-11, SECU-08 |
| P0-3 | PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-04, TEST-04, FULL-03, USER-05, UI-U-09, PROJ-07 |
| P0-5 | SECU-05, SECU-09 |
| P0-8 | USER-01, CRIT-01, REPRO-01, INTE-06, CODE-03, FULL-11, FEAT-11 |
| P0-9 | IX-DOMA-02 |
| P0-10 | SECU-02 |
| P1-1 | INTE-01, UI-U-01, FULL-04 |
| P1-2 | CRIT-07 |
| P1-3 | PROJ-04, TEST-03, FEAT-04 |
| P1-4 | TEST-10 |
| P1-5 | CODE-06 |
| P1-6 | PROJ-02, TEST-01, CODE-11, PROJ-09, PROJ-10 |
| P2-1 | ARCH-10, ARCH-06 |
| P3-1 | CODE-07 |
| P3-2 | ARCH-03, SECU-03, FEAT-05 |
| P3-3 | ARCH-05, FEAT-09 |
| P3-4 | CRIT-05 |
| P3-5 | IX-MCP-09, IX-DOMA-04 |
| P3-6 | IX-DOMA-03 |
| P3-7 | IX-DOMA-08, FEAT-08, TEST-08 |
| P3-8 | CRIT-06 |
| P3-10 | FEAT-10 (P3-9 ships the invite half) |
| P3-11 | — (owner decision 22: mail adapter; no register finding) |
| P4-1 | INTE-02 |
| P4-2 | INTE-08, IX-HTTP-02, IX-HTTP-11, IX-MCP-06, IX-DOMA-09 |
| P4-3 | CRIT-03, IX-MCP-02, IX-MCP-03, IX-MCP-05, IX-MCP-12, IX-DOMA-07, IX-DOMA-11 |
| P4-4 | IX-MCP-01, IX-MCP-04, IX-MCP-07, IX-MCP-08, IX-MCP-10, IX-DOMA-05, IX-DOMA-06, INTE-11 |
| P4-5 | IX-HTTP-01, IX-HTTP-03, IX-HTTP-05, IX-HTTP-07, IX-HTTP-08, IX-HTTP-09, IX-DOMA-01, IX-DOMA-10, INTE-10, ARCH-12 |
| P4-6 | IX-HTTP-04, IX-HTTP-06, USER-06 |
| P4-7 | IX-HTTP-12, INTE-04, FEAT-06, ARCH-08 |
| P4-8 | IX-CLI-02, IX-CLI-04, IX-CLI-05, IX-CLI-08, IX-CLI-09, IX-CLI-10, IX-CLI-12, INTE-05, INTE-07, CRIT-04, CODE-08 |
| P4-9 | IX-CLI-01, IX-CLI-11, IX-DOMA-12, CRIT-08 |
| P4-10 | IX-CLI-03, IX-CLI-06, IX-CLI-07 |
| P4-11 | IX-SKIL-01, IX-SKIL-02, IX-SKIL-03, IX-SKIL-04, IX-SKIL-05, IX-SKIL-06, IX-SKIL-07, IX-SKIL-08, IX-SKIL-09, IX-SKIL-10, IX-SKIL-11, IX-SKIL-12, INTE-03, CODE-09 |
| P4-12 | IX-MCP-11, INTE-09 |
| P5-1 | PROJ-11, ARCH-07, USER-07, TEST-07, SECU-06, CODE-12 |
| P5-2 | IX-UI-U-05, IX-HTTP-10, FULL-07, USER-11 |
| P5-3 | UI-U-06, UI-U-07, UI-U-08, UI-U-10, INTE-12, USER-10, FULL-10, IX-UI-U-09, IX-UI-U-10, IX-UI-U-12 |
| P5-4 | IX-UI-U-02, IX-UI-U-06, IX-UI-U-07, IX-UI-U-08, UI-U-02, UI-U-03, UI-U-11, USER-03, USER-12, FULL-09 |
| P5-5 | IX-UI-U-01, IX-UI-U-04, USER-02, USER-08, FULL-02, FEAT-03 |
| P5-6 | FULL-08, FEAT-12, IX-UI-U-11 |
| P5-7 | UI-U-12 |
| P5-8 | UI-U-04, UI-U-05, IX-UI-U-03 |
| P6-1 | FULL-05 |
| P6-2 | FULL-06, REPRO-05 |
| P6-3 | REPRO-02, SECU-07 |
| P6-4 | REPRO-03, REPRO-04 |
| P6-5 | CRIT-02 |
| P6-6 | TEST-09 |
| P6-7 | ARCH-04 |
| P6-8 | TEST-11, TEST-12 |
| P6-9 | PROJ-05, PROJ-06, USER-04, USER-09 |
| P6-10 | PROJ-08 |
| P7-1 | CODE-04, PROJ-12 |
| P9-6 | FEAT-07 (moved from P5-5; no longer partial) |
| P10-12 | ARCH-02 (was deferred) |
| P11-5 | ARCH-09 (was deferred) |
| P12-7 | SECU-10 (was deferred) |
| P13-3 | CODE-10 (moved from P7-1; no longer partial) |

Tasks with no finding row (P0-4, P0-6, P0-7, P1-2b, P2-2, P2-3, P2-4, P3-12, P6-11, P7-2, P7-3) close residual leaks found during design, carry required splits, or ship the release and docs. P1-2b carries owner decision 4 (the local gate).

P5-5 still ships the Workbench part of FEAT-07 and P7-1 the folder hygiene of CODE-10; their closing tasks are P9-6 (annotations inside the RAGFlow viewer) and P13-3 (the `extensions/platform/` rename). USER-08 closes at P5-5 (its register fix is the Workbench notes list); P9-3 adds the RAGFlow-viewer surface it also names. Task Findings lines that say "verifies ... live" (P8-1..P8-12) or "supports" (P0-6, P9-1..P9-5, P10-1) re-check ids already closed by the task in this table and do not reopen them. Phase 8-13 tasks without a row above implement the overhaul designs; the O5 defects they fix are listed below.

**Overhaul defects** (O5-F1..O5-F17 from the live-acceptance design; counted separately from the 204 register ids):

| Task | Defect ids |
| --- | --- |
| P3-11 | O5-F17 (the native magic link never creates an account; was a GoTrue `create_user: false` edit in P4-5) |
| P8-4 | O5-F1, O5-F14 |
| P8-5 | O5-F2 |
| P8-6 | O5-F3, O5-F4, O5-F5 |
| P8-7 | O5-F6 |
| P8-9 | O5-F7, O5-F8, O5-F9, O5-F15, O5-F16 |
| P8-11 | O5-F10, O5-F11, O5-F12 |
| P8-13 | O5-F13 |

## Execution protocol

1. **Branch.** Create a worktree and the branch `rescue/2026-11-19` from `codex/agents-memory-release-2026-11-17` at `0e8de3a`:

   ```bash
   git -C /Users/frankji/Projects/Yalotein/agents_memory fetch origin
   git -C /Users/frankji/Projects/Yalotein/agents_memory worktree add -b rescue/2026-11-19 ../am-rescue 0e8de3a
   ```

   Never edit the `am-release` worktree or `main`.
2. **One PR per phase** into `main`, merged by squash (owner decision 9). Tasks inside a phase commit separately at their commit step. Phase 0 may be tagged 0.1.1 before the local gate script exists (P1-2b); its evidence is the Phase 0 exit-check output (owner decision 3).
3. **The local gate is required.** `bash scripts/gate_local.sh` (full mode, no flags) must print `result: PASS` with `dirty=no` on the exact commit before a phase PR merges or a tag is cut. Paste its summary block into the phase changelog. From 0.2.2 on, step 7 (two acceptance passes) is the release gate on top of it.
4. **Local stack for live checks.** Use the recipe in the [review README](../../review/2026-11-19-release-candidate-review/README.md#bugs-reproduced-by-running-the-code): Postgres 16 provisioned by `scripts/ci/run_memory_gates.sh` (the gate's provisioning), RAGFlow v0.27.2 run natively from the vendored tree with MySQL, Elasticsearch, MinIO and Valkey on Docker, the platform API on `:8009` (or `:18080` in compose) and the gateway on `:18081`. Personas: `owner`, and `alice` (invited, accepted, removed). Record HTTP codes and counts only, never tokens.
5. **Per phase:** update [the tracker](2026-11-19-release-rescue.track.yaml) and append a line to [its history](2026-11-19-release-rescue.track.history.jsonl). Add a dated entry under `docs/changelogs/` and update the [changelog index](../../changelogs/README.md), the [plans board](../README.md) and every index the phase touched.
6. **Owner decisions** in the table above must be answered before the tasks they block start. Record each answer in the tracker history.
7. **Acceptance gate.** From 0.2.2 on (P8-13), every tag also needs two consecutive passes of `scripts/acceptance/run.sh --fleet up --require all` on the exact commit: every scenario PASS, residue 0, and spend within 20 LLM calls and 80k tokens. Record both run ids in the tag's `### <version>` block in `docs/plans/2026-11-17-github-refresh.md` (owner decision 18). Evidence holds HTTP codes, counts and run ids only.

## Status
Done 2026-11-21: release 0.3.0 on branch `rescue/2026-11-19`, the local annotated tag `v0.3.0`
on the release-exit records commit (not pushed). The release exit had a full `scripts/gate_local.sh` PASS on `89b3d9b`, two consecutive acceptance passes 10/10 at residue 0 (`20261121T031321Z-4010c8f06f2a`, `20261121T032054Z-bcaf6911f274`). Record:
[release 0.3.0](../../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21). The owner
ticks the gate block and pushes the tags.

- **Phase 0 (0.1.1): done 2026-11-20.** All ten tasks plus one review fix (`36158e9`); exit check
  passed and `v0.1.1` is tagged locally. Evidence:
  [2026-11-20 Rescue Phase 0 closed](../../changelogs/2026-11-20-rescue-p0.md). Open: the owner
  rotates the RAGFlow service key on deployment hosts before deploying (decision 2), and
  [member mode dataset settings leftovers](../../issues/2026-11-20-member-mode-dataset-settings.md).
- **Phase 1 (0.1.2): exit passed 2026-11-20.** All seven tasks plus two exit fixes (`d68b9d0`,
  `f4535eb`); full `scripts/gate_local.sh` PASS on `f4535eb` (mode full, dirty=no). Evidence:
  [2026-11-20 Rescue Phase 1 closed](../../changelogs/2026-11-20-rescue-p1.md). `v0.1.2` is
  tagged locally on `e23c955`; the owner's ticks in the
  [release gate record](../2026-11-17-github-refresh.md#release-gate-record) are still pending.
- **Phase 2 (internal): done 2026-11-20.** All four tasks (`47f48b2`, `2134df2`, `84d1d76`,
  `d8aae43`); pure-move splits of `server.py`, `repo.py`, `cli.py`, `rate_limit.py` and
  `tracing.py`, identical tools/list and `am --help`; full `scripts/gate_local.sh` PASS on
  `d8aae43` (mode full, dirty=no). Evidence:
  [2026-11-20 Rescue Phase 2 closed](../../changelogs/2026-11-20-rescue-p2.md). No tag (ships
  inside 0.1.3).
- **Phase 3 (0.1.3): done 2026-11-20.** All twelve tasks (`33308cf`, `5ad161e`, `e9bfec0`,
  `b468588`, `d955b59`, `5e7ebc6`, `6bb2fb5`, `caf8564`, `21fc415`, `b618ec2`, `ddd61e1`,
  `91ddeb6`), three review fixes (`6e3bbed`, `30dada5`, `f8dc680`) and two exit fixes to live
  gates (`4bdec07`, `c13faf3`); exit-check items 1-9 pass; full `scripts/gate_local.sh` PASS on
  `c13faf3` (mode full, dirty=no); `v0.1.3` tagged locally. Evidence:
  [2026-11-20 Rescue Phase 3 closed](../../changelogs/2026-11-20-rescue-p3.md). Open: owner
  release-record ticks and host key rotation before deploy.
- **Phase 4 (0.2.0-rc1): done 2026-11-20.** All twelve tasks (`5c1173c`, `a881bf4`, `6833b76`,
  `6c127ab`, `17a4dfd`, `295d13e`, `8cf3af6`, `bad9943`, `0609a2c`, `4f18394`, `77984b2`,
  `1fb36f5`), two review fixes (`a1d21fb`, `3c7173b`) and one exit fix (`e1d92b1`, version
  `0.2.0rc1`); exit-check items 1-7 pass; full `scripts/gate_local.sh` PASS on `e1d92b1` (mode
  full, dirty=no); `v0.2.0-rc1` tagged locally. Evidence:
  [2026-11-20 Rescue Phase 4 closed](../../changelogs/2026-11-20-rescue-p4.md). Open: owner
  release-record ticks and host key rotation before deploy.
- **Phase 5 (0.2.0-rc2): done 2026-11-20.** All eight tasks (`6fb78cf`, `738afff`, `94f9b34`,
  `1af0b84`, `1389cab`, `2be53f6`, `6f56f0f`, `d75b393`), three review fixes (`0f17dee`,
  `9ece9c3`, `9953445`) and four exit fixes (`fbee48a` rate limits follow `RATE_LIMIT_*` env,
  `d23dacb` version `0.2.0rc2`, `85535d9` `/workbench/` trailing slash, `4ca71fa` DB-free gateway
  helper tests); exit checks 1-7 pass, browser suite 16/16 in EN and ZH, light and dark; full
  `scripts/gate_local.sh` PASS on `4ca71fa` (mode full, dirty=no); `v0.2.0-rc2` tagged locally.
  Evidence: [2026-11-20 Rescue Phase 5 closed](../../changelogs/2026-11-20-rescue-p5.md). Open:
  owner release-record ticks and host key rotation before deploy; Resend delivery check skipped
  (no mail backend).
- **Phase 6 (0.2.0): done 2026-11-20.** All eleven tasks (`b021400`, `47a831e`, `269e547`,
  `46d250b`, `5f45daa`, `58a964d`, `4199dcd`, `d40bd1f`, `7ef2a8c`, `ff229a6`, `6089b21`) and
  four review fixes (`6d9837c`, `31e3165`, `66d5932`, `1ed13e4`); exit checks 1-9 pass on a
  compose stack from a fresh clone (Compose 5.0.2 shim); full `scripts/gate_local.sh` PASS on
  `1ed13e4` (mode full, dirty=no); `v0.2.0` tagged locally. Evidence:
  [2026-11-20 Rescue Phase 6 closed](../../changelogs/2026-11-20-rescue-p6.md). Open: the owner
  publishes the `demo-2026-11-17` release before the squash merge, ticks the `### 0.2.0` gate
  block and rotates host keys before deploy; dockerized RAGFlow `up` and `claude mcp add` not run.
- **Phase 7 (0.2.1): done 2026-11-20.** P7-1 (`519d8d6`) folder hygiene, the 500-line
  size guard and the closed modularity record; P7-2 (`71c0bb3`) the parity matrix generated from
  the verb registry and every documented `am` example doc-tested; P7-3 (`55b63d9`) the
  [0.3.0 alias-removal ticket](../../issues/2026-11-20-remove-0.2-aliases.md) and the 0.2.1
  closure; review fixes `e74c869` (RAGFlow logout after workspace removal) and `d98ad4c`; exit
  fix `2bf7366` (version `0.2.1`). Exit checks 1-5 pass; full `scripts/gate_local.sh` PASS on
  `2bf7366` (mode full, dirty=no); `v0.2.1` tagged locally. Evidence:
  [Rescue Phase 7 closed](../../changelogs/2026-11-20-rescue-p7.md),
  [0.2.1 closure](../../changelogs/2026-11-20-release-rescue-closure.md). Open: owner
  release-record ticks and host key rotation before deploy. Status stays in progress until P13-4.
- **Phase 8 (0.2.2): done 2026-11-20.** All thirteen tasks (`1b0c436`, `682a100`, `29f6111`,
  `7cc0587`, `100e26f`, `8864b3d`, `c3dacc4`, `6a3d37b`, `f65cb7b`, `137eca2`, `fd95ee5`,
  `937c8f0`, `814dd34`, `56dc9b4`) and two review fixes (`1e9970d` cleanup refuses non-team ids,
  `6287e79`); `scripts/acceptance/run.sh` is the release oracle and the superseded live gates
  are retired. Exit items 1-7 pass on the main QA database, with two consecutive 8/8 acceptance
  passes at residue 0; full `scripts/gate_local.sh` PASS on `6287e79` (mode full, dirty=no);
  `v0.2.2` tagged locally. Evidence:
  [Rescue Phase 8 closed](../../changelogs/2026-11-20-rescue-p8.md),
  [live acceptance 0.2.2](../../changelogs/2026-11-20-live-acceptance-0.2.2.md). Open: owner
  ticks the `### 0.2.2` gate block, fills the acceptance values in `secrets.env`, rotates host
  keys before deploy; the narrative check is model-dependent.
- **Phases 9-13 (0.3.0): done 2026-11-21** as one release (owner decision 23): viewer
  annotations, per-workspace RAGFlow tenants, named datasets, row-level security, alias removal
  and the `extensions/platform/` rename. Evidence:
  [release 0.3.0](../../changelogs/2026-11-20-release-0.3.0.md); gate block `### 0.3.0` in the
  [release gate record](../2026-11-17-github-refresh.md#030). Release exit 2026-11-21:
  full `scripts/gate_local.sh` PASS on `89b3d9b`, two consecutive acceptance passes 10/10 at residue 0 (`20261121T031321Z-4010c8f06f2a`, `20261121T032054Z-bcaf6911f274`); acceptance-suite fixes `c494bd5`, `bbde66d`, `929e6d8`, `89b3d9b`; `v0.3.0` tagged
  locally. Open: owner gate ticks, host key rotation before deploy, pushing the tags, and
  [`acceptance-provider-latency`](../../issues/2026-11-21-acceptance-provider-latency.md).
