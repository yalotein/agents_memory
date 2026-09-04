# Issues

Concrete, actionable records of known problems and deliberately deferred work. Each file is a
bounded prompt a future agent (or human) can pick up without re-discovering the problem.

## Convention

- One issue per dated file: `YYYY-MM-DD-<clear-title>.md`.
- Required content: what is wrong (with `path:line` evidence), the risk it creates, the proposed
  fix or target structure, acceptance checks, and why it is being recorded rather than fixed now.
- Close an issue by deleting the file in the same change set that fixes it (or marking it
  `resolved` with the fix referenced).
- For a **chunky / mixed-responsibility file** that is out of scope for current work, record a
  modularity issue here instead of silently leaving it — include the target module structure and
  a bounded fix prompt.

## Open issues

| Issue | Recorded | Summary |
|---|---|---|
| Secrets reachable in git history (M5) | 2026-09-04 | [`2026-09-04-git-history-secrets.md`](2026-09-04-git-history-secrets.md) — 65 `--refs HEAD` findings; rotate + scrub/ruling + CI refs gate; owner-gated |
| Ruff pinned at 0.9.3 | 2026-09-04 | [`2026-09-04-ruff-0.16-upgrade.md`](2026-09-04-ruff-0.16-upgrade.md) — unpinning needs a 315-finding pass |
| Review findings (15 dimensions, scored 5.6/10) | 2026-09-04 | [`../review/2026-09-04-codespace-review/README.md`](../review/2026-09-04-codespace-review/README.md) — the authoritative list; goal milestones fixed in [`../plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md); remaining lows tracked from the review README |
