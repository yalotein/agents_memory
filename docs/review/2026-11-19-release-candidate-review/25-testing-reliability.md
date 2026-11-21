# 25 · Testing and reliability

**Lens:** testing-reliability
**Score:** **3.4 / 10**
**Bottom line:** The release has no green verification at all. Every CI job failed on the release head (run 44149410371). The release's own changelogs say "No tests were run". The two new team-collaboration authorization features, workspace selection and annotations, have zero tests. The one real-Postgres security gate that would check them (removed member gets NOT_FOUND on every tool) crashes with KeyError on all four new tools. Gateway tests send every upstream call to a fake that always answers 200, so they never reach the default passthrough. Ops limits are also missing: gateway sessions are never swept, retention cannot run on the Docker deploy, annotations escape retention, and the platform image is never built in CI.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).


---

## Testing and reliability-ops review: `codex/agents-memory-release-2026-11-17` @ 0e8de3a

**Scope.** pytest config (`pyproject.toml`), `.github/workflows/ci.yml`, `scripts/ci/run_memory_gates.sh`, the test suites under `tests/` and `extensions/**/test_*.py`, `tests/test_web_gateway.py`, the gateway session and HTTP-client code, `retention.py`, `annotations.py` with migration 0010, `docker-compose.platform.yml`, `Dockerfile.platform`, and `docs/usage/operations.md`. I also pulled the real GitHub Actions result for the release head (run 44149410371). Nothing was modified and no servers were started.

**Score: 3.4 / 10.** The test design has good parts. The release itself has no green verification, and the new team-collaboration features are untested.

### What is good

- **A real Postgres in CI.** The `memory-gates` job runs a `postgres:16` service, so DB-backed isolation tests run instead of self-skipping (`.github/workflows/ci.yml:74-80`). `scripts/ci/run_memory_gates.sh` is the same script for CI and for local repro.
- **A gate that grows with the tool list.** `test_removed_member_not_found_envelope_on_every_tool` is parametrized over `TOOL_ORDER` (`extensions/memory/test_server.py:1349`). It caught every new tool that lacked coverage. The problem is that nobody looked at the result.
- **Retention is well designed.** It purges the index first, commits in bounded batches, is idempotent, and keeps the audit ledger (`extensions/memory/retention.py:16-37`).
- **Defense in depth in the schema.** `CHECK (tenant ~ '^team_' OR visibility = 'private')` (`migrations/0010_document_annotations.sql:22`).
- **Compose hygiene.** Healthchecks, `restart: unless-stopped`, and migrate as a `service_completed_successfully` dependency (`docker-compose.platform.yml:16-31,63-70`).

### Findings (worst first)

1. **TEST-01 High: CI red everywhere, release cut anyway.** Run 44149410371 on the release head: lint+test fails at `ruff check .` (`ci.yml:50`), memory hard-gates reports `9 failed, 589 passed`, and the history scan fails. Main has been red since at least 2026-10-04. The release's own records say *"No tests were run."* (`docs/changelogs/2026-11-13-workspaces-and-annotations.md:26`) and *"Static syntax checks passed; no tests run."* (`docs/plans/2026-11-13-team-dataset-workbench-annotations.md:69`).
2. **TEST-02 High: the security floor crashes on every new tool.** `return calls[name]()` (`test_server.py:1346`) raises `KeyError` for `create_annotation`, `list_annotations`, `delete_annotation` and `list_accessible_workspaces`. So nothing on Postgres verifies revocation for the new team surface.
3. **TEST-03 High: zero tests for workspace selection and annotations.** A grep for `resolve_workspace`, `workspace_id=`, `create_annotation`, `list_annotations` or `list_accessible_workspaces` across all `test_*.py` files finds nothing. The privacy predicate `AND (visibility = 'team' OR author_user_id = :author_user_id)` (`annotations.py:265`) and `def resolve_workspace(...)` (`server.py:204`) are unprotected. No `test_migration_0010.py` exists, while 0005-0009 each have one.
4. **TEST-04 High: gateway tests never reach the passthrough default.** Every upstream call goes to `httpx.MockTransport(upstream)`, which answers 200 (`tests/test_web_gateway.py:108`). Only helpers and the no-cookie 401 are asserted. The branch that forwards with `headers["authorization"] = f"Bearer {ragflow_api_key}"` (`web_gateway.py:878`) for anything outside datasets/chunks/documents/chats/searches is never exercised. That includes `/api/v1/files` GET/DELETE (`ragflow/api/apps/restful_apis/file_api.py:99,154`), `/agents`, and the explicitly excluded `/documents/upload` (`web_gateway.py:871`).
5. **TEST-05 High: default `pytest` aborts at collection.** Nine `tests/*.py` files exec scripts from the untracked `in-depth test/` folder, e.g. `AUDIT_PATH = ROOT / "in-depth test/scripts/audit_d06_candidate.py"` (`tests/test_audit_d06_candidate.py:7`).
6. **TEST-06 Medium: fakes drift from the contract.** `class _AcceptAllResolver:` (`test_server_index_stats.py:32`) has no `resolve_workspace`, which `server.py:302` now calls. `assert names[-5] == "index_projection_stats"` (`test_server.py:114`) is positional and stale. This also cuts against the repo's no-mock rule in the authorization path.
7. **TEST-07 Medium: unbounded in-memory sessions holding plaintext keys.** Sessions are written at `app.state.workspace_sessions[session_id] = {"api_key": api_key, ...}` (`web_gateway.py:333`). Expired entries are removed only when that same cookie is presented again (`:260-262`), and nothing else sweeps. A restart logs everyone out, and more than one worker breaks sessions.
8. **TEST-08 Medium: retention skips annotations.** The table allows `quote` up to 8000 chars (`0010...sql`), and `retention.py` never touches `document_annotations`. Quoted document text outlives the purged document.
9. **TEST-09 Medium: the retention runbook cannot run on the Docker deploy.** `.venv/bin/python -m extensions.memory.cli teams retention enforce <team-id> --local` (`docs/usage/operations.md:18-20`) runs on the host, but the compose `postgres` publishes no port. The job also works one team at a time with no `--all`.
10. **TEST-10 Medium: the platform image is never built in CI and fails on a fresh clone.** `COPY ragflow/web/dist ./ragflow/web/dist` (`Dockerfile.platform:6`), while `/dist` is gitignored (`ragflow/web/.gitignore:8`). The CI compose job builds only `docker-compose.test.yml` (`ci.yml:205-208`).
11. **TEST-11 Low: no logging at the gateway boundary.** A grep finds no logger in `web_gateway.py`. Denials like `"This RAGFlow operation is outside the selected workspace"` (`:877`) leave no audit trail.
12. **TEST-12 Low: one 180 s timeout for everything.** `httpx.Timeout(180, connect=5)` (`web_gateway.py:140`) also covers the per-request membership check, and there are no pool limits.

