# Secret Scanner Green Gate

| | |
|---|---|
| **Date started** | 2026-06-23 |
| **Owner** | Codex |
| **Status** | `Done` |
| **Related** | [`2026-06-22-memory-wedge-build-log.md`](2026-06-22-memory-wedge-build-log.md) |

## Goal

Make `python scripts/security/scan_secrets.py --tracked --fail-on-defaults` exit 0 without
weakening scanner coverage. The current findings are documentation references to known insecure
defaults; redact the literal bytes while preserving the security meaning.

## Context

The scanner's sentinel catalogue lives in `scripts/security/scan_secrets.py`. The five baseline
findings are in one RAGFlow schema-config plan and one production-readiness review report. No code or
runtime config defaults should change.

## Scope

- **In scope:** Redact the five documented insecure-default literals; update the memory wedge build
  log to remove the scanner baseline residual; run scanner, ruff, memory/auth tests, and default
  non-e2e tests.
- **Out of scope / non-goals:** Changing scanner rules, weakening sentinels, altering functional
  config/defaults, pushing or opening a PR.

## Plan (steps)

- [x] Step 1 — Read the scanner and reproduce the five baseline findings.
- [x] Step 2 — Redact the five literal values in docs only.
- [x] Step 3 — Re-run scanner and test gates.
- [x] Step 4 — Update this plan/build log, commit locally, and report the scanner exit code.

## Risks & open questions

- Redactions must keep the docs actionable: readers still need to know which upstream/default value
  class must be rotated without seeing the exact literal.

## Execution log

- **2026-06-23** — Created plan. Scanner reproduced 5 findings:
  `ragflow.shared_password.<redacted>`, `ragflow.secret_key.default`,
  `supabase.postgres_password.envold_literal`, `scripts.hosted_supabase.project_url`, and
  `supabase.realtime.db_enc_key.default`.
- **2026-06-23** — Redacted the five literal values in docs only, preserving the finding/remediation
  text without printing the exact compromised defaults.
- **2026-06-23** — Gates passed: scanner rc 0, `ruff check .` clean,
  `python -m pytest -q extensions/memory extensions/auth` → 72 passed,
  `python -m pytest -q tests extensions/testing -m "not e2e"` → 124 passed / 10 skipped /
  7 deselected.
- **2026-06-23** — Post-commit scanner caught this plan's own reproduction log because one sentinel
  label contained the literal substring. Redacted that label too; no scanner rule changes.

## Outcome

The scanner baseline is resolved without changing scanner sentinels or allowlists. The five known
default literals are redacted in docs, and the memory wedge build log no longer lists the scanner as
a residual or next-step blocker.
