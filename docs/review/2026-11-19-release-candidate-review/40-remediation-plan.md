# 40 · Remediation plan

Waves are ordered by impact over effort. Each wave names its own check. Register IDs refer to
[01-findings-register.md](01-findings-register.md).

## Wave 0: isolation blockers (before anyone but the owner uses the gateway)

| Step | IDs | File | Change | Diff size |
| --- | --- | --- | --- | --- |
| 0.1 | PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-02 | `extensions/custom_services/langchain_agent/web_gateway.py` `route()` | Invert the default. Build one table of `(method, path regex, scope check)` for the RAGFlow routes the dataset, chat and search pages need (scoped datasets/documents/chunks, retrieval, owned chats/searches, `/users/me` GET, `/system/config`, `/system/version`, models GET, thumbnails after an owned-doc check). Return 403 for everything else, explicitly `/system/tokens*`, `/files*`, `/file/*`, `/document/*`, `/chats_openai/*`, `/agents_openai/*`, `/dify/*`, `/agents*`, `/memories*`, `/messages*`, `/providers` writes, `/tenants*`, `/mcp*`, `/connectors*`, `/admin*`, `/v1/*`. | ~150 lines |
| 0.2 | same | `ragflow/web/src/layouts/components/global-navbar.tsx` | Hide the navbar items for denied families (Agents, Memory, File management, API settings) so users don't land on 403 pages. | ~20 lines |
| 0.3 | USER-01, CRIT-01, REPRO-01 | `langchain_agent/app.py` (`/prompt-templates*`, `/agent`, `/a2a/*` dependencies) | Resolve team keys through the same live-membership check that `server._guard` uses (`resolver.resolve` raises NOT_FOUND for a removed member). Share one dependency; don't add a fourth copy. | ~30 lines |
| 0.4 | SECU-02 | operations | **Rotate the RAGFlow service API key** on every deployment that ran this branch, and delete any tokens on the service tenant you did not create. | operator task |

