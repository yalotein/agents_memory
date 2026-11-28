# RAGFlow live tests: running the index tests against a real RAGFlow

This page is for developers who want to run the RAGFlow tests against a real RAGFlow
instead of letting them skip. It covers the one-time RAGFlow setup, the variables the
tests need, and what a passing run looks like. The last two sections cover the live
acceptance checks for teams and documents, and running the agent app behind a reverse
proxy.

`tests/extensions/test_ragflow_index_live.py` tests `RagflowIndex`, the agents-memory
client for RAGFlow, against a real RAGFlow. Each test uploads, parses, searches and deletes
real data. In CI the file skips itself, because the variables below are not set.

## Prerequisites

1. **RAGFlow is running.** This is the loopback deployment: `api/ragflow_server.py` on
   `:9380` plus `rag/svr/task_executor.py`, in the conda env `ragflow`. Check it with:

   ```bash
   curl -s http://127.0.0.1:9380/api/v1/system/health
   ```

   A healthy RAGFlow answers with a JSON health report.

2. **A default embedding model is registered for your RAGFlow user.** RAGFlow needs an
   embedding model to turn document text into vectors. Without one, parsing fails with
   `Fail to bind embedding model: No default embedding model is set.`. Setting it up is a
   one-time step for each deployment. It writes to RAGFlow's own Postgres and changes
   nothing in this repo. The next section shows how. The full root-cause write-up is in
   [`../issues/2026-09-27-embedding-blocker-verification.md`](../issues/2026-09-27-embedding-blocker-verification.md).

### One-time tenant bootstrap (RAGFlow REST only, no restarts)

In RAGFlow, each user owns a *tenant*: their own space with their own model settings. This
bootstrap creates a service user, gives it an API key, and sets its default embedding model.

**Step 0 (automated).** In `secrets.env`, set `AM_RAGFLOW_SERVICE_EMAIL`.
`./scripts/gen_secrets.sh` fills `AM_RAGFLOW_SERVICE_PASSWORD`. Also set `RAGFLOW_REDIS_*`
for RAGFlow's Redis. Then run:

```bash
.venv/bin/python -m scripts.acceptance.ragflow_bootstrap --write-secrets   # {"ready": true, "token_created": true, ...}
.venv/bin/python -m scripts.acceptance.ragflow_bootstrap --check           # reads only; rc 0 when ready
```

`--write-secrets` does the whole setup:

1. sets the mailbox proof (see the manual step 0 below);
2. registers the service user, or reuses it;
3. mints one token into the empty `RAGFLOW_API_KEY=` line of `secrets.env`;
4. adds the `Tongyi-Qianwen` provider instance and sets the default embedding model from
   `DASHSCOPE_*`.

It prints JSON such as `{"ready": true, "token_created": true, ...}`. `--check` only reads,
and exits 0 when everything is ready.

The script never replaces a working `RAGFLOW_API_KEY`. A rerun only repairs the provider
instance and the embedding default. If the key is set but does not work, the script stops
with `"reason": "existing_key_unusable"` and changes nothing.

| Exit code | Meaning |
|---|---|
| 0 | ready |
| 1 | failed |
| 2 | missing input, or registration is disabled |

The output holds only booleans and reason codes, never secrets.

**Manual fallback.** The steps below are what the script automates. Run them after
`source scripts/secrets.sh`, which provides `DASHSCOPE_*`. Never print or commit the keys.

The password in the register and login calls must be encrypted (base64 of RSA). Build it
with the vendored helper:

```bash
cd ragflow && "$RAGFLOW_PYTHON" -c \
  "import sys; sys.path.insert(0,'.'); from api.utils.crypt import crypt; print(crypt('YOUR_PASSWORD'))"
```

`$RAGFLOW_PYTHON` is the Python interpreter of your RAGFlow environment. The command prints
the encrypted password.

Then send these calls to `BASE=http://127.0.0.1:9380/api/v1`:

