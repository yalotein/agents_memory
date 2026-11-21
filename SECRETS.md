# Secrets and settings

This page explains where agents-memory keeps its passwords, keys and per-machine settings,
how to create that file, and how each part of the system reads it. Read it when you set up
a new machine, add a model key, or rotate a credential.

The full, annotated list of every setting is in
[`secrets.env.example`](secrets.env.example). This page covers the settings most people
actually change.

## One file: `secrets.env`

All secrets and per-machine settings live in one file, `secrets.env`, at the repository
root. Git ignores it, so it never leaves your machine. Every script, Compose file and
service reads its values from there, so you manage secrets in exactly one place.

The tracked template [`secrets.env.example`](secrets.env.example) has the same lines with
obviously fake placeholder values, plus a comment on each line. The comment says what the
setting is, whether you need it, and where to get it.

```
secrets.env.example   (tracked)   ->  ./scripts/gen_secrets.sh  ->  secrets.env   (git-ignored)
                                                                         |
          +-------------------------------+------------------------------+---------------------------+
          v                               v                              v                           v
  Platform deploy                 Python scripts               A2A test fleet               RAGFlow you run yourself
  (--env-file secrets.env)        (source scripts/secrets.sh)  (--env-file secrets.env)     (rendered YAML override)
```

## Create it

From the repository root:

```bash
./scripts/gen_secrets.sh
```

This copies `secrets.env.example` to `secrets.env` (if `secrets.env` does not exist yet) and
fills every value that can be generated with a strong random value. It prints only the
names of the variables it set, never the values. It needs `openssl`, and uses `python3` for
the longer tokens when it is available.

If you deploy the platform with Docker, also run:

```bash
python scripts/platform_deploy.py init
```

This appends the platform's own database passwords (`AM_POSTGRES_PASSWORD`,
`AM_APP_PASSWORD`, `AM_MIGRATE_PASSWORD`, `AM_MAINT_PASSWORD`) when they are missing. Leave
those lines commented out in the template; see the note in `secrets.env.example`
section 2.

Then open `secrets.env` and fill in the values only you can supply, such as model keys. The
next sections list them.

Running `gen_secrets.sh` again is safe:

- It backs up the current file to `secrets.env.bak` first.
- It only replaces a value that is still a placeholder or empty, so values you filled in
  by hand are kept.
- If a generated variable is missing from an older `secrets.env`, it appends that line with
  a fresh value. No other line changes.

A value counts as a placeholder when it is empty or contains `CHANGEME`, `your-`, `<`,
`example` or `placeholder` (in any case). Never use those words in a real value.

## How the values are loaded

Different parts of the system read `secrets.env` in different ways:

| Who reads it | How | What you do |
|---|---|---|
| Platform deploy (`scripts/platform_deploy.py`) | Passes the file to Docker Compose with `--env-file secrets.env` | Nothing; you do not need to source it first. |
| Python scripts (`scripts/*.py`) and host runs of the platform | `os.environ` | Run `source scripts/secrets.sh`, then the script. |
| A2A test fleet (`docker-compose.test.yml`) | Compose `${VAR}` interpolation from an explicit allowlist (no `env_file:`) | `docker compose --env-file secrets.env -f docker-compose.test.yml up -d --build` |
| A RAGFlow you run yourself | Reads `conf/service_conf.yaml` as is, with no `${ENV}` expansion | `source scripts/secrets.sh` renders `ragflow/conf/local.service_conf.yaml`, a git-ignored override that RAGFlow merges over its committed config. RAGFlow cannot read a `.env` file. |

So one `KEY=VALUE` file is the source of truth for Compose and Python, and RAGFlow gets a
generated override built from the same values.

### What `source scripts/secrets.sh` does

Run it from your shell (bash or POSIX sh):

```bash
source scripts/secrets.sh
```

It does three things, and it is safe to run more than once:

1. Exports every line of `secrets.env` into your shell (`set -a; . secrets.env; set +a`).
2. Renders `ragflow/conf/local.service_conf.yaml` from the RAGFlow values. It writes only
   the sections whose values are set and not placeholders, and wraps the chat model key into
   the JSON form RAGFlow expects.
3. Prints a `WARNING` that names any tracked variable still left as a placeholder (names
   only, never values). When everything is set, it prints
   `secrets.sh: all tracked secrets are set.`

If `secrets.env` is missing, it prints an error and `return`s a nonzero status. It never
`exit`s, so it does not close your shell.

It also fills a few convenience values when you have not set them:

| Variable | Default when unset |
|---|---|
| `OPENAI_API_KEY` | `RAGFLOW_LLM_API_KEY`, when `OPENAI_API_KEY` is unset or a placeholder. A real `OPENAI_API_KEY` always wins. Rotate the two together. |
| `OPENAI_BASE_URL` | `RAGFLOW_LLM_BASE_URL`, but only when the key above was derived. A key and its base URL must belong to the same provider. |
| `AM_ACCEPT_LLM_MODEL` | `OPENROUTER_CHAT_MODEL` |
| `RAGFLOW_BASE_URL` | `http://127.0.0.1:9380` |
| `MODERATOR_LLM_PROVIDER` | `openrouter` (an empty value is also replaced) |
| `MODERATOR_LLM_MODEL` | `OPENROUTER_CHAT_MODEL` |
| `MODERATOR_LLM_API_KEY` | `RAGFLOW_LLM_API_KEY` |

