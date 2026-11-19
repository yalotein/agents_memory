# 12 · Project manager

**Lens:** project-manager
**Score:** **3.8 / 10**
**Bottom line:** The release candidate is not shippable to a pilot team yet. CI is red: GitHub run 44149410371 failed ruff and the memory hard-gates, and main has not had a green run since at least 2026-10-04. The release excluded `in-depth test/` but left 9 tracked tests that load files from it. The headline annotation and workspace feature shipped with "No tests were run". A stranger has no documented path from clone to a first shared team workspace. The gateway's pass-through policy also gives every member the same RAGFlow service identity for everything except datasets, chats and searches, which contradicts the README's "Multi-tenancy + API-key isolation" claim.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).
- [Correction] PROJ-06 downgraded High → Medium: The defect is real: tier (a) steps at README.md:155-159 never create or export secrets, and gen_secrets.sh first appears at line 169 under tier b. docker-compose.test.yml:51 uses `${A2A_ALPHA_KEY:?...}` interpolation, which env_file (secrets.env, required: false) does not satisfy. It is downgraded because it is a quick-start docs defect that fails loudly on the first command with an actionable error, not a functional or security defect in the product.

---

## Project manager review: release candidate `codex/agents-memory-release-2026-11-17` @ 0e8de3a

### Scope
I read README.md, README_zh.md, CLAUDE.md, AGENTS.md, CONTRIBUTING.md, SECRETS.md, pyproject.toml, docs/HANDOFF.md, docs/plans/README.md and the 2026-11-1x plans, the November changelogs, docs/issues/, component-status.md, tool-surface-parity.md, the route audit, the usage guides and `.github/workflows/ci.yml`. I checked the GitHub Actions history for the RC branch and main and ran `pytest --collect-only` locally. Nothing was modified and no services were started.

The question I asked: **can a small team clone this, deploy it, and get a first shared team workspace working, and is the RC actually green?**

### What is good
- **Honest status docs.** `docs/architecture/component-status.md` says what is missing: annotations are not wired into the RAGFlow PDF viewer, and legacy `/agent` ignores workspace selection. `tool-surface-parity.md:21-29` lists CLI gaps rather than claiming parity.
- **A real security floor in CI.** `.github/workflows/ci.yml:74-80` provisions throwaway Postgres so the isolation gates run for real instead of self-skipping.
- **Careful release mechanics.** `docs/plans/2026-11-17-github-refresh.md:93-114` disposes of every untracked path. It excludes the 185 MB QA archive, the local Supabase volume with its `.env`, and a private journal, and builds the candidate with an isolated index.
- **Safe deploy init.** `scripts/platform_deploy.py` preserves secrets.env, writes it 0600 and never prints values. `platform-deployment.md` openly says "do not call this a full-stack release".
- **Documented gateway limits.** `workspaces-and-annotations.md:36-45` states the process-local session store and the single-worker constraint.

### Findings (worst first)

**PROJ-01 Critical: everything outside datasets, chats and searches is shared across teams.** `web_gateway.py:862-878`: `# are valid, pass native RAGFlow operations through by default.` followed by `headers["authorization"] = f"Bearer {ragflow_api_key}"`. The route audit (`ragflow-workspace-route-audit.md:50,53`) confirms `/user-setting/api` and `/admin*` pass through with the service credential. Agents, files, RAGFlow memories, model keys and API tokens are therefore shared by every member of every team, which contradicts `README.md:74` "Multi-tenancy + API-key isolation ✅ built-in". Fix: deny by default outside the needed routes now, and map teams to RAGFlow tenants later.

**PROJ-02 High: CI is red, but the docs say green.** RC run 44149410371 failed `Ruff` (ci.yml:50) and the memory hard-gates job. The 12 most recent runs on main all failed or were cancelled, and only 3 of the last 50 succeeded. `HANDOFF.md:29-31` still claims "860 passed ... ruff ... clean", and `CLAUDE.md:116` claims "572 passed".

**PROJ-03 High: the release excluded `in-depth test/**` but kept the tests that need it.** `tests/test_audit_d06_candidate.py:7`: `AUDIT_PATH = ROOT / "in-depth test/scripts/audit_d06_candidate.py"`. Eleven tracked files (9 tests, 2 CI scripts) reference the archive, and collection gives `1071 tests collected, 7 errors`. The README's own `pytest` command fails on a fresh clone.

**PROJ-04 High: the headline feature is untested.** `changelogs/2026-11-13-workspaces-and-annotations.md:26`: "No tests were run." No test references `create_annotation` or `list_accessible_workspaces`. The added `resolver.resolve_workspace(...)` at `server.py:302` broke 4 index-stats tests, and the new tools broke the TOOL_ORDER test.