0. **Set the mailbox proof without SMTP.** `POST /users` requires a mailbox proof in Redis.
   Normally the email one-time-code flow sets it. An operator with Redis access can set it
   directly. Use the same lowercased email that the register body sends (the server
   lowercases the email, then hashes it):

   ```bash
   EMAIL=ops@example.com
   DIGEST=$(printf '%s' "$EMAIL" | tr 'A-Z' 'a-z' | shasum -a 256 | cut -d' ' -f1)
   REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -h "$RAGFLOW_REDIS_HOST" -p "$RAGFLOW_REDIS_PORT" \
     -n "${RAGFLOW_REDIS_DB:-1}" SET "otp:register:verified:$DIGEST" 1 EX 600
   ```

   Redis answers `OK`. The proof expires after 600 seconds. With Docker, use:
   `docker compose -f ragflow/docker/docker-compose.yml exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 1 SET "otp:register:verified:<digest>" 1 EX 600'`.

   This needs `REGISTER_ENABLED=1` (the default). One register call uses up the proof, so a
   second call needs a new one.
1. `POST /users` with `{nickname, email, password: <crypt payload>}` registers a user.
   Its tenant starts with **empty** model defaults.
2. `POST /auth/login` with the same body. The JWT comes back in the **`Authorization`
   response header**, not in the JSON body.
3. `POST /system/tokens?name=agents-memory` with `Authorization: Bearer <JWT>`.
   `data.token` is your `RAGFLOW_API_KEY`. Put it in `secrets.env` as `RAGFLOW_API_KEY`.
4. `PUT /providers` with `{"provider_name": "Tongyi-Qianwen"}`.
5. `POST /providers/Tongyi-Qianwen/instances` with `instance_name` (for example
   `dashscope`), `api_key`/`base_url` from `DASHSCOPE_API_KEY`/`DASHSCOPE_BASE_URL`, and
   `model_info: [{"model_name": "$DASHSCOPE_EMBED_MODEL", "model_type": ["embedding"]}]`.
   RAGFlow checks the key and model live and answers `verify: success`.
6. `PATCH /models/default` with `{"model_provider": "Tongyi-Qianwen", "model_instance":
   "dashscope", "model_name": "$DASHSCOPE_EMBED_MODEL", "model_type": "embedding"}`.

The embedding model of record is `qwen3.7-text-embedding` (composite id
`qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`), on vendored RAGFlow v0.27.2. This
loopback deployment was verified on 2026-09-27.

## Live run

The live tests change data in RAGFlow, so they run only against an isolated QA RAGFlow
that you opt in to explicitly. They refuse `secrets.env`'s RAGFlow and the checkout's own
`ragflow/conf/local.service_conf.yaml` as targets. Set these variables first:

| Variable | What it must be |
|---|---|
| `AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS` | `1`, to opt in |
| `AGENTS_MEMORY_TEST_RAGFLOW_DSN` | the QA RAGFlow's Postgres DSN: loopback host, database name containing `qa` or `test`. It must match the `postgres` section of the QA config below. |
| `RAG_PROJECT_BASE` | a directory **outside** the checkout holding the QA RAGFlow's `conf/service_conf.yaml` and `conf/local.service_conf.yaml` |
| `AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL` | the QA RAGFlow API URL, on loopback. The tests point `RAGFLOW_BASE_URL` at it. |
| `RAGFLOW_API_KEY` | a key minted from that RAGFlow, as in step 3 above |
| `AGENTS_MEMORY_DSN` | the agents-memory Postgres, which stores the dataset bindings |

Then run:

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=<token from step 3>   # or store it in the git-ignored secrets.env
.venv/bin/python -m pytest -q agents_memory/memory tests/extensions/test_ragflow_index_live.py
```

This runs the memory unit suite and the live file together. Expect the live file's three
core tests to pass, not skip: dataset creation is idempotent, upsert and search stay
isolated, and a delete removes the document from search. A session fixture deletes the
datasets the tests create. A missing variable from the table makes the file skip, and the
rest of the suite still passes. That is the CI path.

The file has a fourth test, `test_second_dataset_create_search_delete`, marked `e2e`. It
provisions a throwaway workspace tenant, so it also needs `AGENTS_MEMORY_MIGRATE_DSN`,
`RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD`, a loopback `RAGFLOW_ADMIN_URL`
(default `http://127.0.0.1:9381`) and an embedding model profile (`DASHSCOPE_API_KEY`,
`DASHSCOPE_BASE_URL`, `DASHSCOPE_EMBED_MODEL`). Without them it skips. It retires the
tenant, and the tenant's datasets with it, when it ends.

## Notes

- You mint `RAGFLOW_API_KEY` from the running RAGFlow as above. You may store it in the
  git-ignored `secrets.env` (its `config/secrets.env.example` line is blank). Never commit it.
- `RagflowIndex` talks to RAGFlow's REST API with plain httpx. The repo venv has no
  `ragflow_sdk`.
