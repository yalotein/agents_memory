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

## Team-shared-memory live lead gates (M2/M3/M4)

Three standalone lead gates under `scripts/ci/` prove the team shared memory
milestones against the **live** stack (real Postgres store + real RAGFlow).
They are the CI-committed form of the ad-hoc gates the M2–M4 milestones were
accepted with; the stdio smoke (`scripts/ci/smoke_live_stdio.py`, two-key
section) remains the fourth, transport-level proof and is *driven* by the M4
gate.

| Gate | Proves |
|------|--------|
| `scripts/ci/gate_team_shared_reads.py` (M2) | Two-member shared reads: B recalls A's team investigation/provenance/memory under B's own team key; personal scope invisible from team scope (scoped + cross_scope); member `forget` of a teammate's row -> NOT_FOUND; owner override forget -> audited `memory_forgotten_owner_override` verb; team dataset `agent-memory::<team>` live in RAGFlow with projection to run=DONE; `forget`/`redact_quote` purge the semantic index; redacted quote suppressed for teammate reads; removed member -> NOT_FOUND. |
| `scripts/ci/gate_team_corpus.py` (M3) | `list_workspaces` roles per membership (owner/member), empty for outsiders, resolving under a team key; team corpus upload -> parse DONE -> cross-member search/list; foreign `dataset_id` -> NOT_FOUND from both a team key and an outsider key; CLI `--team <id>` keyring selection driving repo verbs live; removed member's corpus access dies with NOT_FOUND. |
| `scripts/ci/gate_four_surface_matrix.py` (M4) | The four-surface matrix: API (live HTTP `/provision-key` member-200 / non-member+unknown-team 404 / team-key 403, HTTP-minted key works end to end), MCP (the real stdio two-key smoke pass), CLI (`teams list`, `remember --team`, `recall --cross-scope --team`, personal-key isolation), Skill (SKILL.md documents the two-key pattern). |

Run each (from anywhere — the gates derive the repo root from their own path):

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=<token>   # mint per the bootstrap above, or keep it in secrets.env
.venv/bin/python scripts/ci/gate_team_shared_reads.py
.venv/bin/python scripts/ci/gate_team_corpus.py
.venv/bin/python scripts/ci/gate_four_surface_matrix.py
```

Requirements and SKIP semantics: every gate needs `AGENTS_MEMORY_DSN`
(seeding/cleanup seam) and `RAGFLOW_API_KEY` (the live index/corpus legs and
dataset cleanup), plus reachable loopback services — RAGFlow at
`RAGFLOW_BASE_URL` (default `http://127.0.0.1:9380`) and, for the M4 gate, a
free `:8009` (it launches the agent itself). When any requirement is missing
the gate prints one `SKIP: <reason>` line and exits 0 — CI without the live
stack stays green. Any failed check exits 1.

Residue convention: a green run leaves **zero residue**. Every gate wipes its
nonce-tenant fixtures in FK-safe order — projections first, then keys, then
the team glue (memberships -> membership_events -> the existence-tolerant
0007/0008 tables -> teams; the memberships DELETE fires the 0006 audit
trigger, so the events sweep must come after it) — and the run's RAGFlow
datasets are deleted via exact-name match. Each gate prints a
`<gate> RESIDUE: {json}` line either way, and its final check asserts the
counts are all zero. A final `GATE REPORT: {json}` line carries the full
per-check results for machine consumption.

## Real-user scenario acceptance gate

`scripts/ci/gate_real_user_scenarios.py` (kit: `scripts/ci/realuser/`) is the
M9 acceptance gate: real users minted only through the documented flows, real
stdlib-built `.docx`/`.pptx`/`.pdf` artifacts through the corpus, and all four
surfaces (HTTP `:8009`, MCP stdio, CLI, Claude-Code skill client) asserted per
scenario. Personas: `alex.dev.<nonce>` (developer), `maria.office.<nonce>`
(office), `wei.pharma.<nonce>` (pharma), and the two-real-user team share
`sam.lead.<nonce>` + `alex.dev.<nonce>`. Lead-verified 2026-09-29: **86/86
checks PASS, run twice live, residue 0 both runs** — evidence and recorded
observations in
[`../changelogs/2026-09-29-real-user-acceptance.md`](../changelogs/2026-09-29-real-user-acceptance.md);
plan + execution log in
[`../plans/2026-09-29-real-user-scenario-acceptance.md`](../plans/2026-09-29-real-user-scenario-acceptance.md).

