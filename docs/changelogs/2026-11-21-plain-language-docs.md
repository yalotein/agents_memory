# 2026-11-21: README and docs rewritten in plain language

The owner asked for a README that helps people start using agents-memory, and for every
README and doc to read well for people as well as agents.

## What changed

- **Writing rule.** [`docs/practices/writing-docs.md`](../practices/writing-docs.md) sets the
  rule, and `CLAUDE.md` and `AGENTS.md` point to it. Docs use plain sentences, explain each
  term once, keep commands and names exact, and leave out internal ids. The root README is
  an onboarding page. Dated records keep their original wording.
- **README.** [`README.md`](../../README.md) and [`README_zh.md`](../../README_zh.md) (commit
  `323c469`) are now: what agents-memory is, what you can do with it, a simple diagram, one
  five-step Get started path for a team on Docker, and a "Where to go next" table. They went
  from 364 lines to about 170. The memory-only setup with Postgres and no RAGFlow moved to
  [`docs/usage/agent-memory-only.md`](../usage/agent-memory-only.md). The README tests now
  check the commands, not the old "tier" headings.
- **Reader-facing docs.** 70 pages were rewritten (commit `c5dc98a`): `docs/usage/`,
  `docs/architecture/`, `SECRETS.md`, `CONTRIBUTING.md`, the analyst guide, the doc indexes
  and the folder READMEs.
  - `operations.md` is now an index of five task pages: CLI profiles, retention, RAGFlow
    tenants, row-level security, and older upgrades.
  - The RAGFlow setup in `platform-deployment.md` is a seven-step walk-through.
- **Facts corrected against the code:**
  - the sign-in route is `POST /am/v1/auth/session`, and the response fields are listed
    correctly;
  - `init` writes four passwords, including `AM_MAINT_PASSWORD`;
  - two preflight errors were missing from the docs;
  - the `reconcile` cron line needs `--project-name`.

## Evidence

- Doc tests (`-k 'doc or readme or parity or layout or stale'`): 95 passed, 18 skipped.
- `scan_secrets.py --tracked --fail-on-defaults` exits 0.
- Every relative link and anchor outside old plan files resolves.

## Not done

- [`docs/issues/2026-11-21-ragflow-tenants-compose-network.md`](../issues/2026-11-21-ragflow-tenants-compose-network.md):
  `ragflow-tenants` is not on RAGFlow's Docker network.
- `docs/architecture/four-surface-parity.md` is a historical record and keeps the 2026-09
  command names.
- Ten links in old plan files point to files that were never created. They were left as written.
