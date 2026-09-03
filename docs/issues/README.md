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
| Review findings (15 dimensions, scored 5.6/10 mean) | 2026-09-04 | [`../review/2026-09-04-codespace-review/README.md`](../review/2026-09-04-codespace-review/README.md) — the authoritative list; fixes are planned in [`../plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md) |

Individual issue files will be carved out of the review as work is deferred or scoped.
