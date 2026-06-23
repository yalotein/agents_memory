# AGENTS.md

Guidance for any AI coding agent working in this repository (tool-agnostic). It mirrors
[`CLAUDE.md`](CLAUDE.md); keep the two in sync. Architecture detail lives in
[`docs/architecture/`](docs/architecture/) — read it rather than duplicating it here.

## What this is

`agents_memory` — a self-hosted RAG + multi-agent **memory platform**: vendored RAGFlow (capability
layer, via MCP) + a designed LangGraph/LangChain orchestrator that **owns memory** + a Postgres
backing store fronted by external (Pigsty) Supabase via its Kong gateway (URL + anon key) + an A2A
agent-to-agent protocol. See [`docs/architecture/overview.md`](docs/architecture/overview.md).

## Start here

1. [`docs/architecture/README.md`](docs/architecture/README.md) — index + diagram.
2. [`docs/architecture/component-status.md`](docs/architecture/component-status.md) — **what is real
   vs. design-only.** Read before trusting any doc.
3. [`docs/architecture/repository-layout.md`](docs/architecture/repository-layout.md) — layout,
   branches, ports.

## Non-negotiable rules

1. **Plans → `docs/plans/`.** Before any multi-step task, write or copy the plan to
   `docs/plans/YYYY-MM-DD-<short-kebab-name>.md`, and **track execution in that same file** as you
   work (check off steps, log changes, record blockers). Template:
   [`docs/plans/TEMPLATE.md`](docs/plans/TEMPLATE.md); conventions:
   [`docs/plans/README.md`](docs/plans/README.md).
   - **Code reviews → `docs/review/`.** Write review reports to
     `docs/review/YYYY-MM-DD-<review-name>/<aspect>.md` — one file per aspect plus a `README.md`
     index. Pattern: [`docs/review/2026-06-17-production-readiness/`](docs/review/2026-06-17-production-readiness/README.md).
2. **Keep docs true.** When you change architecture, update the relevant
   [`docs/architecture/`](docs/architecture/) file in the same change — especially the status in
   [`component-status.md`](docs/architecture/component-status.md).
3. **No secrets** in plans, docs, or commits. All secrets live in one git-ignored file,
   `secrets.env` (root) — bootstrap with `./scripts/gen_secrets.sh`, load with
   `source scripts/secrets.sh`. See [`SECRETS.md`](SECRETS.md).

## Repository reality

- `main` is empty; real code is on feature branches (this work targets **`new-update`**).
- **Partial snapshot:** the LangGraph orchestrator core (intended at `ragflow/langchain_agent/`;
  only the hardening modules under `extensions/custom_services/langchain_agent/` are present),
  the Vue frontend, and most of `extensions/a2a/` (only `skills.py` exists) are **not in this
  checkout**. The real upstream RAGFlow v0.21.1 `ragflow/rag/` tree is now vendored.
- **Packaging (P1):** a root `pyproject.toml` makes the repo pip-installable (`pip install -e .[dev]`);
  the hardening modules import as `extensions.custom_services.langchain_agent.*`. ruff + pytest config
  live in `pyproject.toml` (pytest `testpaths = ["tests", "extensions/testing"]`; `ragflow/` excluded).
- Plan/design docs use machine-specific paths (`/home/xiaozhou/...`) and port `8008`; the real repo is
  at `/home/frankji/Projects/Yalotein/agents_memory` and the agent runs on `8009`. The P1 run scripts
  (`start_all.sh`) are portable now, but `stop_all.sh` and the plan docs are not — adapt and note.
- `ragflow/` is **vendored** — change minimally, document local mods.

## gstack team workflow

This project uses [gstack](https://github.com/garrytan/gstack) for AI-assisted workflows. Treat it
as a repo team convention for Claude, Codex, and any subagents.

- **Installed source:** `~/.claude/skills/gstack`
- **Codex skill links:** `~/.codex/skills/gstack-*`
- **Team mode:** enabled via gstack config (`team_mode=true`, `auto_upgrade=true`)

When a user or plan names a Claude-style gstack command, translate it to the host's available skill
name:

| Claude-style command | Codex skill name |
|---|---|
| `/review` | `gstack-review` |
| `/qa` | `gstack-qa` |
| `/qa-only` | `gstack-qa-only` |
| `/browse` | `gstack-browse` |
| `/investigate` | `gstack-investigate` |
| `/ship` | `gstack-ship` |
| `/autoplan` | `gstack-autoplan` |
| `/plan-ceo-review` | `gstack-plan-ceo-review` |
| `/plan-eng-review` | `gstack-plan-eng-review` |
| `/plan-design-review` | `gstack-plan-design-review` |
| `/plan-devex-review` | `gstack-plan-devex-review` |

For Codex work in this repo:

- Prefer the installed `gstack-*` skill whenever the task matches a gstack workflow.
- Use `gstack-browse` for browser-driven browsing, QA, screenshots, authenticated flows, and live UI
  inspection.
- Do not vendor gstack into this repository. Update the global checkout and rerun
  `PATH="$HOME/.bun/bin:$PATH" ~/.claude/skills/gstack/setup --host codex --no-team` if Codex links
  need refreshing.

When spawning Codex subagents or background Codex threads for this repo, include the following in
their prompt:

> Read `AGENTS.md` first. This repo uses gstack team workflows. Codex gstack skills are installed as
> `gstack-*` under `~/.codex/skills`; translate Claude-style commands like `/review` and `/qa` to
> `gstack-review` and `gstack-qa`. Follow the repo plan/review conventions in `docs/plans/` and
> `docs/review/`.

## Commands

See the command block in [`CLAUDE.md`](CLAUDE.md) and the full guide in
[`docs/architecture/testing-and-development.md`](docs/architecture/testing-and-development.md).
