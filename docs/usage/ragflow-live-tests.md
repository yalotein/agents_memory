# RAGFlow live tests — running `test_ragflow_index_live.py` unskipped

`tests/extensions/test_ragflow_index_live.py` exercises `RagflowIndex` against a **real**
RAGFlow instance (upload → parse → search → delete). It self-skips when `RAGFLOW_API_KEY`
is absent (the CI behavior) — this is the recipe for a live, unskipped run.

## Prerequisites

1. RAGFlow live (the loopback deployment: `api/ragflow_server.py` on `:9380` plus
   `rag/svr/task_executor.py`, conda env `ragflow`). Check:
   `curl -s http://127.0.0.1:9380/api/v1/system/health`.
2. **The tenant embedding model must be registered** — parse fails at the bind step
   without it (`Fail to bind embedding model: No default embedding model is set.`).
   This is a one-time, deployment-local bootstrap (it writes to RAGFlow's own Postgres;
   nothing in the repo changes). Full root-cause write-up:
   [`../issues/2026-09-27-embedding-blocker-verification.md`](../issues/2026-09-27-embedding-blocker-verification.md).

### One-time tenant bootstrap (RAGFlow REST only, no restarts)

**Step 0 (automated).** Set `AM_RAGFLOW_SERVICE_EMAIL` in `secrets.env` (`./scripts/gen_secrets.sh`
fills `AM_RAGFLOW_SERVICE_PASSWORD`), set `RAGFLOW_REDIS_*` for RAGFlow's Redis, then:

```bash
.venv/bin/python -m scripts.acceptance.ragflow_bootstrap --write-secrets   # {"ready": true, "token_created": true, ...}
.venv/bin/python -m scripts.acceptance.ragflow_bootstrap --check           # reads only; rc 0 when ready
```

It sets the mailbox proof, registers (or reuses) the service user, mints one token into the
empty `RAGFLOW_API_KEY=` line, adds the `Tongyi-Qianwen` instance and sets the default
embedding from `DASHSCOPE_*`. A working `RAGFLOW_API_KEY` is never replaced: a rerun only
repairs the provider instance and the embedding default with it. A set key that fails stops
with `"reason": "existing_key_unusable"` and changes nothing. Exit codes: 0 ready, 1 failed,
2 missing input or registration disabled. Output is booleans and reason codes only.

**Manual fallback.** The recipe below is what the script automates. Run it with `source scripts/secrets.sh` (provides `DASHSCOPE_*`). Never print or commit
the keys. The password payload for register/login is base64(RSA) — build it with the
vendored helper:

```bash
cd ragflow && "$RAGFLOW_PYTHON" -c \
  "import sys; sys.path.insert(0,'.'); from api.utils.crypt import crypt; print(crypt('YOUR_PASSWORD'))"
```

`$RAGFLOW_PYTHON` is the interpreter of your RAGFlow environment.

Then, against `BASE=http://127.0.0.1:9380/api/v1`:

0. **Mailbox proof without SMTP.** `POST /users` requires a mailbox proof in Redis, normally
   set by the email OTP flow. An operator with Redis access can set it directly. Use the same
   lowercased email the register body sends (the server lowercases it, then hashes it):

   ```bash
   EMAIL=ops@example.com
   DIGEST=$(printf '%s' "$EMAIL" | tr 'A-Z' 'a-z' | shasum -a 256 | cut -d' ' -f1)
   REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -h "$RAGFLOW_REDIS_HOST" -p "$RAGFLOW_REDIS_PORT" \
     -n "${RAGFLOW_REDIS_DB:-1}" SET "otp:register:verified:$DIGEST" 1 EX 600
   ```

   Docker form:
   `docker compose -f ragflow/docker/docker-compose.yml exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 1 SET "otp:register:verified:<digest>" 1 EX 600'`.
   This needs `REGISTER_ENABLED=1` (the default). One register call consumes the proof, so a
   second call needs a new one. Step 3's token goes into `secrets.env` as `RAGFLOW_API_KEY`.
1. `POST /users` `{nickname, email, password: <crypt payload>}` — registers a user;
   the tenant is seeded with **empty** model defaults.
2. `POST /auth/login` same body → the JWT rides in the **`Authorization` response
   header** (not the JSON body).
3. `POST /system/tokens?name=agents-memory` with `Authorization: Bearer <JWT>` →
   `data.token` is your `RAGFLOW_API_KEY`.
4. `PUT /providers` `{"provider_name": "Tongyi-Qianwen"}`.
5. `POST /providers/Tongyi-Qianwen/instances` with `instance_name` (e.g. `dashscope`),
   `api_key`/`base_url` from `DASHSCOPE_API_KEY`/`DASHSCOPE_BASE_URL`, and
   `model_info: [{"model_name": "$DASHSCOPE_EMBED_MODEL", "model_type": ["embedding"]}]`.
   RAGFlow verifies the key+model live (`verify: success`).
6. `PATCH /models/default` `{"model_provider": "Tongyi-Qianwen", "model_instance":
   "dashscope", "model_name": "$DASHSCOPE_EMBED_MODEL", "model_type": "embedding"}`.

