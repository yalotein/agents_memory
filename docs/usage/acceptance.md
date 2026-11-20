# Live acceptance suite

`scripts/acceptance/run.sh` is the release oracle from 0.2.2 on: every tag needs two
consecutive passes of `run.sh --fleet up --require all` with residue 0 (owner decision 18 in the
[release-rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)).

## What it proves

Four throwaway personas (`owner`, `member`, `removed`, `outsider`) per run, exercised on every
surface (`/am/v1`, remote MCP, stdio MCP, the CLI, the Skill and the gateway) across eight
scenarios, run in this order: `personas`, `repros`, `documents`, `investigations`, `assistant`,
`a2a`, `retention`, `login`. `personas` always runs first, even under `--only`.

A scenario module that is not in the tree yet is reported `not_built` and fails the run.

## Running it

```bash
bash scripts/acceptance/run.sh --dry-run          # the read-only plan as JSON: no socket, no write
bash scripts/acceptance/run.sh --preflight        # read-only DB, projection and RAGFlow checks
bash scripts/acceptance/run.sh --only documents   # personas + documents
bash scripts/acceptance/run.sh --fleet up --require all   # the release run
```

The runner reads `secrets.env` itself and never exports it into your shell; variables already
in the environment win over the file (so a QA DSN exported for the run is used). Each child
process (platform, gateway, stdio MCP, CLI, Skill, fleet) gets an explicit allowlisted
environment, and model-provider names reach a child only when its leg needs a model. The
suite boots its own platform and gateway on free loopback ports against the QA Postgres and
RAGFlow, and stops them before it exits.

| Flag | Default | Meaning |
|---|---|---|
| `--only <csv>` | all | scenarios to run (`personas` is always added) |
| `--dry-run` | off | print the plan (scenarios, which required names are set, worst-case spend) and exit 0 |
| `--preflight` | off | run the read-only preflight, print `{"ok", "problems"}`, exit 0 or 1 |
| `--require all` | off | a scenario with a missing required name exits 2 instead of being skipped |
| `--fleet up\|existing\|off` | `off` | `up` starts the A2A test fleet (refused while any `test_*` container exists) and tears it down after; `existing` uses a running fleet; `off` marks `a2a` not configured |
| `--max-model-calls` | 20 | hard cap: a leg reserves its calls first and fails with `budget_exhausted` when the reservation does not fit |
| `--max-tokens` | 80000 | soft cap: charged from reported usage, or the leg's worst case when usage is missing |
| `--max-documents` | 3 | documents the suite may parse |
| `--max-emails` | 1 | emails the suite may send |
| `--evidence-dir` | `.acceptance` | where run directories go |

The last stdout line is always:

```text
ACCEPTANCE PASS|FAIL run=<id> scenarios=<passed>/<selected> not_configured=<k> checks=<c> model_calls=<u>/<max> tokens=<u>/<max> residue=<r> evidence=.acceptance/<id>
```

A failed preflight prints its problems and `ACCEPTANCE FAIL preflight problems=<n>` before any
write.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | every selected scenario passed or is not configured (without `--require all`), residue 0, no redaction hit, budget not exceeded |
| 1 | a failed or `not_built` scenario, residue above 0, a redaction hit, an exceeded budget, or a failed preflight |
| 2 | `--require all` and at least one scenario is missing a required name |

## Preflight

Each problem is one line naming a variable or check, never a value:

- applied migration filenames differ from the shipped set;
- `move_projections --json` reports `moved`, `deleted_stale` or `failures` above 0;
- `AGENTS_MEMORY_MIGRATE_DSN` or `AGENTS_MEMORY_DSN` is unset, not loopback, or not a database named with `qa`/`test`;
- RAGFlow `/api/v1/system/ping` is not `pong`, `GET /api/v1/datasets?page_size=1` has `code != 0`, or `/api/v1/models/default` has no embedding model;
- `A2A_AGENT_LLM` is set and not `0`;
- `platform_deploy.check_prerequisites(..., native=True)` errors (for example a missing `ragflow/web/dist`).

