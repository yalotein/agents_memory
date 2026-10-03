# Real-user, real-scenario acceptance gate

**Created:** 2026-09-29 · **Status:** complete (2026-09-29, T7 docs closeout) · **Owner:** technical-lead + dev-worker (goal mode)
**Goal-mode contract:** real users (documented bootstrap only), real artifacts, all four surfaces, persisted gate, zero residue, zero commits.

## Why

Every prior live gate seeded identities with direct SQL (`INSERT INTO api_keys`) and asserted on synthetic marker strings. That proves the mechanism, not the product: nobody ever minted a user through the documented operator path, and no real document ever went through the corpus. This milestone closes that credibility gap: real users, real files, real workflows — persisted as a runnable gate so it stays true.

## Hard rules (from the goal contract)

1. **Identities only via documented flows.** Personal users: `am keys mint --local --identity` (the Postgres-native bootstrap). Team keys: the self-serve HTTP flow (POST /teams → invite → accept → /provision-key). **Zero direct-SQL identity fixtures** in the acceptance path. Cleanup SQL after the run is fine (it is not identity creation).
2. **Real artifacts.** Office/pharma files are real-format binaries built with stdlib only (OOXML zip for `.docx`/`.pptx`, hand-rolled minimal PDF) carrying real prose content — no new dependencies, no marker-only payloads.
3. **Four surfaces asserted:** HTTP API (:8009), MCP stdio tools, CLI verbs, and the Claude-Code skill client (`extensions/claude-code-skills/memory/memory_client.py`) driven as its SKILL.md documents.
4. **Zero residue** after the gate: DB rows (all projection tables + api_keys + memberships + membership_events + team_invites + team_policies + teams), RAGFlow datasets (personal + team, deleted via the RAGFlow API per `gate_team_corpus.py`'s idiom), stray processes. SKIP semantics (exit 0 with a SKIP line) when `AGENTS_MEMORY_DSN` or `RAGFLOW_API_KEY` is absent.
5. Bugs found during acceptance are fixed **TDD-first** (failing test → fix → green), then the gate re-runs.
6. English-only docs; zero git commits.

## Personas (real-feeling identities, nonce-suffixed)

| Persona | Scenario | Surfaces |
|---|---|---|
| `alex.dev.<nonce>` | Multi-repo software engineer | skill CLI, CLI, MCP, HTTP |
| `maria.office.<nonce>` | Office worker (documents/reports) | MCP corpus, CLI memory, HTTP |
| `wei.pharma.<nonce>` | Pharma researcher (literature + internal notes) | MCP corpus+investigation, CLI, HTTP |
| `sam.lead.<nonce>` + `alex.dev.<nonce>` | Two-real-user team share | HTTP (invite flow), MCP, CLI, skill |

## Scenarios

- **T2 developer**: investigation `api-gateway timeout regression` via skill CLI (start → record-finding → record-ruled-out → record-provenance quoting a real log file) + second namespace `repo:ml-pipeline` memory via `am remember`; namespace isolation vs `cross_scope` over MCP; recall token-budget behavior (the 2026-09-27 budgets feature) observed with long content; HTTP identity route confirms tenant==user.
- **T3 office**: real `.docx` quarterly report + `.pptx` board deck + `.pdf` budget → `corpus_upload` (content_base64) → `corpus_parse` to DONE → `search_corpus` finds distinctive prose; meeting notes via `remember`/`recall_latest`; `forget` one note (index_purged) → gone from recall.
- **T4 pharma**: two literature-style PDFs (structured abstract/results) + internal `.pptx` meeting notes → corpus round-trip; investigation `Drug-X Phase II readout` with `support` + `contradict` provenance against the uploaded literature → recall surfaces the contradiction (post-item-7 behavior observed and recorded); a ruled-out dead-end direction recorded.
- **T5 team**: `sam.lead` POST /teams → invite `alex.dev` → accept → both mint team keys over real HTTP; sam uploads a team runbook `.md` under the team key, alex finds it via `search_corpus` (cross-member); alex remembers a team fact, sam recalls it (MCP) and via `am recall --team` (CLI); alex `list_my_teams` via the skill client; sam removes alex over HTTP → alex's team-key recall collapses to the closed NOT_FOUND.

## Architecture (persisted gate)

```
scripts/ci/realuser/
  __init__.py
  harness.py            # check registry, persona mint via CLI, Mcp stdio wrap, http, cli,
                        # stdlib file builders (docx/pptx/pdf), cleanup + residue reporter
  scenario_developer.py # run(ctx) — built WITH the harness (wave 1, the example)
  scenario_office.py    # run(ctx) — wave 2
  scenario_pharma.py    # run(ctx) — wave 2
  scenario_team.py      # run(ctx) — wave 2
scripts/ci/gate_real_user_scenarios.py  # runner: SKIP guards, runs all scenarios, aggregates, cleanup
```

Interface contract (wave 1 defines it; waves 2 mimic the example): each scenario module exposes `run(ctx: harness.Ctx) -> None`; `harness.check(name, ok, detail)` records/raises; `ctx` carries the nonce, engine, minted persona keys, and the cleanup registry. Every scenario registers its residue as it goes; the runner's `finally` sweeps everything and asserts zero.

## Tasks

- [x] T1 harness + file builders + scenario_developer + runner — **smallest end-to-end first**, live-passing solo (wave 1, one agent)
- [x] T2 scenario_office (wave 2, parallel)
- [x] T3 scenario_pharma (wave 2, parallel)
- [x] T4 scenario_team (wave 2, parallel)
- [x] T5 full runner: all scenarios green in one live run, residue 0, stray-process check
- [x] T6 bug-fix lane (TDD-first) — populated from observed failures; **closed empty** (zero product bugs observed)
- [x] T7 docs closeout: this plan's log, dated changelog, `docs/usage/` acceptance page, component-status / four-surface-parity touch-ups, indexes

## Execution log

- 2026-09-29 · goal + plan created. Environment facts: `am keys mint --local --identity` is the documented bootstrap; corpus ingest is MCP-only (`content_base64` + filename suffix picks the parser); the skill client is `extensions/claude-code-skills/memory/memory_client.py` (stdio MCP driver); no docx/pptx/pdf libs in `.venv` → stdlib-built real-format files; known still-open item: corpus-hit scope metadata undesigned (scenario-gaps issue item 6) — observed, not fixed here.
- 2026-09-29 · **wave 1 live-green.** Harness (`scripts/ci/realuser/harness.py`) + `scenario_developer.py` + runner, driven solo against the real stack: persona `alex.dev.<nonce>` minted only via `am keys mint --local --identity`; skill-CLI investigation (`start` → `record-finding` → `record-ruled-out` → `record-provenance` quoting a real `gateway.log` under the scenario tmp dir); `am remember` into `repo:ml-pipeline`; MCP recall-investigation (budget block by default, limit 6000), small-`budget_chars` whole-item drop behavior, namespace isolation vs opt-in `cross_scope`; HTTP `GET /tenant` → `tenant_id == sub`. 17/17 checks PASS, residue 0, SKIP paths (missing DSN / missing `RAGFLOW_API_KEY`) verified exit 0, FAIL path verified (abort → cleanup → exit 1). No product bugs.
- 2026-09-29 · **wave 2 live-green.** Three parallel scenario modules: `scenario_office.py` (real stdlib `.docx`/`.pptx`/`.pdf` through corpus upload→parse→search; `remember`/`recall_latest`/`forget` with `index_purged`), `scenario_pharma.py` (literature PDFs + internal `.pptx`; `Drug-X Phase II readout` investigation with support+contradict provenance; ruled-out dead end), `scenario_team.py` (sam.lead invites alex.dev over real HTTP → accept → both mint team keys via `/provision-key`; team runbook corpus cross-member; team fact recalled over MCP and `am recall --team --cross-scope`; alex removed → his team-key recall collapses to NOT_FOUND).
- 2026-09-29 · **full-runner lead verification: 86/86 checks PASS, run twice live on :8009, residue 0 both runs** (developer 17 → office 23 → pharma 25 → team 20, plus 5 infra/mint checks). `ruff check scripts/ci` clean. Zero git commits — everything stays in the working tree.
- 2026-09-29 · **T6 bug lane closed empty.** Every observed anomaly traced to documented contract or environment, not product defects. Recorded observations (full text in [`../changelogs/2026-09-29-real-user-acceptance.md`](../changelogs/2026-09-29-real-user-acceptance.md)):
  1. `corpus_parse`'s bounded ~30s poll expiring while `run=RUNNING` is the documented contract — scenarios fall back to polling `corpus_documents` to a terminal run (not a bug).
  2. With RAGFlow `one`-chunk datasets, `search_corpus` snippets carry only the chunk's first ~400 chars, and vendored deepdoc glues/drops spaces in PDF extraction — asserted phrases must live on one source line near the top (hazard note for future corpus scenarios).
  3. Contradiction surfacing is the deterministic heuristic path (LLM narrative dormant — placeholder LLM key): `why` renders `contradict via …: "…"; support via …: "…"` with both verbatim quotes, contradict first; the `contested` tag applies only to open findings; ruled-out doors appear in `decided` after `record_ruled_out`.
  4. Bare `am recall` requires an investigation id or `--cross-scope` (CLI contract, confirmed live).
  5. Recall budget block: default `limit 6000`, self-reporting `used`/`dropped`/`fetch`, whole-item drops never truncation.
  One real gap surfaced for the lead: the skill client has no `list-my-teams` verb, so `scenario_team` drives team discovery over MCP — recorded as [`../issues/2026-09-29-skill-cli-team-verbs-gap.md`](../issues/2026-09-29-skill-cli-team-verbs-gap.md).
