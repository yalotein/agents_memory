# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

It is intentionally thin. The architecture lives in **[`docs/architecture/`](docs/architecture/)** —
read it instead of duplicating it here.

## What this is

`agents_memory` is a **self-hosted RAG + multi-agent memory platform**: a vendored RAGFlow engine
(retrieval/parsing, exposed via an MCP server) wrapped by a designed LangGraph/LangChain orchestrator
that **owns memory** (checkpoints, long-term store, audit log), backed by an external **Pigsty**
Supabase/Postgres stack (reached via its Kong gateway using only `SUPABASE_URL` + `SUPABASE_ANON_KEY`),
with an A2A agent-to-agent HTTP protocol. Full model:
[`docs/architecture/overview.md`](docs/architecture/overview.md);
Supabase wiring: [`docs/SUPABASE_PIGSTY_INTEGRATION.md`](docs/SUPABASE_PIGSTY_INTEGRATION.md).

## Start here

1. [`docs/architecture/README.md`](docs/architecture/README.md) — index + system-at-a-glance.
2. [`docs/architecture/component-status.md`](docs/architecture/component-status.md) — **what is real
   vs. design-only.** Read before trusting any doc.
3. [`docs/architecture/repository-layout.md`](docs/architecture/repository-layout.md) — directory
   map, branches, ports.

## Repository reality (don't get tripped up)

- **`main` is empty.** Real code lives on feature branches; this work targets **`new-update`**.
- **Partial snapshot.** Much of the documented system is **not vendored here** — the LangGraph
  orchestrator core (intended at `ragflow/langchain_agent/`; only the hardening modules under
  `extensions/custom_services/langchain_agent/` are present), the Vue frontend, and most of
  `extensions/a2a/` (only `skills.py` exists) are absent. The real upstream RAGFlow v0.21.1
  `ragflow/rag/` tree is now vendored. The status matrix lists every gap.
- **Machine-specific paths.** Plan/design docs reference `/home/xiaozhou/...` and port `8008`; this
  repo is at `/home/frankji/Projects/Yalotein/agents_memory` and the agent really runs on `8009`. The
  P1 run scripts (`start_all.sh`) now derive `REPO_ROOT` and honor `RAGFLOW_DIR`/`CONDA_ENV`, but
  `stop_all.sh` and the plan docs are still hardcoded — adapt, and note corrections.
- **Vendored trees** (`ragflow/`) are upstream — change them minimally and document local mods.

## Golden rules

1. **Plans → `docs/plans/`.** Before any multi-step task, write or copy the plan to
   `docs/plans/YYYY-MM-DD-<short-kebab-name>.md` and **track execution in that same file** (check off
   steps, log what changed, record blockers). Start from
   [`docs/plans/TEMPLATE.md`](docs/plans/TEMPLATE.md); conventions in
   [`docs/plans/README.md`](docs/plans/README.md).
   - **Code reviews → `docs/review/`.** Write review reports to
     `docs/review/YYYY-MM-DD-<review-name>/<aspect>.md` — one file per aspect (security, correctness,
     reliability, …) plus a `README.md` index. Pattern:
     [`docs/review/2026-06-17-production-readiness/`](docs/review/2026-06-17-production-readiness/README.md).
2. **Keep the docs true.** When you change architecture, update the relevant file in
   [`docs/architecture/`](docs/architecture/) in the same change — especially the status entry in
   [`component-status.md`](docs/architecture/component-status.md). Don't grow this file instead.
3. **No secrets** in plans, docs, or commits. The committed `.env.*` values are insecure demos. All
   secrets live in one git-ignored file, `secrets.env` (root) — bootstrap with
   `./scripts/gen_secrets.sh`, load with `source scripts/secrets.sh`. See [`SECRETS.md`](SECRETS.md).

## Common commands

A root `pyproject.toml` is committed (no lockfile yet): `pip install -e .[dev]` is the dev setup, and
it carries the ruff + pytest config (pytest `testpaths = ["tests", "extensions/testing"]`; `ragflow/`
excluded). Python is still expected via a conda env named `ragflow` per the
docs; demo agent targets Python 3.11. See
[`testing-and-development.md`](docs/architecture/testing-and-development.md) for the full picture.

```bash
# Dev setup (P1): pip-install the repo + dev tools, then lint/test
pip install -e .[dev]                         # core fastapi/pydantic + ruff/pytest/httpx/…
ruff check . ; pytest                          # config in pyproject.toml; ragflow/ excluded

# A2A multi-agent test fleet (works today) — alpha:8010 beta:8011 gamma:8012
docker compose -f docker-compose.test.yml up -d --build
python tests/test_real_a2a.py                 # scripted A2A suite (writes JSON+MD reports)
python scripts/interactive_test.py            # REPL driving the demo agents
docker compose -f docker-compose.test.yml down -v

# Single-agent RAG path (needs RAGFlow :9380 + MCP :9382 up first; orchestrator code must be vendored)
bash scripts/start_all.sh                     # launches the LangChain agent on :8009
export SUPABASE_USER_JWT=...; python scripts/chat_with_agent.py
bash scripts/stop_all.sh

# Supabase is the external Pigsty stack (Kong gateway via SUPABASE_URL + SUPABASE_ANON_KEY);
# see docs/SUPABASE_PIGSTY_INTEGRATION.md. Log in to mint a user token:
python scripts/supabase_login.py              # → SUPABASE_USER_JWT (end-user access token)

# Vector-cache benchmark for the hardening modules
python extensions/testing/test_vector_benchmark.py            # → benchmark_results.json
```

Key ports: RAGFlow API `9380`, RAGFlow MCP `9382`, agent `8009` (docs say 8008). Supabase is the
external Pigsty stack, reached through its Kong gateway via `SUPABASE_URL` (no locally-bound port).
Full table in [`repository-layout.md`](docs/architecture/repository-layout.md).

## See also

`AGENTS.md` (same rules, tool-agnostic) · [`docs/architecture/`](docs/architecture/) ·
[`docs/plans/`](docs/plans/).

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
