# scripts

Command-line helpers for running, checking and testing agents-memory. Run them from the
repository root. They are grouped below by who uses them: operators, users, demos and
provider checks, test and release gates, and secrets.

All settings and passwords live in one git-ignored file, `secrets.env`. See the
[secrets guide](../docs/usage/secrets.md).

## Deploy and operate

| File | What it does |
| --- | --- |
| [platform_deploy.py](platform_deploy.py) | Sets up and runs the platform (API, database and Workbench) without overwriting existing secrets. Actions: `init`, `check`, `up`, `status`, `down`, `retention`, `ragflow-env`, `create-user`. It does not cover full RAGFlow acceptance; see the [deployment guide](../docs/usage/platform-deployment.md). |
| [provision_postgres.py](provision_postgres.py) | Creates the agents-memory database, roles and schema on an existing Postgres. A wrapper around `agents_memory/memory/provision.py`. |
| [start_all.sh](start_all.sh) | Starts the platform API on port `8009` without Docker. It checks whether the optional RAGFlow backend is up, starts the app with `PY` (default `.venv/bin/python`) in the background with a pidfile, and reports success only after the health check passes. |
| [stop_all.sh](stop_all.sh) | Stops only what `start_all.sh` started (pidfile first, exact command-line match as fallback). With `--with-ragflow` it also tears down the RAGFlow compose stack. |
| [restart_ragflow.sh](restart_ragflow.sh) | Restarts a RAGFlow API and task executor that run without Docker, with the current secrets, then waits until `/v1/system/healthz` answers 200. Prints `OK` or `FAIL`. |
| [render_ragflow_conf.py](render_ragflow_conf.py) | Writes `ragflow/conf/local.service_conf.yaml` from the secrets in the environment. It writes whole top-level sections, because RAGFlow merges its config only one level deep, and never prints secret values. `secrets.sh` runs it for you. |
| [check_tenant_models.py](check_tenant_models.py) | Checks that each RAGFlow tenant points at valid embedding and Docmind settings and the current DashScope key. Report only by default; `--fix` repairs them. Exits 1 when problems remain. |

## Use

| File | What it does |
| --- | --- |
| [chat_with_agent.py](chat_with_agent.py) | Interactive terminal chat client for the agent's `/agent` endpoint. Persists the last session id at `~/.config/agents_memory/session.json` (mode 0600) so consecutive runs share one memory thread; `--session-id` resumes a given id, `--new-session` rotates it. Import-safe (everything runs in `main()`). |
| [interactive_client.py](interactive_client.py) (+ `interactive_client_state.py`) | Interactive multi-agent test client against the `deploy/docker-compose.test.yml` fleet: chat with Alpha/Beta/Gamma, slash commands (`/agents`, `/skills`, `/switch`, `/save`, ...), and A2A consultations. Exits with code 2 and a hint if the `A2A_*_KEY` env vars are unset or still placeholders. |

## Demos and provider checks

| File | What it does |
| --- | --- |
| [seed_demo_data.py](seed_demo_data.py) | Seeds a nonce-scoped demo dataset into RAGFlow over the v0.27.2 REST API (`/api/v1/datasets` + upload/parse + chat assistant), verifies parse DONE, then deletes it again (unless `--keep`). Credentials come from the environment — see the module docstring. |
| [a2a_converse.py](a2a_converse.py) | Lets two running demo agents talk to each other for a few turns (`--turns 3` by default) and prints the transcript |
| [test_a2a_fleet.sh](test_a2a_fleet.sh) | Makes real calls between the three running demo agents (ports `8010`-`8012`) and prints PASS or FAIL, never a key |
| [test_dashscope.py](test_dashscope.py) | Calls the DashScope embedding, rerank, and vision models named in `secrets.env` and prints only pass or fail. |
| [test_docmind.py](test_docmind.py) | Parses a tiny generated PDF through Aliyun Docmind and prints `DOCMIND_OK` or `DOCMIND_FAIL` |
| [test_docmind_dataset.py](test_docmind_dataset.py) | Checks that a new RAGFlow dataset parses with Docmind by default. Prints `DOCMIND_DATASET_OK` or `DOCMIND_DATASET_FAIL`. |

The `test_*` files here are manual checks against live services, not pytest tests.

## Tests and release gates

| Path | What it is |
| --- | --- |
| [gate_local.sh](gate_local.sh) | The local release gate: `bash scripts/gate_local.sh [--fast] [--no-db] [--only STEP]`. It runs every step even if an earlier one fails, and ends with a summary block. |
| [acceptance/](acceptance/run.sh) | The live acceptance suite, the test that decides whether a release is ready: `bash scripts/acceptance/run.sh` (see [usage](../docs/usage/acceptance.md)). |
| [ci/](ci/) | Gate and harness helpers (invoked from `scripts/gate_local.sh` or run by hand). |
| [hooks/pre-push](hooks/pre-push) | Runs the fast gate before each push and refuses the push on failure. Enable with `git config core.hooksPath scripts/hooks`. |

## Secrets

| Path | What it does |
| --- | --- |
| [gen_secrets.sh](gen_secrets.sh) | Mints strong random values into the git-ignored root `secrets.env` (created from `config/secrets.env.example` if absent), filling only values that are still placeholders so re-runs never clobber real secrets. |
| [secrets.sh](secrets.sh) | Sourceable loader (`source scripts/secrets.sh`): exports every `KEY=VALUE` from `secrets.env` and renders the RAGFlow local config via `render_ragflow_conf.py`. |
| [security/](security/) | The secret scanner, the startup secret check, and their test fixtures |
