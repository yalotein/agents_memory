# 2026-09-27 — Personal-memory wedge fixes (A/B-class gaps 1–6)

**Plan:** [`../plans/2026-09-27-personal-memory-wedge-fixes.md`](../plans/2026-09-27-personal-memory-wedge-fixes.md)
· **Goal:** user-approved goal created 2026-09-27. All work TDD (failing test first).

## What changed

Six gaps from [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md)
fixed in `extensions/memory/` (+ tests):

1. **Citation-quote redaction is now real.** New `repo.redact_claim_content(scope,
   provenance_id=...)` + MCP tool `redact_quote`: NULLs the `claim_content` row through its
   `claim_provenance` link, appends a structure-only `claim_content_redacted` event,
   idempotent, cross-user → NOT_FOUND. The tool description's "forgettable quote" promise
   finally holds. Also fixed along the way: idempotent replay of `record_memory` no longer
   orphans a duplicate `claim_content` row (orphaned PII).
2. **`search_corpus` honesty.** Unconfigured (no `RAGFLOW_API_KEY` / no `dataset_id`) now
   returns `{"degraded": true, "results": [], reason}` — fabricated `MOCK-DOC-n` results
   removed.
3. **`list_investigations` exposed over MCP** (tool #15): title, finding/ruled-out/provenance
   counts, `last_activity`; cross-user isolation tested.
4. **Time windows.** `since`/`until` (half-open `[since, until)`, date-only = midnight UTC)
   on `recall`, `recall_investigation` (filters compression inputs), `list_investigations`,
   `list_my_memory`; `provenance_for` now returns `created_at`.
5. **Opt-in cross-scope recall.** `recall(cross_scope=true)` unions namespaces for the same
   identity; `(tenant, user_id)` isolation is untouched and test-proven. The `agent` vs
   `default` namespace silo is kept deliberately — bridged by cross-scope (decision recorded
   in the plan).
6. **`record_finding.status` validated** against `recall.FINDING_STATUSES`
   (`open|decided|closed|resolved`) → structured `ValidationError`.

The MCP surface is now **16 tools** (added `redact_quote`, `list_investigations`).

## Evidence

- `pytest -q extensions/memory extensions/auth` (the CI `memory-gates` scope): **148 passed**
  (baseline 124 + 24 new), run 3× stable.
- Full default suite `pytest -q -m "not e2e"`: **184 passed, 13 skipped, 11 deselected**.
- `pytest -q tests/test_principal.py tests/extensions/test_ragflow_index.py tests/test_orchestrator_slice_e2e.py`: 34 passed.
- `ruff check extensions/`: clean.
- Incidental fix: a pre-existing order-dependent test (`test_recall_latest_and_list_my_memory`,
  red at HEAD) was rewritten to assert the actual contract (freshest-first ordering) rather
  than a specific winner among transaction-time ties.

## Live verification (2026-09-27, post-implementation, real surfaces — not just pytest)

- **MCP stdio (real subprocess, official MCP client):** `scripts/ci/smoke_live_stdio.py`
  exit=0 across two sessions (cross-session persistence proven); live tool list matches the
  new 16-tool `TOOL_ORDER`. All six fixes re-exercised over the real transport: **11/11
  checks passed** — `list_investigations` lists what was created; `redact_quote` →
  `provenance_for` shows `quote: null, redacted: true` and recall's `why` drops the quote
  (re-redact is a no-op); `since`/`until` windows return only in-window rows, bad dates →
  `VALIDATION_ERROR`; `cross_scope=true` unions namespaces; typo'd status → closed
  `VALIDATION_ERROR`; unconfigured `search_corpus` → `degraded: true`, no mock rows.
  Verification rows cleaned up afterwards (direct SQL, FK-ordered, one txn); gates re-run
  green after cleanup (148 passed).
- **CLI (real `am` binary, live Postgres):** `am investigations` and `am recall <id>` work
  live (four-axis compression printed). `am keys list` correctly returns a closed
  UNAUTHORIZED envelope without login (needs the orchestrator). New params not exposed on
  the CLI — filed as [`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md).
- **HTTP API (real server, `:8009`):** process started live; `GET /health` →
  `{"status":"ok"}`; unauthenticated `POST /agent` and `GET /tenant` → 401 (fail-closed).
  The authenticated JWT round-trip is **not live-testable in this checkout** — local Supabase
  (Kong :8000/GoTrue) is down and `secrets.env` carries placeholder `SUPABASE_URL`/anon key;
  that path's last live proof is M7 (2026-09-04, 3/3 PASS) plus today's
  `test_orchestrator_slice_e2e.py` (4 passed, real Postgres). The new wedge features are
  MCP/repo-level only and have no HTTP surface.
- **Skills:** no memory skill exists to test — `extensions/claude-code-skills/` contains only
  the `auto_commit.py` git helper; the skill→orchestrator request flow is design-only
  (component-status matrix).

## Docs synced in this change

`component-status.md` (MCP row), `memory-and-persistence.md` (redaction promise + tool
surface), `shared-memory-fit.md` (tool counts + same-day fix notes),
`personal-memory-scenarios.md` (status banner), issue status updates in
`docs/issues/` (+ README table).

## Deliberately deferred

- `forget` → RAGFlow index purge; `search_corpus` tenant↔dataset binding; recall token
  budgets; `rebuild_from_events` — tracked in
  [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md).
- Semantic-search hit metadata — blocked on the embedding bug
  ([`../issues/2026-09-27-embedding-blocker-verification.md`](../issues/2026-09-27-embedding-blocker-verification.md)).
- Remaining integrity polish (duplicate `sources` rows, `confidence` bounds, narrative
  citation fidelity) — item 7 in the scenario-gaps issue.
