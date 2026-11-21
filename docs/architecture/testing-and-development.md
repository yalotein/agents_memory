# Testing & Development

> How to actually bring the system up and exercise it. Current as of the 2026-09-04
> review-and-fix branch: the run scripts are truthful (`start_all.sh` derives `REPO_ROOT`,
> launches `python -m extensions.platform` on **8009**, and treats
> RAGFlow/MCP as optional warnings), and `POST /agent` runs the real memory slice (M6).
> Older plan docs (2024-12-20) still carry a previous developer's machine-specific paths
> and port 8008 — treat them as historical context.

## Dev setup (P1)

A root `pyproject.toml` makes the repo pip-installable. The dev workflow:

```bash
pip install -e .[dev]        # core (fastapi, pydantic, requests, mcp<2, …) + dev (ruff, pytest, httpx, pyyaml, uvicorn)
ruff check .                 # lint (ragflow/ excluded via [tool.ruff])
pytest                       # testpaths: see pyproject.toml; ragflow/ excluded
```

The full pre-push command list lives in [CONTRIBUTING "Before you push"](../../CONTRIBUTING.md#before-you-push).

Installing the package makes the hardening modules importable as
`extensions.platform.*`.

## Test roots

`pyproject.toml` `[tool.pytest.ini_options]` is the source of truth. A bare `pytest` collects:

| Root | Holds |
|---|---|
| `tests/` (including `tests/extensions/` and `tests/security/`) | platform, gateway, deployment, RAGFlow index and secret-scanner tests |
| `extensions/memory` | the memory wedge: repo, MCP server, CLI, migrations, Workbench API |
| `extensions/auth` | key-auth library (no test modules today; kept as a root so new ones are collected) |
| `extensions/platform` | platform app routes, credential endpoints, gateway sessions |
| `extensions/testing` | A2A demo-agent contract and benchmarks |

`extensions/claude-code-skills/agents-memory` (the Skill driver) is also a test root; its live
selftest tests are in `tests/test_memory_skill_selftest.py`. `ragflow/` is excluded.

DB-backed tests run only when `AGENTS_MEMORY_TEST_QA_DSN` points at a loopback QA database;
without it they skip and the run prints `agents_memory: N DB-backed test(s) skipped`. With
`AGENTS_MEMORY_REQUIRE_DB=1`, any DB skip fails the run, and a run without the DSN stops at
startup with exit code 4. The gate sets `AGENTS_MEMORY_REQUIRE_DB=1` for its DB steps, so a DB
skip fails the gate. Markers: `e2e` (live fleet or network) and `ragflow` (a reachable RAGFlow).
Suite sizes change often, so docs do not quote counts; the gate summary in the newest release
changelog is the current record.

## Local gate

There is no hosted CI (owner decision 4 of the
[rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md#owner-answers-2026-11-19)).
`bash scripts/gate_local.sh` is the gate. Steps, in order:

| Step | Runs |
|---|---|
| `ruff` | `ruff check .` |
| `secrets` | `scripts/security/scan_secrets.py --tracked --fail-on-defaults` |
| `collect` | `pytest --collect-only -q` |
| `unit` | `pytest -m "not e2e and not ragflow" --cov=extensions --cov-fail-under=$COV_FLOOR`, with the QA DSNs and `AGENTS_MEMORY_REQUIRE_DB` unset |
| `memory-gates` | `scripts/ci/run_memory_gates.sh` (provision, migrate, `pytest extensions/memory extensions/auth`) |
| `platform-db` | `pytest -m "not e2e and not ragflow" tests extensions/platform extensions/testing` |
| `e2e` | `pytest -m e2e` |
| `coverage` | `coverage report --fail-under=$COV_COMBINED_FLOOR` over the data the `unit` step starts and the three DB steps append to (`PYTEST_ADDOPTS=--cov=extensions --cov-append`) |
| `js` | `node --input-type=module --check` on every `extensions/memory/web/*.js` |
| `image` | on a fresh `git clone --depth 1` of `HEAD`: compose `config` for the platform and test stacks, `docker build -f Dockerfile.platform`, a check that the image holds `/app/ragflow/web/dist/index.html`, and `docker compose -f docker-compose.test.yml build` |

The three DB steps run with `AGENTS_MEMORY_REQUIRE_DB=1`; `coverage` counts as a DB step for `--no-db`. Every step runs even after an earlier
one fails; each writes `<step>.log` under `$TMPDIR/gate_local.<short sha>/`.

Options and environment:

- `--fast` skips `image`; `--no-db` skips the three DB steps and `coverage`; `--only STEP` runs one step. Any
  other argument prints usage.
- `COV_FLOOR` (default 56, re-baselined at the P13 exit from a measured 58.18%: the 0.3.0 tenant,
  dataset and RLS code is tested against the real QA database, which the `unit` step leaves out), `COV_COMBINED_FLOOR` (default 87: the unit and DB
  steps together measured 89.98% on 2026-11-21, minus 2), `PY` (default `.venv/bin/python`),
  `C` (the Apple Container CLI, default `~/.codex/apple-container/Payload/bin/container`),
  `GATE_PG_PORT` (default 55433).
- Database: with `AGENTS_MEMORY_TEST_QA_DSN` exported, the DB steps use the caller's QA
  environment as is (the external-DSN path; also export `SUPERUSER_DSN`,
  `AGENTS_MEMORY_MIGRATE_DSN`, `AGENTS_MEMORY_DSN`, `PGHOST`, `PGPORT`, `AM_MIGRATE_PW` and
  `AM_APP_PW`, which `run_memory_gates.sh` requires). Otherwise the gate starts a throwaway
  Apple Container `postgres:16` on `127.0.0.1:$GATE_PG_PORT` with throwaway credentials,
  provisions and migrates it, and removes it on exit.

Prerequisites: `.venv` with `pip install -e .[dev]`; `psql`; Apple Container (or an exported
QA DSN); Node 20+ for the `js` step; Docker with the Compose plugin 2.24.1 or newer for the
`image` step (older plugins reject the long-form `env_file` in `docker-compose.test.yml`).
With an older plugin, put a newer standalone `docker-compose` first on `PATH` behind a
`docker` shim; if buildx is older than 0.17, also export `COMPOSE_BAKE=false DOCKER_BUILDKIT=0`
(the Phase 1 exit run used Compose 5.0.2 this way).

Exit codes: `0` every step passed or was skipped, `1` at least one step failed, `2` usage error.

Output ends with a summary block that release changelogs paste verbatim:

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
tagged sha ([CONTRIBUTING "Releases"](../../CONTRIBUTING.md#releases)). The manual equivalent of
the steps is in [CONTRIBUTING "What the gate runs"](../../CONTRIBUTING.md#what-the-gate-runs).

## Release oracle: the live acceptance suite

`scripts/acceptance/run.sh` is the release oracle from 0.2.2 on (owner decision 18 of the
[rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)). Every tag needs
`gate_local.sh` above plus two consecutive passes of
`bash scripts/acceptance/run.sh --fleet up --require all`, each ending in
`ACCEPTANCE PASS ... scenarios=8/8 not_configured=0 ... residue=0`. The suite boots its own
platform and gateway on free loopback ports against the QA Postgres and RAGFlow, drives four
personas over every surface in eight scenarios (`personas`, `repros`, `documents`,
`investigations`, `assistant`, `a2a`, `retention`, `login`), caps model calls and tokens, and
writes private redacted evidence under `.acceptance/<run id>/`. Flags, exit codes, cost guards
and the per-scenario `secrets.env` names: [usage/acceptance.md](../usage/acceptance.md).
Hermetic tests of the kit live in `tests/acceptance/`.

It replaced the earlier live gates in 0.2.2 (owner decision 19): the team lead gates M2-M4, the
real-user scenario gate and its kit, the team corpus retention gate, the stdio smoke and the
strict PASS-line wrapper. `tests/acceptance/test_no_stale_gates.py` keeps their names out of the
live tree; [usage/ragflow-live-tests.md](../usage/ragflow-live-tests.md#team-corpus-and-retention-live-checks)
maps each old proof to its scenario.

## Secrets (single file)

All secrets for every path below come from one git-ignored file, **`secrets.env`** (repo root).
Bootstrap and load it once:

```bash
./scripts/gen_secrets.sh        # mint strong randoms; leaves provider keys as placeholders
source scripts/secrets.sh       # export everything + render ragflow/conf/local.service_conf.yaml
```

`docker-compose.test.yml` reads it via `env_file: secrets.env`; run other compose stacks with
`docker compose --env-file secrets.env ...` (or after sourcing). Full model: [`../../SECRETS.md`](../../SECRETS.md).

There are **two distinct test paths**. They are independent; pick the one your task needs.

## Path A — the agent + memory slice (was: single LangChain agent + vendored RAGFlow)

Exercises the M6 orchestrator slice: `POST /agent` recalls and records memories scoped to
the authenticated principal. Retrieval via RAGFlow is optional and layered on top.

```bash
bash scripts/start_all.sh          # launches the agent on :8009 (RAGFlow absent → warning, not failure)
export AGENTS_MEMORY_API_KEY=...    # a personal access key (am keys create)
python scripts/chat_with_agent.py   # CLI → POST {AGENT_URL}/agent with Authorization: Bearer <key>
bash scripts/stop_all.sh           # stops the agent it started (pidfile); --with-ragflow also tears down RAGFlow
```

Behavior notes:
- `start_all.sh` precondition-checks RAGFlow (`:9380`) and MCP (`:9382`) and prints
  how-to-start hints when they are down, but **still launches the agent** — the memory
  slice does not need them.
- The agent `/health` returns `{"status": "ok", "service": "langchain-agent"}`; a real
  memory store needs `AGENTS_MEMORY_DSN` (without it, `/agent` returns a closed 500
  envelope saying the memory store is not configured).
- With RAGFlow up, retrieval/RAG capabilities light up on the same endpoint.

## Path B — 3-node A2A demo fleet (the multi-agent path)

Exercises the A2A channel in isolation (no RAG, in-memory agent memory). Fully runnable today.

```bash
docker compose -f docker-compose.test.yml up -d --build   # alpha:8010 beta:8011 gamma:8012 + pg/redis/postgrest
python scripts/interactive_client.py                       # REPL: /agents /skills /switch /trace /save /load
python tests/test_real_a2a.py                              # scripted 7-test suite, writes JSON+MD reports
docker compose -f docker-compose.test.yml down -v
```

In `interactive_client.py`, a plain message goes to the current agent's `/chat`; mentioning another
agent's name fires a direct A2A `ask_opinion`. See [`multi-agent-a2a.md`](multi-agent-a2a.md).

## Web UI — the vendored RAGFlow front end (dev server, :9222)

There is no script or compose service that starts the web UI; it is a manual dev-server
step on top of a running RAGFlow backend (Path A). The knowledge below is operational,
so it lives here rather than only in the dated plan where it was first recorded
(`docs/plans/2026-08-26-bring-up-backend-for-web.md`):

- The front end is vendored RAGFlow's React/umi source (`ragflow/web/`), **not** a
  repo-authored Vue app. It needs **Node 20** — Node 24 fails (`http_parser` error).
- **Keep stdin open when starting the dev server.** umi's tailwindcss plugin spawns
  tailwind `--watch`, which exits immediately on stdin EOF (zombie prevention); the
  plugin then hits its 5 s timeout and umi `process.exit(1)`. Plain `nohup` or
  `< /dev/null` startup dies within seconds. Working invocation (from the repo root,
  RAGFlow :9380 already up):

  ```bash
  cd ragflow/web && npm install
  sleep infinity | npx cross-env UMI_DEV_SERVER_COMPRESS=none umi dev
  ```

- umi binds **9222** by built-in default (`PORT=8080` did not take effect in the
  2026-08-27 bring-up). If Infinity is the doc engine, keep it on loopback with a
  container memory limit (see the same plan doc for the working compose shape).


## The reference demo agent

`extensions/testing/demo_agent/main.py` is the canonical A2A implementation: FastAPI + httpx +
pydantic v2 + pyyaml, endpoints `/health`, `/chat`, `/a2a/call`, `/a2a/agents`, `/a2a/skills`, `/`.
Per-session memory is an in-process dict (last 5 turns) — the Postgres tables in `sql/init.sql` are
provisioned but never written to. `Dockerfile` is `python:3.11-slim`, `EXPOSE 8000`, healthcheck on
`/health`.

## Dev scripts reference

| Script | Purpose |
|--------|---------|
| `scripts/start_all.sh` / `stop_all.sh` | bring up / tear down the single-agent path |
| `scripts/provision_postgres.py` | database, role and schema provisioning on any Postgres 13+ (`am_migrate` DDL + `am_app` runtime roles, `agents_memory` schema), idempotent — once per environment, before `python -m extensions.memory.migrate`. Wraps `python -m extensions.memory.provision`, which compose and `scripts/ci/run_memory_gates.sh` also run. Usage: [accounts.md](../usage/accounts.md#provision-the-database) |
| `scripts/chat_with_agent.py` | CLI to the real agent's `POST /agent` (`AGENTS_MEMORY_API_KEY` bearer) |
| `scripts/interactive_client.py` | REPL driving the 3 demo agents |
| `scripts/acceptance/run.sh` | the live acceptance suite, the release oracle — see [Release oracle](#release-oracle-the-live-acceptance-suite) |

## Existing plan docs (`docs/plans/`)

Four pre-existing guides (2024-12-20 era, translated 2026-09-27; all reference a previous
developer's machine-specific paths) plus one superseded stub. They overlap and
are partly aspirational — treat as historical context, prefer this architecture set for current
truth. (For the *plan-writing convention* going forward, see [`../plans/README.md`](../plans/README.md).)

| Doc | Covers |
|-----|--------|
| `QUICK_START.md` | **superseded stub** (memory-first flip, 2026-06): no operational content — points at the repo-root README's MCP quickstart; ignore its historical claims (the old version said port 8008; the live port is **8009**) |
| `RAGFLOW_AGENT_TEST_GUIDE.md` | manual bring-up of RAGFlow backend + MCP + agent; dataset creation |
| `REAL_ENVIRONMENT_TESTING_PLAN.md` | the origin 6-phase plan that specified `demo_agent/`, `docker-compose.test.yml`, `/a2a/skills` |
| `REAL_TESTING_GUIDE.md` | code-grounded guide; JWT-free vs JWT-required endpoints; multiple agents |
| `REAL_TESTING_SUMMARY.md` | most complete runbook: RAGFlow+MCP+a self-hosted auth stack (since removed), manual + cross-agent memory tests |

## Top gotchas

- Older plan docs (2024-12-20) use a previous developer's machine-specific paths and port
  8008 — the live agent port is **8009**. Derive paths from the
  repo root, not from doc examples.
- `pytest` needs `AGENTS_MEMORY_TEST_QA_DSN` for the DB-backed suites; without it those tests
  skip by design (root `conftest.py`). The gate's DB steps run them for real (see
  [Test roots](#test-roots)).
- `docker-compose.test.yml` uses long-form `env_file`, which requires Docker Compose
  **≥ 2.24.1** (recorded during M7 validation; see
  [`../changelogs/2026-09-04-deployment-validation-m7.md`](../changelogs/2026-09-04-deployment-validation-m7.md)).
- Resolve the RAGFlow embedding-bind blocker before expecting real retrieval (`todo.md`).
