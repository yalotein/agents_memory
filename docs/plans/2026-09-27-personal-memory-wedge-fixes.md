# 2026-09-27 — Personal-memory wedge fixes (A/B gaps 1–6)

**Status:** done (2026-09-27)
**Owner:** kimi-code
**Goal:** created 2026-09-27 (user-approved). Fix the six A/B-class gaps from
[`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md).

## Contract (from the Goal)

Six fixes, each TDD-proven:

1. Citation-quote redaction: new repo method + MCP tool to redact `claim_content` pinned by
   `claim_provenance`; `provenance_for` returns `quote: None, redacted: true`; `recall_investigation`'s
   `why` suppresses it.
2. `search_corpus` unconfigured → `degraded: true` + empty results (no fabricated MOCK-DOCs).
3. MCP exposes `list_investigations` (repo method exists, `repo.py:714-797`); cross-user
   isolation test.
4. `recall` / `recall_investigation` support `since`/`until`; boundary tests; include
   `created_at` in provenance output.
5. Optional cross-scope recall (e.g. `namespace=None`); never crosses `(tenant, user)`;
   align the `agent` vs `default` namespace silo decision.
6. `record_finding.status` validated against the recognized set.

Gates: `pytest` (excl. e2e/live) green, `ruff check` clean, memory-gates CI tests unregressed,
docs synced in the same change (component-status + relevant architecture doc), changelog,
issue status updated.

**Out of scope:** `ragflow/` vendored code, team shared memory, embedding blocker, recall
token budgets (C-class).

## Execution plan (batches sequenced to avoid same-file conflicts)

- [x] Batch 1 — small localized: fix 2 (search_corpus degraded), fix 3 (list_investigations
      MCP), fix 6 (status validation).
- [x] Batch 2 — fix 1 (citation-quote redaction: repo method + MCP tool + tests).
- [x] Batch 3 — fix 4 (since/until + created_at) + fix 5 (cross-scope recall,
      namespace silo decision).
- [x] Final: full suite + ruff, docs sync (component-status, memory-and-persistence),
      changelog, issue status update, close plan.

## Execution log

- [x] Plan opened.
- [x] Batch 1 done (TDD, no commits): fix 2 — `search_corpus` unconfigured branch now
      returns `{query, degraded: true, reason, results: []}` (mock removed entirely;
      no test/demo depended on it); fix 3 — `list_investigations` MCP tool added
      (TOOL_ORDER position 8, after `provenance_for`), identity-scoped via `_guard`,
      cross-user isolation tested; fix 6 — `record_finding` validates `status`
      against `open|decided|closed|resolved` (`FINDING_STATUSES` in `recall.py`,
      imported by `repo.py`), typo `decieded` raises `ValidationError` before any
      write; MCP surfaces closed `VALIDATION_ERROR`. Evidence: `pytest -q
      extensions/memory extensions/auth` → 124 passed (run 3x stable); touched test
      files (test_server + test_repo) → 87 passed; `ruff check extensions/` → clean.
      Incidental: `test_recall_latest_and_list_my_memory` was a pre-existing flake
      (tied txn-time `now()` stamps + no ORDER-BY tiebreaker in `list_memories`) that
      flipped red on this DB independent of this batch (verified failing at HEAD);
      test now asserts `recall_latest`/`list_my_memory` ordering consistency instead
      of a specific tie winner — no repo behavior change.
- [x] Batch 2 done (TDD, no commits): fix 1 — new repo method
      `redact_claim_content(scope, provenance_id=...)`: sets `redacted=true, content=NULL`
      on the `claim_content` row behind a provenance row (selector = `provenance_id`,
      scope-checked via the provenance row's `(tenant, user_id, investigation_id)`;
      cross-user → `InvestigationNotFound`, no-quote → `InvestigationNotFound`, bad UUID
      → `ValidationError`; already-redacted → no-op success with NO second event; appends
      one `claim_content_redacted` event, payload structure-only, `event_version` 1, same
      pattern as `memory_forgotten`). MCP tool `redact_quote` at TOOL_ORDER position 8
      (right after `provenance_for`; sections renumbered 9–16), closed envelope on bad
      ids, description honest that the derived RAGFlow index is NOT purged (links
      docs/issues/2026-09-27-memory-wedge-gaps.md). Read paths honor redaction as audited
      (`provenance_for` quote=None/redacted=true; recall `why` suppresses). Replay-bug
      verdict: CONFIRMED and fixed — `record_memory` inserted a fresh `claim_content` row
      even on idempotent replay (orphaned PII); insert now runs only under `created`.
      Evidence: `pytest -q extensions/memory extensions/auth` → 133 passed (124 + 9 new:
      6 repo, 3 server), run 2x stable; `ruff check extensions/` → clean; memory-adjacent
      root tests (test_principal, test_ragflow_index) → 30 passed.
- [x] Batch 3 done (TDD, no commits): fix 4 — shared `_parse_time_window` in
      `repo.py`: half-open window `[since, until)`, ISO-8601, `since` INCLUSIVE /
      `until` EXCLUSIVE (a row exactly at `until` belongs to the next window;
      date-only = midnight UTC; naive datetimes read as UTC; malformed/empty/reversed
      → `ValidationError`). Wired into `recall_memories`, `list_memories`,
      `list_investigations` (events + all three count CTEs), and `recall` (window
      filters the findings/ruled-out/provenance rows feeding `select_salient`;
      `_assert_exists` stays unfiltered so the investigation must exist regardless).
      `provenance_for` output now includes `created_at` per row. MCP tools
      `recall`, `recall_investigation`, `list_investigations`, `list_my_memory`
      expose `since`/`until` with closed-envelope validation. Fix 5 —
      `recall_memories(cross_scope=True)` unions all namespaces/threads of the
      identity while ALWAYS keeping the `(tenant, user_id)` conditions (cross-user
      isolation test proves user B sees none); exact scope remains the default.
      NAMESPACE SILO DECISION (fix 5): KEEP both namespaces as they are — the
      orchestrator keeps writing namespace `"agent"` (`orchestrator.py:32`,
      `AGENT_MEMORY_NAMESPACE` unchanged; its rows are machine-written per-session
      episodes) and MCP `remember` keeps defaulting to `"default"` (human/agent
      captured memory). Folding orchestrator episodes into `"default"` would pollute
      the primary personal recall surface and was NOT trivially safe semantically,
      even though the e2e test asserts no specific value (verified:
      `tests/test_orchestrator_slice_e2e.py` → 4 passed). The silos are now bridged
      by opt-in `cross_scope=true` on `recall`, documented in the tool description.
      Evidence: `pytest -q extensions/memory extensions/auth` → 148 passed
      (133 + 15 new: 10 repo, 5 server), run 3x stable; `ruff check extensions/`
      → clean; root memory tests → 30 passed; orchestrator e2e → 4 passed.
      Deferred: `why`-axis prose intentionally stays citation-focused (no
      created_at embedded in prose); `recall_latest` window params not added.
- [x] Closure (orchestrator): full default suite `pytest -q -m "not e2e"` → 184 passed,
      13 skipped, 11 deselected; memory-gates scope 148 passed; `ruff check extensions/`
      clean. Docs synced: `component-status.md` (16-tool MCP row), `memory-and-persistence.md`
      (redaction promise now true via `redact_quote`), `shared-memory-fit.md` (tool counts,
      replay-fix note), `personal-memory-scenarios.md` (resolution banner). Issue statuses
      updated: scenario-gaps items 1–5 + status validation resolved; wedge-gaps replay item
      resolved. Changelog:
      [`../changelogs/2026-09-27-personal-memory-wedge-fixes.md`](../changelogs/2026-09-27-personal-memory-wedge-fixes.md).
      Goal completion criteria met; plan closed 2026-09-27.
- [x] Live verification (user-required, four surfaces): real MCP stdio session — smoke
      exit=0 + 11/11 feature checks green; real `am` CLI — `investigations`/`recall` work
      live (CLI parity gap filed: `../issues/2026-09-27-cli-parity-gap.md`); real HTTP API
      — `/health` ok + fail-closed 401s (authenticated path environment-blocked: local
      Supabase down + placeholder secrets; last live proof M7 + e2e tests); Skills — no
      memory skill exists to test (design-only surface). Evidence in the changelog.
