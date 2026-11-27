# Testing and development

This page explains how to set up a development checkout, run the tests and the release
gate, and bring up the platform's test paths: the agent with its memory, and the
three-agent A2A demo. Read it before you change code or cut a release.
[CONTRIBUTING](../CONTRIBUTING.md) has the short checklist; this page has the detail.

Some older plan docs (2024-12-20) use another developer's machine paths and port 8008.
Ignore those: derive paths from the repo root, and use port **8009** for the agent.

## Dev setup

A root `pyproject.toml` makes the repo pip-installable:

```bash
pip install -e ".[dev]"      # core (fastapi, pydantic, requests, mcp<2, …) + dev (ruff, pytest, httpx, pyyaml, uvicorn)
ruff check .                 # lint (ragflow/ excluded via [tool.ruff])
pytest                       # testpaths: see pyproject.toml; ragflow/ excluded
```

The first command installs the package and its development tools, which makes the platform
modules importable as `agents_memory.platform.*`. `ruff check .` should print `All checks
passed!`. `pytest` runs the test roots below; without a test database, the DB-backed tests
are reported as skipped.

The full list of checks to run before you push is in
[CONTRIBUTING "Before you push"](../CONTRIBUTING.md#before-you-push).

## Test roots

`[tool.pytest.ini_options]` in `pyproject.toml` is the source of truth. A bare `pytest`
collects:

| Root | Holds |
|---|---|
| `tests/` (including `tests/extensions/` and `tests/security/`) | platform, gateway, deployment, RAGFlow index and secret-scanner tests |
| `agents_memory/memory` | the memory service: repository, MCP server, CLI, migrations, Workbench API |
| `agents_memory/auth` | key-auth library (no test modules today; kept as a root so new ones are collected) |
| `agents_memory/platform` | platform app routes, credential endpoints, gateway sessions |
| `agents_memory/testing` | A2A demo-agent contract and benchmarks |

`agents_memory/claude-code-skills/agents-memory` (the memory Skill) is also a test root; its
live selftest tests are in `tests/test_memory_skill_selftest.py`. `ragflow/` is excluded.

**Database tests.** Tests that need Postgres run only when `AGENTS_MEMORY_TEST_QA_DSN`
points at a loopback QA database. Without it they skip, and the run prints
`agents_memory: N DB-backed test(s) skipped`. With `AGENTS_MEMORY_REQUIRE_DB=1`, any DB skip
fails the run, and a run without the DSN stops at startup with exit code 4. The gate sets
`AGENTS_MEMORY_REQUIRE_DB=1` for its DB steps, so a DB skip fails the gate.

**Markers.** `e2e` marks tests that need a live fleet or network; `ragflow` marks tests that
need a reachable RAGFlow.

Suite sizes change often, so docs do not quote test counts. The gate summary in the newest
release changelog is the current record.

## Local gate

There is no hosted CI and there are no GitHub workflows. Hosted CI was retired in 0.1.2, as
decided in the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md#owner-answers-2026-11-19).
`bash scripts/gate_local.sh` is the gate. It runs these steps in order:

| Step | Runs |
|---|---|
| `ruff` | `ruff check .` (with `E501` at 120 columns), then `ruff format --check .` (code wrapped at 100) |
| `lock` | `uv lock --check`, then a fresh `uv export --frozen --extra agent --no-dev --no-emit-project` must equal `deploy/requirements.platform.lock`, so the image lock cannot drift from `uv.lock` |
| `secrets` | `scripts/security/scan_secrets.py --tracked --fail-on-defaults` |
| `collect` | `pytest --collect-only -q` |
| `unit` | `pytest -m "not e2e and not ragflow and not browser" --cov=agents_memory --cov-fail-under=$COV_FLOOR`, with the QA DSNs and `AGENTS_MEMORY_REQUIRE_DB` unset |
| `memory-gates` | `scripts/ci/run_memory_gates.sh` (provision, migrate, `pytest agents_memory/memory agents_memory/auth`) |
| `platform-db` | `pytest -m "not e2e and not ragflow and not browser" tests agents_memory/platform agents_memory/testing` |
| `e2e` | `pytest -rs -m "e2e or ragflow"`; the summary quotes every skip reason under the `e2e` line, so a skipped live or browser test is visible. With `AM_UI_E2E=1` the browser suite imports Playwright directly, so a missing package is an error, not a skip |
| `restore` | `scripts/ci/restore_drill.sh`: the database half of the [restore runbook](../usage/platform-deployment.md#database-backup-and-clean-target-restore-partial-coverage) on its own throwaway Postgres on `GATE_PG_PORT + 1`; the restored dump must equal the source |
| `ad-contract` | The memory contract with agents_debate, its consumer (design 12 section 9.9 of agents_debate's rescue plan): agents_debate's `scripts/gate_contract.sh` from the checkout at `GATE_AD_ROOT`, in that checkout's `.venv`, with none of this gate's settings. It starts its own throwaway Postgres on `GATE_PG_PORT + 1` after `restore` is done with that port, serves this checkout on loopback, provisions agents_debate, and runs `tests/contract/test_memory_front_door.py` there: a host publishes a debate through this platform's HTTP tools, a team member recalls it and sees its sources in the Workbench (Chromium), a non-member is refused, a repeat writes nothing, a related Chinese topic recalls it by title. Without such a checkout the step is `SKIP` with `SKIPPED: GATE_AD_ROOT` and the reason; without a container runtime, `SKIPPED: C`. Either skip makes the result `INCOMPLETE`, not `PASS`. A host with no agents_debate checkout opts out with `GATE_AD_ROOT=none`: a visible `SKIP` that does not block the result. The detail line names the agents_debate commit it ran from and whether that tree was dirty |
| `coverage` | `coverage report --fail-under=$COV_COMBINED_FLOOR` over the data the `unit` step starts and the three DB steps append to (`PYTEST_ADDOPTS=--cov=agents_memory --cov-append`) |
| `js` | `node --input-type=module --check` on every `agents_memory/memory/web/*.js`, then the keyboard walk: `pytest -m browser tests/test_workbench_keyboard_walk.py` runs the static Workbench in Chromium against a mocked API, in en and zh, light and dark, at 1440 and 390 px. On every screen Tab must reach every shown control with a visible focus ring, text must meet WCAG AA contrast and no raw locale key may show; the new-key dialog must refuse Escape, keep focus inside and close only on "I saved it", leaving no key on the page. If Chromium cannot start the step fails with `Playwright or its Chromium is missing`; it never skips |
| `image` | on a fresh `git clone --depth 1` of `HEAD`: compose `config` for the platform and test stacks, `docker build -f deploy/Dockerfile.platform`, a check that the image holds `/app/ragflow/web/dist/index.html`, a `python -c` that imports the four entry modules (`agents_memory.platform.app`, `agents_memory.platform.gateway.app`, `agents_memory.memory.retention_job`, `agents_memory.memory.ragflow_tenants_cli`) and calls both `create_app()`, and `docker compose -f deploy/docker-compose.test.yml build`. Each tag the step builds (`agents-memory-platform:gate` and the test stack's images) is looked up before the build; the image a rebuild replaced is removed after it, unless a container still uses it, so gate runs do not pile up dangling images |

The three DB steps (`memory-gates`, `platform-db`, `e2e`) run with
`AGENTS_MEMORY_REQUIRE_DB=1`; `coverage` counts as a DB step for `--no-db`. Every step runs
even after an earlier one fails, and each writes `<step>.log` under
`$TMPDIR/gate_local.<short sha>/`.

### Options and settings

- `--fast` skips `image`; `--no-db` skips the three DB steps, `restore`, `ad-contract` and `coverage`; `--only STEP`
  runs one step. Any other argument prints usage.
- `COV_FLOOR` (default 56) is the coverage floor for the DB-free `unit` step. It was set on
  2026-11-21 from a measured 58.18%, minus 2; it is lower than before because the 0.3.0
  tenant, dataset and row-level-security code is tested against the real QA database, which
  the `unit` step leaves out.
- `COV_COMBINED_FLOOR` (default 87) is the floor for the unit and DB steps together, which
  measured 89.98% on 2026-11-21, minus 2.
- `PY` (default `.venv/bin/python`), `C` (the container runtime: `container` on `PATH`, else
  `docker`, else `~/.codex/apple-container/Payload/bin/container`), `GATE_PG_PORT` (default 55433),
  `GATE_AD_ROOT` (an agents_debate checkout with its own `.venv`; default `../agents_debate`).
- **Database.** With `AGENTS_MEMORY_TEST_QA_DSN` exported, the DB steps use your QA
  environment as it is. In that case also export `SUPERUSER_DSN`,
  `AGENTS_MEMORY_MIGRATE_DSN`, `AGENTS_MEMORY_DSN`, `PGHOST`, `PGPORT`, `AM_MIGRATE_PW` and
  `AM_APP_PW`, which `run_memory_gates.sh` requires. Otherwise the gate starts a throwaway
  `postgres:16` container on `127.0.0.1:$GATE_PG_PORT` with throwaway credentials,
  provisions the `am_app`, `am_migrate` and `am_maint` roles, migrates it, and removes it on
  exit. If it does not answer within 60 s, the gate prints the tail of the container's own
  log (a full disk shows there) before the DB steps fail. `AGENTS_MEMORY_MAINT_DSN` points at `am_maint`, so the maintenance jobs' tests run
  as the maintenance role, as deployed.

### Prerequisites

- `.venv` with `pip install -e ".[dev]"`
- `psql`
- `uv` on `PATH` for the `lock` step
- A container runtime (`container` or `docker`), or an exported QA DSN (the `restore` step
  always needs a container runtime)
- Chromium for Playwright (`.venv/bin/python -m playwright install chromium` after the dev
  install) for the `js` step's keyboard walk and the browser suite (`AM_UI_E2E=1`)
- Node 20+ for the `js` step
- For `ad-contract`: an agents_debate checkout with `uv sync --all-extras` done and Chromium for
  its Playwright, and `openssl` and `curl` on `PATH`
- Docker with the Compose plugin for the `image` step. If your Compose plugin is too old for
  the compose files, put a newer standalone `docker-compose` first on `PATH` behind a
  `docker` shim; if buildx is older than 0.17, also export
  `COMPOSE_BAKE=false DOCKER_BUILDKIT=0`.

### Result

Exit codes: `0` every step passed or was skipped by a flag (`--only`, `--fast`, `--no-db`) or
by `GATE_AD_ROOT=none`; `1` at least one step failed, or a step was skipped for a missing
setting (`SKIPPED: <key>`, result `INCOMPLETE`); `2` usage error.

The output ends with a summary block that release changelogs paste verbatim:

```text
== gate_local summary ==
commit: <full sha> dirty=no
mode: full
ruff: PASS
...
image: PASS
result: PASS
logs: <log directory>
== end gate_local summary ==
```

Release evidence needs `mode: full`, `dirty=no`, `result: PASS`, and `commit` equal to the
tagged sha ([CONTRIBUTING "Releases"](../CONTRIBUTING.md#releases)). The manual
equivalent of the steps is in
[CONTRIBUTING "What the gate runs"](../CONTRIBUTING.md#what-the-gate-runs).

## Release oracle: the live acceptance suite

`scripts/acceptance/run.sh` is the live acceptance suite. Since 0.2.2 it decides whether a
release is good (the *release oracle*). Every tag needs `gate_local.sh` above plus two
passes in a row, within at most three release runs of the tagged commit, of:

```bash
bash scripts/acceptance/run.sh --fleet up --require all
```

Each pass must end in
`ACCEPTANCE PASS ... scenarios=10/10 selected=all not_configured=0 ... residue=0`, and the
second in `release=tag`. A failed run may be repeated only when every failed scenario
names a provider fault the product logged; any other failure blocks the tag for that commit
([the release rule](../usage/acceptance.md#the-release-rule)).

The suite starts its own platform and gateway on free loopback ports, against the QA
Postgres and RAGFlow. It drives four test personas over every surface in ten scenarios
(`personas`, `repros`, `documents`, `investigations`, `assistant`, `a2a`, `retention`,
`login`, `tenancy`, `datasets`), caps model calls and tokens, and writes private, redacted
evidence under `.acceptance/<run id>/`. Flags, exit codes, cost limits and the `secrets.env` names each
scenario needs are in [usage/acceptance.md](../usage/acceptance.md). Tests of the suite
itself, which need no live services, are in `tests/acceptance/`.

In 0.2.2 this suite replaced the earlier separate live gates: the team-lead milestone gates,
the real-user scenario gate and its kit, the team corpus retention gate, the stdio smoke
test and the strict PASS-line wrapper. `tests/acceptance/test_no_stale_gates.py` keeps their
names out of the live tree.
[usage/ragflow-live-tests.md](../usage/ragflow-live-tests.md#team-corpus-and-retention-live-checks)
maps each old check to its scenario.

## Secrets (single file)

All secrets for every path below come from one git-ignored file, **`secrets.env`**, in the
repo root. Create and load it once:

```bash
./scripts/gen_secrets.sh        # mint strong randoms; leaves provider keys as placeholders
source scripts/secrets.sh       # export everything + render ragflow/conf/local.service_conf.yaml
```

The first command writes `secrets.env` with generated passwords and keys, including the A2A
fleet keys; provider keys stay placeholders for you to fill in. It never prints the values.
The second command exports every setting into your shell and writes RAGFlow's local config
file.

`deploy/docker-compose.test.yml` takes its values from your shell, so run it after
`source scripts/secrets.sh`, or pass `--env-file secrets.env`. Run other compose stacks the
same way: `docker compose --env-file secrets.env ...`. Full model:
[secrets guide](../usage/secrets.md).

There are **two separate test paths** below. They do not depend on each other; pick the one
your task needs.

## Path A: the agent and its memory

This path runs the platform's agent step: `POST /am/v1/agent/messages` recalls and saves
memories for the signed-in caller. RAGFlow is optional; with it, the agent can also search
documents. The agent is described in [`orchestrator.md`](orchestrator.md).

```bash
bash scripts/start_all.sh          # launches the agent on :8009 (RAGFlow absent → warning, not failure)
export AGENTS_MEMORY_API_KEY=...    # a personal access key (am keys create)
python scripts/chat_with_agent.py   # terminal chat → POST {AGENT_URL}/am/v1/agent/messages with your key
bash scripts/stop_all.sh           # stops the agent it started (pidfile); --with-ragflow also tears down RAGFlow
```

What to expect:

- `start_all.sh` checks whether RAGFlow is up on `:9380`. If not, it prints a warning and how
  to start it, then **starts the agent anyway**, because the memory step does not need
  RAGFlow. It then checks that `/health` answers `{"status": "ok", "service":
  "langchain-agent"}`.
- The agent needs `AGENTS_MEMORY_DSN` (from the environment or `secrets.env`). Without it,
  `/health` still answers, but authenticated routes answer 503 `STORE_UNAVAILABLE`.
- With RAGFlow up, document search works on the same endpoint.
- The script prints the agent's reply and how many memories it recalled. The route answers
  JSON with `reply`, `recalled` and `memory_id`; a second message in the same session lists
  the first exchange under `recalled`.

## Path B: the three-agent A2A demo

This path runs the agent-to-agent channel on its own: three demo agents, no document search,
and in-memory chat history. It works today. The dialect is private, not A2A 1.0, and the
fleet is frozen (no new features); it is described in [`multi-agent-a2a.md`](multi-agent-a2a.md).

Run it after the [Secrets](#secrets-single-file) step above, in a shell where
`source scripts/secrets.sh` has run:

```bash
docker compose -f deploy/docker-compose.test.yml up -d --build   # alpha:8010 beta:8011 gamma:8012 + postgres/redis
python scripts/interactive_client.py                       # REPL: /agents /skills /switch /trace /save /load
python tests/test_real_a2a.py                              # scripted 7-test suite, writes JSON+MD reports
docker compose -f deploy/docker-compose.test.yml down -v
```

- The first command builds and starts the three agents on `127.0.0.1:8010`, `8011` and
  `8012`. `docker compose -f deploy/docker-compose.test.yml ps` should show them healthy.
- In `interactive_client.py`, a plain message goes to the current agent's `/chat`.
  Mentioning another agent's name sends that agent a direct A2A `ask_opinion`. Type `/help`
  for every command.
- `tests/test_real_a2a.py` runs 7 tests against the live agents and writes
  `test_report.json` and `test_report.md` to the system temp folder (it prints the paths;
  set `REPORT_DIR` to change it).
- The last command stops the fleet and deletes its volumes.

## Web UI: the RAGFlow front end as a dev server (:9222)

No script or compose service starts the RAGFlow web UI in development; you start its dev
server by hand, on top of a running RAGFlow backend. These notes were first recorded in
`docs/plans/2026-08-26-bring-up-backend-for-web.md`.

- The front end is vendored RAGFlow's React/umi source (`ragflow/web/`), **not** a Vue app
  written in this repo. It needs **Node 20**; Node 24 fails with an `http_parser` error.
- **Keep stdin open when you start the dev server.** umi's tailwindcss plugin starts
  tailwind `--watch`, which exits as soon as stdin closes. The plugin then hits its 5 s
  timeout and umi calls `process.exit(1)`. So a plain `nohup` or `< /dev/null` start dies
  within seconds. This works (from the repo root, with RAGFlow already up on `:9380`):

  ```bash
  cd ragflow/web && npm install
  sleep infinity | npx cross-env UMI_DEV_SERVER_COMPRESS=none umi dev
  ```

- umi listens on **9222** by its own default (`PORT=8080` did not take effect in the
  2026-08-27 bring-up). If Infinity is the document engine, keep it on loopback with a
  container memory limit (see the same plan doc for a working compose setup).

## The reference demo agent

`agents_memory/testing/demo_agent/main.py` is the reference A2A implementation: FastAPI, httpx,
pydantic v2 and pyyaml, with the endpoints `/health`, `/chat`, `/a2a/call`, `/a2a/ask`,
`/a2a/agents`, `/a2a/skills` and `/`. Chat history per session is an in-process dictionary
(the last 5 turns); the Postgres tables in `sql/init.sql` are created but never written.
The `Dockerfile` uses `python:3.11-slim`, exposes port 8000 and health-checks `/health`.

## Dev scripts reference

| Script | Purpose |
|--------|---------|
| `scripts/start_all.sh` / `stop_all.sh` | start and stop the single-agent path |
| `scripts/provision_postgres.py` | creates the database, roles and schema on any Postgres 15+ (`am_migrate` DDL role, `am_app` runtime role, `agents_memory` schema); safe to re-run. Run it once per environment, before `python -m agents_memory.memory.migrate`. It wraps `python -m agents_memory.memory.provision`, which compose and `scripts/ci/run_memory_gates.sh` also run. Usage: [accounts.md](../usage/accounts.md#provision-the-database) |
| `scripts/chat_with_agent.py` | terminal chat with the agent (`AGENTS_MEMORY_API_KEY` bearer); sends each line to `POST /am/v1/agent/messages` |
| `scripts/interactive_client.py` | REPL that drives the 3 demo agents |
| `scripts/acceptance/run.sh` | the live acceptance suite, the release oracle — see [Release oracle](#release-oracle-the-live-acceptance-suite) |

## Older guides in `docs/plans/`

Four older guides from 2024-12-20 (translated 2026-09-27) and one replaced stub remain in
`docs/plans/`. They all use another developer's machine paths, overlap, and are partly
aspirational. Treat them as history; this architecture set is the current truth. The
plan-writing convention for new work is in [`../plans/README.md`](../plans/README.md).

| Doc | Covers |
|-----|--------|
| `QUICK_START.md` | **replaced stub** (2026-06): no working content; points to the repo-root README. Ignore its old claims (it said port 8008; the live port is **8009**) |
| `RAGFLOW_AGENT_TEST_GUIDE.md` | starting the RAGFlow backend, MCP and the agent by hand; creating datasets |
| `REAL_ENVIRONMENT_TESTING_PLAN.md` | the original 6-phase plan that specified `demo_agent/`, `deploy/docker-compose.test.yml` and `/a2a/skills` |
| `REAL_TESTING_GUIDE.md` | a guide grounded in the code; endpoints with and without JWT; several agents |
| `REAL_TESTING_SUMMARY.md` | the most complete runbook: RAGFlow, MCP and a self-hosted auth stack (since removed), manual and cross-agent memory tests |

## Common problems

- **Wrong port or paths.** Older plan docs (2024-12-20) use another developer's machine
  paths and port 8008. The agent runs on **8009**. Derive paths from the repo root, not from
  doc examples.
- **DB tests skip.** `pytest` needs `AGENTS_MEMORY_TEST_QA_DSN` for the DB-backed suites;
  without it those tests skip by design (the test policy plugin
  `tests/_support/agents_memory_policy.py`). The gate's DB steps run them
  for real (see [Test roots](#test-roots)).
- **Compose stops with "A2A_ALPHA_KEY is required".** The shell has not loaded
  `secrets.env`. Run `./scripts/gen_secrets.sh` once, then `source scripts/secrets.sh`, or
  pass `--env-file secrets.env`.
- **Parsing fails with `Fail to bind embedding model`.** The RAGFlow tenant has no default
  embedding model. Register one as shown in
  [RAGFlow live tests](../usage/ragflow-live-tests.md) before you expect real retrieval.
