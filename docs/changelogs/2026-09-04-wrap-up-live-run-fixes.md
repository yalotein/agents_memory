# 2026-09-04 — Wrap-up: live-run fixes, doc drift, issue records

Final pass over the `review-and-fix` branch after M7 — small fixes from actually running
the scripts, documentation brought current, and remaining work carved into `docs/issues/`.

## Fixes from live runs (evidence: commands run, outputs observed)

- `scripts/start_all.sh`:
  - RAGFlow/MCP preconditions downgraded from hard failure to **warnings with
    how-to-start hints** — the M6 memory slice does not need them (previously the script
    `exit 1`ed even though the app boots fine without RAGFlow; found during M7).
  - `REPO_ROOT` bug fixed: the `git rev-parse || cd … && pwd` one-liner ran `pwd` even
    when git succeeded, producing a newline-corrupted path under `set -e` contexts.
  - Final status display no longer dies under `set -e` when optional services are down
    (`|| true` on informational checks).
  - Verified live: `start_all.sh` → warnings + agent boots on :18009 → `/health`
    `{"status":"ok"}` → `stop_all.sh` stops exactly its pidfile PID, port confirmed closed.
- `docs/architecture/testing-and-development.md` brought current: truthful Path A section
  (memory slice, optional RAGFlow, real `/health` shape), correct `testpaths`, stale
  gotchas removed (init.sql fixed long ago), compose ≥ 2.24.1 note added.

## Records

- `SECRETS.md`: new "Known exposure — secrets in git history" section (M5 owner steps);
  documented `AGENTS_MEMORY_DSN` / `AGENTS_MEMORY_MIGRATE_DSN` (previously absent from all
  secrets docs).
- `secrets.env.example`: commented placeholders for the two `AGENTS_MEMORY_*` DSNs.
- `docs/issues/`: `2026-09-04-git-history-secrets.md` (M5 owner-gated brief),
  `2026-09-04-ruff-0.16-upgrade.md` (315-finding pass to unpin ruff); index updated.

## Verification

`ruff check .` 0 errors; `pytest -m "not e2e"` 171 passed / 20 skipped / 0 failed;
`bash -n` clean on both run scripts; `scan_secrets.py --tracked` clean.
