# Secrets — one file, one entry point

All secrets for `agents_memory` live in **one** git-ignored file, **`secrets.env`** (repo root).
Every consumer reads from it. You manage secrets in exactly one place.

```
secrets.env.example   (tracked)   →  copy/generate  →  secrets.env   (git-ignored)
                                                            │
                                          source scripts/secrets.sh
                                                            │
        ┌───────────────────────────────┬─────────────────────────────────┐
        ▼                               ▼                                 ▼
  A2A test fleet                  Python scripts                  RAGFlow standalone
 (docker compose)                  (os.environ)               (rendered YAML override)
```

## Quickstart

```bash
# 1. Mint strong randoms for everything auto-generatable.
#    Creates secrets.env from secrets.env.example (backs up any existing one).
./scripts/gen_secrets.sh

# 2. Fill the provider/hosted placeholders it left for you (see below), e.g.
#    RAGFLOW_LLM_API_KEY, OPENAI_API_KEY.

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

## Known exposure — secrets in git history (2026-09-04)

The **working tree is clean** (`scripts/security/scan_secrets.py --tracked --fail-on-defaults`
passes in CI), but `git history` still contains pre-removal material: run
`python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults` and you will see
findings (65 at review time: a live-shaped OpenRouter key in three blobs, valid JWTs in a
historical plan doc). **Owner decision 2026-09-04 (ruling, recorded):** history is **retained** — this is a
private, single-maintainer repository, so the compensating control is **key rotation**, not
history rewriting. Required remaining actions (tracked as M5 in
[`docs/plans/2026-09-04-review-and-fix/`](docs/plans/2026-09-04-review-and-fix/), detailed in
[`docs/issues/2026-09-04-git-history-secrets.md`](docs/issues/2026-09-04-git-history-secrets.md)):
(1) **rotate the exposed OpenRouter key at the provider** — mandatory regardless of the
ruling; update `secrets.env` (`RAGFLOW_LLM_API_KEY`) on every machine; (2) the CI
`history-secret-scan` job scans `--refs HEAD` on every push in **advisory** mode
(`continue-on-error`) — flip it to a hard gate only if a future scrub makes history clean;
(3) if the repo ever goes multi-maintainer or public, re-open the scrub question before
sharing. Until rotation is confirmed, treat every historical value as compromised and **do
not share this repository outside the trusted circle**.

## Why a render step (and not just one .env)

Consumers read secrets three different ways:

| Consumer | How it reads secrets | Wiring |
|---|---|---|
| **A2A test fleet** (`docker-compose.test.yml`) | Compose `env_file:` + `${VAR}` interpolation | `env_file: secrets.env` (already wired). Run after `source scripts/secrets.sh`, or `docker compose --env-file secrets.env -f docker-compose.test.yml up`. |
| **Python scripts** (`scripts/*.py`, orchestrator) | `os.environ` | `source scripts/secrets.sh` first, then run the script. |
| **RAGFlow standalone** | Reads `conf/service_conf.yaml` **verbatim — no `${ENV}` expansion** | `source scripts/secrets.sh` renders `ragflow/conf/local.service_conf.yaml` (a git-ignored override RAGFlow merges over the committed config). RAGFlow cannot read a `.env`. |

So a single `KEY=VALUE` file is the native source of truth for Compose and Python; RAGFlow gets a
**generated override** rendered from the same vars.

## What gen_secrets.sh sets vs. what you must supply

**Auto-generated** (strong randoms, never echoed):

- A2A: `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY`, `A2A_API_KEY` (all `sk_a2a_<hex>`).
- Acceptance suite and RAGFlow tenants: `AM_RAGFLOW_SERVICE_PASSWORD`, `AM_RAGFLOW_TOKEN_KEYS`,
  `AM_RAGFLOW_TENANT_SALT`; the A2A fleet Postgres password `A2A_FLEET_PG_PASSWORD`.
- RAGFlow stores: `RAGFLOW_SECRET_KEY`, `MYSQL_PASSWORD`, `MINIO_PASSWORD`, `ELASTIC_PASSWORD`,
  `OPENSEARCH_PASSWORD`, `REDIS_PASSWORD`.

**You must supply** (provider/hosted — `gen_secrets.sh` leaves these as placeholders):

- `RAGFLOW_LLM_API_KEY` — your OpenRouter chat key. Stored as the **bare** key;
  `secrets.sh` wraps the chat entry into `api_key: '{"api_key": "<key>"}'`.
- `OPENROUTER_CHAT_MODEL` — the OpenRouter model id, such as `anthropic/claude-sonnet-4.5`.
- `DASHSCOPE_API_KEY` — Tongyi-Qianwen key. The model ids are
  `DASHSCOPE_EMBED_MODEL`, `DASHSCOPE_RERANK_MODEL`, and `DASHSCOPE_VISION_MODEL`.
  Change those lines to switch models.
  `DASHSCOPE_BASE_URL` is the workspace URL from the console, such as
  `https://<workspace-id>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`.
- `RUSTFS_ACCESS_KEY` and `RUSTFS_SECRET_KEY` — the RustFS S3 keys. The access key must be alphanumeric.
- MinerU is retired (2026-10-04): no `MINERU_*` variables are read. Docmind is the
  layout parser; see `DOCMIND_ACCESS_KEY_ID` / `DOCMIND_ACCESS_KEY_SECRET`.
- `OPENAI_API_KEY` — OpenAI key (any OpenAI-backed features). Optional: when unset or a placeholder, `scripts/secrets.sh` derives it from `RAGFLOW_LLM_API_KEY` (a real key always wins; rotate together). A derived key also sets `OPENAI_BASE_URL` to `RAGFLOW_LLM_BASE_URL`, because the key and its base URL must belong to the same provider.
- `AM_ACCEPT_LLM_MODEL` / `RAGFLOW_BASE_URL` — non-secret acceptance-suite knobs. When unset, `scripts/secrets.sh` (and the acceptance runner, which reads `secrets.env` itself) defaults them to `OPENROUTER_CHAT_MODEL` and `http://127.0.0.1:9380`.
- `MODERATOR_LLM_PROVIDER` / `MODERATOR_LLM_MODEL` / `MODERATOR_LLM_API_KEY` — the agents_debate flow-control model. Non-secret knobs; sourcing `scripts/secrets.sh` defaults them to openrouter / `OPENROUTER_CHAT_MODEL` / `RAGFLOW_LLM_API_KEY`. Leave the provider empty for heuristic termination.

**Memory store (you must supply — added 2026-09-04):**

- `AGENTS_MEMORY_DSN` — Postgres DSN for the memory wedge / orchestrator slice, `am_app` role
  (DML only, pinned `search_path`). Used by `extensions/memory/` and the `/agent` path; without
  it the DB-backed tests skip and `/agent` returns a closed 500.
- `AGENTS_MEMORY_MIGRATE_DSN` — same database, `am_migrate` role (DDL); used only by
  `python -m extensions.memory.migrate`. Provision the database, roles and schema with
  `python scripts/provision_postgres.py` (owner DSN and both role passwords from env).
- `AGENTS_MEMORY_MAINT_DSN` — optional, same database, `am_maint` role (`BYPASSRLS`, DML, no
  DDL); used by the cross-tenant maintenance jobs, which fall back to the migration DSN when it
  is unset. Provision creates the role when `AM_MAINT_PASSWORD` is set; the platform compose
  file builds this DSN from `AM_MAINT_PASSWORD` (written by `scripts/platform_deploy.py init`).
  See [`docs/usage/operations.md`](docs/usage/operations.md#row-level-security).

**Not in `secrets.env` — user sign-in:** accounts, password hashes, `ams_` session tokens and
`sk_am_` access keys live in the `agents_memory` schema; there is no auth provider to configure.
Operators create accounts with `am admin users create` ([`docs/usage/accounts.md`](docs/usage/accounts.md)).
`scripts/chat_with_agent.py` reads `AGENTS_MEMORY_API_KEY`.

`gen_secrets.sh` re-runs safely: it only overwrites a var that is still a placeholder, so values you
filled by hand are preserved. A generated var missing from an older `secrets.env` is appended with a
fresh value; no other line changes. It backs up an existing `secrets.env` to `secrets.env.bak` first.

## Git hygiene

- `secrets.env`, `secrets.*.env`, and `secrets.env.bak` are git-ignored; **only `secrets.env.example`
  is tracked.** The rendered `ragflow/conf/local.service_conf.yaml` is git-ignored too.
- Every value in `secrets.env.example` is an obviously-fake placeholder. The secret scanner
  (`python scripts/security/scan_secrets.py --tracked --fail-on-defaults`) must stay rc=0.
- Treat any value that was ever committed as **compromised** — rotate it at the source service.

## Back-compat & the running stack

- The old per-subsystem example (`.env.a2a.example`) still exists and still works; the single file
  just supersedes it. New work should use `secrets.env`.