The acceptance runner reads `secrets.env` itself and applies the same `AM_ACCEPT_LLM_MODEL`
and `RAGFLOW_BASE_URL` defaults. The `MODERATOR_LLM_*` settings choose the flow-control
model for the `agents_debate` tooling; none of them is a secret except the key.

## Settings you fill in

Fill only the group for what you want to do. The template's "WHAT DO I NEED?" block lists
the same groups, and each line there is tagged `[YOU PROVIDE]`, `[GENERATED]`,
`[DEFAULT OK]` or `[OPTIONAL]`.

### Memory store (Postgres)

agents-memory keeps accounts, teams, access keys and memories in a Postgres schema called
`agents_memory`. For the Docker platform deploy you set nothing here: the Compose file
builds its own connection strings from the passwords `platform_deploy.py init` wrote. For a
host run (Python on your machine), set:

| Variable | What it is |
|---|---|
| `AGENTS_MEMORY_DSN` | Connection string for the `am_app` role (data only, pinned `search_path`). Used by `extensions/memory/` and the platform at runtime. Without it, DB-backed tests skip and DB-backed endpoints answer with the closed `STORE_UNAVAILABLE` error instead of crashing. |
| `AGENTS_MEMORY_MIGRATE_DSN` | Same database, `am_migrate` role (schema changes). Used only by `python -m extensions.memory.migrate`. |
| `AGENTS_MEMORY_MAINT_DSN` | Optional. Same database, `am_maint` role (`BYPASSRLS`, data changes, no schema changes). Used by the cross-workspace maintenance jobs; when unset they use the migration DSN. |

Create the database, roles and schema with `python scripts/provision_postgres.py` (it reads
the owner DSN and both role passwords from the environment). It creates the `am_maint` role
when `AM_MAINT_PASSWORD` is set, and the platform Compose file builds the maintenance DSN
from that same password. *Row-level security* is the Postgres feature that keeps
each workspace's rows separate; the `am_maint` role bypasses it, so keep that DSN private.
See [Row-level security](docs/usage/row-level-security.md).

### RAGFlow connection (team documents)

RAGFlow is the document engine. agents-memory talks to it with one service key and gives
each workspace its own RAGFlow *tenant* (a private space inside RAGFlow).

