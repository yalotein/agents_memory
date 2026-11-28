# AGENTS.md

Guidance for any AI coding agent working in this repository (tool-agnostic). It mirrors
[`CLAUDE.md`](CLAUDE.md); keep the two in sync — with the gstack team-workflow section
single-sourced here (`CLAUDE.md` links to it, holds no copy). This is a **router** file — the substance
lives in the modular docs under [`docs/`](docs/index.md).

## Working baseline

- **Coding behavior** (Karpathy-inspired): state uncertain assumptions, prefer the simplest
  useful change, edit surgically, and verify against explicit goals before claiming completion.
- **Plan first:** before editing or implementation, open the dated plan in
  [`docs/plans/`](docs/plans/README.md) — it is the live checklist, not an after-the-fact summary.
- **Modular implementation:** keep command entry points thin; a chunky or mixed-responsibility
  file gets split — and when the split is out of scope, record a modularity issue in
  [`docs/issues/`](docs/issues/README.md) with the target structure and a fix prompt instead
  of silently expanding it.
- **Docs are for people and agents alike:** plain, natural language; the root README is a user onboarding page. See
  [`docs/practices/writing-docs.md`](docs/practices/writing-docs.md).
- **Docs prose is English-only** across [`docs/`](docs/index.md) (the one exception is the
  Chinese README, `docs/README_zh.md`); summarize non-English sources in English (exact
  quotes excepted).
- **Links and indexes:** citations are clickable links to real targets; update the nearest
  index for every changed docs aspect.
- **Roles:** the technical lead defines milestone outcomes and acceptance evidence; the
  dev worker authors the engineering plan and owns implementation and TDD. See
  [`docs/practices/technical-lead-dev-worker-ops.md`](docs/practices/technical-lead-dev-worker-ops.md).

## What this is

`agents_memory` — a self-hosted RAG + multi-agent **memory platform**: vendored RAGFlow
(capability layer, via MCP) + a designed LangGraph/LangChain orchestrator that **owns
memory** + a Postgres backing store with native accounts and access keys (any Postgres:
plain, Pigsty or managed).
Model: [`docs/architecture/overview.md`](docs/architecture/overview.md) · accounts:
[`docs/usage/accounts.md`](docs/usage/accounts.md).

## Start here

1. [`docs/index.md`](docs/index.md) — documentation map.
2. [`docs/architecture/README.md`](docs/architecture/README.md) — index + diagram.
3. [`docs/architecture/component-status.md`](docs/architecture/component-status.md) —
   **what is real vs. design-only.** Read before trusting any doc.
4. [`docs/HANDOFF.md`](docs/HANDOFF.md) — what the team is finishing right now.

## Repository reality

- **`main` is the canonical branch.** `review-and-fix` is already fast-forwarded into
  `main`. Older docs claiming "main is empty, target `new-update`" are stale.
- **Product entry and tool boundary.** Agents-memory owns login, personal/team workspace
  membership, and durable memory. After workspace selection, the same-origin gateway opens the
  native React/UmiJS RAGFlow UI using a server-held RAGFlow credential. Team dataset files are
  shared; Chats and saved Search records are account-private. See
  [`docs/architecture/ragflow-workspace-route-audit.md`](docs/architecture/ragflow-workspace-route-audit.md).
- **Separate agent surfaces.** RAGFlow's native Agent workflow is part of its UI/tool layer. The
  optional agents-memory `POST /agent` orchestration path is separate and has its own implementation
  status in [`docs/architecture/component-status.md`](docs/architecture/component-status.md).
  The agent-to-agent relay (`agents_memory/platform/a2a_web.py`) and the demo fleet
  (`agents_memory/testing/`) speak a private 0.1 dialect, not A2A 1.0. They are **frozen**
  and are not the product's A2A layer: remote agents join debates through agents_debate's
  A2A 1.0 seats. See [`docs/issues/2026-11-22-frozen-a2a-relay.md`](docs/issues/2026-11-22-frozen-a2a-relay.md).