**Check:** a new test in `tests/test_web_gateway.py` gives a real workspace cookie and, for each
denied family, expects 403. A removed-member test runs for each HTTP router. Live: repeat
reproductions 1–4 from the [README](README.md#bugs-reproduced-by-running-the-code); all must
fail.

## Wave 1: green CI and one-line regressions (one commit)

| Step | IDs | File | Change | Diff size |
| --- | --- | --- | --- | --- |
| 1.1 | CODE-01 | `web_gateway.py`, `ragflow_index.py`, `server.py` | `ruff check . --fix` plus two manual SIM fixes | 6 lines |
| 1.2 | CODE-02, TEST-06 | `extensions/memory/test_server_index_stats.py:32` | Add `resolve_workspace(self, identity, workspace_id): return identity` to `_AcceptAllResolver` | 2 lines |
| 1.3 | TEST-02, REPRO-06 | `extensions/memory/test_server.py:115`, `:1296` | Update the tool-order slice; add the 4 missing entries to `_removed_member_call` (verified passing in review) | ~10 lines |
| 1.4 | PROJ-03, TEST-05 | `tests/test_d06_*`, `test_audit_d06_candidate.py`, `test_wait_then_audit_d06.py`, `test_acceptance_case_gate.py`, `test_feature_inventory.py` | Remove from the tracked tree, or guard with `pytest.importorskip` on the archive path (pre-existing on main) | delete 9 files |
| 1.5 | INTE-01, UI-U-01, FULL-02, USER-02, FEAT-03 | `extensions/memory/web/app.js` | Restore the deleted catalog load and add a "Tools" button per workspace card that sets `activeWorkspaceId` and un-hides `#workspace-tools`. Fixes `tests/test_memory_web_api.py` (FULL-04) | ~15 lines |
| 1.6 | — | `.github/workflows/ci.yml` | Require `lint-test` and `memory-gates` via branch protection on `main` | settings |

**Check:** `ruff check .` clean, plus `pytest -m "not e2e"` and `bash scripts/ci/run_memory_gates.sh`
against a QA Postgres. Expect 0 failed, with no file under `extensions/memory` skipped when the
DSN is set.

## Wave 2: tests for what this release added

| Step | IDs | File | Change | Diff size |
| --- | --- | --- | --- | --- |
| 2.1 | TEST-03, FEAT-04, PROJ-04 | new `extensions/memory/test_annotations.py` | DB-backed: team vs private listing, author-only delete, cross-team `workspace_id` rejected, `dataset_id` mismatch rejected, removed member | ~150 lines |
| 2.2 | TEST-03 | new `extensions/memory/test_workspaces.py` | `resolve_workspace`: personal must match the user; team needs a live membership; team key cannot select another team | ~80 lines |
| 2.3 | TEST-04, SECU-08 | `tests/test_web_gateway.py` | Drive `route()` with a workspace session against a recording fake RAGFlow: dataset scoping, chat/search ownership, denied families from 0.1 | ~120 lines |
| 2.4 | TEST-10 | `.github/workflows/ci.yml` | Build `Dockerfile.platform` in CI (with a stub `ragflow/web/dist`, or build the web) | ~15 lines |

**Check:** the new tests fail on `0e8de3a` and pass after Waves 0–1.

## Wave 3: binding, docs truth, onboarding

| Step | IDs | File | Change | Diff size |
| --- | --- | --- | --- | --- |
| 3.1 | ARCH-03, SECU-03, FEAT-05 | new migration + `extensions/memory/ragflow_index.py:207` | Persist `(scope → ragflow dataset_id)` in Postgres. Resolve by id, never by name. Deny dataset PUT of `name` from members. | migration + ~60 lines |
| 3.2 | FULL-03, USER-05, PROJ-07, UI-U-09 | `guide.html`, `platform-deployment.md`, `workspaces-and-annotations.md`, `component-status.md`, `README.md:74` | Make the docs match the code after 0.1; downgrade "multi-tenancy ✅" until per-team tenants exist | docs |
| 3.3 | PROJ-05, USER-04, USER-09 | `scripts/platform_deploy.py`, `README.md`, `README_zh.md` | Add a `mint-key --identity` action and a README tier "(d) Team workspace" covering two users, a team, an upload, and a chat | ~40 lines + docs |
| 3.4 | USER-03, UI-U-02, FEAT-10, USER-06 | `app.js`, `teams.py`, `app.py` | Show "your account id (copy)" on the picker; add `GET /invites` for the invitee; one membership flow | ~80 lines |
| 3.5 | FEAT-08, TEST-08 | `extensions/memory/retention.py:313` | Purge `document_annotations` together with expired documents | ~15 lines |
| 3.6 | REPRO-02..05, CRIT-02 | `ragflow/docker/.env.example`, `ragflow/UPSTREAM.md`, `docs/usage/ragflow-live-tests.md` | Make the vendored RAGFlow bootable as shipped; record the 5 local mods | docs + 1 file |

## Wave 4: structure and parity (after the pilot gate)

- Split `web_gateway.py` into `policy.py` (route table), `sessions.py`, `ownership.py`
  (chat/search markers), and `proxy.py` (CODE-05). Then do the CQ-03 splits already planned in
  `docs/issues/2026-10-03-modularity-target-structures.md` for `repo.py`, `cli.py`, `server.py`,
  and `app.py` (CODE-04).
- Collapse the duplicate `GET /teams/{tenant}/members` and retention routes into one
  (INTE-06, CODE-03, ARCH-06).
- CLI: add `workspaces`, `--workspace`, `corpus`, `annotation`, and `record-finding` commands,
  either generated from `TOOL_ORDER` or reusing the Skill's verb map (INTE-07, CRIT-04).
- Skill: pass the 7 dropped MCP arguments, `idempotency_key` first (INTE-03).
- One error envelope across HTTP families (INTE-08).
- Workbench: light theme, complete EN/CN strings, and status near the form (UI-U-06..08).
- Move gateway sessions to Postgres or Redis with a sweeper. Store a key reference, not the raw
  key (PROJ-11, FULL-07, SECU-06, TEST-07).

## Not in scope for this release

- Per-team RAGFlow tenants (ARCH-02). This is the right end state, but it is a project. Wave 0's
  allowlist makes the pilot safe without it.
- Multiple datasets per workspace (ARCH-09).
- Rendering annotations inside the RAGFlow PDF viewer (FEAT-07).
- Removing the model-visible `api_key` MCP argument (CRIT-03). This needs a transport auth
  design first.
