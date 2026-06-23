# Testing & Development

> How to actually bring the system up and exercise it. ⚠ The run scripts were made portable in P1
> (`start_all.sh` derives `REPO_ROOT` and takes `RAGFLOW_DIR`/`CONDA_ENV` overrides; agent on **8009**),
> but plan/design docs — and `stop_all.sh` — still use machine-specific paths (a previous developer's machine-specific paths)
> and port 8008; adapt them. See [`component-status.md`](component-status.md) for the full drift list.

## Dev setup (P1)

A root `pyproject.toml` makes the repo pip-installable. The dev workflow:

```bash
pip install -e .[dev]        # core (fastapi, pydantic) + dev (ruff, pytest, pytest-asyncio, httpx, pyyaml, uvicorn, redis)
ruff check .                 # lint (ragflow/ excluded via [tool.ruff])
pytest                       # testpaths = ["tests", "extensions/testing"]; ragflow/ excluded
```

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

## Path A — single LangChain agent + vendored RAGFlow (the RAG path)

Exercises Layer 2 → Layer 3: the (📐 absent) orchestrator calling RAGFlow via MCP.

```bash
# Preconditions: RAGFlow backend (:9380) and MCP server (:9382) must already be running.
bash scripts/start_all.sh          # checks :9380 + :9382, then launches the LangChain agent on :8009
export JWT=...                      # a Supabase JWT (see scripts/supabase_login.py)
python scripts/chat_with_agent.py   # CLI → POST {AGENT_URL}/agent with Authorization: Bearer $JWT
bash scripts/stop_all.sh           # pkill agents + docker compose down
```

Reality check:
- `start_all.sh` does **not** start Docker/RAGFlow/MCP (despite `QUICK_START.md` saying so). It
  precondition-checks them (`/v1/system/version`, `/mcp/`), `exit 1`s if down, then `nohup`-launches
  `python -m langchain_agent` on **8009** — but no top-level `langchain_agent` package with a runnable
  `__main__` exists in this checkout (only the hardening submodules under
  `extensions.custom_services.langchain_agent`), so this only works once the orchestrator is
  vendored/written.
- The real agent `/health` returns `{"ok": true}` (distinct from the demo agent's
  `{"status":"healthy"}`).
- `chat_with_agent.py` can pre-create a `chat_sessions` row via Supabase PostgREST.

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

## The reference demo agent

`extensions/testing/demo_agent/main.py` is the canonical A2A implementation: FastAPI + httpx +
pydantic v2 + pyyaml, endpoints `/health`, `/chat`, `/a2a/call`, `/a2a/agents`, `/a2a/skills`, `/`.
Per-session memory is an in-process dict (last 5 turns) — the Postgres tables in `sql/init.sql` are
provisioned but never written to. `Dockerfile` is `python:3.11-slim`, `EXPOSE 8000`, healthcheck on
`/health`.

## Vector cache benchmark

`extensions/testing/test_vector_benchmark.py` is both a pytest module and a standalone script
benchmarking the [agent-services](agent-services.md) cache (`vector_cache_v2` / `unified_cache`):
embedding latency (<1ms), cache read/write + hit-rate (>95%), an **optional** live Qdrant (:6333,
skipped if unreachable), `@cached` speedup, and a 100-op concurrency test.

```bash
python extensions/testing/test_vector_benchmark.py   # runs the suite → benchmark_results.json
pytest extensions/testing/test_vector_benchmark.py
```
It imports the bare `langchain_agent.vector_cache_v2` / `langchain_agent.unified_cache`. After P1
the hardening modules live under `extensions.custom_services.langchain_agent.*` (and `vector_cache_v2`
is not present at all), so these imports do **not** resolve as written — the benchmark still needs
updating to the package path / the missing module supplied before it can be collected.

## Dev scripts reference

| Script | Purpose |
|--------|---------|
| `scripts/start_all.sh` / `stop_all.sh` | bring up / tear down the single-agent path |
| `scripts/chat_with_agent.py` | CLI to the real agent's `POST /agent` (JWT bearer) |
| `scripts/interactive_test.py` | REPL driving the 3 demo agents |
| `scripts/supabase_login.py` | obtain a Supabase JWT → `~/.supabase_jwt` |
| `scripts/verify_supabase.sh` | smoke-test the URL+anon Supabase integration (auth + remote verify) |
| `scripts/init-db.sql` / `create_provisioning_table.sql` | app schema + provisioning table |

## Existing plan docs (`docs/plans/`)

Five pre-existing guides (all dated 2024-12-20, all reference a previous developer's machine-specific paths). They overlap and
are partly aspirational — treat as historical context, prefer this architecture set for current
truth. (For the *plan-writing convention* going forward, see [`../plans/README.md`](../plans/README.md).)

| Doc | Covers |
|-----|--------|
| `QUICK_START.md` | happy-path cheat sheet (claims `start_all.sh` auto-starts everything; says port 8008) |
| `RAGFLOW_AGENT_TEST_GUIDE.md` | manual bring-up of RAGFlow backend + MCP + agent; dataset creation |
| `REAL_ENVIRONMENT_TESTING_PLAN.md` | the origin 6-phase plan that specified `demo_agent/`, `docker-compose.test.yml`, `/a2a/skills` |
| `REAL_TESTING_GUIDE.md` | code-grounded guide; JWT-free vs JWT-required endpoints; multiple agents |
| `REAL_TESTING_SUMMARY.md` | most complete runbook: RAGFlow+MCP+self-hosted Supabase, manual + cross-agent memory tests |

## Top gotchas

- Adapt a previous developer's machine-specific paths paths; the repo is at `$REPO_ROOT`.
- Agent port is **8009**, not the docs' 8008. Kong (Supabase) also uses 8000 — watch the collision.
- `demo_agent/sql/init.sql` uses MySQL-style inline `INDEX` → invalid Postgres DDL (init will fail).
- A2A example in `REAL_TESTING_SUMMARY.md` uses key `ragflow-mcp-test-token`, which lacks the
  `sk_a2a_` prefix and would be `401`-rejected by the demo server.
- Resolve the RAGFlow embedding-bind blocker before expecting real retrieval (`todo.md`).
