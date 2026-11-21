# Live acceptance suite

`scripts/acceptance/run.sh` is the release oracle from 0.2.2 on: every tag needs two
consecutive passes of `run.sh --fleet up --require all` with residue 0 (owner decision 18 in the
[release-rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)).

## What it proves

Four throwaway personas (`owner`, `member`, `removed`, `outsider`) per run, exercised on every
surface (`/am/v1`, remote MCP, stdio MCP, the CLI, the Skill and the gateway) across ten
scenarios, run in this order: `personas`, `repros`, `documents`, `investigations`, `assistant`,
`a2a`, `retention`, `login`, `tenancy`, `datasets`. `personas` always runs first, even under `--only`.

## The tenancy scenario

`tenancy` (0.3.0) proves that every workspace reads and writes through its own RAGFlow tenant
([P10-11](../plans/2026-11-19-release-rescue/phase-10-workspace-tenants.md)). It creates team A
(with `member` and `removed`) and team B (owner only), opens gateway sessions in team A, and
records, in order:

| Check | Expects |
|---|---|
| `tenancy.provision` | the first document call in team A provisions its tenant: row `active`, `list_workspaces` shows `ragflow_status: ready` |
| `tenancy.cross_tenant` | a team A member's `GET /api/v1/datasets` lists team A's dataset and not team B's; `POST /api/v1/chat/mindmap` with team B's dataset id answers `code != 0` |
| `tenancy.denied` | `POST /api/v1/system/tokens`, `POST /api/v1/datasets`, `PATCH /api/v1/users/me/models` answer 403 |
| `tenancy.families` | `GET /api/v1/agents`, `/memories` and `/files` answer `code 0` |
| `tenancy.migrating_503` | with team A's row set to `migrating` (owner DSN), a GET and a document POST both answer 503 `WORKSPACE_PREPARING` (no shared-tenant reads since P10-12); the row is restored |
| `tenancy.removal` | after the owner removes `removed`, its first gateway request answers 403 `OUTSIDE_WORKSPACE`, the next 401 `NO_SESSION` |
| `tenancy.migrate_legacy` | a team seeded on the shared service tenant (a document and an annotation) migrates with `migrate_scope(apply=True)`, the annotation lists against the native document, and the legacy dataset is purged |

It needs the provisioner superuser, the token key ring and salt, and the service key (see the
table at the end), plus a running admin server on `RAGFLOW_ADMIN_URL` (loopback `:9381`). The
booted platform receives the tenancy names and the DashScope embedding names (the tenants'
model profile) but no chat-model name; the gateway receives `AM_RAGFLOW_TOKEN_KEYS`.

Cleanup retires every registered scope's tenant before the sweep (`on_purge`, then
`retire(delete_user=True)`, then the row is deleted through the owner DSN), so residue includes
`ragflow_tenants` and `ragflow_migration_items`. The sweep never deletes a tenant row that is not
`retired`. RAGFlow keeps a retired tenant's Elasticsearch index `ragflow_<user id>`; set
`AM_ACCEPT_ES_URL` (credentials in the URL) and cleanup drops it too, otherwise drop it by hand
with the command `ragflow_tenants_cli retire` prints.

## The datasets scenario

`datasets` (0.3.0) proves one default plus named document datasets in a team workspace. It needs
the same names as `tenancy`. Check ids:

| Check | Proves |
|---|---|
| `datasets.owner_create` | the owner's `POST /am/v1/workspaces/{team}/datasets` "Acceptance B" answers 201 |
| `datasets.member_upload` | the member uploads and parses one document into "Acceptance B" (`dataset_id`) and one into the default over remote MCP; both reach `DONE` (a `FAIL` is re-parsed once) |
| `datasets.search_all` | `search_documents` without `dataset_id` returns hits from both datasets |
| `datasets.search_selected` | with `dataset_id` = "Acceptance B" every hit carries that id |
| `datasets.foreign_dataset` | the outsider's own default `dataset_id` is `NOT_FOUND`, `details.object='dataset'` |
| `datasets.limit` | rows seeded through the owner DSN (registry kind `dataset_row`, never RAGFlow) bring the workspace to 20; the next create is 409 `DATASET_LIMIT_REACHED`; the seeded rows are deleted |
| `datasets.member_gateway_delete` | the member's gateway `DELETE /api/v1/datasets/<id>` answers 403 `ROUTE_NOT_ALLOWED` |
| `datasets.owner_delete` | the owner's `DELETE` with `confirm_name` answers 204, the dataset's one annotation is gone, and a gateway `GET /api/v1/datasets/<id>` answers a non-zero code |

Cleanup sweeps `scope_datasets` by `workspace_id`, so named rows of a registered workspace are
removed and counted in the residue; `dataset_row` entries are deleted through the owner DSN
without a RAGFlow call. The named RAGFlow dataset goes with the retired team tenant.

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
| `--max-documents` | 6 | documents the suite may parse |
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
- `platform_deploy.check_prerequisites(..., native=True)` errors (for example a missing `ragflow/web/dist`);
- when `RAGFLOW_PROVISIONER_EMAIL` or `AM_RAGFLOW_TOKEN_KEYS` is set: the admin server does not answer
  `GET /api/v1/admin/ping` with `code 0` on `RAGFLOW_ADMIN_URL`, the token key ring or salt is
  missing or malformed (`RagflowTenants.from_env` would be `None`), or
  `ragflow_tenants_cli status --json` does not report `migrating == 0`.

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
| tenancy | 0 | 0 | 1 | 0 |
| datasets | 0 | 0 | 2 | 0 |
| **total** | 15 | 75000 | 6 | 1 |

## Provider latency

The documents, assistant and datasets scenarios parse real files, so every run depends on the
embedding provider. From a host whose provider calls are slow now and then (one embedding call
taking 75-155 s, a dropped TLS read, a 10 s provider-instance check that times out), the suite
absorbs one fault per step and no more (0.3.0 release exit):

- a parse wait is 180 s, and a document that ends in `FAIL` is re-parsed once;
- a persona's first document call, which provisions its RAGFlow tenant, is retried once when it
  answers `WORKSPACE_PREPARING` (an upload's error or a listing's warning).

A search whose query embedding fails still fails its check, and a run that hits two faults in one
step fails. Re-run; the release needs two consecutive passes. Record:
[release 0.3.0](../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21).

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
sweep and reports the count as `stopped`, and retires the run's RAGFlow tenants before the sweep
(`tenants_retired`). A pid whose start time differs was reused by another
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
| retention | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL`, and the owner DSN `AGENTS_MEMORY_MIGRATE_DSN` (as `retention_job`; `personas` already requires it) |
| login | `AGENTS_MEMORY_DSN` |
| tenancy | `RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD`, `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_API_KEY` (optional: `AM_ACCEPT_ES_URL`) |
| datasets | the same names as `tenancy` |

Both DSNs must be loopback and name a `qa`/`test` database; the suite never runs against a
production store.