- **Vendored engine.** RAGFlow is upstream v0.27.2; see [`ragflow/UPSTREAM.md`](ragflow/UPSTREAM.md).
  Some `ragflow/*.md` files describe historical upstream designs. Current repository status lives
  in [`docs/architecture/component-status.md`](docs/architecture/component-status.md).
- **Ports:** the agent runs on `8009` (some old docs say `8008`). RAGFlow API `9380`,
  RAGFlow MCP `9382`; full table in
  [`docs/architecture/repository-layout.md`](docs/architecture/repository-layout.md).
- **Machine-specific paths.** Older plan docs reference another developer's machine paths;
  ignore absolute paths in docs and derive locations from the repo root. The run scripts
  (`start_all.sh`, `stop_all.sh`) derive `REPO_ROOT`; `stop_all.sh` stops the agent via its
  pidfile first with a cmdline-exact `pgrep` fallback, and only `--with-ragflow` tears down
  RAGFlow/MCP (the loose `pkill` is confined to that branch). Behavior: `scripts/stop_all.sh`;
  walkthrough: [`docs/architecture/testing-and-development.md`](docs/architecture/testing-and-development.md).
- **Root layout.** The repo root holds only folders and the files a tool needs there
  (Docker files are in `deploy/`, the settings template in `config/`, docs in `docs/`);
  `tests/test_repository_layout.py` fails on a new loose root file.
- **`ragflow/` is vendored** — change minimally, document local mods.

## Golden rules

1. **Plans → [`docs/plans/`](docs/plans/README.md).** Before any multi-step task, open a
   dated plan there and track execution in it. Flat `YYYY-MM-DD-<slug>.md` for simple work;
   once a `*.track.yaml` tracker exists the plan owns a folder
   `docs/plans/<slug>/<slug>.md` + tracker + history. `docs/plans/README.md` is the task
   board. Reviews → `docs/review/YYYY-MM-DD-<name>/` with a `README.md` index.
2. **Keep docs true.** Architecture changes update
   [`docs/architecture/`](docs/architecture/README.md) in the same change — especially
   [`component-status.md`](docs/architecture/component-status.md). Command/install/workflow
   changes update [`docs/usage/`](docs/usage/README.md).
3. **No secrets** in plans, docs, or commits. All secrets live in one git-ignored file,
   `secrets.env` (root) — bootstrap with `./scripts/gen_secrets.sh`, load with
   `source scripts/secrets.sh`. See [`docs/usage/secrets.md`](docs/usage/secrets.md). Never commit or quote
   `secrets.env`, `*.pem`, or any captured token; if a transcript/doc must reference one,
   redact to a placeholder.
4. **Records at milestones.** Meaningful changes get a dated entry in
   [`docs/changelogs/`](docs/changelogs/README.md) (folder form for large changes); deferred
   problems get a file in [`docs/issues/`](docs/issues/README.md); durable lessons go to
   [`docs/learning/`](docs/learning/README.md). Update the nearest index in the same change.
5. **Roles.** Technical lead defines milestone outcomes + acceptance evidence and reviews
   the dev-worker's plan for alignment; the dev worker (any capable coding client) authors
   the concrete plan and owns implementation, TDD, and routine verification. Both files
   link the same guide: [`docs/practices/technical-lead-dev-worker-ops.md`](docs/practices/technical-lead-dev-worker-ops.md).

## gstack team workflow

This project uses [gstack](https://github.com/garrytan/gstack) for AI-assisted workflows.
Treat it as a repo team convention for Claude, Codex, and any subagents.

- **Installed source:** `~/.claude/skills/gstack`
- **Codex skill links:** `~/.codex/skills/gstack-*`
- **Team mode:** enabled via gstack config (`team_mode=true`, `auto_upgrade=true`)

When a user or plan names a Claude-style gstack command, translate it to the host's
available skill name:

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

Test config: `pyproject.toml` `[tool.pytest.ini_options]`. Test roots and the gate: `bash scripts/gate_local.sh`
([testing-and-development](docs/architecture/testing-and-development.md#local-gate)). Current
counts: the gate summary in the newest release changelog.

```bash
bash scripts/gate_local.sh                    # the release gate: ruff, unit, real-Postgres gates, restore drill, JS, image (--fast skips image, --no-db skips DB)
```
