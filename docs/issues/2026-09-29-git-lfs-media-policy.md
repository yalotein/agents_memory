# Binary churn in git history: media assets and a 42 MB tarball bloat the repo

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

**RESOLVED 2026-10-03.** Decision recorded as policy, not LFS adoption:
`CONTRIBUTING.md` (Conventions) now states media/screenshots/recordings are **not
committed** going forward; `docs/assets/` and its capture scripts are already
deleted from the working tree, the old blobs stay in git history, and the repo
stays private. The note binds any future sharing scrub to handle that media in
the same pass as the secrets/history work
([`2026-09-04-git-history-secrets.md`](2026-09-04-git-history-secrets.md)).
Acceptance "no new multi-MB binary lands in plain git" is enforced by the policy
note (no new media is committed at all). Doc-only change; no tests/ruff needed.
Body below kept for the record.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[project-management](../review/2026-09-04-codespace-review/project-management.md) (Low:
binary churn / LFS).

## What is wrong

`.gitattributes` manages LFS for exactly one file (`ragflow/rag/res/huqie.txt`) while
binary assets churn in plain git: the demo video exists as multiple ~2 MB blobs across
recent commits, and a 42 MB `supabase-project/supabase-images.tar.gz` (plus ~25 MB of
large SVGs) sits in history even though removed from the tree (`.git` was ~121 MB at
review time). The September README/demo-video iteration pattern will keep growing history.

## Risk

Low — clone time and disk for a private single-maintainer repo; becomes real only if the
repo is shared or open-sourced (see also
[`2026-09-04-git-history-secrets.md`](2026-09-04-git-history-secrets.md), which already
requires a history decision before sharing).

## Bounded fix prompt

Decide deliberately: either adopt Git LFS for `docs/assets/**/*.mp4`/screenshots going
forward (history rewrite is *not* required — just stop adding plain-git binaries), or
record an explicit "media lives in plain git, repo stays private" policy note in the PM
review's spirit. If the repo is ever scrubbed for sharing, handle the tarball and media in
the same pass as the secrets scrub.

## Acceptance checks

- New media commits after this note use LFS (or the policy note exists in a tracked doc).
- No new multi-MB binary lands in plain git.
