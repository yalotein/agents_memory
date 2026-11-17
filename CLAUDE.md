# CLAUDE.md

Guidance for Claude Code (claude.ai/code) working in this repository. It is intentionally
thin — this is a **router** file; the substance lives in the modular docs under
[`docs/`](docs/index.md). The tool-agnostic twin of this file is [`AGENTS.md`](AGENTS.md);
keep the two in sync.

## Working baseline

- **Coding behavior** (Karpathy-inspired): state uncertain assumptions, prefer the simplest
  useful change, edit surgically, and verify against explicit goals before claiming completion.
- **Plan first:** before editing or implementation, open the dated plan in
  [`docs/plans/`](docs/plans/README.md) — it is the live checklist, not an after-the-fact summary.
- **Modular implementation:** keep command entry points thin; a chunky or mixed-responsibility
  file gets split — and when the split is out of scope, record a modularity issue in
  [`docs/issues/`](docs/issues/README.md) with the target structure and a fix prompt instead
  of silently expanding it.
- **Docs prose is English-only** across [`docs/`](docs/index.md); summarize non-English
  sources in English (exact quotes excepted).
- **Links and indexes:** citations are clickable links to real targets; update the nearest
  index for every changed docs aspect.
- **Roles:** the technical lead defines milestone outcomes and acceptance evidence; the
  dev worker authors the engineering plan and owns implementation and TDD. See
  [`docs/practices/technical-lead-dev-worker-ops.md`](docs/practices/technical-lead-dev-worker-ops.md).

## What this is

`agents_memory` — a self-hosted RAG + multi-agent **memory platform**: vendored RAGFlow
(capability layer, via MCP) + a designed LangGraph/LangChain orchestrator that **owns
memory** + a Postgres backing store fronted by external (Pigsty) Supabase via its Kong
gateway (URL + anon key) + an A2A agent-to-agent protocol.
Model: [`docs/architecture/overview.md`](docs/architecture/overview.md) · wiring:
[`docs/SUPABASE_PIGSTY_INTEGRATION.md`](docs/SUPABASE_PIGSTY_INTEGRATION.md).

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
  The `extensions/a2a/` package contains placeholders; the demo-skill contract is at
  `extensions/testing/a2a_skills_contract.py`.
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
  walkthrough: `docs/architecture/testing-and-development.md:49`.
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
   `source scripts/secrets.sh`. See [`SECRETS.md`](SECRETS.md). Never commit or quote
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

## Common commands

Root `pyproject.toml` makes the repo pip-installable (`pip install -e .[dev]`); ruff +
pytest config live there — verbatim from `[tool.pytest.ini_options]`:

```toml
testpaths = [
    "tests",
    "extensions/testing",
    # Credential-endpoint tests (provision-key / keys / magic-link) live next to
    # the app they test, inside the langchain_agent package.
    "extensions/custom_services/langchain_agent",
]
asyncio_mode = "auto"
markers = [
    "e2e: end-to-end tests requiring a live fleet/network",
]
```

`ragflow/` is excluded (both ruff and pytest). Note the memory wedge is **not** in
`testpaths` — its suite only runs when invoked explicitly (572 passed measured
2026-10-03 across `pytest extensions/memory -q -m "not e2e"`):

```bash
pytest extensions/memory          # memory-wedge unit suite
bash scripts/ci/run_memory_gates.sh  # hard gates vs a throwaway Postgres, CI-identical
```

Full picture: [`docs/architecture/testing-and-development.md`](docs/architecture/testing-and-development.md).

```bash
pip install -e .[dev]                         # dev setup
ruff check . ; pytest                          # lint + test (config in pyproject.toml)

# A2A multi-agent test fleet — alpha:8010 beta:8011 gamma:8012 (loopback-only binds)
docker compose -f docker-compose.test.yml up -d --build
python tests/test_real_a2a.py
docker compose -f docker-compose.test.yml down -v

# Single-agent RAG path (needs RAGFlow :9380 + MCP :9382 already running)
bash scripts/start_all.sh                     # launches the agent on :8009
python scripts/chat_with_agent.py             # needs SUPABASE_USER_JWT
bash scripts/stop_all.sh

python scripts/supabase_login.py              # mint SUPABASE_USER_JWT via Pigsty Supabase
```

## gstack team workflow

Single-sourced in [`AGENTS.md`](AGENTS.md#gstack-team-workflow) — the command table,
Codex install notes, and the subagent prompt live there; edit that section there, not here.
This project uses [gstack](https://github.com/garrytan/gstack) for AI-assisted workflows, as a
repo team convention for Claude, Codex, and any subagents.
