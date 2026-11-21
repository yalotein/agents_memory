# 30 · Completeness critic

**Score:** **3.6 / 10** (consolidated)
**Bottom line:** The ten reviews converge correctly on the release blockers: the gateway's default pass-through with the service RAGFlow key, the unreachable Workbench tool panel, red CI and the untested workspace/annotation code. Four things got thin coverage. (1) Team lifecycle and data ownership: no team delete, and annotations depend on RAGFlow being up. (2) Model-facing MCP schema design: every tool takes a raw api_key argument. (3) Hygiene of the local RAGFlow changes: ragflow/UPSTREAM.md was not updated. (4) CLI functional completeness: you can start an investigation from the CLI but cannot add a finding to it. Two documentation contradictions went unfiled. component-status.md:72 and app.py:27 say team keys are rejected everywhere except /agent, but /a2a/* and /prompt-templates admit them too, which is the root of USER-01. feature-implementation's 4.0 is out of line with its own two confirmed Criticals. The collection break blamed on the release in PROJ-03 was already present on main. Consolidated: 3.6/10, not pilot-ready.

---

## Completeness critic: what the ten reviews missed

**Consolidated score: 3.6 / 10**, not pilot-ready.

### Scope
I read the release worktree `/Users/frankji/Projects/Yalotein/am-release` at `0e8de3a` (3 commits over `1fc9fa9`) and checked the ten role reviews and the verdict pass against the five requested dimensions: functionality design, code quality, file/folder modularity, interface parity (MCP/CLI/API/frontend), and UI look. Measurements I ran myself: `pytest --collect-only` (7 errors, 1071 collected), `git ls-tree origin/main -- "in-depth test"` (0 files), `am --help`, plus greps over app.py, server.py, teams.py, the migrations and ragflow/UPSTREAM.md.

### What is good (verified)
- `extensions/memory/server.py:1454`: annotations resolve the dataset server-side (`_corpus_bound_dataset`) before inserting, so a caller cannot annotate a foreign dataset.
- `extensions/memory/migrations/0010_document_annotations.sql`: `CHECK (tenant ~ '^team_' OR visibility = 'private')` enforces the private/team rule in the database.
- `docker-compose.platform.yml:61,85`: platform and gateway bind to loopback by default, which limits how far ARCH-01 reaches.
- `scripts/platform_deploy.py`: secret-preserving init that refuses symlinks, sets 0600 and never prints values.
- `docs/architecture/tool-surface-parity.md`: an honest gap table, not a parity boast.

### Under-reviewed dimensions
| Dimension | Coverage | Gap |
|---|---|---|
| Functionality design | Strong on gateway and Workbench | **Team lifecycle** (no delete/archive, no backup), **annotation ownership** depends on RAGFlow liveness |
| Code quality | Strong (CI, fakes, duplicates) | Silent DB-skip makes the documented `pytest` misleading |
| File/folder modularity | Sizes listed (L7, CODE-04/10) | Nobody checked **vendored-mod hygiene**: `ragflow/UPSTREAM.md` not updated for 5 changed files |
| Interface parity | MCP↔Skill↔Workbench well covered | **CLI functional completeness** (cannot record a finding) and **MCP schema safety** (`api_key` arg on all 29 tools) not reviewed |
| UI look | One reviewer, static reading | No reviewer rendered pages. Visual claims await the coordinator's live run |

