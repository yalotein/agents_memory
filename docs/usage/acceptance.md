# Live acceptance suite

This page is for maintainers who run the live acceptance suite before a release, or who
need to understand why a run failed. It explains what the suite checks, how to run it,
what it costs, and where it leaves its evidence.

The suite is `scripts/acceptance/run.sh`. It is the release check: every release tag needs
two consecutive passes of `run.sh --fleet up --require all` with residue 0, within at most
three release runs of the tagged commit ([the release rule](#the-release-rule)). (The
two-pass rule is recorded in the
[release-rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md).)

## Terms used on this page

| Term | Meaning |
|---|---|
| persona | A throwaway user account the suite creates for one run. |
| scenario | One group of related checks, such as `documents` or `tenancy`. |
| check | One named assertion inside a scenario, such as `tenancy.denied`. |
| surface | One way to reach agents-memory: the `/am/v1` HTTP API, remote MCP, stdio MCP, the `am` CLI, the Skill, or the gateway. |
| gateway | The Workbench gateway that sits in front of RAGFlow and only lets a signed-in person reach their own workspace. |
| tenant | A workspace's own private space inside RAGFlow. Each workspace reads and writes only through its tenant. |
| owner DSN | `AGENTS_MEMORY_MIGRATE_DSN`, the Postgres connection string with owner rights. The suite uses it to seed and clean up rows. |
| residue | Test data still left in Postgres or RAGFlow after cleanup. A release run needs residue 0. |

## What it proves

Each run creates four throwaway personas: `owner`, `member`, `removed` and `outsider`. It
uses them on every surface (`/am/v1`, remote MCP, stdio MCP, the CLI, the Skill and the
gateway).

There are ten scenarios. They run in this order: `personas`, `repros`, `documents`,
`investigations`, `assistant`, `a2a`, `retention`, `login`, `tenancy`, `datasets`.
`personas` always runs first, even when you pick scenarios with `--only`.

A scenario module that is not in the tree yet is reported `not_built` and fails the run.

The two newest scenarios, `tenancy` and `datasets`, are described in detail
[further down](#the-tenancy-scenario).

## Running it

```bash
bash scripts/acceptance/run.sh --dry-run          # the read-only plan as JSON: no socket, no write
bash scripts/acceptance/run.sh --preflight        # read-only DB, projection and RAGFlow checks
bash scripts/acceptance/run.sh --only documents   # personas + documents
bash scripts/acceptance/run.sh --fleet up --require all   # the release run
```

Start with `--dry-run`. It prints the plan as JSON and changes nothing. Then run
`--preflight`, which checks the database, the projections and RAGFlow without writing.
`--only documents` is a quick partial run. The last command is the full release run.

How the runner handles settings and processes:

- It reads `secrets.env` itself and never exports it into your shell.
- Variables already set in your environment win over the file. So a QA DSN you export for
  the run is the one it uses.
- Each child process (platform, gateway, stdio MCP, CLI, Skill, fleet) gets an explicit
  allowlisted environment. Model-provider names reach a child only when its step needs a
  model.
- The suite starts its own platform and gateway on free loopback ports, against the QA
  Postgres and RAGFlow. It stops them before it exits.

| Flag | Default | Meaning |
|---|---|---|
| `--only <csv>` | all | scenarios to run (`personas` is always added) |
| `--dry-run` | off | print the plan (scenarios, which required names are set, worst-case spend) and exit 0 |
| `--preflight` | off | run the read-only preflight, print `{"ok", "problems"}`, exit 0 or 1 |
| `--require all` | off | a missing required name exits 2 before anything runs, instead of skipping the scenario |
| `--fleet up\|existing\|off` | `off` | `up` starts the A2A test fleet (refused while any `test_*` container exists) and tears it down after; `existing` uses a running fleet; `off` marks `a2a` not configured |
| `--max-model-calls` | 20 | hard cap: a step reserves its calls first and fails with `budget_exhausted` when the reservation does not fit |
| `--max-tokens` | 80000 | soft cap: charged from reported usage, or the step's worst case when usage is missing |
| `--max-documents` | 6 | documents the suite may parse |
| `--max-emails` | 1 | emails the suite may send |
| `--evidence-dir` | `.acceptance` | where run directories go |

The last line on stdout is always the summary:

```text
ACCEPTANCE PASS|FAIL run=<id> scenarios=<passed>/<selected> selected=all|partial not_configured=<k> checks=<c> model_calls=<u>/<max> tokens=<u>/<max> residue=<r>|kept release=none|tag|retry|blocked [attempt=<n>/3] evidence=.acceptance/<id>
```

`selected=partial` means `--only` left scenarios out, so the run cannot be a release run.
`residue=kept` means a scenario of a release run failed and the run kept its data (see
[Resuming a killed run](#resuming-a-killed-run)). The `release` field is explained in
[the release rule](#the-release-rule).

If the preflight fails, the runner prints its problems and
`ACCEPTANCE FAIL preflight problems=<n>` before it writes anything. With `--require all` and
a missing name it prints `ACCEPTANCE FAIL not_configured=<k> selected=...` and exits 2, also
before it writes anything. A release run the rule refuses prints
`ACCEPTANCE REFUSED commit=<sha> release=tag|blocked attempt=<n>/3` and exits 1.

## The release rule

A *release run* is `--require all` with every scenario selected, on a clean working tree
(`git status --porcelain` empty). Any other run prints `release=none` and does not count.

- Each commit gets at most three release runs. The tag needs two passes in a row.
- A failed release run may be followed by another only when every failed scenario names a
  provider fault: a `model profile failed after retry: provider_unavailable` or
  `... ragflow_unavailable` line that the suite's platform or gateway logged for one of the
  run's workspaces (`scope=`) while serving one of that scenario's own requests
  (`request_id=`). The scenario's request ids are the `X-Request-ID` of every answer it got
  (the gateway sends its own id to the platform, which keeps a well-formed one, so a fault
  the platform logs while serving a gateway request names the gateway's id), the
  `request_id` of an error a child printed, the ids `am --verbose` prints for its successes,
  and the ids of fault lines a CLI, Skill or stdio MCP child logged itself (an in-process tool
  call gets its own id; the runner keeps each child's stderr as `cli.log`, `skill.log` or
  `stdio.log`). A fault of another tenant, or of background provisioning
  (`request_id=-`), does not count, and neither does a fault the one retry absorbed (logged
  only as `model profile not applied`). The codes are stored as `faults` on the scenario in
  `evidence.json`.
- Any other failure blocks the tag for that commit: a failed scenario with no recorded fault,
  residue, a redaction hit, an exhausted budget, or a release run that never finished (for
  example one that was killed). Fix the cause in a new commit.

The runs are counted in the QA database, not in the evidence folder: the table
`am_acceptance.release_runs` (commit, run id, outcome, start time) in the database of
`AGENTS_MEMORY_MIGRATE_DSN`, which the runner creates on first use. A fresh `--evidence-dir` or
a deleted `.acceptance/` does not reset the count. Right after the preflight the runner
checks the count and records the new run as `incomplete` under one Postgres advisory lock,
so two release runs started together cannot both pass the check; the second one sees the
first as unfinished and is refused. After a run, `release=tag` means the commit has its two
passes, `release=retry` that another run may still bring them, and `release=blocked` that it
cannot. A fourth run, or any run after `tag` or `blocked`, is refused after the preflight and
before any scenario, and leaves no run directory.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | every selected scenario passed or is not configured (without `--require all`), residue 0, no redaction hit, budget not exceeded |
| 1 | a failed or `not_built` scenario, residue above 0, a redaction hit, an exceeded budget, a failed preflight, or a release run [the release rule](#the-release-rule) refuses |
| 2 | `--require all` and at least one scenario is missing a required name (nothing runs) |

## Preflight

The preflight reports each problem on its own line. A line names a variable or a check,
never a value. It reports a problem when:

- the applied migration filenames differ from the shipped set;
- `move_projections --json` reports `moved`, `deleted_stale` or `failures` above 0;
- `AGENTS_MEMORY_MIGRATE_DSN` or `AGENTS_MEMORY_DSN` is unset, not loopback, or not a
  database named with `qa`/`test`;
- RAGFlow `/api/v1/system/ping` is not `pong`, `GET /api/v1/datasets?page_size=1` has
  `code != 0`, or `/api/v1/models/default` has no embedding model;
- `A2A_AGENT_LLM` is set and not `0`;
- `platform_deploy.check_prerequisites(..., native=True)` errors (for example a missing
  `ragflow/web/dist`);
- `RAGFLOW_PROVISIONER_EMAIL` or `AM_RAGFLOW_TOKEN_KEYS` is set, and one of these is true:
  the admin server does not answer `GET /api/v1/admin/ping` with `code 0` on
  `RAGFLOW_ADMIN_URL`; the token key ring or salt is missing or malformed
  (`RagflowTenants.from_env` would be `None`); or `ragflow_tenants_cli status --json` does
  not report `migrating == 0`.

### Where the settings come from

The suite needs nothing but `secrets.env`. Variables you set in the shell override the
file. Then the runner applies the same defaults as `scripts/secrets.sh`:

- `RAGFLOW_BASE_URL` defaults to the loopback `http://127.0.0.1:9380`.
- `AM_ACCEPT_LLM_MODEL` defaults to `OPENROUTER_CHAT_MODEL`.
- When `OPENAI_API_KEY` is unset or a placeholder, it is derived from
  `RAGFLOW_LLM_API_KEY`, and `OPENAI_BASE_URL` from `RAGFLOW_LLM_BASE_URL`. (An OpenRouter
  key sent to the OpenAI URL answers 401.)
- `A2A_WEB_KEY` comes from `./scripts/gen_secrets.sh`. That script appends any missing
  generated keys to an existing `secrets.env` and leaves the other lines alone.

### The narrative check

One step of the `investigations` scenario asks a real model to narrate the investigation
the run recorded. It passes when the structured summary is present and the model's
narrative cites valid sources. Model output is
not deterministic, so a `NARRATIVE_FALLBACK` gets one retry. The check records `retries`
in the evidence.

## Cost guards

The suite calls real models, parses real documents and sends real email, so it has a
budget. This table is the worst-case spend per scenario. `--dry-run` prints the totals for
your selection.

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

The `documents`, `assistant` and `datasets` scenarios parse real files, so every run
depends on the embedding provider. Provider calls are sometimes slow: one embedding call
can take 75-155 s, a TLS read can drop, or a 10 s provider-instance check can time out. The
suite absorbs one such fault per step, and no more:

- A parse wait is 180 s. A document that ends in `FAIL` is re-parsed once.
- A persona's first document call provisions its RAGFlow tenant. If it answers
  `WORKSPACE_PREPARING` (an upload's error or a listing's warning), it is retried once.

A search whose query embedding fails still fails its check. A run that hits two faults in
one step fails. A release run may then be repeated only under
[the release rule](#the-release-rule). The
[release 0.3.0 record](../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21)
shows how this was measured.

## Evidence

Each run writes a directory `.acceptance/<run_id>/` (mode 0700, git-ignored) and points
`.acceptance/latest` at it. It holds:

- `evidence.json` (0600): budget use, residue, each scenario's status and facts, and every
  check. Checks carry codes, counts and ids only.
- `registry.json` (0600): the write-ahead list of every user, team, document and content id
  the run creates. It is fsynced before each create. Only `acc.<nonce>.<persona>` users of
  this run are accepted.
- `platform-<port>.log`, `gateway-<port>.log` (0600): the output of the processes the run
  started.
- `cleaned`, once `cleanup --resume` has left the run with zero residue.

`evidence.json` also says whether the run `kept` its data. Residue includes
`ragflow_indexes_left`: the retired tenants' `ragflow_<user id>` indexes Elasticsearch still
holds. It is counted only when `AM_ACCEPT_ES_URL` is set (0 otherwise).

After writing evidence, the runner scans `evidence.json` and every `*.log` for leaked
secrets. It looks for key, token, bearer, JWT, session (`ams_`) and link-token (`amt_`)
shapes, and for the values of every secret-named variable. Any hit fails the run. To
re-scan a run by hand:

```bash
.venv/bin/python -m scripts.acceptance.kit --scan .acceptance/latest   # redaction ok, or the hit kinds and rc 1
```

It prints `redaction ok`, or the kinds of secret it found and exits 1.

## Resuming a killed run

A release run in which a scenario failed skips cleanup on purpose: its personas, tenants,
datasets and Elasticsearch indexes stay so you can inspect them (for example query the chunk a
`0 citations` check missed). It prints the command below on stderr (with `--evidence-dir`
when the run used another one); run it when you are done. Any other run cleans up as usual.

The registry is written before every create, so you can also clean up after a run that was
killed:

```bash
.venv/bin/python -m scripts.acceptance.cleanup --resume <run_id>
```

`--resume` does three things, in order:

1. It stops any platform or gateway the run started that is still running, and reports the
   count as `stopped`. The registry records each one's pid and start time. A pid whose
   start time differs now belongs to another process, so it is left alone.
2. It retires the run's RAGFlow tenants and reports the count as `tenants_retired`.
3. It sweeps everything the registry lists (`swept`), then reports what is left
   (`residue`). At zero residue it writes `cleaned` into the run directory.

To see which runs still hold data, list them:

```bash
.venv/bin/python -m scripts.acceptance.cleanup --list-kept   # {"kept": [run ids]}
```

It lists every run under `--evidence-dir` that kept its data (`kept` in `evidence.json`),
whose cleanup left residue (a non-zero `residue` count), or never finished (no
`evidence.json`), unless `--resume` has cleaned it. A run whose runner is still alive (the
registry records the runner's pid and start time) is in progress: it is not listed, and
`--resume` refuses it with `{"error": "the run is still in progress"}`.

## Which `secrets.env` names enable each scenario

| Scenario | Needs |
|---|---|
| personas | `AGENTS_MEMORY_DSN`, `AGENTS_MEMORY_MIGRATE_DSN` |
| repros | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL` |
| documents | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL` |
| investigations | `AGENTS_MEMORY_DSN` (the narrative step also uses `AM_ACCEPT_LLM_MODEL`) |
| assistant | `AM_ACCEPT_LLM_MODEL` and one of `OPENAI_API_KEY` / `RAGFLOW_LLM_API_KEY` |
| a2a | `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY`, plus `--fleet up` or `--fleet existing` |
| retention | `RAGFLOW_API_KEY`, `RAGFLOW_BASE_URL`, and the owner DSN `AGENTS_MEMORY_MIGRATE_DSN` (as `retention_job`; `personas` already requires it) |
| login | `AGENTS_MEMORY_DSN` |
| tenancy | `RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD`, `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_API_KEY` (optional: `AM_ACCEPT_ES_URL`) |
| datasets | the same names as `tenancy` |

Both DSNs must be loopback and name a `qa`/`test` database. The suite never runs against a
production store.

## The tenancy scenario

`tenancy` (added in 0.3.0) proves that every workspace reads and writes through its own
RAGFlow tenant. The design is in
[phase 10 of the release-rescue plan](../plans/2026-11-19-release-rescue/phase-10-workspace-tenants.md).

The scenario creates team A (with `member` and `removed`) and team B (owner only). It opens
gateway sessions in team A, then records these checks in order:

| Check | Expects |
|---|---|
| `tenancy.provision` | the first document call in team A provisions its tenant: row `active`, `list_workspaces` shows `ragflow_status: ready` |
| `tenancy.cross_tenant` | a team A member's `GET /api/v1/datasets` lists team A's dataset and not team B's; `POST /api/v1/chat/mindmap` with team B's dataset id answers `code != 0` |
| `tenancy.denied` | `POST /api/v1/system/tokens`, `POST /api/v1/datasets`, `PATCH /api/v1/users/me/models` answer 403 |
| `tenancy.families` | `GET /api/v1/agents`, `/memories` and `/files` answer `code 0` |
| `tenancy.migrating_503` | with team A's row set to `migrating` (owner DSN), a GET and a document POST both answer 503 `WORKSPACE_PREPARING` (a workspace never falls back to reading the shared tenant); the row is restored |
| `tenancy.removal` | after the owner removes `removed`, its first gateway request answers 403 `OUTSIDE_WORKSPACE`, the next 401 `NO_SESSION` |
| `tenancy.migrate_legacy` | a team seeded on the shared service tenant (a document and an annotation) migrates with `migrate_scope(apply=True)`, the annotation lists against the native document, and the legacy dataset is purged |

What it needs:

- the provisioner superuser, the token key ring and salt, and the service key (see
  [the table above](#which-secretsenv-names-enable-each-scenario));
- a running RAGFlow admin server on `RAGFLOW_ADMIN_URL` (loopback `:9381`).

The platform the suite starts receives the tenancy names and the DashScope embedding names
(the tenants' model profile), but no chat-model name. The gateway receives
`AM_RAGFLOW_TOKEN_KEYS`.

Cleanup retires every registered workspace's tenant before the sweep: `on_purge`, then
`retire(delete_user=True)`, then the row is deleted through the owner DSN. That is why
residue includes `ragflow_tenants` and `ragflow_migration_items`. The sweep never deletes a
tenant row that is not `retired`.

RAGFlow keeps a retired tenant's Elasticsearch index, `ragflow_<user id>`. If you set
`AM_ACCEPT_ES_URL` (credentials in the URL), cleanup drops that index too. Otherwise drop
it by hand with the command that `ragflow_tenants_cli retire` prints.

## The datasets scenario

`datasets` (added in 0.3.0) proves that a team workspace has one default dataset plus named
document datasets. A *dataset* is a named collection of documents inside the workspace's
RAGFlow tenant; see [Datasets](workspaces-and-annotations.md#datasets). It needs the same
names as `tenancy`. Its checks:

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

Cleanup sweeps `scope_datasets` by `workspace_id`. So the named rows of a registered
workspace are removed and counted in the residue. `dataset_row` entries are deleted through
the owner DSN without a RAGFlow call. The named RAGFlow dataset goes away with the retired
team tenant.
