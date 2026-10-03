# 2026-09-27 — Four-surface parity for personal memory (stream C)

**Plan:** [`../plans/2026-09-27-embedding-corpus-parity-fixes.md`](../plans/2026-09-27-embedding-corpus-parity-fixes.md)
(stream C; streams A/B and integration are separate).
**Question answered:** for personal memory, are API / MCP / CLI / Skill all usable
across scenarios and matched consistently? Ground truth:
[`../architecture/four-surface-parity.md`](../architecture/four-surface-parity.md).

## What changed

1. **Parity matrix (new doc).** `docs/architecture/four-surface-parity.md` — a
   verb × surface matrix grounded in code (`file:line` citation per cell), an
   intentional-scope paragraph per surface, and a gap ledger where every non-✅
   cell is CLOSED, INTENTIONAL (one-line justification), or DEFERRED (pointer to
   a `docs/issues/` file).
2. **Skill → full MCP-verb parity.** `memory_client.py` `_VERBS` grows from 9 to
   16 verbs: `remember`, `recall-memories` (generic MCP `recall`; the existing
   investigation `recall` is unchanged — the collision is resolved by the
   non-colliding name), `forget`, `recall-latest`, `list-my-memory`,
   `search-memory`, and `search-corpus` (the server's honest `degraded` envelope
   passes through untouched). Parsers, SKILL.md, and tests move in sync.
3. **Selftest 13 → 22 steps.** The live round-trip now also proves: remember →
   exact-scope recall → opt-in cross-scope recall → namespace listing →
   recall-latest → both retrieval envelopes (degraded ⇒ reason + empty results)
   → forget → post-forget recall suppression. The test-only cleanup SQL widened
   to cover general-memory rows (`memories` + `memory_recorded`/
   `memory_forgotten` events + their `claim_content` rows, which live under a
   uuid5 event-group id that never equals the investigation UUID); the
   selftest-tenant guard is unchanged.
4. **CLI thin closures.** The CLI's repo-backed seam (resolve `sk_am_` identity
   → `MemoryRepo` method, same as the MCP tools) made four verbs thin:
   `am start` (mints/resumes an investigation UUID), `am ruled-out`,
   `am remember` (`--kind/--namespace/--thread/--tags`), `am forget`. 9 live-DB
   tests. Not thin / out of scope → matrix: CLI `record-*`/`provenance` DEFERRED
   (reported to lead), retrieval and `recall_latest` INTENTIONAL.
5. **Status rows.** `component-status.md` — Claude Code skills row + Memory
   wedge CLI row updated (only those two).

## Live verification (Postgres 18.4, 2026-09-27)

| Check | Result |
|---|---|
| `pytest -q extensions/claude-code-skills extensions/memory extensions/auth` | **240 passed** (199 pre-stream baseline; +14 stream C tests, remainder is stream B's in-flight corpus tests) |
| `memory_client.py selftest` (DSN via `scripts/secrets.sh`) | **SELFTEST: PASS (22/22 steps)**, two stdio sessions, cleanup removed 15 rows |
| Residue check (direct scoped counts, all tables incl. `claim_content` reachable via provenance/memories joins) | **0 rows** for the throwaway identity |
| CLI live subprocess round-trip | `keys mint --local` → `am start` → `am remember` → `am forget` → `am ruled-out` → `keys revoke` all green; manual-check rows deleted afterwards |
| `ruff check` on touched files | clean |

## Notes for the lead

- **DEFERRED debt to file:** CLI `record-finding` / `record-ruled-out` /
  `record-provenance` / `provenance` are thin over the same repo seam
  (`repo.py:472`, `:535`, `:586`, `:1023`) but were outside stream C's candidate
  list; natural home is a follow-up on
  [`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md)
  (currently marked RESOLVED).
- Stream B's `corpus_*` tools landed in `server.py` during this stream
  (`TOOL_ORDER` now 19 entries); the matrix lists them as in-flight, owned by
  stream B. `server.py` / `ragflow_index.py` were not edited here.
- `docs/architecture/personal-memory-scenarios.md` verdicts were **not** refreshed
  here per stream boundaries (lead refreshes at integration).
