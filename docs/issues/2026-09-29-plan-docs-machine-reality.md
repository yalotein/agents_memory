# Recent plan docs encode a third machine/branch reality with no historical-context banner

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

**RESOLVED 2026-10-03.** Both
[`2026-08-26-bring-up-backend-for-web.md`](../plans/2026-08-26-bring-up-backend-for-web.md)
and
[`2026-09-01-app-readme-and-stack.md`](../plans/2026-09-01-app-readme-and-stack.md)
now open (directly below the translation note) with the same historical-context
banner: executed on the Pigsty admin node as user `xiaozhou` (branch `master`,
`/home/xiaozhou/...` paths), paths/ports not portable, per the repo rule ignore
absolute paths and derive from the repo root, current bring-up truth in
`docs/architecture/testing-and-development.md`. Bodies untouched (honest
execution records). Verified: both banners present, banner links resolve. No
other undated plan doc names `/home/xiaozhou` without a banner (grep). Doc-only
change; no tests/ruff needed. Body below kept for the record.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[project-management](../review/2026-09-04-codespace-review/project-management.md) (Low:
recent plans machine/branch reality).

## What is wrong

`docs/plans/2026-08-26-bring-up-backend-for-web.md` documents `/home/xiaozhou/Projects/agents_memory`
on branch `master` (verified still present, line 13) and
`docs/plans/2026-09-01-app-readme-and-stack.md` is the same era/voice. Combined with the
(now-fixed) stale paths in `CLAUDE.md`/`AGENTS.md`, the docs carry at least two machine
realities. Unlike the older 2024-12-20 guides — which
`docs/architecture/testing-and-development.md` explicitly labels historical — these two
have no banner, so an agent can read them as current instructions and go looking for
`xiaozhou`'s paths.

## Risk

Low; the "ignore absolute paths in docs" rule covers most of it, but every agent run pays
the rediscovery cost the repo's own policy exists to eliminate.

## Bounded fix prompt

Prepend a short historical-context banner to both files (machine = Pigsty admin node,
branch `master`, paths not portable; current bring-up truth lives in
`docs/architecture/testing-and-development.md`), mirroring how the 2024-12-20 guides are
handled. Do not rewrite the logs — they are honest execution records.

## Acceptance checks

- Both files open with the banner and link to the current bring-up doc.
- No other undated plan doc names `/home/xiaozhou` without a banner.
