# 2026-09-26 main is the current branch

## What changed

`CLAUDE.md`, `AGENTS.md`, and `docs/HANDOFF.md` no longer tell the next reader
to work on `review-and-fix` or to treat the vendored tree as RAGFlow v0.21.1.

## Why

`review-and-fix` is already fast-forwarded into `main`. The vendored tree is
upstream v0.27.2, recorded in `ragflow/UPSTREAM.md`.

## Verification

Those three files name `main` and v0.27.2. `ragflow/UPSTREAM.md` records the
upstream commit.
