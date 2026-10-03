# `AGENTS.md` ↔ `CLAUDE.md` drift insurance: duplicated gstack block, no sync check

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

**RESOLVED 2026-10-03.** gstack section is now single-sourced in `AGENTS.md`
(`## gstack team workflow`); `CLAUDE.md` keeps only the anchor heading plus a
2-line pointer (command table/install notes/subagent prompt live only in
`AGENTS.md`), and `AGENTS.md`'s mirror sentence records the single-sourcing, so a
future edit cannot silently fork the two files. Both files' machine-paths bullet
was rewritten to `stop_all.sh`'s verified real behavior: derives `REPO_ROOT`
(`scripts/stop_all.sh:13`), pidfile stop with cmdline-exact check (:34-50),
`pgrep -if` module-path fallback (:52-64), `--with-ragflow`-gated RAGFlow/MCP
teardown with the loose `pkill` confined to that branch (:76-87); bullet points
to `docs/architecture/testing-and-development.md:49`. Doc-only lane: no code or
test changes; `pytest tests/test_auth_app.py -q` unaffected (22 passed) and ruff
0.16.9 clean on the touched `.py` (none). Body below kept for the record.

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[documentation L4](../review/2026-09-04-codespace-review/documentation.md),
[usage-patterns #10](../review/2026-09-04-codespace-review/usage-patterns.md).
Root-level instruction files, so recorded here for the owning lane rather than edited in
the 2026-09-29 docs sweep.

## What is wrong

- The gstack team-workflow section is duplicated across `AGENTS.md` (full command table,
  ~40 lines) and `CLAUDE.md` (condensed paragraph, `CLAUDE.md:109-113`) — already forked
  in format; the next edit will fork them in content. `AGENTS.md` says the two files
  mirror each other; nothing checks it.
- Residual half-stale note: both files still say to "treat `stop_all.sh` … as suspect"
  for machine-specific paths, but `stop_all.sh` was rewritten in the M1 round (pidfile +
  cmdline-exact fallback, teardown behind `--with-ragflow`) — the caution now overstates
  the risk while the real hazard (loose `pkill` fallback, per the devops High) is
  undescribed.

## Risk

Low; exactly the kind of duplicated usage documentation that rots, in the two files every
agent reads first.

## Bounded fix prompt

Single-source the gstack section (one file holds it, the other links), or add a CI/docs
check that the two sections match; update the `stop_all.sh` note to describe its actual
current behavior (pidfile-based, `--with-ragflow` teardown) with a pointer to
`scripts/stop_all.sh`.

## Acceptance checks

- Editing one file's gstack content cannot silently fork the other (link or check).
- The `stop_all.sh` sentence matches the script's real behavior.
