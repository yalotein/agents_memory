# 2026-09-27 — English-only docs sweep + personal-memory scenario audit

**Plan:** [`../plans/2026-09-27-personal-memory-scenario-audit.md`](../plans/2026-09-27-personal-memory-scenario-audit.md)

## What changed

1. **English-only sweep.** A full `docs/` scan found 6 legacy Chinese-written files (567 hit
   lines), all pre-convention plan/test docs. All six were translated in place to faithful
   English (structure, code blocks, paths, and historical stale references preserved; each
   carries a translation note): `docs/plans/2026-09-01-app-readme-and-stack.md`,
   `2026-08-26-bring-up-backend-for-web.md`, `REAL_TESTING_GUIDE.md`,
   `REAL_ENVIRONMENT_TESTING_PLAN.md`, `REAL_TESTING_SUMMARY.md`,
   `RAGFLOW_AGENT_TEST_GUIDE.md`. Post-sweep scan is clean except three legitimate exact-quote
   hits (code samples / a drift-check string) and the `中文文档` link label in the app README,
   which stay per the exact-quotes exception.
2. **Personal-memory scenario audit** (3-agent evaluation): new
   [`../architecture/personal-memory-scenarios.md`](../architecture/personal-memory-scenarios.md)
   — per-persona workflow walkthroughs (software engineer / office worker / pharma
   specialist) with code-cited verdicts and a cross-persona ranked gap list.
3. **New issue:** [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md)
   — 7 wedge-local gaps; top items: citation-quote redaction unreachable (breaks a documented
   promise), `search_corpus` mock results lack a `degraded` flag, no MCP investigation
   discovery, no time-range/delta filtering, no cross-scope recall.

## Verdict (user-facing question)

Personal memory is **not yet sufficient** for the three typical scenarios, but the core
investigation loop is real and the top fixes are small and wedge-local. Details and the full
evidence matrix: [`../architecture/personal-memory-scenarios.md`](../architecture/personal-memory-scenarios.md).

## Evidence

Docs-only change. Each translation agent verified zero residual CJK (perl/ripgrep Unicode
scan); final whole-tree re-scan confirmed clean. Scenario claims carry file:line citations
verified by the auditing agents against the current tree. No behavior changed.