Embedding model of record: `qwen3.7-text-embedding`
(composite id `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`), RAGFlow vendored
v0.27.2, loopback deployment verified 2026-09-27.

## Live run

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=<token from step 3>   # or store it in the git-ignored secrets.env
.venv/bin/python -m pytest -q extensions/memory tests/extensions/test_ragflow_index_live.py
```

Expected: the live file reports **3 passed, unskipped** (idempotent ensure_dataset;
upsert/search isolation; delete removes from search), inside the ~218-test memory suite.
Datasets created by the tests are cleaned up by a session fixture. Without the key the
file self-skips (3 skipped) and the rest of the suite still passes — that is the CI path.

## Notes

- `RAGFLOW_API_KEY` is minted from the running RAGFlow as above and may be stored in the
  git-ignored `secrets.env` (its `secrets.env.example` line is blank); never commit it.
- `RagflowIndex` speaks the plain httpx REST path; the repo venv ships no `ragflow_sdk`.
- The platform seam check (`search_documents` returning real `ragflow_corpus` results) is
  exercised the same way as `extensions/memory/test_server.py` does it — a rolled-back
  `agents_memory` transaction, a minted `sk_am_` key, and `build_server()` — with
  `RAGFLOW_API_KEY` set and a seeded `dataset_id`.

## Team, corpus and retention live checks

The live acceptance suite, `scripts/acceptance/run.sh`, is the only live gate since 0.2.2
(see [acceptance.md](acceptance.md)). It replaced the team-shared-memory lead gates (M2, M3,
M4), the real-user scenario gate with its `scripts/ci` kit, the team corpus retention gate and
the stdio smoke. Each old proof now lives in a scenario:

| Old proof | Scenario |
|---|---|
| Two-member shared reads and the removed member (M2) | `investigations` (the member reads the owner's finding), `personas` (removal bites on the first request) |
| Team corpus upload, parse and member search (M3) | `documents` |
| Four-surface matrix, stdio MCP transport (M4) | `personas` (`/am/v1`, remote and stdio MCP, the CLI, the Skill, the gateway) |
| Real-user personas and real `.docx`/`.pdf` artifacts | `personas`, `documents`, `investigations` |
| Team corpus retention | `retention` (memories, documents, annotations and projections) |

```bash
bash scripts/acceptance/run.sh --only documents,retention   # needs RAGFlow; personas always runs
```

Hazard note for future corpus scenarios: with RAGFlow `one`-chunk datasets,
`search_documents` snippets carry only the chunk's first ~400 chars and vendored
deepdoc glues/drops spaces in PDF extraction — keep asserted phrases on one
source line near the top of the document, and keep PDF asserted phrases short
and space-tolerant. Also, `parse_document`'s own poll is bounded (~30s); poll
`list_documents` to a terminal `run` instead of expecting `parse_document` to
block (`scripts/acceptance/scenarios/documents.py` carries a working idiom).

**Retention age basis.** Corpus age is RAGFlow document `create_time` — the
wedge holds no corpus-document table, so RAGFlow's ingest timestamp is the
only truthful basis (caveat: ingest time, not source-document time). Live
note: v0.27.2 returns `create_time` in epoch **milliseconds**; the client
normalizes ms→s (pinned by hermetic tests). `enforce_team_retention(...,
reference_time=...)` is a deterministic-clock seam that exists solely so live
gates can construct honest ages (RAGFlow timestamps are server-set and not
writable); **the CLI never exposes it** — retention is a compliance verb and
an operator must not be able to backdate the comparison.

## Agent app behind a reverse proxy — `AGENT_TRUSTED_PROXIES`

The agent app (`:8009` by default) has a rate-limit middleware
(`extensions/custom_services/langchain_agent/rate_limit.py`) that throttles per
client IP. The client IP is the **transport peer** (`request.client.host`)
unless that peer is in the trusted-proxies allowlist — only a listed proxy's
`X-Forwarded-For` / `X-Real-IP` headers are honored. With an empty list any
forged header is ignored, so clients cannot escape (or inflate) the per-IP
limit by spoofing a proxy header.

- Set `AGENT_TRUSTED_PROXIES` in `secrets.env` (exported with everything else)
  to a comma-separated list of IPs/CIDRs you control — e.g. `127.0.0.1,10.0.0.0/8`
  for a loopback nginx. A plain IP means /32 (/128); whitespace is trimmed;
  unparsable entries are skipped with a logged warning.
- Unset or empty trusts **loopback only** (`127.0.0.1`, `::1`): the native Workbench
  gateway on the same host sets `X-Forwarded-For` to each browser's address, so
  users get separate budgets. The compose `platform` service defaults to
  `gateway` (a hostname, resolved and cached 30 s). Any other peer's proxy headers
  are ignored. A value replaces the default, so keep `127.0.0.1` or `gateway` in it.
- The list is read once when the middleware is constructed, and limiter state
  stays per-process regardless (see
  [`../architecture/agent-services.md`](../architecture/agent-services.md)).
