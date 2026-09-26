# 2026-09-26 docs folder indexes

## What changed

Added READMEs for the docs folders, extensions, tests, scripts, and config
that did not have one. Named the plan, changelog, usage, and architecture
files that the indexes had skipped. Repaired relative links in the handoff,
the RAGFlow README translations, `docker/README.md`, `how_to_start.md`,
`docs/release_notes.md`, and the MCP launch note.

Vendored RAGFlow directories under `ragflow/` keep the upstream layout. The
root `ragflow/README.md` remains their index. `ragflow/.venv` is not part of
the docs tree.

## Verification

A scan of this repository, excluding caches and `ragflow/.venv`, found a
README in every owned folder. Relative links in RAGFlow source Markdown
resolve.