| Variable | What it is |
|---|---|
| `RAGFLOW_API_KEY` | API key of the RAGFlow service account. It starts with `ragflow-`. Keep it empty until you have a real key: any non-empty value is sent as a token. |
| `RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD` | The dedicated RAGFlow admin account that creates one tenant per workspace. Create it once; see [RAGFlow provisioner](docs/usage/ragflow-tenants.md#ragflow-provisioner). |
| `RAGFLOW_BASE_URL`, `RAGFLOW_ADMIN_URL` | Where host runs reach RAGFlow (defaults `http://127.0.0.1:9380` and `http://127.0.0.1:9381`). Docker runs use `AM_PLATFORM_RAGFLOW_URL` and `AM_PLATFORM_RAGFLOW_ADMIN_URL` instead. |

`AM_RAGFLOW_TOKEN_KEYS` and `AM_RAGFLOW_TENANT_SALT` are generated for you. Never change the
salt once workspaces exist: a new salt maps every workspace to a different tenant. The
[RAGFlow setup guide](docs/usage/platform-deployment.md#self-hosted-ragflow-in-docker)
explains where each RAGFlow value comes from.

### Models

RAGFlow needs an embedding model to index documents, and a chat model to answer questions.
The key guides explain how to get, check and rotate each key:
[DashScope](docs/usage/keys/dashscope/README.md) and
[OpenRouter](docs/usage/keys/openrouter/README.md).

| Variable | What it is |
|---|---|
| `DASHSCOPE_API_KEY` | Alibaba Cloud DashScope (Tongyi-Qianwen) key for embeddings, rerank and vision. |
| `DASHSCOPE_BASE_URL` | The workspace URL from the DashScope console, such as `https://<workspace-id>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`. |
| `DASHSCOPE_EMBED_MODEL`, `DASHSCOPE_RERANK_MODEL`, `DASHSCOPE_VISION_MODEL` | Model ids. Change these lines to switch models. |
| `RAGFLOW_LLM_API_KEY` | Your OpenRouter chat key, stored as the bare key. `secrets.sh` wraps it for RAGFlow as `api_key: '{"api_key": "<key>"}'`. |
| `OPENROUTER_CHAT_MODEL` | The OpenRouter model id, such as `anthropic/claude-sonnet-4.5`. |
| `AM_AGENT_MODE`, `AM_AGENT_API_KEY` | The Docker platform's built-in assistant. `memory` (the default) makes no model calls. `llm` makes paid calls with `AM_AGENT_API_KEY`; the platform never reuses `RAGFLOW_LLM_API_KEY` on its own. |
| `OPENAI_API_KEY` | Optional key for OpenAI-SDK features. When unset, `secrets.sh` derives it (see above). |
| `DOCMIND_ACCESS_KEY_ID`, `DOCMIND_ACCESS_KEY_SECRET` | Optional Aliyun Docmind layout parser. With placeholders, RAGFlow's built-in DeepDOC parser is used. MinerU is retired: no `MINERU_*` variable is read. |

### RAGFlow's own stores (only if you run RAGFlow yourself)

`RAGFLOW_SECRET_KEY` and the store passwords (`MYSQL_PASSWORD`, `MINIO_PASSWORD`,
`ELASTIC_PASSWORD`, `OPENSEARCH_PASSWORD`, `REDIS_PASSWORD`) are generated. For a native
(non-Docker) RAGFlow install you also fill `RAGFLOW_PG_PASSWORD`, `RUSTFS_ACCESS_KEY` and
`RUSTFS_SECRET_KEY`. The RustFS access key must be alphanumeric.

### Email (optional)

With `MAIL_BACKEND=none` (the default) no email is sent, and an operator prints one-time
sign-in links instead. To send invites and password resets by email, set `MAIL_BACKEND`,
`MAIL_FROM`, and either `RESEND_API_KEY` or the `SMTP_*` lines. See the
[Resend key guide](docs/usage/keys/resend/README.md).

### Generated for you

`gen_secrets.sh` fills these; change them only when you rotate:

- A2A test fleet: `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY`,
  `A2A_API_KEY` (all `sk_a2a_<hex>`), and the fleet's Postgres password
  `A2A_FLEET_PG_PASSWORD`.
- Acceptance suite and RAGFlow tenants: `AM_RAGFLOW_SERVICE_PASSWORD`,
  `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`.
- RAGFlow stores: `RAGFLOW_SECRET_KEY`, `MYSQL_PASSWORD`, `MINIO_PASSWORD`,
  `ELASTIC_PASSWORD`, `OPENSEARCH_PASSWORD`, `REDIS_PASSWORD`.

## What is not in `secrets.env`: user sign-in

People's accounts, password hashes, `ams_` session tokens and `sk_am_` access keys live in
the `agents_memory` database schema. There is no outside sign-in provider to configure.
Operators create accounts with `am admin users create`; see
[Accounts](docs/usage/accounts.md).

Your personal access key is not a server setting either. Client scripts such as
`scripts/chat_with_agent.py` read it from `AGENTS_MEMORY_API_KEY`; prefer exporting it per
shell session over storing it in `secrets.env`.

## Rotating a secret

The step-by-step procedure is the
[secrets rotation runbook](docs/usage/operations.md#secrets-rotation-runbook). The key
guides under [`docs/usage/keys/`](docs/usage/keys/README.md) cover each provider key.

## Keeping secrets out of git

- `secrets.env`, `secrets.*.env` and `secrets.env.bak` are git-ignored. Only
  `secrets.env.example` is tracked. The rendered `ragflow/conf/local.service_conf.yaml` is
  git-ignored too.
- Every value in `secrets.env.example` is an obviously fake placeholder. The secret scanner
  must pass on tracked files:

  ```bash
  python scripts/security/scan_secrets.py --tracked --fail-on-defaults
  ```

  It exits `0` when clean. The local release gate (`bash scripts/gate_local.sh`) runs it as
  its `secrets` step.
- Treat any value that was ever committed, pasted or logged as compromised, and rotate it at
  the service that issued it.

## Known exposure: secrets in git history

The working tree is clean, but older commits still contain secrets that were removed later.
To see them, run:

```bash
python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults
```

It reports findings, including an OpenRouter key in three old files and valid JWTs in an
old plan document. The owner decided on 2026-09-04 to keep the history as it is, because
this is a private repository with one maintainer. The protection is key rotation, not
rewriting history. What remains:

1. **Rotate the exposed OpenRouter key at the provider.** This is required either way. Then
   update `RAGFLOW_LLM_API_KEY` in `secrets.env` on every machine.
2. **Scan history by hand.** There is no hosted CI, so run the `--refs HEAD` scan above
   yourself. Each release tag needs the rotation, or an owner waiver recorded in the issue,
   before it is cut (see the
   [release gate record](docs/plans/2026-11-17-github-refresh.md#release-gate-record)).
3. **Reopen the question before sharing.** If the repository ever gets more maintainers or
   goes public, decide again whether to scrub history first.

Until rotation is confirmed, treat every value in history as compromised and do not share
this repository outside the trusted circle. Details and the full scan breakdown:
[the git history issue](docs/issues/2026-09-04-git-history-secrets.md).

## The older `.env.a2a.example`

The repository still contains `.env.a2a.example`, the old template for the A2A test fleet's
keys. Nothing reads `.env.a2a` on its own any more; the fleet reads `secrets.env` through
`--env-file`. Use `secrets.env` for all new work.
