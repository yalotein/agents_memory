# 2026-09-29 — Real-user, real-scenario acceptance gate (live-green 86/86)

Stream: [`../plans/2026-09-29-real-user-scenario-acceptance.md`](../plans/2026-09-29-real-user-scenario-acceptance.md)
(T1–T7 all ticked). No commit — the gate and these docs live in the working tree.

## What landed

`scripts/ci/gate_real_user_scenarios.py` + `scripts/ci/realuser/` (`harness.py`,
`scenario_developer.py`, `scenario_office.py`, `scenario_pharma.py`,
`scenario_team.py`) — the persisted, re-runnable acceptance gate the milestone
was contracted for. What it proves, live against the real stack (real Postgres,
real RAGFlow with a live index, real `:8009` HTTP service):

- **Identities only via documented flows.** Every persona is minted through
  `am keys mint --local --identity` (personal; `sub = tenant = user`) or the
  self-serve HTTP flow (`POST /teams` → invite → accept → `/provision-key`,
  team scenario) — **zero direct-SQL identity fixtures** in the acceptance path
  (cleanup SQL after the run is not identity creation).
- **Real artifacts.** Office/pharma corpora are real-format binaries built with
  the stdlib only (OOXML zip `.docx`/`.pptx`, hand-rolled minimal PDF) carrying
  real prose, driven through `corpus_upload` → `corpus_parse` (run=DONE) →
  `search_corpus` / `corpus_documents`.
- **Four surfaces asserted per scenario:** HTTP API (`:8009`), MCP stdio tools,
  CLI verbs (`am …`), and the Claude-Code skill client
  (`extensions/claude-code-skills/memory/memory_client.py`) driven as its
  SKILL.md documents.
- **Personas:** `alex.dev.<nonce>` (multi-repo engineer), `maria.office.<nonce>`
  (office worker), `wei.pharma.<nonce>` (pharma researcher), and the
  two-real-user team share `sam.lead.<nonce>` + `alex.dev.<nonce>`.

## Evidence

- Lead-run live on `:8009`, **twice**: **86/86 checks PASS both runs, residue 0
  both runs** — developer 17 → office 23 → pharma 25 → team 20, plus 5
  infra/mint checks. `ruff check scripts/ci` clean.
- SKIP semantics verified: missing `AGENTS_MEMORY_DSN` or `RAGFLOW_API_KEY` →
  one `SKIP:` line, exit 0. FAIL path verified: a failed check aborts into the
  runner's `finally`, cleanup still sweeps, exit 1.
- Zero product bugs found — the T6 bug-fix lane closed empty. Operator recipe:
  [`../usage/ragflow-live-tests.md`](../usage/ragflow-live-tests.md#real-user-scenario-acceptance-gate).

## Recorded observations (contracts and hazards, not bugs)

1. **`corpus_parse`'s bounded ~30s poll** expiring while `run=RUNNING` is the
   documented contract — the gate falls back to polling `corpus_documents` to a
   terminal run (up to ~4 min) before failing. Not a bug; scenario authors
   should reuse that idiom rather than expect `corpus_parse` to block.
2. **Snippet hazard for corpus scenarios.** With RAGFlow `one`-chunk datasets,
   `search_corpus` snippets carry only the chunk's first ~400 chars, and the
   vendored deepdoc glues/drops spaces in PDF extraction. Keep every asserted
   phrase on ONE source line near the top of the document, and keep PDF
   asserted phrases short and space-tolerant.
3. **Contradiction surfacing is the deterministic heuristic path** (the LLM
   narrative path is dormant — placeholder LLM key): `why` renders
   `contradict via …: "…"; support via …: "…"` with both verbatim quotes,
   contradict first. The `contested` tag applies only to open findings, and
   ruled-out doors appear in `decided` after `record_ruled_out`.
4. **Bare `am recall` requires an investigation id or `--cross-scope`** (CLI
   contract, confirmed live) — the union form is the only zero-argument recall.
5. **Recall budget block** (`recall_investigation`): default `limit 6000`,
   self-reporting `used`/`dropped`/`fetch`, and items are dropped whole —
   never truncated mid-item.

## Gap surfaced for the lead

The skill client has **no `list-my-teams` verb** (team discovery is MCP-only),
so `scenario_team` drives alex's team discovery over the MCP `list_my_teams`
tool instead of the skill surface — a four-surface parity gap recorded as
[`../issues/2026-09-29-skill-cli-team-verbs-gap.md`](../issues/2026-09-29-skill-cli-team-verbs-gap.md)
with the repo-convention fix prompt and acceptance checks.