Run it (from anywhere — the gate derives the repo root from its own path):

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=$(PGPASSWORD="$RAGFLOW_PG_PASSWORD" psql \
  -h "$RAGFLOW_PG_HOST" -p "$RAGFLOW_PG_PORT" -U "$RAGFLOW_PG_USER" \
  -d "$RAGFLOW_PG_DATABASE" -tA \
  -c "SELECT token FROM api_token ORDER BY create_time DESC LIMIT 1")
.venv/bin/python scripts/ci/gate_real_user_scenarios.py
```

Requirements and SKIP semantics: same as the lead gates above —
`AGENTS_MEMORY_DSN`, `RAGFLOW_API_KEY`, reachable RAGFlow at
`RAGFLOW_BASE_URL` (default `http://127.0.0.1:9380`), and a free `:8009` (the
runner launches the agent itself and terminates it in a `finally`). A missing
requirement prints one `SKIP: <reason>` line and exits 0; any failed check or
nonzero residue exits 1. Overrides for parallel runs: point
`AM_ORCHESTRATOR_URL` at the parallel HTTP service (full base URL, e.g.
`http://127.0.0.1:8010` — the gate reads this, **not** `AGENT_PORT`) and set
`RAGFLOW_BASE_URL` if the parallel stack uses a different RAGFlow. The residue
contract is identical (DB tables + `agent-memory::<tenant>` datasets via
exact-name delete), printed as `RESIDUE: {json}` with a zero assertion.

Hazard note for future corpus scenarios: with RAGFlow `one`-chunk datasets,
`search_documents` snippets carry only the chunk's first ~400 chars and vendored
deepdoc glues/drops spaces in PDF extraction — keep asserted phrases on one
source line near the top of the document, and keep PDF asserted phrases short
and space-tolerant. Also, `parse_document`'s own poll is bounded (~30s); poll
`list_documents` to a terminal `run` instead of expecting `parse_document` to
block (the scenario modules carry a working idiom).

## Team corpus retention live gate

`scripts/ci/gate_team_corpus_retention.py` proves that a team retention
policy now covers the **team corpus**, not just the `memories` projection:
an owner sets a 30-day window; the corpus document that outlives it is
REST-deleted from the team dataset BEFORE its audit event lands; one
`corpus_retention_purged` ledger event is appended per purged document
(idempotency key `retention:<dataset_id>:<document_id>`); the
`memory_retention_enforced` summary carries `corpus_purged` /
`corpus_failures`; the dataset itself always survives; a fresh document
survives a real-clock CLI enforce; a rerun is a no-op (no duplicate audit
events); and a team without a policy is a pure no-op that never even
enumerates the corpus. Lead-verified 2026-09-29: **25/25 checks ×2 live
runs, residue 0** (incl. `ragflow_datasets_left` 0). Design + TDD evidence:
[`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md).

Run it (same requirements as the other gates):

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=<token>   # mint per the bootstrap above, or keep it in secrets.env
.venv/bin/python scripts/ci/gate_team_corpus_retention.py
```

Since 0.1.3 the gate also needs the platform and the Web gateway running
(`GATEWAY_BASE_URL`, default `http://127.0.0.1:18081`): after the purge it
enters a workbench session with the owner's personal key and checks that the
team dataset listing no longer holds the purged document. This replaces the
old Workbench browser leg, whose tool console was removed.

SKIP semantics and the residue contract are identical to the gates above:
missing `AGENTS_MEMORY_DSN` / `RAGFLOW_API_KEY` / unreachable RAGFlow → one
`SKIP:` line, exit 0; any failed check or nonzero residue → exit 1.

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

The gates above launch the agent app on `:8009`, whose rate-limit middleware
(`extensions/custom_services/langchain_agent/rate_limit.py`) throttles per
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