**PROJ-05 High: no path from clone to the first team workspace.** The README tiers (`README.md:136-139`) never mention the gateway or workspaces and do not link to the platform or workspace guides. `workspaces-and-annotations.md:32-34`: "does not provide account sign-up". `platform-deployment.md:51`: "Postgres has no host port". `platform_deploy.py:60` has no key-mint action. A stranger reaches 18081 and cannot obtain a key.

**PROJ-06 High: README tier (a) "fully runnable" aborts.** `README.md:157` runs `docker compose ... up` without generating or exporting secrets, so `docker-compose.test.yml:51` (`${A2A_ALPHA_KEY:?...}`) fails immediately.

**PROJ-07 Medium: contradictory security docs.** `platform-deployment.md:28-30`: "forwarding only the caller's credentials. It does not inject operator keys", while the gateway injects the service key at line 878.

**PROJ-08 Medium: 8.9 MB of media in plain git, against policy.** `CONTRIBUTING.md:68`: "**Media is not tracked.**" The RC adds `agents-memory-workspace.zh.mp4` (5.1 MB) and the `.en.mp4` (3.1 MB) plus PNGs, reopening a RESOLVED issue.

**PROJ-09 Medium: stale pickup docs.** `HANDOFF.md:10`: "Nothing — every planned arc is COMPLETE". The plans README "Active" list (lines 5-10) disagrees with its board (lines 67-70), and two active plans are missing from the board. `github-refresh.md:3` says "no push has been made", yet the origin branch exists.

**PROJ-10 Medium: the release gate was skipped.** `github-refresh.md:151-152` requires confirmed key rotation before any push. The secrets-history issue is still "STAYS OPEN (owner-gated)" (`issues/README.md:21`), and the execution log records no test or lint run.

**PROJ-11 Medium: sessions are process-local and hold raw keys.** `web_gateway.py:145` `app.state.workspace_sessions = {}` and `:334` `"api_key": api_key`. Every redeploy logs out the whole team, and the gateway is limited to one worker.

**PROJ-12 Low: modularity debt grew instead of shrinking.** CQ-03 has been OPEN since 2026-10-03, yet `web_gateway.py` went from 132 to 1049 lines in this release with no modularity record.

### Lead verification

| Lead | Verdict | Note |
|---|---|---|
| L1 ruff 6 errors | Confirmed | Also fails in GitHub CI on the RC (run 44149410371) |
| L2 collection abort | Confirmed, expanded | 7 collection errors; 11 tracked files reference `in-depth test/` |
| L3 memory 5 failures | Confirmed | These are in the CI memory-gates job, which failed on the RC; the breakage comes from this release's `resolve_workspace` |
| L4 pass-through | Confirmed in code and docs | Route audit admits `/user-setting/api` and `/admin*` pass through; live exploit not run by me |
| L5 in-process sessions | Confirmed | Raw sk_am_ key stored at line 334 |
| L6 CLI gaps | Confirmed | Documented honestly in tool-surface-parity.md |
| L7 >500-line files | Confirmed | web_gateway.py 132→1049 in this release |
| L8 HANDOFF stale | Confirmed | Plans board is also internally inconsistent |
| L9 workbench | Not re-checked | Outside PM scope |
| L10 web dist | Confirmed | Build steps are documented in platform-deployment.md:13-24 but not linked from the README |
| L11 media | Confirmed | 8.9M on disk; violates CONTRIBUTING.md:68 |
| L12 container runtime | Not re-checked | |

### Recommendations
1. Green CI on the RC commit, then branch protection on main.
2. A deny-by-default gateway policy, with the README isolation claims downgraded until per-team RAGFlow tenancy exists.
3. A README tier (d) "Team workspace" with a `platform_deploy.py mint-key` action, dry-run by someone with no prior context.
4. DB-backed tests for annotations and workspace selection.
5. Drop the media from the branch before merging (GitHub Release or LFS).
6. Refresh HANDOFF and the plans board, record the rotation-gate decision, and tag `v0.1.0-rc` only after all of the above.

### What this role would do first
Block the merge and get CI green on the RC commit: the 6 ruff errors, the 9 orphaned QA tests and the 5 memory failures together are under a day of work. Then make lint-test and memory-gates required checks on main. Until the pipeline is trustworthy, no other status claim in HANDOFF, the changelogs or component-status can be relied on, and the Critical gateway tenancy fix needs a working red/green signal to land safely.

**Release gate:** do not merge or pilot until CI is green on the RC commit, the gateway denies non-workspace RAGFlow routes by default, and a documented clone-to-first-team-workspace path has been dry-run.