The suite runs from `secrets.env` alone. Set variables override `secrets.env`, then the runner
applies the same defaults as `scripts/secrets.sh`: `RAGFLOW_BASE_URL` defaults to the loopback
`http://127.0.0.1:9380`, `AM_ACCEPT_LLM_MODEL` defaults to `OPENROUTER_CHAT_MODEL`, and when
`OPENAI_API_KEY` is unset or a placeholder it is derived from `RAGFLOW_LLM_API_KEY` together with
`OPENAI_BASE_URL` from `RAGFLOW_LLM_BASE_URL` (an OpenRouter key against the OpenAI URL answers
401). `A2A_WEB_KEY` comes from `./scripts/gen_secrets.sh`, which appends missing generated keys to
an existing `secrets.env` without touching other lines.

The narrative check accepts a run when the structured summary is present and the model narrative
cites valid sources. Model output is non-deterministic, so a `NARRATIVE_FALLBACK` gets one retry;
the check records `retries` in the evidence.

## Cost guards

Worst-case spend per scenario (`--dry-run` prints the totals for the selection):

| Scenario | Model calls | Tokens | Documents | Emails |
|---|---|---|---|---|
| personas | 0 | 0 | 0 | 0 |
| repros | 0 | 0 | 0 | 0 |
| documents | 0 | 0 | 2 | 0 |
| investigations | 2 | 10000 | 0 | 0 |
| assistant | 13 | 65000 | 0 | 0 |
| a2a | 0 | 0 | 0 | 0 |
| retention | 0 | 0 | 1 | 0 |
| login | 0 | 0 | 0 | 1 |
| **total** | 15 | 75000 | 3 | 1 |

## Evidence

Each run writes `.acceptance/<run_id>/` (mode 0700, git-ignored) and points
`.acceptance/latest` at it:

- `evidence.json` (0600): budget use, residue, per-scenario status and facts, and every check;
  checks carry codes, counts and ids only.
- `registry.json` (0600): the write-ahead list of every user, team, document and content id the
  run creates, fsynced before each create. Only `acc.<nonce>.<persona>` users of this run are
  accepted.
- `platform-<port>.log`, `gateway-<port>.log` (0600): the booted processes' output.

After writing evidence the runner scans `evidence.json` and every `*.log` for key, token,
bearer, JWT, session (`ams_`) and link-token (`amt_`) shapes and for the values of every
secret-named variable; any hit fails the run. Re-scan a run by hand:

```bash
.venv/bin/python -m scripts.acceptance.kit --scan .acceptance/latest   # redaction ok, or the hit kinds and rc 1
```

## Resuming a killed run

The registry is written before every create, so a killed run can be swept afterwards with the
cleanup entry point (added with the personas scenario). The registry also lists every platform and
gateway the run started (pid and start time); `--resume` stops those still running before the
sweep and reports the count as `stopped`. A pid whose start time differs was reused by another
process and is left alone.

```bash
.venv/bin/python -m scripts.acceptance.cleanup --resume <run_id>
```

## Which `secrets.env` names enable each scenario

| Scenario | Needs |
|---|---|
| personas | `AGENTS_MEMORY_DSN`, `AGENTS_MEMORY_MIGRATE_DSN` |
| repros | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL` |
| documents | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL` |
| investigations | `AGENTS_MEMORY_DSN` (the narrative leg also uses `AM_ACCEPT_LLM_MODEL`) |
| assistant | `AM_ACCEPT_LLM_MODEL` and one of `OPENAI_API_KEY` / `RAGFLOW_LLM_API_KEY` |
| a2a | `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY`, plus `--fleet up` or `--fleet existing` |
| retention | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL` |
| login | `AGENTS_MEMORY_DSN` |

Both DSNs must be loopback and name a `qa`/`test` database; the suite never runs against a
production store.
