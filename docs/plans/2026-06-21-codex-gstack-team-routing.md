# Codex Gstack Team Routing

| | |
|---|---|
| **Date started** | 2026-06-21 |
| **Owner** | Codex |
| **Status** | `Done` |
| **Related** | [`CLAUDE.md`](../../CLAUDE.md), [`AGENTS.md`](../../AGENTS.md) |

## Goal

Make Codex and Codex-spawned subagents pick up this repo's gstack team workflow as reliably as
Claude Code does, without vendoring gstack into this repository.

## Context

Claude installed gstack in team mode at `~/.claude/skills/gstack`. Codex has generated gstack
skills linked under `~/.codex/skills/gstack-*`, but repo-local guidance currently lives only in
`CLAUDE.md`. `AGENTS.md` is the tool-agnostic instruction file Codex and subagents should read.

This changes agent guidance only. It does not change application architecture or component status.

## Scope

- **In scope:** Sync gstack guidance into `AGENTS.md`; clarify Codex skill names and subagent
  expectations in both `AGENTS.md` and `CLAUDE.md`; verify installed Codex gstack skills.
- **Out of scope / non-goals:** Add gstack files to the repo, create a Codex marketplace plugin,
  enable global Codex behavior for all repositories, or change application code.

## Plan (steps)

- [x] Step 1 — Record this plan and the intended repo-local route.
- [x] Step 2 — Update `AGENTS.md` with Codex-aware gstack routing and subagent instructions.
- [x] Step 3 — Update `CLAUDE.md` so it mirrors the same gstack/subagent guidance.
- [x] Step 4 — Verify the gstack skill links are present for Codex and the two instruction files
  stay aligned.
- [x] Step 5 — Mark this plan done with the outcome.

## Risks & open questions

- Codex may need a new thread or reload to see newly linked skills; this is expected.
- Some gstack skills are generated as `gstack-*` for Codex even when Claude presents short slash
  commands such as `/qa`.

## Execution log

- **2026-06-21** — Created plan for repo-local Codex/gstack team routing.
- **2026-06-21** — Step 1 ✅. Recorded repo-local route and explicitly kept global Codex behavior
  out of scope for this pass.
- **2026-06-21** — Step 2 ✅. Added Codex `gstack-*` translation table, refresh command, and
  subagent prompt snippet to `AGENTS.md`.
- **2026-06-21** — Step 3 ✅. Replaced the shorter `CLAUDE.md` install note with the same
  gstack team workflow and subagent guidance.
- **2026-06-21** — Step 4 ✅. Verified 54 Codex-visible gstack skill files with `find -L
  ~/.codex/skills`, including `gstack-review`, `gstack-qa`, `gstack-browse`, and the plan-review
  skills. Verified gstack config still reports `team_mode=true` and `auto_upgrade=true`.
- **2026-06-21** — Step 5 ✅. Marked the plan done.

## Outcome

`AGENTS.md` and `CLAUDE.md` now share a `gstack team workflow` section. Codex agents and subagents
are instructed to translate Claude-style commands such as `/review` and `/qa` into Codex skill names
such as `gstack-review` and `gstack-qa`, use the installed gstack skills when relevant, and include a
specific `AGENTS.md`/gstack preamble when spawning subagents or background Codex threads. No
architecture docs or component status entries needed updates because this was agent guidance only.
