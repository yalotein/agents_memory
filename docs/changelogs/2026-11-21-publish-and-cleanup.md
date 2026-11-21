# 2026-11-21: Publish to main, demo release and repository cleanup

The owner asked for the remaining release steps to be done.

## What was done

- **Release records.** The 0.1.2 to 0.3.1 records in
  [`../plans/2026-11-17-github-refresh.md`](../plans/2026-11-17-github-refresh.md) are ticked
  on the owner's instruction. They include a waiver for the RAGFlow service key: no known
  deployment ran `0e8de3a`.
- **Demo release.** `demo-2026-11-17` was published with the two walkthrough videos and four
  screenshots, so the README media links work.
- **Push and merge.** The branch `rescue/2026-11-19` and the tags `v0.1.1` to `v0.3.1` were
  pushed. Pull requests #3 to #12 merged one release each, and #13 merged the docs rewrite
  and the fixes after 0.3.1. Merge commits keep each release tag on `main`. The full
  `scripts/gate_local.sh` passed on `b843f83`, and the outgoing commits were scanned for
  secrets before the push.
- **Old keys in git history.** Each value that could still work was tested. The OpenRouter
  key answers 401, the hosted Supabase project no longer exists, and no Supabase gateway
  accepts the old tokens. A waiver is recorded in
  [`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md#resolution-2026-11-21),
  and history is not rewritten.
- **Cleanup.**
  - The ten merged `release/*` branches were deleted from GitHub. The tags keep each release.
  - The local `main` checkout was fast-forwarded to `origin/main`. Its old uncommitted edits
    were checked against commit `83fcdc9`, which is on `main`, and kept in a git stash, not
    deleted.

## Still open

- If a Supabase instance still uses the JWT secret from the old `supabase-project`
  configuration, rotate that secret on the instance itself.
