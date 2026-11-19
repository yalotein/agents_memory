# Testing & Development

> How to actually bring the system up and exercise it. Current as of the 2026-09-04
> review-and-fix branch: the run scripts are truthful (`start_all.sh` derives `REPO_ROOT`,
> launches `python -m extensions.custom_services.langchain_agent` on **8009**, and treats
> RAGFlow/MCP as optional warnings), and `POST /agent` runs the real memory slice (M6).
> Older plan docs (2024-12-20) still carry a previous developer's machine-specific paths
> and port 8008 — treat them as historical context.

## Dev setup (P1)

A root `pyproject.toml` makes the repo pip-installable. The dev workflow:

```bash
pip install -e .[dev]        # core (fastapi, pydantic, requests, mcp<2, …) + dev (ruff, pytest, httpx, pyyaml, uvicorn, redis)
ruff check .                 # lint (ragflow/ excluded via [tool.ruff])
pytest                       # testpaths: see pyproject.toml; ragflow/ excluded
```

The full pre-push command list lives in [CONTRIBUTING "Before you push"](../../CONTRIBUTING.md#before-you-push).

Without a QA DSN, DB-backed tests skip and the run prints their count; `scripts/gate_local.sh` sets `AGENTS_MEMORY_REQUIRE_DB=1` for its DB steps, so any DB skip fails the gate.

Installing the package makes the hardening modules importable as
`extensions.custom_services.langchain_agent.*` (the package `__init__` keeps `unified_cache`
stdlib-only on import). Note `extensions/testing/test_vector_benchmark.py` still imports the legacy
bare `langchain_agent.*` names, so those imports do not yet resolve — see below.

## Secrets (single file)

All secrets for every path below come from one git-ignored file, **`secrets.env`** (repo root).
Bootstrap and load it once:

```bash
./scripts/gen_secrets.sh        # mint strong randoms; leaves provider keys as placeholders
source scripts/secrets.sh       # export everything + render ragflow/conf/local.service_conf.yaml
```

`docker-compose.test.yml` reads it via `env_file: secrets.env`; run the Supabase stack with
`docker compose --env-file secrets.env ...` (or after sourcing). Full model: [`../../SECRETS.md`](../../SECRETS.md).

There are **two distinct test paths**. They are independent; pick the one your task needs.

## Path A — the agent + memory slice (was: single LangChain agent + vendored RAGFlow)

Exercises the M6 orchestrator slice: `POST /agent` recalls and records memories scoped to
the authenticated principal. Retrieval via RAGFlow is optional and layered on top.

```bash
bash scripts/start_all.sh          # launches the agent on :8009 (RAGFlow absent → warning, not failure)
export JWT=...                      # a Supabase JWT (see scripts/supabase_login.py)
python scripts/chat_with_agent.py   # CLI → POST {AGENT_URL}/agent with Authorization: Bearer $JWT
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
python scripts/interactive_test.py                         # REPL: /agents /skills /switch /trace /save /load
python tests/test_real_a2a.py                              # scripted 7-test suite, writes JSON+MD reports
docker compose -f docker-compose.test.yml down -v
```

In `interactive_test.py`, a plain message goes to the current agent's `/chat`; mentioning another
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

## Vector cache benchmark

`extensions/testing/test_vector_benchmark.py` is a pytest module benchmarking the
[agent-services](agent-services.md) cache (`unified_cache`): `@cached` speedup, and a 100-op
concurrency test. (The standalone `__main__` runner and the 9 tests targeting the absent
`vector_cache_v2`/orchestrator core were deleted 2026-10-03, Wave 3 TESTING-03 — they could never
run in this checkout.)

```bash
pytest extensions/testing/test_vector_benchmark.py
```
The remaining tests exercise the real `extensions.custom_services.langchain_agent.unified_cache`.
The deleted cases' design targets (embedding latency, cache hit-rate, Qdrant) remain outside
this benchmark. The current `/agent` path is partial; see [component-status.md](component-status.md)
and the in-depth test plan for its implemented and unaccepted behavior.

## Dev scripts reference

| Script | Purpose |
|--------|---------|
| `scripts/start_all.sh` / `stop_all.sh` | bring up / tear down the single-agent path |
| `scripts/provision_schema.sql` | operator-grade schema/role provisioning (`am_migrate` DDL + `am_app` runtime roles, `agents_memory` schema) on a real Postgres — once per environment, before `python -m extensions.memory.migrate`; run it with the psql invocation in its header. CI twin: `scripts/ci/provision_test_db.sql` (keep the two in sync) |
| `scripts/chat_with_agent.py` | CLI to the real agent's `POST /agent` (JWT bearer) |
| `scripts/interactive_test.py` | REPL driving the 3 demo agents |
| `scripts/supabase_login.py` | obtain a Supabase JWT → `~/.supabase_jwt` |
| `scripts/verify_supabase.sh` | smoke-test the URL+anon Supabase integration (auth + remote verify) |
| `scripts/ci/gate_team_shared_reads.py` / `gate_team_corpus.py` / `gate_four_surface_matrix.py` | live lead gates for team shared memory M2/M3/M4 (run via `source scripts/secrets.sh && .venv/bin/python scripts/ci/gate_*.py`; SKIP + exit 0 without the live stack, zero-residue) — see [usage/ragflow-live-tests.md](../usage/ragflow-live-tests.md#team-shared-memory-live-lead-gates-m2m3m4) |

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
| `REAL_TESTING_SUMMARY.md` | most complete runbook: RAGFlow+MCP+self-hosted Supabase, manual + cross-agent memory tests |

## Top gotchas

- Older plan docs (2024-12-20) use a previous developer's machine-specific paths and port
  8008 — the live agent port is **8009**; Kong (Supabase) uses 8000. Derive paths from the
  repo root, not from doc examples.
- `pytest` needs `AGENTS_MEMORY_DSN` for the DB-backed suites; without it those tests skip
  by design (root `conftest.py`). The CI `memory-gates` job runs them for real.
- `docker-compose.test.yml` uses long-form `env_file`, which requires Docker Compose
  **≥ 2.24.1** (recorded during M7 validation; see
  [`../changelogs/2026-09-04-deployment-validation-m7.md`](../changelogs/2026-09-04-deployment-validation-m7.md)).
- Resolve the RAGFlow embedding-bind blocker before expecting real retrieval (`todo.md`).
