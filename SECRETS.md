# Secrets — one file, one entry point

All secrets for `agents_memory` live in **one** git-ignored file, **`secrets.env`** (repo root).
Every consumer reads from it. You manage secrets in exactly one place.

```
secrets.env.example   (tracked)   →  copy/generate  →  secrets.env   (git-ignored)
                                                            │
                                          source scripts/secrets.sh
                                                            │
        ┌───────────────────────┬───────────────────────┬──┴─────────────────────────┐
        ▼                       ▼                       ▼                            ▼
  A2A test fleet        Self-hosted Supabase      Python scripts            RAGFlow standalone
 (docker compose)        (docker compose)         (os.environ)        (rendered YAML override)
```

## Quickstart

```bash
# 1. Mint strong randoms for everything auto-generatable.
#    Creates secrets.env from secrets.env.example (backs up any existing one).
./scripts/gen_secrets.sh

# 2. Fill the provider/hosted placeholders it left for you (see below), e.g.
#    RAGFLOW_LLM_API_KEY, OPENAI_API_KEY, SUPABASE_URL, SUPABASE_ANON_KEY.

# 3. Export everything + render the RAGFlow override.
source scripts/secrets.sh
```

`source scripts/secrets.sh` does three things, idempotently:
1. `set -a; . secrets.env; set +a` — exports every var into your shell.
2. Renders `ragflow/conf/local.service_conf.yaml` from the RAGFlow vars (only sections whose vars
   are set and not placeholders), wrapping the LLM key into the JSON form RAGFlow expects.
3. Prints a WARNING naming any var still left as a `CHANGEME`/placeholder (names only, never values).

It `return`s nonzero if `secrets.env` is missing (it never `exit`s your shell), and is safe to source
under both bash and POSIX sh.

## Why a render step (and not just one .env)

Consumers read secrets three different ways:

| Consumer | How it reads secrets | Wiring |
|---|---|---|
| **A2A test fleet** (`docker-compose.test.yml`) | Compose `env_file:` + `${VAR}` interpolation | `env_file: secrets.env` (already wired). Run after `source scripts/secrets.sh`, or `docker compose --env-file secrets.env -f docker-compose.test.yml up`. |
| **Self-hosted Supabase** (`supabase-project/docker-compose.yml`, `docker-compose.s3.yml`) | Compose `env_file`/`${VAR}` | `docker compose --env-file ../secrets.env -f supabase-project/docker-compose.yml up` (or run after `source scripts/secrets.sh`). |
| **Python scripts** (`scripts/*.py`, orchestrator) | `os.environ` | `source scripts/secrets.sh` first, then run the script. |
| **RAGFlow standalone** | Reads `conf/service_conf.yaml` **verbatim — no `${ENV}` expansion** | `source scripts/secrets.sh` renders `ragflow/conf/local.service_conf.yaml` (a git-ignored override RAGFlow merges over the committed config). RAGFlow cannot read a `.env`. |

So a single `KEY=VALUE` file is the native source of truth for Compose and Python; RAGFlow gets a
**generated override** rendered from the same vars.

## What gen_secrets.sh sets vs. what you must supply

**Auto-generated** (strong randoms, never echoed):

- A2A: `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_API_KEY` (all `sk_a2a_<hex>`).
- RAGFlow stores: `RAGFLOW_SECRET_KEY`, `MYSQL_PASSWORD`, `MINIO_PASSWORD`, `ELASTIC_PASSWORD`,
  `OPENSEARCH_PASSWORD`, `REDIS_PASSWORD`.
- Supabase (via `supabase-project/utils/generate-keys.sh`, so the JWT triad stays derived):
  `JWT_SECRET` → `ANON_KEY` / `SERVICE_ROLE_KEY`, plus `POSTGRES_PASSWORD`, `DASHBOARD_PASSWORD`,
  `SECRET_KEY_BASE`, `VAULT_ENC_KEY`, `PG_META_CRYPTO_KEY`, `DB_ENC_KEY`,
  `LOGFLARE_PUBLIC_ACCESS_TOKEN`, `LOGFLARE_PRIVATE_ACCESS_TOKEN`, `MINIO_ROOT_USER`,
  `MINIO_ROOT_PASSWORD`, `S3_PROTOCOL_ACCESS_KEY_ID`, `S3_PROTOCOL_ACCESS_KEY_SECRET`.

**You must supply** (provider/hosted — `gen_secrets.sh` leaves these as placeholders):

- `RAGFLOW_LLM_API_KEY` — your OpenRouter (or other) default-LLM key. Stored as the **bare** key;
  `secrets.sh` wraps it into `api_key: '{"api_key": "<key>"}'` for RAGFlow.
- `OPENAI_API_KEY` — OpenAI key (Supabase Studio SQL assistant + any OpenAI-backed features).
- `SUPABASE_URL`, `SUPABASE_ANON_KEY` — your **hosted** Supabase project URL + anon key. Used by the
  provisioning/chat `scripts/*.py`.

**Not in `secrets.env` — the per-user token `SUPABASE_USER_JWT`:** it is an *ephemeral* end-user
access token (issued at login, ~1h expiry), not set-once infra, so it is resolved at **runtime**, not
stored in the file. **Login now goes through the orchestrator backend, not straight to GoTrue.** Start
the backend (it owns login + JWT verification + tenant resolution):

```bash
python -m extensions.custom_services.langchain_agent      # serves :8009 (AGENT_PORT overrides)
```

Then mint the token: `python scripts/supabase_login.py` brokers `POST {AGENT_URL}/login`
(`AGENT_URL` defaults to `http://127.0.0.1:8009`) and writes the `access_token` to `~/.supabase_jwt`
and the `refresh_token` to `~/.supabase_refresh`. If the backend is unreachable it falls back to
direct GoTrue using `SUPABASE_URL` + `SUPABASE_ANON_KEY`. The scripts read the access token
automatically in this order: `$SUPABASE_USER_JWT` → legacy `$JWT` → `~/.supabase_jwt`. The backend
verifies it with **HS256 against `JWT_SECRET`** (the same secret behind the self-hosted Supabase
triad), so `JWT_SECRET` must be set in the backend's environment.

`gen_secrets.sh` re-runs safely: it only overwrites a var that is still a placeholder, so values you
filled by hand are preserved. It backs up an existing `secrets.env` to `secrets.env.bak` first.

## Git hygiene

- `secrets.env`, `secrets.*.env`, and `secrets.env.bak` are git-ignored; **only `secrets.env.example`
  is tracked.** The rendered `ragflow/conf/local.service_conf.yaml` is git-ignored too.
- Every value in `secrets.env.example` is an obviously-fake placeholder. The secret scanner
  (`python scripts/security/scan_secrets.py --tracked --fail-on-defaults`) must stay rc=0.
- Treat any value that was ever committed as **compromised** — rotate it at the source service.

## Back-compat & the running stack

- The old per-subsystem examples (`.env.a2a.example`, `supabase-project/.env.example`) still exist
  and still work; the single file just supersedes them. New work should use `secrets.env`.
- A separately-managed Supabase stack running at `/opt/supabase` (if present on this host) is **not**
  governed by this file — it has its own `.env`. This single-file model covers the in-repo
  `supabase-project/` stack only.
