# Deep-test baseline and platform foundation

Plan: [deep-test execution](../plans/2026-10-13-deep-test-execution.md).
Status: implementation in progress; NOT RELEASE READY.

## Implemented

- Python 3.13 environment; repaired 10 baseline lint findings while preserving
  the narrative gate's `_citation_index` export.
- Added memory/auth to default pytest discovery and moved known warning filters
  out of the incorrect coverage section into pytest configuration.
- Replaced synthetic bad-auth key literals without weakening secret scanning.
- Corrected the frontend source `lib/` ignore rule; restored/verified 26 pinned
  upstream library files (missing source and existing ignored-source drift),
  including the required editor and schema helpers. Original differing files
  were retained in a temporary source-only backup before alignment.
- Made Less preprocessors run without worker contention. Verified production
  frontend build with esbuild and source maps disabled; made those the defaults.
- Added scoped `--tenant` diagnostics so fresh-tenant acceptance is not decided
  by unrelated tenants' stale parser configuration. Existing all-tenant mode remains.
- Added a bearer-authenticated HTTP/browser transport for the existing MCP
  memory operations; no operator alias/env fallback for remote callers.
- Added isolated Postgres/platform Compose deployment, non-root runtime image,
  hashed runtime dependency pins, secret-preserving bootstrap, and database readiness.
- Added source feature inventory and strict PASS-line live-gate enforcement.

## Verification to date

- Ruff 0.16.9: clean. Tracked secret scan after synthetic-key correction: clean.
- Isolated Postgres memory/auth gates: 573 passed; orchestrator slice e2e: 6 passed.
- Correct dependency environment full non-e2e run: 912 passed, 4 skipped,
  6 deselected, coverage 82.05%. Skips are NOT accepted as release evidence.
- RAGFlow/parser/fresh-tenant/model diagnostics selection: 10 passed on the real
  existing RAGFlow database; temporary registration rows were cleaned up.
- New transport/deployment/strict-gate tests: 12 passed. App/auth regression
  selection: 39 passed before subsequent readiness additions.
- Live HTTP: authentication, persistence/recall, thread isolation and key
  revocation verified against isolated DB; created rows removed.
- Real Chromium: workbench authentication, investigation creation, finding capture,
  evidence recall, safe HTML rendering and disconnect passed; test rows removed.
- Fresh Docker foundation reached healthy API/DB; browser authentication and
  investigation persistence verified. Candidate rebuilds require revalidation.
- Wheel/sdist built; wheel contains eight migrations, zero test modules, no
  secret/runtime-data files; install outside the repo and CLI help verified.
- Production RAGFlow frontend build passed. Type checking still reports 219
  diagnostics across 94 files; it is a known blocker, not suppressed.

## Remaining

Complete leaf-level Web feature cases and all-operator/provider requirements,
account/team management UX, unified RAGFlow navigation, model-backed agent
behavior, paid-service allowance/credentials, Mac ARM64 and cross-machine tests,
full live corpus gates, faults/recovery/performance/stability, history-secret
rotation/public-candidate hygiene, and final owner Web review.

No public release, history rewrite, or external messages were performed.
Existing services/data are preserved. Private platform deployment passwords were
appended only to git-ignored `secrets.env`; values were not printed.

## Subsequent execution evidence

- Frontend Jest: 69 suites and 388 tests passed, with actual Markdown parsing
  and tree sanitization (no raw-HTML-renderer mock bypassing the plugins).
- Fresh production build passed in 57.26 seconds; later form/type changes require
  a new candidate build. Strict type diagnostics reduced from 207 to 180; still
  a release blocker, with no strictness suppression.
- Genuine Skill STDIO/Postgres selftest: 23/23 steps, scoped cleanup of 15 rows.
  Corpus/search envelopes intentionally degraded with no provider credentials.
- Genuine independent MCP STDIO probe: memory and cross-process persistence
  passed; two-key/live corpus coverage skipped and is NOT a release pass. Scoped
  cleanup removed 16 rows.
- Gateway/graph/browser transport regression selection: 16 passed.
- Optional LangGraph recall/respond/persist implemented and tested without paid
  calls; actual provider/corpus/checkpoint acceptance remains outstanding.
- A later full frontend Jest run passed 70 suites/390 tests. A bounded strict
  TypeScript run still found 88 diagnostics, including stale memory-detail API
  calls, workflow option shapes, and existing UI type gaps; the memory-detail
  hook was corrected to call the existing ID-based endpoint. No type-check
  success is claimed. The next production build was terminated by host OOM, so
  the earlier 57-second build is not evidence for the current candidate.
- Inspection found the live A2A fleet helper points to a nonexistent launcher
  and uses a broad `pkill` cleanup. The script is quarantined from execution
  until its temporary fleet is isolated and cleanup is limited to owned PIDs.
- Replaced that helper path with an ephemeral ACL fleet using random in-memory
  keys, a private temp config, and PID-scoped cleanup. The real HTTP fleet run
  passed 30 checks across health, peer calls, auth, session continuity, tracing,
  chains, and ACL allow/deny. Existing fleet health remained intact.
- Frontend strict TypeScript now passes, and the full Jest suite passes 70/70
  suites and 390/390 tests after the latest UI/type fixes. Repeated production
  build attempts at a 2.4/2.8 GiB heap cap self-terminated with V8 OOM. A no-minify
  diagnostic build and Rollup `maxParallelFileOps: 100` did not bring peak usage
  under the cap. No unlimited retry was made against the shared host.