### Lead verification

| Lead | Status | Note |
|---|---|---|
| L1 ruff fails | Confirmed | Also fails in CI: run 44149410371 stops at the Ruff step, so collection and tests never run in lint-test |
| L2 collection abort | Confirmed, extended | 9 test files depend on the untracked `in-depth test/`, not 1 |
| L3 5 failed without DSN | Confirmed, extended | With a DSN (CI memory-gates): 9 failed / 589 passed. The 4 extra failures are KeyErrors in the removed-member security gate for the new tools |
| L4 passthrough default | Confirmed (test side) | No test covers it; the fake transport makes passthrough look like success |
| L5 in-process sessions | Confirmed, extended | No sweeper or cap; plaintext keys kept until restart |
| L10 dist not built | Confirmed, extended | CI never builds Dockerfile.platform, so this cannot be caught |
| L6-L9, L11, L12 | Not re-checked | Outside this dimension |

### Three tests that would have caught real bugs

1. **Removed-member every-tool gate, extended.** Add the 4 missing entries and a personal-key + `workspace_id=<team>` variant after membership removal. It already exists and is already red; it only needed to be run and read.
2. **Annotation visibility on real Postgres.** Two members of one team: a private annotation is invisible to the peer, a non-author delete gets `NOT_FOUND`, and `visibility='team'` is rejected in personal scope.
3. **Gateway route inventory plus session-driven proxy test.** Enumerate the `@manager.route` paths in `ragflow/api/apps/restful_apis`, assert each is scoped, explicitly allowed, or denied, and drive `/api/v1/files` with a real workspace session.

### Two limits to set

- **Gateway sessions:** at most 1000 entries, with an expired-entry sweep on every insert and the 8 h TTL enforced (plus a documented single-worker constraint).
- **Membership/account check timeout:** 10 s per call, separate from the 180 s streaming timeout, with `httpx.Limits(max_connections=200)`.

### Recommendations

Make `lint-test` and `memory-gates` required checks. Treat "no tests run" in a plan or changelog as a release blocker. Default-deny unclassified RAGFlow routes at the gateway. Make retention a compose service with `--all`, and have it purge annotations. Add a node build stage for the RAGFlow web dist and build the platform image in CI. Replace drifting fakes with subclasses of the real `KeyResolver`.

### What this role would do first

Get the `memory-gates` job green on the release branch. Add the four missing tool entries and a workspace-selector-after-removal case to `test_removed_member_not_found_envelope_on_every_tool`, fix `_AcceptAllResolver`, and fix the positional tool-order assertion. That job is the only real-Postgres check of the new team boundary and it is currently crashing. Once it is green and required, every later change to workspaces, annotations or the gateway has a floor to land on.