### Docs that contradict code and nobody filed
- `extensions/custom_services/langchain_agent/app.py:27`: "`require_agent_principal` (bound ONLY by ``/agent``)". In fact `app.py:694` (`create_a2a_web_router(require_agent_principal)`) and `app.py:786` (`/prompt-templates`) also admit team keys.
- `docs/architecture/component-status.md:72`: "HTTP front door rejects shared-scope identities (403, v1)". This is false for /agent, /a2a/* and /prompt-templates.
- `docs/architecture/component-status.md:65`: "REAL & tested (pilot-ready) … 572 passed". L3 measured 5 failed / 132 passed / 461 skipped.
- `docs/architecture/tool-surface-parity.md` annotation row: the CLI/HTTP cell says "Same workspace scope and defaults through the shared MCP contract", but the CLI has no annotation commands.

### New findings (worst first)
1. **CRIT-01 High**, `app.py:27/224/694/786`: the docstring and status doc say team keys are rejected on HTTP except at /agent, but A2A and prompt templates admit them, and only the MCP path rechecks membership. This is the root of USER-01. Fix: run `teams.assert_membership` inside `_resolve_principal` when `admit_shared` is set. Diff ~15 LOC + 1 test.
2. **CRIT-02 Medium**, `ragflow/UPSTREAM.md:19`: last entry is "2026-10-13". The release's navbar, locales, begin-form and `mem_limit: 6g` changes are not recorded, which breaks the CLAUDE.md vendoring rule and the Apache-2.0 §4(b) change-notice requirement.
3. **CRIT-03 Medium**, `server.py:104`: "A tool takes it as an explicit ``api_key`` argument". This invites models to put raw `sk_am_` keys into transcripts. Use the env/keyring alias only.
4. **CRIT-04 Medium**, `cli.py:207`: `am` has `start` and `ruled-out` (a list command) but no record-finding, record-ruled-out or provenance command. The headline investigation loop cannot be completed from the CLI.
5. **CRIT-05 Medium**, `server.py:1497`: `list_annotations` returns `degraded` with `[]` when RAGFlow is down. Annotations are keyed by a dataset_id that a rebind orphans.
6. **CRIT-06 Medium**, `teams.py:139`: there is `create_team` but no delete or archive anywhere, and there is no backup procedure spanning Postgres and RAGFlow.
7. **CRIT-07 Low**, `_repo_test_support.py:29`: `requires_db = pytest.mark.skipif(` silently skips 461 tests, every isolation test among them, when no DSN is set.
8. **CRIT-08 Low**, `cli.py:106-108,888`: the key is accepted on argv, plus a stale `AGENTS_MEMORY_DEMO_KEY` fallback.

### Score-consistency table
| Role | Score | Confirmed Crit / High after verdicts | Consistent? |
|---|---|---|---|
| security | 3.2 | 2 / 2 | Yes |
| fullstack | 3.4 | 1 / 3 | Yes |
| testing-reliability | 3.4 | 0 / 5 | Borderline: scores lower than feature-impl, which has 2 Criticals |
| user | 3.6 | 0 (USER-01 downgraded) / 4 | Yes, but see USER-01 below |
| architect | 3.8 | 1 / 2 (ARCH-02 → Medium) | Yes |
| project-manager | 3.8 | 1 / 4 (PROJ-06 → Medium) | Yes |
| **feature-implementation** | **4.0** | **2 / 3** | **No.** Two confirmed Criticals should put it at or below fullstack's 3.4 |
| interface-parity | 4.4 | 0 / 1 (INTE-02 → Medium) | Yes (could be ~4.6) |
| ui-ux | 4.4 | 0 / 1 (UI-U-02/03 → Medium) | Slightly harsh, acceptable |
| code-quality | 4.8 | 0 / 2 | Yes |

### Verdicts vs lead measurements (verification table)
| Item | Status | Note |
|---|---|---|
| PROJ-03 "release left 9 tests loading `in-depth test/`" | **Partly refuted** | `git ls-tree origin/main -- "in-depth test"` returns 0 files, so the break is pre-existing on main (CODE-01's verdict says so too). Measured **7** collection errors, 1071 collected; "9" and "11" are reference counts, not errors |
| USER-01 downgraded Critical → High | **Disputed** | The rubric defines a cross-team leak as Critical. A removed member reading team memory is one, and CRIT-01 shows the surface also covers /a2a and /prompt-templates |
| L6 "Skill maps all 29 tools" vs INTE-03 (drops idempotency_key) | **Unresolved** | No verdict was run on INTE-03. The verb map is complete but the arguments are not |
| PROJ-02 "12 red main runs" | Confirmed with correction | 11 failed + 1 cancelled (the verdict's own correction) |
| ARCH-04 (High) vs SECU-10 (Low): same no-RLS mechanism | **Inconsistent** | The DSN-on-every-laptop model makes missing RLS High, not Low |
| CODE-11 testpaths include memory/auth | Confirmed | pyproject.toml lists both. The CLAUDE.md "verbatim" quote is stale |
| FEAT-02..05, INTE-01, UI-U-01, CODE-01/02 | Confirmed | Verdicts carry no severity value. The consolidator must assign one |

### What this review could not cover
- No live rendering: UI look, the RAGFlow navbar mod and the begin-form label bug were judged from source only.
- No live exploitation of the gateway pass-through (the coordinator owns that). /v1 legacy routes were checked statically: only healthz, upload_info and attachment download are mounted.
- Dependency pinning and image supply chain (Dockerfile.platform base image, hashed pins) were not audited by any role, this one included.
- Performance under load (chat-list pagination over all chats, 180 s shared httpx client) was only reasoned about, not measured.

### Recommendations
Ship one security milestone: a gateway allowlist plus the HTTP team-key membership recheck. Restore the Workbench catalog line and pin it with a TOOL_ORDER↔Skill↔Workbench parity test. Make CI green (pre-existing collection break, ruff, fakes, removed-member cases) and set `AM_REQUIRE_DB=1` in memory-gates. Update ragflow/UPSTREAM.md. Close the team lifecycle and stop annotations depending on RAGFlow being up.

### What this role would do first
I would make one change in `_resolve_principal` (`app.py:224`): when a shared-scope key arrives, re-check live membership the way the MCP `KeyResolver` already does. In the same PR I would flip `web_gateway.py:862` from pass-through-by-default to an explicit allowlist. Every Critical across the ten reviews comes down to "identity checked once, then trusted with a broader credential", and these two lines are where that happens.

Skipped or not checked: dependency pins, live runs, rendered UI. Risk: CRIT-01 means owner removal does not revoke HTTP team access today.

---

## Findings added by the reviewer of record during reproduction

These came from building and running the stack (see the reproduced table in the [README](README.md#bugs-reproduced-by-running-the-code)). None of the ten readers found them.

| ID | Severity | Where | Finding | Fix |
| --- | --- | --- | --- | --- |
| REPRO-01 | High | `extensions/custom_services/langchain_agent/app.py` (`/prompt-templates`, `/agent`) | Confirms USER-01 and CRIT-01 live. After the owner removes a member, that member's team key still **creates team-scoped prompt templates** (`scope: team`, HTTP 200) and runs `/agent` as `tenant_id: team_…`. The same key gets `NOT_FOUND` on `/memory/tools/list_prompt_templates`, so one operation gives two authorization answers depending on the surface. | Route `/prompt-templates*`, `/agent` and `/a2a/*` through the same live-membership check as the MCP `_guard`. Add a removed-member test for each HTTP route. |
| REPRO-02 | Medium | `ragflow/docker/` | The vendored RAGFlow has no `docker/.env`. RAGFlow's own `.gitignore` drops it, so `docker compose -f ragflow/docker/docker-compose.yml up` cannot start from this repo. The review pulled upstream v0.27.2's `.env`. | Track it as `ragflow/docker/.env.example` (upstream defaults only), document the copy step, and list the change in `ragflow/UPSTREAM.md`. |
| REPRO-03 | Medium | `ragflow/conf/` | `conf/private.pem` is missing (the root `.gitignore` excludes `*.pem`), and the native `api/ragflow_server.py` path did not create it before the first registration call. Registration failed with `FileNotFoundError` until `api.utils.crypt.ensure_private_key()` was run by hand. | Call `ensure_private_key()` in the documented native start path, or add the step to `docs/usage/ragflow-live-tests.md`. |
| REPRO-04 | Low | `docs/usage/ragflow-live-tests.md:24` | The bootstrap recipe (`POST /users` then login) no longer works. Vendored v0.27.2 needs an emailed OTP first (`Email verification is required or has expired.`), so a local operator without SMTP is stuck. | Document the operator path: RAGFlow admin CLI or `REGISTER_ENABLED` plus a local OTP step. |
| REPRO-05 | Low | `docs/usage/platform-deployment.md:12` | The host had Docker Compose v2.15.1. The vendored RAGFlow compose uses `include:` and `depends_on.required`, which need ≥ 2.20, while the guide states ≥ 2.17. The repo's `platform_deploy.py check` does not test this. | Raise the stated floor to 2.20 and add a version check to `platform_deploy.py check`. |
| REPRO-06 | Info | `.github/workflows/ci.yml` memory-gates | With a real Postgres (Apple Container, CI-identical env), the gate run is **9 failed / 589 passed**. Four failures are `KeyError` in the removed-member gate for the new tools. When the missing arguments were supplied in a scratch copy, **all 29 tools passed**: the isolation holds and only the test is stale. | Add the 4 tool entries to `_removed_member_call` (`extensions/memory/test_server.py:1296`). |