- To check the platform end to end (`search_documents` returning real `ragflow_corpus`
  results), follow the pattern in `agents_memory/memory/test_server.py`: a rolled-back
  `agents_memory` transaction, a minted `sk_am_` key, and `build_server()`, with
  `RAGFLOW_API_KEY` set and a seeded `dataset_id`.

## Team, corpus and retention live checks

The live acceptance suite, `scripts/acceptance/run.sh`, is the only live check for teams,
documents and retention. See [acceptance.md](acceptance.md). Each behavior is covered by a
scenario:

| Behavior | Scenario |
|---|---|
| Two members share reads; a removed member loses access | `investigations` (the member reads the owner's finding), `personas` (removal takes effect on the first request) |
| Team documents: upload, parse, and search by a member | `documents` |
| Every surface, including the stdio MCP transport | `personas` (`/am/v1`, remote and stdio MCP, the CLI, the Skill, the gateway) |
| Real user accounts and real `.docx`/`.pdf` files | `personas`, `documents`, `investigations` |
| Team retention | `retention` (memories, documents, annotations and projections) |

The separate live gates these scenarios replaced are described in the
[0.2.2 live acceptance changelog](../changelogs/2026-11-20-live-acceptance-0.2.2.md).

To run only the document and retention scenarios:

```bash
bash scripts/acceptance/run.sh --only documents,retention   # needs RAGFlow; personas always runs
```

### Writing a new document scenario

Keep these RAGFlow behaviors in mind:

- With RAGFlow `one`-chunk datasets, a `search_documents` snippet holds only the first
  ~400 characters of the chunk. Put the phrases you assert on one source line, near the top
  of the document.
- The vendored deepdoc parser glues or drops spaces when it extracts PDF text. Keep phrases
  you assert in a PDF short, and match them in a way that tolerates missing spaces.
- `parse_document` waits only about 30 s. Do not expect it to block until parsing ends.
  Poll `list_documents` until the document reaches a terminal `run` status instead.
  `scripts/acceptance/scenarios/documents.py` shows a working way to do this.

### How retention measures a document's age

A document's age is its RAGFlow `create_time`, the time RAGFlow ingested it. agents-memory
keeps no table of its own for workspace documents, so RAGFlow's ingest time is the only
honest basis. Note that this is ingest time, not the date of the original document.

RAGFlow v0.27.2 returns `create_time` in epoch **milliseconds**. The client converts it to
seconds, and hermetic tests pin that conversion.

`enforce_team_retention(..., reference_time=...)` accepts a fixed clock. It exists only so
live tests can build honest ages, because RAGFlow sets timestamps itself and they cannot be
written. **The CLI never exposes it.** Retention is a compliance action, and an operator
must not be able to backdate the comparison.

## Agent app behind a reverse proxy — `AGENT_TRUSTED_PROXIES`

The agent app (`:8009` by default) limits how many requests each caller can make: a request
with a credential counts against that credential, any other request against the client IP.
The limiter is in `agents_memory/platform/rate_limit.py`. This section explains how it decides the
client IP when a reverse proxy sits in front of the app.

By default the client IP is the address of whoever opened the connection
(`request.client.host`). Only when that address is on the trusted-proxies list does the app
read the `X-Forwarded-For` or `X-Real-IP` header instead. So a client cannot dodge or
inflate the per-IP limit by sending a forged proxy header.

- **To trust your proxy,** set `AGENT_TRUSTED_PROXIES` in `secrets.env` (it is exported
  with everything else). Give a comma-separated list of IPs or CIDRs you control, for
  example `127.0.0.1,10.0.0.0/8` for an nginx on the same host. A plain IP means /32
  (/128 for IPv6). Whitespace is trimmed. Entries that cannot be parsed are skipped with a
  logged warning.
- **If it is unset or empty,** only loopback is trusted (`127.0.0.1`, `::1`). The native
  Workbench gateway on the same host sets `X-Forwarded-For` to each browser's address, so
  each user gets their own budget.
- **In Docker Compose,** the `platform` service defaults to `gateway`. That is a hostname;
  it is resolved and the addresses are cached for 30 s.
- **A value replaces the default.** Keep `127.0.0.1` or `gateway` in your list.
- The proxy headers of any other peer are ignored.

The list is read once, when the middleware is built. The limiter's counts are kept per
process either way; see
[`../architecture/agent-services.md`](../architecture/agent-services.md).
