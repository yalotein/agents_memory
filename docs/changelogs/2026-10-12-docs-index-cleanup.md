# 2026-10-12 · Docs index and cross-link cleanup (parent docs unification)

## What changed

The parent repository's docs unification pass (agents_home plan
`2026-10-12-docs-marksman-unification`) surfaced this repository's
informational findings from its new docs gate
(`scripts/check_doc_links.py` in the parent), and they were closed here:

- Root `README.md` gained a repository-map line linking the previously
  unindexed READMEs (`extensions/`, `config/`, `tests/`, `.github/`,
  `docs/README.md`).
- `docs/README.md` dropped the `assets/` row (no such tracked folder — the
  link was broken).
- `docs/changelogs/README.md` indexed the two unlisted entries
  (`2026-10-04-mineru-retired.md`, `2026-10-04-gap-closure-g1-g3.md`).
- `docs/plans/TEMPLATE.md` wrapped its example wiki-link in backticks so it
  stops parsing as a broken reference.
- `extensions/claude-code-skills/` links the new `memory/README.md`, which
  indexes that folder's files (the one folder with markdown and no README).
- `extensions/memory/README.md` links `test_repo.py` context correctly.

## Why

No document should be unreachable from the repository's indexes, and no
index should point at files that do not exist. The parent's gate now checks
both across all three repositories.

## Evidence

Parent gate `python3 scripts/check_doc_links.py --marksman` reports 0
broken links, 0 missing READMEs, 0 orphan documents for this repository.
