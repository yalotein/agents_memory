# scripts

Start, stop, secret, and client helpers for this app — grouped by who uses them:
**platform** (ops tooling), **clients** (user-facing entry points), **demo**
(self-contained demos and provider smoke tests), **ci** (CI-only helpers), and
**security** (the single-secret-file model; see [SECRETS.md](../SECRETS.md)).

## Platform (ops tooling)

| Path | What it is |
| --- | --- |
| [platform_deploy.py](platform_deploy.py) | Secret-preserving init/check/up/status/down for the isolated platform/DB foundation. Full RAGFlow acceptance is separate; see [deployment guide](../docs/usage/platform-deployment.md). |
| [start_all.sh](start_all.sh) | Starts the LangChain agent (memory slice) on port 8009: precondition checks for the optional RAGFlow backend/MCP services, conda env activation, background launch with pidfile, and health verification before reporting success. |
| [stop_all.sh](stop_all.sh) | Stops only what `start_all.sh` started (pidfile first, exact command-line match as fallback). With `--with-ragflow` it also tears down the RAGFlow compose stack. |
| [render_ragflow_conf.py](render_ragflow_conf.py) | Renders `ragflow/conf/local.service_conf.yaml` from environment secrets. Emits complete top-level sections (RAGFlow's config merge is shallow, not deep) and never prints secret values. Sourced indirectly by `secrets.sh`. |
| [verify_supabase.sh](verify_supabase.sh) | One-command smoke test of the agents_memory ↔ Supabase integration: posture, reachability, a real negative auth check (garbage token → 401), unit tests, and lint. On the Pigsty host it additionally runs a disposable positive round-trip. No hardcoded keys. |

## Clients (user-facing entry points)

| Path | What it is |
| --- | --- |
| [chat_with_agent.py](chat_with_agent.py) | Interactive terminal chat client for the agent's `/agent` endpoint. Persists the last session id at `~/.config/agents_memory/session.json` (mode 0600) so consecutive runs share one memory thread; `--session-id` resumes a given id, `--new-session` rotates it. Import-safe (everything runs in `main()`). |
| [interactive_test.py](interactive_test.py) | Interactive multi-agent test client against the `docker-compose.test.yml` fleet: chat with Alpha/Beta/Gamma, slash commands (`/agents`, `/skills`, `/switch`, `/save`, ...), and A2A consultations. Exits with code 2 and a hint if the `A2A_*_KEY` env vars are unset or still placeholders. |
| [supabase_login.py](supabase_login.py) | Logs in via the orchestrator backend's `/login` auth seam (falling back to direct GoTrue if the backend is unreachable) and writes `~/.supabase_jwt` for the chat client. |

## Demo (self-contained demos and provider smoke tests)

| Path | What it is |
| --- | --- |
| [seed_demo_data.py](seed_demo_data.py) | Seeds a nonce-scoped demo dataset into RAGFlow over the v0.27.2 REST API (`/api/v1/datasets` + upload/parse + chat assistant), verifies parse DONE, then deletes it again (unless `--keep`). Credentials come from the environment — see the module docstring. |
| [test_dashscope.py](test_dashscope.py) | Calls the DashScope embedding, rerank, and vision models named in `secrets.env` and prints only pass or fail. |

## CI

| Path | What it is |
| --- | --- |
| [ci/](ci/) | CI-only helpers (invoked from `.github/workflows/ci.yml`, not meant for local use). |

## Security (single-secret-file model)

| Path | What it is |
| --- | --- |
| [gen_secrets.sh](gen_secrets.sh) | Mints strong random values into the git-ignored root `secrets.env` (created from `secrets.env.example` if absent), filling only values that are still placeholders so re-runs never clobber real secrets. |
| [secrets.sh](secrets.sh) | Sourceable loader (`source scripts/secrets.sh`): exports every `KEY=VALUE` from `secrets.env` and renders the RAGFlow local config via `render_ragflow_conf.py`. |
| [security/](security/) | Security-scan helpers and their tests (e.g. the repo secret-scan gate). |
