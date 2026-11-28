# Phase 10: Per-workspace RAGFlow tenants

**Release:** 0.3.0-rc1

**Goal:** Give every personal and team workspace its own RAGFlow tenant with a sealed API token, and route each gateway and platform request by workspace:
- vendored guards close the cross-tenant reads that RAGFlow itself leaves open
- a provisioner superuser on the loopback admin server creates tenants, mints tokens and retires them
- the platform sends document, annotation and agent-retrieval calls through the workspace token; memory projections stay on the service key
- the gateway forwards with the workspace token and reopens Agents, Memories and Files to members (owner decision 14)
- existing documents, chats, searches and annotations migrate resumably, with a write freeze per workspace
- the shared-tenant pin layer and the gateway's service key are then retired (ARCH-02)

**Why this order:** This is the highest-risk stream: vendored patches, a new admin credential and a re-embedding migration. It runs only after the P8 acceptance suite exists, and after P9 so annotation document ids are remapped once, against a viewer that already depends on them. P11 (several datasets) is native-only and builds on this token routing, and P12 (RLS) must cover `ragflow_tenants` and `ragflow_migration_items`, so P10 comes before both.

**Depends on phases:**
- Phase 0: P0-2 split the gateway into `gateway/{app,sessions,ownership,datasets,proxy,policy}.py` with `RouteRule`, `RULES`, `classify`, `api_path_for` and `ScopeResult`. P0-3 made routing deny-by-default, answers `PATCH /users/me` locally (language only), and exports `policy.DENIED_FAMILIES` (earlier edit). P0-4 added the per-scope `authorize_*` functions, the pins and the `PUT /datasets/{own}` strip. P0-6 filters Agents, Memories and Files out of the RAGFlow navbar when `appConf.workbenchUrl` is set.
- Phase 3: P3-2 created `scope_datasets(scope_id, purpose, dataset_id)` with `_resolve_dataset`, `bind_dataset` and the `{name, chunk_method, permission:'me'}` create body (earlier edit: no `embedding_model`). P3-3 created `move_projections`. P3-7 created `retention_documents.sweep_annotations(..., dataset_id)` (earlier edit). P3-8 created `retention_documents.purge_archived_team`.
- Phase 4: P4-2 created `error_catalog.py` (`CATALOG`, `WARNINGS`, `error_body`, `warning`). P4-4 fixed `list_workspaces` as `{workspaces: [{workspace_id, kind, name, role, dataset_id, is_default}]}`. P4-7 created `POST /am/v1/agent/messages`. P4-12 made RAGFlow MCP operator-only.
- Phase 5: P5-1 created `gateway_sessions` (0015) and `PgSessionStore`. P5-2 re-checks the directory through `GET /am/v1/workspaces` on every request and fixed the `IDENTITY_PATH_RE` injection allowlist. P5-4 created `screens/team.js`.
- Phase 6: P6-1 fixed the env vocabulary and `tests/test_compose_env.py`. P6-2 created the deploy preflight. P6-3 binds every vendored RAGFlow port to `RAGFLOW_BIND_HOST` (loopback) and created `tests/test_vendored_ragflow.py`. P6-5 requires a ledger row and a notice line for every vendored edit. P6-6 created the `retention` ops compose service. P6-8 added `log_decision`.
- Phase 7: P7-1 moved `ragflow_qa_support.py` to `tests/_support/` and added the 500-line guard.
- Phase 8: P8-1..P8-13 created `scripts/acceptance/` (run.sh, kit, stack, personas, surfaces, cleanup, 8 scenarios) and the two-pass release gate (owner decision 18). P8-2's `ragflow_bootstrap` holds the OTP-free registration helpers.
- Phase 9: P9-6 shipped viewer annotations (0.2.3); annotation rows carry the RAGFlow `dataset_id` and `document_id` that P10-9 remaps.

**Owner decisions:** 11 (tenancy costs; blocks P10-2..P10-13), 12 (provisioner superuser, key ring and salt; blocks P10-3, P10-5, P10-8), 13 (migration windows; blocks the P10-9 apply step and P10-12), 14 (reopen Agents, Memories and Files; blocks P10-8 policy rows and P10-13), 18 (two acceptance passes per tag).

**Exit check:**
```bash
# 1) unit and DB suites, no silent skips
$PYTEST extensions/memory/test_token_vault.py extensions/memory/test_migration_0016.py \
  extensions/memory/test_ragflow_admin.py extensions/memory/test_ragflow_models.py \
  extensions/memory/test_ragflow_tenants.py extensions/memory/test_server_corpus_tenants.py \
  extensions/memory/test_ragflow_migrate.py extensions/memory/test_ragflow_migrate_chats.py \
  tests/test_gateway_native.py tests/test_gateway_native_inventory.py tests/test_gateway_no_service_key.py \
  tests/test_vendored_ragflow.py tests/test_compose_env.py tests/test_migrate_packaging.py
#   N passed, 0 failed, 0 skipped
.venv/bin/ruff check .                                    # All checks passed!
env $DBENV $PY -m pytest -q -p no:cacheprovider -m "not e2e"   # 0 failed
bash scripts/ci/run_memory_gates.sh                       # exit 0
# 2) live component suites against :9380/:9381
env $DBENV $LIVE $PY -m pytest -q -m e2e tests/extensions/test_ragflow_cross_tenant_live.py \
  tests/extensions/test_ragflow_admin_live.py tests/extensions/test_ragflow_tenants_live.py \
  tests/extensions/test_ragflow_migrate_live.py           # all passed, 0 skipped
# 3) tenant state on every deployment
$PY -m extensions.memory.ragflow_tenants_cli status --json | jq '{legacy, failed, migrating}'
#   {"legacy": 0, "failed": 0, "migrating": 0}
# 4) admin server is loopback only; the gateway holds no service key
lsof -nP -iTCP:9381 -sTCP:LISTEN | awk 'NR>1{print $9}'  # 127.0.0.1:9381
docker compose -f docker-compose.platform.yml config | yq '.services.gateway.environment | has("RAGFLOW_API_KEY")'   # false
# 5) gateway on :18081, no sleeps; jarA = member of team A, jarB = member about to be removed
curl -s -b jarA -X POST http://127.0.0.1:18081/api/v1/system/tokens -o /dev/null -w '%{http_code}\n'   # 403
curl -s -b jarA -X POST http://127.0.0.1:18081/api/v1/datasets -H 'content-type: application/json' -d '{"name":"x"}' -o /dev/null -w '%{http_code}\n'   # 403
curl -s -b jarA http://127.0.0.1:18081/api/v1/agents | jq .code      # 0
curl -s -b jarA http://127.0.0.1:18081/api/v1/memories | jq .code    # 0
curl -s -b jarA http://127.0.0.1:18081/api/v1/files | jq .code       # 0
curl -s -X DELETE -H "Authorization: Bearer $OWNER_KEY" http://127.0.0.1:8009/am/v1/teams/$TEAM_A/members/$MEMBER_B -o /dev/null -w '%{http_code}\n'   # 204
curl -s -b jarB http://127.0.0.1:18081/api/v1/datasets -o /dev/null -w '%{http_code}\n'   # 403 (OUTSIDE_WORKSPACE)
curl -s -b jarB http://127.0.0.1:18081/api/v1/datasets -o /dev/null -w '%{http_code}\n'   # 401 (NO_SESSION)
# 6) release oracle, twice
bash scripts/acceptance/run.sh --fleet up --require all | tail -1
#   ACCEPTANCE PASS run=<id> scenarios=9/9 not_configured=0 ... residue=0 evidence=<path>   (run twice)
git tag --list v0.3.0-rc1                                 # v0.3.0-rc1
```

**Conventions used below**
- `$PY` is `.venv/bin/python`. Every command runs from the root of the execution worktree, which carries Phases 0-9. Never run them in `/Users/frankji/Projects/Yalotein/am-release`.
- `DBENV` is `AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1`; `PYTEST` is `env $DBENV $PY -m pytest -p no:cacheprovider -q`. Migrations are applied with `AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate`.
- `LIVE` is `AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS=1`. Live tests carry `pytestmark = [pytest.mark.e2e, pytest.mark.ragflow]` and call `disposable_ragflow_qa_target(monkeypatch=..., require_api=True)` from `tests/_support/ragflow_qa_support.py`.
- `$RAGFLOW_PYTHON` is the interpreter of the vendored RAGFlow environment (`docs/usage/ragflow-live-tests.md`).
- Local stack: the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing), RAGFlow native on :9380 with the admin server on :9381 (`cd ragflow && $RAGFLOW_PYTHON admin/server/admin_server.py`), platform on :8009, gateway on :18081. Live checks run `source scripts/secrets.sh` first and use only env vars and placeholders (`<personal-key>`, `$OWNER_KEY`, `<project-ref>`). Tokens, sealed values and the salt are never printed; record HTTP codes and counts only.
- RAGFlow is faked only by the recording `FakeHttpClient` from `extensions/memory/_ragflow_test_fake.py` (P3-1) or, in gateway and admin-client tests, by a recording `httpx.MockTransport`. Our own database is always the real QA Postgres.
- Every error is a catalog code raised as `MemoryError(code=...)`. Gateway errors on `/api` and `/v1` keep RAGFlow's `{code, message, data}` shape through `ragflow_error` (P0-3).
- Line numbers are from `0e8de3a` and are given only for vendored files, which Phases 0-9 did not move. Product code is named by module and symbol as Phases 0-9 left it.

## Tasks

### Task P10-1: Vendored cross-tenant guards and admin bind host
**Findings:** none of its own; this is the runtime half of SECU-04, whose row stays at P0-3   **Depends on:** P9-6, P6-3, P6-5; owner decisions 11 and 12

**Files:**
- Modify: `ragflow/agent/tools/retrieval.py:118-133` (the `get_by_id(nm_or_id)` fallback and the final `get_by_ids` load) and `:255-260` (`_retrieve_memory`)
- Modify: `ragflow/agent/component/message.py:600-606` (memory save)
- Modify: `ragflow/api/apps/restful_apis/document_api.py:1327` (`/thumbnails`) and `:1856-1860` (`/documents/images`)
- Modify: `ragflow/api/apps/restful_apis/chat_api.py:1194-1230` (`/chat/mindmap`, `/chat/recommendation`)
- Modify: `ragflow/admin/server/admin_server.py:84` (bind host)
- Modify: `ragflow/docker/docker-compose.yml` (the `environment:` list of both services that pass `--enable-adminserver`, at `:41` and `:111`, gains `- ADMIN_SVR_HOST=0.0.0.0`; see Deviations)
- Modify: `ragflow/UPSTREAM.md` (one row per file under the 2026-11 section, in this commit) and a `Modified by agents-memory; see ragflow/UPSTREAM.md` notice line in each code file
- Test: `tests/test_vendored_ragflow.py` (append); create `tests/extensions/test_ragflow_cross_tenant_live.py`

**Interfaces:**
- Consumes: P6-5 `NOTICE_MARK` and its ledger test; P6-3 `RAGFLOW_BIND_HOST`; P8-2 `scripts.acceptance.ragflow_bootstrap.{password_payload, otp_verified_key, redis_set, redis_del}` (signatures as P8-2 declares them) for throwaway registration; `disposable_ragflow_qa_target`; vendored `KnowledgebaseService.accessible(kb_id, user_id)`, `DocumentService.accessible(doc_id, user_id)` and `SearchService.query(**filters)`.
- Produces:
  - Vendored env `ADMIN_SVR_HOST` (default `127.0.0.1`; `0.0.0.0` only inside the RAGFlow container, whose host mapping is loopback-bound by P6-3).
  - RAGFlow behavior for a token of tenant B against tenant A's objects: agent Retrieval with `A_kb` raises "No dataset is selected."; Message memory saves skip A's memory ids; `/thumbnails?doc_ids=<A_doc>` returns `{}`; `/documents/images/<A_kb>-<key>` and `/documents/images/<A_folder>-<key>` return "Image not found."; `/chat/mindmap` with `kb_ids:[A_kb]` or `search_id:<A_search>` and `/chat/recommendation` with `search_id:<A_search>` return a non-zero `code`.

- [x] **Step 1: Write the failing test**
```python
# tests/test_vendored_ragflow.py (append)
def _src(rel):
    return (ROOT / "ragflow" / rel).read_text()


def test_agent_retrieval_checks_canvas_tenant():
    s = _src("agent/tools/retrieval.py")
    assert "KnowledgebaseService.accessible(kb.id, self._canvas._tenant_id)" in s
    assert "m.tenant_id == self._canvas._tenant_id" in s  # _retrieve_memory filter


def test_message_saves_only_own_memories():
    assert "m.tenant_id == self._canvas._tenant_id" in _src("agent/component/message.py")


def test_thumbnails_and_images_check_access():
    s = _src("api/apps/restful_apis/document_api.py")
    assert "DocumentService.accessible(doc_id, current_user.id)" in s
    assert "KnowledgebaseService.accessible(bkt, current_user.id)" in s


def test_mindmap_and_recommendation_check_access():
    s = _src("api/apps/restful_apis/chat_api.py")
    assert s.count("SearchService.query(tenant_id=current_user.id, id=search_id)") == 2
    assert "KnowledgebaseService.accessible(kb_id=kb_id, user_id=current_user.id)" in s
    assert 'gen_mindmap(req["question"], kb_ids, current_user.id, search_config)' in s


def test_admin_bind_host_from_env():
    s = _src("admin/server/admin_server.py")
    assert 'os.environ.get("ADMIN_SVR_HOST", "127.0.0.1")' in s and 'hostname="0.0.0.0"' not in s
    assert _src("docker/docker-compose.yml").count("ADMIN_SVR_HOST=0.0.0.0") == 2


# tests/extensions/test_ragflow_cross_tenant_live.py
# Module fixture two_tenants: registers am-xt-a-<nonce>/am-xt-b-<nonce>@agents-memory.invalid with the
# P8-2 helpers; A creates a dataset (doc with a thumbnail), a search and a Files folder; teardown deactivates
# and deletes both users through /api/v1/admin with RAGFLOW_PROVISIONER_EMAIL/PASSWORD (skip if unset).
def test_agent_retrieval_foreign_kb(
    two_tenants,
): ...  # B's canvas Retrieval dataset_ids=[A_kb] -> "No dataset is selected."
def test_images_foreign_dataset(
    two_tenants,
): ...  # B: GET /documents/images/<A_kb>-<thumb> -> message "Image not found."
def test_images_files_bucket(
    two_tenants,
): ...  # B: GET /documents/images/<A_folder>-<loc> -> "Image not found."
def test_thumbnails_foreign_doc(
    two_tenants,
): ...  # B: GET /thumbnails?doc_ids=<A_doc> -> data == {}
def test_mindmap_foreign_kb_and_search(
    two_tenants,
): ...  # B: POST /chat/mindmap {kb_ids:[A_kb]} and {search_id:A_search,kb_ids:[]} -> code != 0
def test_recommendation_foreign_search(
    two_tenants,
): ...  # B: POST /chat/recommendation {question, search_id:A_search} -> code != 0
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_vendored_ragflow.py -k "canvas_tenant or own_memories or check_access or bind_host"`. Expected: 5 `AssertionError`s (the strings are absent; `admin_server.py:84` still has `hostname="0.0.0.0"`).
- [x] **Step 3: Implement.** One minimal hunk per file, each with its notice line and ledger row:
  - `retrieval.py`: after the `get_by_id(nm_or_id)` fallback, a KB that fails `KnowledgebaseService.accessible(kb.id, self._canvas._tenant_id)` is skipped; `kbs` from `get_by_ids` is filtered the same way, so an all-foreign list reaches the existing "No dataset is selected." raise. `_retrieve_memory` keeps only `m.tenant_id == self._canvas._tenant_id`.
  - `message.py`: `memory_ids` passed to `queue_save_to_memory_task` are those of `MemoryService.get_by_ids(...)` with `m.tenant_id == self._canvas._tenant_id`; an empty list skips the save.
  - `document_api.py`: `/thumbnails` keeps only `doc_ids` that pass `DocumentService.accessible(doc_id, current_user.id)`; `/documents/images` returns the existing "Image not found." error unless `KnowledgebaseService.accessible(bkt, current_user.id)`, which also refuses Files-folder and sandbox buckets.
  - `chat_api.py`: in both handlers a non-empty `search_id` must match `SearchService.query(tenant_id=current_user.id, id=search_id)`, else the existing argument-error response; in `mindmap` every `kb_id` must pass `KnowledgebaseService.accessible(kb_id=kb_id, user_id=current_user.id)`, and `gen_mindmap` receives `current_user.id` as the tenant.
  - `admin_server.py`: `hostname=os.environ.get("ADMIN_SVR_HOST", "127.0.0.1")` (`os` is already imported at `:21`).
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `$PYTEST tests/test_vendored_ragflow.py` (the P6-5 notice and ledger tests included) and `cd ragflow && $RAGFLOW_PYTHON -m pytest test/unit_test -q -k "retrieval or document or chat or admin"`. Expected: `0 failed` in both.
- [x] **Step 5: Live check.** Restart native RAGFlow and its admin server with `ADMIN_SVR_HOST` unset. `lsof -nP -iTCP:9381 -sTCP:LISTEN | awk 'NR>1{print $9}'` prints `127.0.0.1:9381`. Then `env $DBENV $LIVE $PY -m pytest -q -m e2e tests/extensions/test_ragflow_cross_tenant_live.py` reports `6 passed`, and `curl -s -H "Authorization: Bearer $RAGFLOW_API_KEY" http://127.0.0.1:9380/api/v1/datasets?name=am-xt | jq '.data|length'` after teardown prints `0`.
- [x] **Step 6: Commit.** `git add ragflow/agent/tools/retrieval.py ragflow/agent/component/message.py ragflow/api/apps/restful_apis/document_api.py ragflow/api/apps/restful_apis/chat_api.py ragflow/admin/server/admin_server.py ragflow/docker/docker-compose.yml ragflow/UPSTREAM.md tests/test_vendored_ragflow.py tests/extensions/test_ragflow_cross_tenant_live.py && git commit -m "fix(ragflow): tenant-check agent kb/memory ids, thumbnails, images, mindmap; loopback admin bind host"`

### Task P10-2: Migration 0016 ragflow_tenants, rollback file and token vault
**Findings:** none (storage for ARCH-02)   **Depends on:** P3-2, P3-8, P5-1; owner decisions 11 and 12

**Files:**
- Create: `extensions/memory/migrations/0016_ragflow_tenants.sql`
- Create: `extensions/memory/migrations/rollback/0016_ragflow_tenants.down.sql`
- Modify: `extensions/memory/migrations/README.md` (row `| [0016_ragflow_tenants.sql](0016_ragflow_tenants.sql) | Per-workspace RAGFlow tenant state and sealed tokens; migration items. Rollback: rollback/0016_ragflow_tenants.down.sql (refuses while any token is sealed) |`)
- Create: `extensions/memory/token_vault.py`
- Modify: `scripts/gen_secrets.sh` (generate `AM_RAGFLOW_TOKEN_KEYS` and `AM_RAGFLOW_TENANT_SALT` when absent; never overwrite)
- Modify: `secrets.env.example` (both names under the `### PLATFORM COMPOSE` block, with the never-rotate note on the salt)
- Test: create `extensions/memory/test_token_vault.py`, `extensions/memory/test_migration_0016.py`; modify `tests/test_migrate_packaging.py`, `tests/test_compose_env.py`

**Interfaces:**
- Consumes: `cryptography` (declared directly by P5-1); `migrate._discover` (top-level `*.sql` only); the P3-2 earlier edit that ships `migrations/rollback/*.down.sql` as package data; fixtures `conn` (app role, rolled back) and `migrate_conn` from the memory test recipe.
- Produces:
  - Env `AM_RAGFLOW_TOKEN_KEYS="k1:<b64 32 bytes>[,k0:<b64 32 bytes>]"` (the first key seals; the others only open) and `AM_RAGFLOW_TENANT_SALT=<b64 32 bytes>` (platform only; never rotated, because tenant emails derive from it).
  - `token_vault.parse_key_ring(value: str) -> tuple[dict[str, bytes], str]`: returns `(keys, active_kid)`; `ValueError` unless every key decodes to 32 bytes and kids are unique and match `^[a-z0-9]{1,8}$`.
  - `class TokenVault`: `__init__(self, keys: Mapping[str, bytes], active: str)`; `classmethod from_env(cls, env: Mapping[str, str] = os.environ) -> TokenVault | None` (None when the variable is unset); `seal(self, scope_id: str, token: str) -> str` returning `"<kid>:<b64(nonce||ciphertext)>"` with AES-GCM, a 12-byte random nonce and `scope_id` as AAD; `open(self, scope_id: str, sealed: str) -> str` raising `ValueError` on an unknown kid, a wrong scope or tampering; `needs_rekey(self, sealed: str) -> bool`.
  - Tables `agents_memory.ragflow_tenants` and `agents_memory.ragflow_migration_items` (DDL below). `am_app` keeps SELECT, INSERT and UPDATE on `ragflow_tenants` but not DELETE.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_token_vault.py
K1, K0 = os.urandom(32), os.urandom(32)


def test_round_trip_binds_scope():
    v = TokenVault({"k1": K1}, "k1")
    s = v.seal("team_a", "ragflow-tok")
    assert s.startswith("k1:") and "ragflow-tok" not in s and v.open("team_a", s) == "ragflow-tok"
    with pytest.raises(ValueError):
        v.open("team_b", s)


def test_tamper_and_unknown_kid_raise():
    v = TokenVault({"k1": K1}, "k1")
    kid, body = v.seal("u_a", "t").split(":", 1)
    for bad in (f"k1:{body[:-4]}AAAA", f"k9:{body}"):
        with pytest.raises(ValueError):
            v.open("u_a", bad)


def test_old_key_opens_and_needs_rekey():
    old = TokenVault({"k0": K0}, "k0").seal("u_a", "t")
    v = TokenVault({"k1": K1, "k0": K0}, "k1")
    assert (
        v.open("u_a", old) == "t" and v.needs_rekey(old) and not v.needs_rekey(v.seal("u_a", "t"))
    )


def test_from_env(monkeypatch):
    monkeypatch.delenv("AM_RAGFLOW_TOKEN_KEYS", raising=False)
    assert TokenVault.from_env() is None
    with pytest.raises(ValueError):
        parse_key_ring("k1:" + base64.b64encode(os.urandom(16)).decode())
    keys, active = parse_key_ring(f"k1:{b64(K1)},k0:{b64(K0)}")
    assert active == "k1" and set(keys) == {"k1", "k0"}


# extensions/memory/test_migration_0016.py
def test_status_and_email_checks(
    conn,
): ...  # status 'live' -> IntegrityError; ragflow_email 'x@y.z' -> IntegrityError
def test_items_accept_deleted_status(conn): ...  # kind 'document', status 'deleted' inserts
def test_am_app_cannot_delete_tenants(conn):
    _insert_tenant(conn, "u_del")
    with pytest.raises(sa.exc.ProgrammingError, match="permission denied"):
        conn.execute(sa.text("DELETE FROM agents_memory.ragflow_tenants WHERE scope_id='u_del'"))


def test_reapply_is_noop(migrate_conn): ...  # exec_driver_sql(0016 text) twice
def test_down_refuses_with_tokens(migrate_conn):
    _insert_tenant(migrate_conn, "u_tok", status="ready", token_sealed="k1:x")
    with pytest.raises(sa.exc.DBAPIError, match="0016 rollback refused"):
        migrate_conn.exec_driver_sql(DOWN)


def test_down_drops_when_clean(
    migrate_conn,
): ...  # no tokens: both tables and the schema_migrations row are gone (transaction rolled back after)
# tests/test_migrate_packaging.py
def test_0016_contiguous_with_shipped_rollback():
    assert [r.name for r in migrate._discover()][-1] == "0016_ragflow_tenants.sql"
    assert (MIGRATIONS / "rollback" / "0016_ragflow_tenants.down.sql").is_file()


# tests/test_compose_env.py
def test_tenancy_secrets_are_templated_and_generated(): ...  # both names in secrets.env.example and in gen_secrets.sh
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_token_vault.py extensions/memory/test_migration_0016.py tests/test_migrate_packaging.py tests/test_compose_env.py -k "vault or round_trip or tamper or rekey or from_env or 0015 or tenants or status or items or reapply or down or tenancy"`. Expected: `ModuleNotFoundError: extensions.memory.token_vault`, `FileNotFoundError` for `0016_ragflow_tenants.sql`, and `AssertionError` in the packaging and compose tests.
- [x] **Step 3: Implement.** Migration (the DDL is the contract):
  ```sql
  CREATE TABLE IF NOT EXISTS agents_memory.ragflow_tenants (
      scope_id          text PRIMARY KEY CHECK (length(scope_id) BETWEEN 1 AND 300),
      ragflow_email     text NOT NULL UNIQUE CHECK (ragflow_email ~ '^am-[0-9a-f]{32}@agents-memory\.invalid$'),
      ragflow_user_id   text UNIQUE,
      token_sealed      text,                         -- '<kid>:<b64(nonce||ct)>', AAD = scope_id
      model_profile_sha text,
      status            text NOT NULL DEFAULT 'pending'
          CHECK (status IN ('pending','ready','migrating','active','retiring','retired','failed')),
      last_error        text CHECK (length(last_error) <= 2000),
      attempts          integer NOT NULL DEFAULT 0,
      status_changed_at timestamptz NOT NULL DEFAULT now(),
      created_at        timestamptz NOT NULL DEFAULT now()
  );
  CREATE INDEX IF NOT EXISTS ragflow_tenants_status_idx ON agents_memory.ragflow_tenants (status, status_changed_at);
  CREATE TABLE IF NOT EXISTS agents_memory.ragflow_migration_items (
      scope_id   text NOT NULL,
      kind       text NOT NULL CHECK (kind IN ('dataset','document','chat','search','chat_history')),
      source_id  text NOT NULL,
      target_id  text,
      pass       smallint NOT NULL DEFAULT 1 CHECK (pass IN (1,2)),
      status     text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','copied','skipped','failed','deleted')),
      detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (scope_id, kind, source_id)
  );
  -- Default privileges grant am_app full DML (0001); tenant rows are retired, never deleted by the app.
  REVOKE DELETE ON agents_memory.ragflow_tenants FROM am_app;
  ```
  The down file runs a `DO` block that raises `'0016 rollback refused: retire every tenant first'` when any row has `token_sealed IS NOT NULL OR status IN ('migrating','active')`, then drops `ragflow_migration_items` and `ragflow_tenants` and deletes the `0016_ragflow_tenants.sql` row from `schema_migrations`. The vault uses `cryptography.hazmat.primitives.ciphers.aead.AESGCM`; it never logs a token or a key. `gen_secrets.sh` writes `AM_RAGFLOW_TOKEN_KEYS=k1:$(openssl rand -base64 32)` and `AM_RAGFLOW_TENANT_SALT=$(openssl rand -base64 32)` only when the names are absent or empty.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command, then `$PYTEST tests/test_migrate_packaging.py tests/test_compose_env.py` and `bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`, gates exit 0, and the contiguity check accepts 0011-0015.
- [x] **Step 5: Live check.** `AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate --status | tail -1` prints `[applied] 0016_ragflow_tenants.sql`. On a scratch copy, `./scripts/gen_secrets.sh` then `grep -c '^AM_RAGFLOW_\(TOKEN_KEYS\|TENANT_SALT\)=.\+' secrets.env` prints `2`; a second run leaves both values unchanged (`sha256sum` of the two lines matches).
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0016_ragflow_tenants.sql extensions/memory/migrations/rollback/0016_ragflow_tenants.down.sql extensions/memory/migrations/README.md extensions/memory/token_vault.py extensions/memory/test_token_vault.py extensions/memory/test_migration_0016.py tests/test_migrate_packaging.py scripts/gen_secrets.sh secrets.env.example tests/test_compose_env.py && git commit -m "feat(memory): ragflow_tenants schema with guarded rollback; AES-GCM token vault"`

### Task P10-3: RAGFlow admin client on the provisioner superuser
**Findings:** none   **Depends on:** P10-1, P6-4; owner decision 12

**Files:**
- Create: `extensions/memory/ragflow_admin.py`
- Modify: `secrets.env.example` (`RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD`, `RAGFLOW_ADMIN_URL` with the host default `http://127.0.0.1:9381`)
- Modify: `docs/usage/operations.md` (new section "RAGFlow provisioner": create the dedicated superuser once with the vendored admin CLI, never reuse the bootstrap admin, store both values in `secrets.env`; the admin server listens on loopback only)
- Modify: `docs/usage/platform-deployment.md` (the admin server is required from 0.3.0; `RAGFLOW_ADMIN_URL` is `http://host.docker.internal:9381` inside compose; on a Linux docker host set `ADMIN_SVR_HOST` to the docker bridge address)
- Test: create `extensions/memory/test_ragflow_admin.py`, `tests/extensions/test_ragflow_admin_live.py`; modify `tests/test_compose_env.py`

**Interfaces:**
- Consumes: RAGFlow admin routes under `/api/v1/admin` (`POST /login`, `POST /users`, `GET /users/<email>`, `PUT /users/<email>/activate {activate_status: "on"|"off"}`, `DELETE /users/<email>`, `GET|POST /users/<email>/keys`, `DELETE /users/<email>/keys/<token>`) and the API route `GET /api/v1/auth/public-key`; `RAGFLOW_BASE_URL`.
- Produces:
  - `class RagflowAdminError(RuntimeError)` with attribute `status: int` (HTTP status, or 0 for a transport failure).
  - `def encrypt_password(public_key_pem: str, password: str) -> str`: `base64(RSA_PKCS1v15(base64(password)))`, the payload RAGFlow's `decrypt` expects.
  - `class RagflowAdmin`: `__init__(self, admin_url: str, api_url: str, email: str, password: str, *, transport: httpx.BaseTransport | None = None)`; `classmethod from_env(cls) -> RagflowAdmin | None`; `ensure_user(self, email: str, password: str) -> str` (returns the RAGFlow user id; a 409 "already exists" reads `GET /users/<email>`); `list_keys(self, email: str) -> list[str]`; `mint_key(self, email: str) -> str` (returns `token` only; the `beta` value is discarded and never logged); `delete_key(self, email: str, token: str) -> None`; `deactivate(self, email: str) -> None`; `delete_user(self, email: str) -> None` (deactivates first).
  - The admin JWT from the login response's `Authorization` header is reused; a 401 triggers exactly one re-login, because every admin login rotates the provisioner's own `access_token`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_ragflow_admin.py (recording httpx.MockTransport + a test RSA key pair)
def test_from_env_requires_provisioner(monkeypatch):
    monkeypatch.setenv("RAGFLOW_ADMIN_URL", "http://admin.test")
    monkeypatch.delenv("RAGFLOW_PROVISIONER_EMAIL", raising=False)
    assert RagflowAdmin.from_env() is None  # never falls back to the bootstrap admin


def test_login_once_encrypted_and_reused(rec):
    a = rec.admin()
    a.ensure_user("am-" + "a" * 32 + "@agents-memory.invalid", "pw")
    assert (
        rec.count("GET", "/api/v1/auth/public-key") == 1
        and rec.count("POST", "/api/v1/admin/login") == 1
    )
    assert rec.private_decrypt(
        rec.body("POST", "/api/v1/admin/login")["password"]
    ) == base64.b64encode(b"prov-pw")
    assert rec.last("POST", "/api/v1/admin/users").headers["authorization"] == rec.login_jwt


def test_relogin_once_on_401(
    rec,
): ...  # first /users call 401, second 200 -> 2 logins; two 401s -> RagflowAdminError(status=401)
def test_ensure_user_existing_returns_id(
    rec,
): ...  # POST /users -> 409 "already exists"; GET /users/<email> -> id "rf-1"
def test_mint_key_returns_token_only(rec, caplog):
    assert rec.admin().mint_key(E) == "ragflow-tok" and "beta-secret" not in caplog.text


def test_delete_user_deactivates_first(rec):
    rec.admin().delete_user(E)
    assert rec.methods_paths()[-2:] == [
        ("PUT", f"/api/v1/admin/users/{E}/activate"),
        ("DELETE", f"/api/v1/admin/users/{E}"),
    ]


def test_server_error_raises_with_status(
    rec,
): ...  # 503 -> RagflowAdminError(status=503); ConnectError -> status 0
# tests/extensions/test_ragflow_admin_live.py
def test_provision_mint_and_delete(
    live_admin,
): ...  # ensure_user twice -> same id; mint_key works on GET /api/v1/datasets; delete_key -> 401; delete_user -> GET /users/<email> 404
def test_operator_admin_session_survives(
    live_admin,
): ...  # an admin-UI JWT for the bootstrap admin still answers GET /api/v1/admin/users after 3 provisioner logins
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_ragflow_admin.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.ragflow_admin'`.
- [x] **Step 3: Implement.** `RagflowAdmin` holds one `httpx.Client(timeout=15)` per instance. `_request(method, path, **kw)` adds the cached JWT, logs in on first use, re-logs in once on 401, and maps a non-2xx status or a body `code != 0` to `RagflowAdminError(status)`; messages carry the status and path only. `from_env` reads `RAGFLOW_ADMIN_URL` (default `http://127.0.0.1:9381`), `RAGFLOW_BASE_URL`, `RAGFLOW_PROVISIONER_EMAIL` and `RAGFLOW_PROVISIONER_PASSWORD`, and returns None when either provisioner value is empty.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_ragflow_admin.py tests/test_compose_env.py`. Expected: `0 failed`. `wc -l extensions/memory/ragflow_admin.py` is under 250.
- [x] **Step 5: Live check.** Create the provisioner once per `docs/usage/operations.md` (owner decision 12), then `env $DBENV $LIVE $PY -m pytest -q -m e2e tests/extensions/test_ragflow_admin_live.py`. Expected: `2 passed`. Also re-run `tests/extensions/test_ragflow_cross_tenant_live.py`, whose teardown uses the same provisioner: `6 passed`.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_admin.py extensions/memory/test_ragflow_admin.py tests/extensions/test_ragflow_admin_live.py secrets.env.example tests/test_compose_env.py docs/usage/operations.md docs/usage/platform-deployment.md && git commit -m "feat(memory): RAGFlow admin client on a dedicated provisioner superuser"`

### Task P10-4: Per-tenant model profile
**Findings:** none   **Depends on:** P10-3, P6-1, P4-2; owner decision 11

**Files:**
- Create: `extensions/memory/ragflow_models.py`
- Modify: `extensions/memory/error_catalog.py` (row `MODEL_UNAVAILABLE`)
- Test: create `extensions/memory/test_ragflow_models.py`; `tests/test_error_catalog.py` keeps passing (EN/ZH completeness)

**Interfaces:**
- Consumes: the P6-1 model variables (`RAGFLOW_EMBED_PROVIDER`, `DASHSCOPE_API_KEY`, `DASHSCOPE_BASE_URL`, `DASHSCOPE_EMBED_MODEL`, `RAGFLOW_LLM_FACTORY`, `RAGFLOW_LLM_API_KEY`, `RAGFLOW_LLM_BASE_URL`, `OPENROUTER_CHAT_MODEL`); the tenant REST recipe of `ragflow/UPSTREAM.md` "Tenant bootstrap" steps 4-6 (`PUT /providers`, `POST /providers/<provider>/instances`, `PATCH /models/default`); `MemoryError`.
- Produces:
  - `@dataclass(frozen=True) class ModelProfile: embedding: dict[str, str]; chat: dict[str, str] | None`. Each dict holds `provider, instance, base_url, api_key, model`.
  - `def model_profile_from_env(env: Mapping[str, str] = os.environ) -> ModelProfile | None` (None when no embedding model is configured).
  - `def profile_sha(profile: ModelProfile) -> str`: sha256 hex over the profile with every `api_key` replaced by its own sha256, so the stored value reveals no key.
  - `def apply_model_profile(client: httpx.Client, profile: ModelProfile | None) -> str`: applies the embedding default and, when set, the chat default with the tenant's own token client, and returns `profile_sha(profile)`. It raises `MemoryError(code="MODEL_UNAVAILABLE", details={"reason": r})` with `r` in `not_configured` (profile None), `provider_rejected` (RAGFlow `code != 0` on the instance or default call) or `ragflow_unavailable` (transport error or HTTP 5xx).
  - Catalog row: `MODEL_UNAVAILABLE | 503 | 4 | The model service is unavailable. | 模型服务暂不可用。 | See details.reason; ask the operator to check the model settings. | 请查看 details.reason；请运维人员检查模型配置。`
  - New tenants get their embedding model from this profile; the P3-2 dataset create body carries no `embedding_model`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_ragflow_models.py (FakeHttpClient as the tenant client)
def test_profile_from_env_and_sha_hides_keys(monkeypatch):
    _env(monkeypatch, DASHSCOPE_API_KEY="sk-1")
    p = model_profile_from_env()
    assert p.embedding["model"] == "qwen3.7-text-embedding" and "sk-1" not in profile_sha(p)
    _env(monkeypatch, DASHSCOPE_API_KEY="sk-2")
    assert profile_sha(model_profile_from_env()) != profile_sha(p)


def test_apply_sends_recipe_in_order():
    fake = _ok_fake()
    sha = apply_model_profile(fake, PROFILE)
    assert [(m, p) for m, p, _ in fake.calls] == [
        ("PUT", "/providers"),
        ("POST", "/providers/Tongyi-Qianwen/instances"),
        ("PATCH", "/models/default"),
        ("PUT", "/providers"),
        ("POST", f"/providers/{CHAT_PROVIDER}/instances"),
        ("PATCH", "/models/default"),
    ]
    assert sha == profile_sha(PROFILE)


def test_not_configured():
    with pytest.raises(MemoryError) as e:
        apply_model_profile(FakeHttpClient(), None)
    assert e.value.code == "MODEL_UNAVAILABLE" and e.value.details["reason"] == "not_configured"


def test_provider_rejected_and_unavailable(): ...  # code 101 -> provider_rejected; FakeResponse({}, 502) -> ragflow_unavailable
def test_catalog_row():
    assert (
        CATALOG["MODEL_UNAVAILABLE"]["http"] == 503
        and CATALOG["MODEL_UNAVAILABLE"]["exit"] == 4
        and CATALOG["MODEL_UNAVAILABLE"]["zh"]
    )
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_ragflow_models.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.ragflow_models'`.
- [x] **Step 3: Implement.** `apply_model_profile(client, profile) -> str`: for each configured type, `PUT /providers {provider_name}`, `POST /providers/<provider>/instances {instance_name, api_key, base_url, model_info: [{model_name, model_type: [<type>]}]}` and `PATCH /models/default {model_provider, model_instance, model_name, model_type}`, as recorded in `ragflow/UPSTREAM.md`. An "instance already exists" answer counts as success, so re-applying on drift is idempotent. Add the catalog row; errors log the reason only.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_ragflow_models.py tests/test_error_catalog.py`. Expected: `0 failed`.
- [x] **Step 5: Live check.** Part of P10-5's live suite: a freshly provisioned tenant's `GET /api/v1/models/default` (with its token, value never printed) reports the configured embedding model, and a parse of one document in that tenant reaches `run == "DONE"`.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_models.py extensions/memory/error_catalog.py extensions/memory/test_ragflow_models.py && git commit -m "feat(memory): apply the operator model profile to each RAGFlow tenant"`

### Task P10-5: Tenant lifecycle, reconciler and operator CLI
**Findings:** none   **Depends on:** P10-2, P10-3, P10-4, P3-8, P6-6; owner decisions 11 and 12

**Files:**
- Create: `extensions/memory/ragflow_tenants.py`
- Create: `extensions/memory/ragflow_tenants_cli.py` (`python -m extensions.memory.ragflow_tenants_cli`)
- Modify: `extensions/memory/retention_documents.py` (`purge_archived_team` calls `on_purge(team)` after its rows are purged, when the index carries tenants)
- Modify: `docker-compose.platform.yml`:
  - new service `ragflow-tenants` following the P6-6 `retention` pattern (same build, `profiles: ["ops"]`, `command: ["python", "-m", "extensions.memory.ragflow_tenants_cli", "reconcile"]`, `AGENTS_MEMORY_DSN` as am_app until P12-5, `extra_hosts`, `depends_on: migrate`, `restart: "no"`)
  - platform and `ragflow-tenants` gain `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD` and `RAGFLOW_ADMIN_URL: ${AM_PLATFORM_RAGFLOW_ADMIN_URL:-http://host.docker.internal:9381}`; the gateway gains `AM_RAGFLOW_TOKEN_KEYS` only (used from P10-8)
- Modify: `docs/usage/operations.md` (section "RAGFlow tenants": statuses, `status`, `reconcile` cron line, `rotate-token`, `rekey`, `retire`, and the printed index-drop step)
- Test: create `extensions/memory/test_ragflow_tenants.py`, `tests/extensions/test_ragflow_tenants_live.py`; modify `tests/test_compose_env.py`

**Interfaces:**
- Consumes: `TokenVault` (P10-2); `RagflowAdmin`, `RagflowAdminError` (P10-3); `model_profile_from_env`, `apply_model_profile` (P10-4); `MemoryRepo._connect/_begin` and `bound_dataset_id` (P3-2); `retention_documents.purge_archived_team` (P3-8); `FakeHttpClient` (P3-1).
- Produces:
  - `def tenant_email(scope_id: str, salt: bytes) -> str`: `am-<hex(HMAC_SHA256(salt, scope_id))[:32]>@agents-memory.invalid`.
  - `@dataclass(frozen=True) class TenantRow: scope_id: str; status: str; ragflow_email: str; ragflow_user_id: str | None; token_sealed: str | None; model_profile_sha: str | None; attempts: int; last_error: str | None`
  - `@contextmanager def scope_lock(store, scope_id: str) -> Iterator[bool]`: `pg_try_advisory_lock(hashtextextended('am.ragflow_tenant:' || scope_id, 0))` on a dedicated connection, unlocked in `finally`; yields whether the lock was taken.
  - `class RagflowTenants`:
    - `__init__(self, store, *, admin: RagflowAdmin | None, vault: TokenVault, salt: bytes, api_url: str, profile: ModelProfile | None)` and `classmethod from_env(cls, store) -> RagflowTenants | None` (None unless the key ring and the salt are set).
    - `status_of(self, scope_id: str) -> TenantRow | None`: one primary-key select, never cached.
    - `token_for(self, scope_id: str, *, states: frozenset[str] = frozenset({"active"})) -> str | None`: opens `token_sealed` only for a row in `states`; decrypted tokens are cached in a 256-entry dict keyed by `sha256(token_sealed)`.
    - `request_tenant(self, scope_id: str) -> TenantRow`: inserts a `pending` row if absent, then makes one `ensure_tenant(scope_id, activate=True)` attempt; a busy lock or an admin failure returns the current row without raising.
    - `ensure_tenant(self, scope_id: str, *, activate: bool) -> TenantRow`
    - `on_purge(self, scope_id: str) -> None`: any status to `retiring`, deleting every key at once.
    - `retire(self, scope_id: str, *, delete_user: bool) -> dict`: `{"keys_deleted": int, "user_deleted": bool, "index_drop": "curl -X DELETE \"$ES_URL/ragflow_<ragflow_user_id>\""}`.
    - `rotate_token(self, scope_id: str, *, grace_s: int = 60) -> None`, `rekey(self) -> int`, `reconcile(self, *, limit: int = 50) -> dict[str, int]`.
  - CLI: `ragflow_tenants_cli {status [--json] | reconcile [--limit N] | rotate-token (--scope S | --all) [--grace 60] | rekey | retire --scope S [--delete-user]}`. Exit codes: 0 ok, 1 a scope failed, 2 usage, 4 the admin server or RAGFlow is unavailable. P10-9 and P10-10 add the migration subcommands.

Status machine (binding):

| From | Event | To |
|---|---|---|
| none | `request_tenant` | `pending` |
| `pending`, `failed` | `ensure_tenant` succeeds, no legacy `(ws,'documents')` row, `activate=True` | `active` |
| `pending`, `failed` | `ensure_tenant` succeeds, legacy row exists | `ready` |
| `ready` | migration freeze (P10-9) | `migrating` |
| `migrating` | cutover (P10-9) / rollback (P10-9) | `active` / `ready` |
| any but `retired` | `on_purge` (team purge, or operator `retire`) | `retiring` (keys deleted) |
| `retiring` | `retire(delete_user=True)` | `retired` |
| `pending`, `ready`, `active` | any provisioning error | `failed` (`attempts + 1`, `last_error` = exception type name) |

`ensure_tenant` runs under `scope_lock`: `admin.ensure_user(email, <random 32-byte password, discarded>)`, `admin.mint_key` when `token_sealed` is null, `vault.seal`, `apply_model_profile` with a client on that token, then the status row update in one statement. `retire` deletes every key, creates an empty dataset through the token if the tenant has none (so RAGFlow's `delete_user_data` also removes agents, dialogs and searches), deactivates and deletes the user, and returns the index-drop line, because RAGFlow never drops the chunk index. `reconcile` handles `pending` and `failed` (ensure), `retiring` (retire with `delete_user=True`), and `active` (a token probe `GET /datasets?page_size=1`, where a 401 rotates the token, plus a profile re-apply when `model_profile_sha` differs).

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_ragflow_tenants.py (real QA Postgres via repo; RagflowAdmin over MockTransport; FakeHttpClient per token)
def test_email_uses_salt():
    assert tenant_email("team_a", b"s1") != tenant_email("team_a", b"s2")
    assert re.fullmatch(r"am-[0-9a-f]{32}@agents-memory\.invalid", tenant_email("team_a", b"s1"))


def test_new_scope_becomes_active_with_sealed_token(tenants, repo):
    row = tenants.request_tenant("u_new")
    assert (
        row.status == "active"
        and row.token_sealed.startswith("k1:")
        and "ragflow-tok" not in row.token_sealed
    )
    assert tenants.token_for("u_new") == "ragflow-tok" and row.model_profile_sha == profile_sha(
        PROFILE
    )


def test_legacy_bound_scope_parks_ready(tenants, repo):
    repo.bind_dataset("team_l", "ds-legacy")
    assert tenants.request_tenant("team_l").status == "ready"
    assert (
        tenants.token_for("team_l") is None
        and tenants.token_for("team_l", states=frozenset({"ready"})) == "ragflow-tok"
    )


def test_admin_down_marks_failed_then_reconcile_activates(tenants_admin_down, repo):
    row = tenants_admin_down.request_tenant("u_f")
    assert (row.status, row.attempts) == ("failed", 1)
    assert repo.bound_dataset_id("u_f") is None  # never a service-tenant binding
    tenants_admin_down.admin_up()
    tenants_admin_down.reconcile()
    assert tenants_admin_down.status_of("u_f").status == "active"


def test_binding_race(
    tenants, repo
): ...  # thread A holds scope_lock while a legacy backfill for the scope runs -> exactly one of (ready + legacy row) or (active + no legacy row)
def test_advisory_lock_released_on_error(
    tenants,
): ...  # mint_key raises -> pg_locks has no advisory lock for the key afterwards
@pytest.mark.parametrize("status", ["pending", "ready", "migrating", "failed", "active"])
def test_purge_from_any_status(tenants, status):
    _seed(status, token=True)
    tenants.on_purge("team_p")
    assert (
        tenants.status_of("team_p").status == "retiring"
        and tenants.status_of("team_p").token_sealed is None
    )
    assert ("DELETE", f"/api/v1/admin/users/{EMAIL_P}/keys/ragflow-tok") in admin_calls()


def test_retire_creates_dataset_then_deletes_user(
    tenants,
): ...  # no datasets -> POST /datasets before DELETE /admin/users/<email>; result["index_drop"] names ragflow_<user id>
def test_status_not_cached(
    tenants, conn
): ...  # active -> UPDATE status='migrating' -> token_for(...) is None on the next call
def test_purge_archived_team_calls_on_purge(
    repo,
): ...  # P3-8 purge with a tenants-carrying index -> row 'retiring'
def test_cli_status_json(
    capsys,
): ...  # {"pending":0,"ready":0,"migrating":0,"active":1,"retiring":0,"retired":0,"failed":0,"legacy":0,"items_failed":0,"stuck_migrating":0}
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_ragflow_tenants.py tests/test_compose_env.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.ragflow_tenants'`, and `AssertionError` for the missing `ragflow-tenants` service variables.
- [x] **Step 3: Implement** the status machine and functions above. `status --json` counts rows by status plus `legacy` (`scope_datasets` rows with `purpose='documents'` whose tenant row is missing or not `active`), `items_failed` and `stuck_migrating` (`migrating` for more than 15 minutes). `last_error` stores the exception type and HTTP status only. `ragflow_tenants.py` stays under 500 lines; the CLI holds only argument parsing and JSON output.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_ragflow_tenants.py extensions/memory/test_retention_corpus.py extensions/memory/test_team_lifecycle.py tests/test_compose_env.py`. Expected: `0 failed`. `docker compose --env-file secrets.env.example -f docker-compose.platform.yml config --quiet` reports only the existing `AM_*_PASSWORD` init errors.
- [x] **Step 5: Live check.** `env $DBENV $LIVE $PY -m pytest -q -m e2e tests/extensions/test_ragflow_tenants_live.py`: provisions a throwaway scope (status `active`, token answers `GET /api/v1/datasets` with `code == 0`, the default embedding model is set), runs `on_purge` (the old token now gets a non-zero code on `GET /api/v1/users/me`) and `retire --delete-user` (the admin `GET /users/<email>` returns 404). Expected: `3 passed`. Then `$PY -m extensions.memory.ragflow_tenants_cli status --json | jq .failed` prints `0`.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_tenants.py extensions/memory/ragflow_tenants_cli.py extensions/memory/retention_documents.py extensions/memory/test_ragflow_tenants.py tests/extensions/test_ragflow_tenants_live.py docker-compose.platform.yml tests/test_compose_env.py docs/usage/operations.md && git commit -m "feat(memory): per-workspace RAGFlow tenant lifecycle, reconciler and operator CLI"`

### Task P10-6: Platform routes corpus calls through the workspace tenant
**Findings:** none   **Depends on:** P10-5, P3-1, P3-2, P3-3, P3-4, P3-7, P4-2, P4-4

**Files:**
- Modify: `extensions/memory/ragflow_index.py`:
  - `attach_bindings(store)` (P3-2) also calls `self.attach_tenants(RagflowTenants.from_env(store))`.
  - Add `attach_tenants`, `for_scope` and `_client_for_token`.
  - The documents cache key becomes `(scope_id, purpose, mode)`, so a cutover or rollback re-reads the binding.
  - `_resolve_dataset(purpose="documents")` on the service client never creates a dataset, and runs its legacy-name backfill under `scope_lock` only for scopes with no `ragflow_tenants` row.
- Modify: `extensions/memory/ragflow_documents.py` (`DocumentOps` methods take the client of the view they are called on; no behavior change for the service view)
- Modify: `extensions/memory/repo_documents.py` (`search_corpus` and `corpus_dataset_id` resolve `self._index.for_scope(tenant, write=False)`; `WORKSPACE_PREPARING` becomes `{"degraded": True, "reason": "workspace_preparing", "results": []}`)
- Modify: `extensions/memory/server_tools_documents.py`, `server_tools_annotations.py` (every index call goes through `deps.index.for_scope(workspace_id, write=<verb writes>)`; a degraded read adds `warning("WORKSPACE_PREPARING")`)
- Modify: `extensions/memory/server_tools_workspaces.py` (`list_workspaces` rows gain `ragflow_status`)
- Modify: `extensions/memory/retention_documents.py` (document deletes and `delete_dataset` for the documents purpose use `for_scope(team, write=True)`; the memory dataset stays on the service key)
- Modify: `extensions/memory/move_projections.py` (scopes whose tenant is `active` are skipped and counted under a new `skipped_active` key)
- Modify: `extensions/memory/error_catalog.py` (row and warning `WORKSPACE_PREPARING`)
- Modify: `extensions/memory/_ragflow_test_fake.py` (`FakeHttpClient` records the `Authorization` header it was built with, as `.token`)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md` (§9 rows: `list_workspaces[].ragflow_status`, `WORKSPACE_PREPARING`, `MODEL_UNAVAILABLE`; see Deviations)
- Test: create `extensions/memory/test_server_corpus_tenants.py`

**Interfaces:**
- Consumes: `RagflowTenants.{from_env, status_of, token_for, request_tenant}` and `scope_lock` (P10-5); `_resolve_dataset`, `bound_dataset_id` (P3-2); `error_catalog.warning` (P4-2); `ToolDeps.index` (P2-1).
- Produces:
  - `RagflowIndex.attach_tenants(tenants: RagflowTenants | None) -> None`
  - `RagflowIndex.for_scope(scope_id: str, *, write: bool) -> RagflowIndex`. Mode resolution, read on every call:

    | Tenant status | Legacy `(ws,'documents')` row | Read | Write |
    |---|---|---|---|
    | `active` | any | tenant view (workspace token) | tenant view |
    | `migrating` | yes | service view, legacy dataset | `MemoryError(code="WORKSPACE_PREPARING")` |
    | missing, `pending`, `ready`, `failed` | yes | service view (legacy until P10-12) | service view |
    | missing, `pending`, `failed` | no | `request_tenant`, then tenant view if it became `active`, else `WORKSPACE_PREPARING` | same |
    | `retiring`, `retired` | any | `WORKSPACE_PREPARING` | `WORKSPACE_PREPARING` |

    No tenants attached means the service view, exactly as before this task. The memory purpose (`upsert_memory`, `search`, `delete_memory`) is always the service view.
  - `RagflowIndex._client_for_token(token: str) -> httpx.Client`: one client per token, cached by `sha256(token)`; tests replace it.
  - `list_workspaces` rows: `ragflow_status: "ready" | "preparing" | "unavailable"`: `ready` for `active` or a non-migrating legacy row; `preparing` for `migrating`, `pending`, `failed` or no binding yet; `unavailable` for `retiring`, `retired` or a no-op index.
  - Catalog row `WORKSPACE_PREPARING | 503 | 4 | This workspace is being prepared. | 此空间正在准备中。 | Wait Retry-After seconds, then retry. | 请等待 Retry-After 指定的秒数后重试。`; HTTP responses add `Retry-After: 5`. Warning `WORKSPACE_PREPARING`: ("This workspace is being prepared; document results are empty.", "此空间正在准备中，文档结果为空。").

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_server_corpus_tenants.py (real QA Postgres; service and per-token FakeHttpClients)
def test_active_scope_uses_workspace_token(srv):
    srv.seed_tenant("team_a", "active", token="tok-a")
    srv.call("upload_document", workspace_id="team_a", **DOC)
    assert srv.tenant_fake("tok-a").calls and not srv.service_fake.calls


def test_memory_purpose_stays_on_service_key(srv):
    srv.seed_tenant("team_a", "active", token="tok-a")
    srv.call("remember", workspace_id="team_a", content="x")
    assert (
        any(p.startswith("/datasets") for _, p, _ in srv.service_fake.calls)
        and not srv.tenant_fake("tok-a").calls
    )


def test_migrating_reads_use_legacy_writes_refused(srv):
    srv.repo.bind_dataset("team_m", "ds-legacy")
    srv.seed_tenant("team_m", "migrating", token="tok-m")
    assert srv.call("list_documents", workspace_id="team_m")["dataset_id"] == "ds-legacy"
    assert (
        srv.call_error("upload_document", workspace_id="team_m", **DOC)["code"]
        == "WORKSPACE_PREPARING"
    )


def test_unbound_inactive_scope_never_uses_service_key(srv_admin_down):
    out = srv_admin_down.call("search_documents", workspace_id="u_new", query="q")
    assert out["results"] == [] and out["warnings"][0]["code"] == "WORKSPACE_PREPARING"
    assert srv_admin_down.service_fake.calls == []


def test_status_not_cached(
    srv, conn
): ...  # active upload ok -> UPDATE status='migrating' -> next upload WORKSPACE_PREPARING
def test_native_default_dataset_keeps_legacy_name(
    srv,
): ...  # first native write posts {"name": "agent-memory::team_n", "chunk_method": ..., "permission": "me"} with tok-n
def test_list_workspaces_reports_ragflow_status(
    srv,
): ...  # active -> ready; legacy -> ready; migrating -> preparing; retired -> unavailable
def test_retention_purge_uses_workspace_token(
    srv,
): ...  # P3-8 purge of an archived active team deletes its documents dataset via tok-t, its memory dataset via the service key
def test_move_projections_skips_active_scopes(
    srv,
): ...  # summary["skipped_active"] == 1; no service call for that scope
def test_catalog_rows():
    assert CATALOG["WORKSPACE_PREPARING"]["http"] == 503 and "WORKSPACE_PREPARING" in WARNINGS
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_server_corpus_tenants.py`. Expected: `AttributeError: 'RagflowIndex' object has no attribute 'for_scope'` and `KeyError: 'WORKSPACE_PREPARING'`.
- [x] **Step 3: Implement** the table above. `for_scope` returns `self` for the service view, or a shallow copy whose `_client` is `_client_for_token(token)` and which shares `_bindings`, `_tenants` and the dataset cache. Each tool decides `write` by its verb: upload, parse and create/delete annotation write; list, search and the annotation document check read. `ragflow_index.py` and `ragflow_documents.py` stay at 500 lines or fewer (P3-1's `test_ragflow_modules_bounded`).
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_server_corpus_tenants.py extensions/memory/test_ragflow_dataset_binding.py extensions/memory/test_server_corpus_binding.py extensions/memory/test_server_corpus_teams.py extensions/memory/test_move_projections.py extensions/memory/test_retention_corpus.py extensions/memory/test_server_schema.py tests/extensions/test_ragflow_index.py tests/test_error_catalog.py`. Expected: `0 failed`.
- [x] **Step 5: Live check.** Restart the platform on :8009 with the tenancy variables set. For a new throwaway personal account: `am --profile <throwaway> documents upload <fixture.pdf>` succeeds; `psql "$AGENTS_MEMORY_DSN" -Atc "select status from agents_memory.ragflow_tenants where scope_id='<user id>'"` prints `active`; `curl -s -H "Authorization: Bearer $RAGFLOW_API_KEY" "http://127.0.0.1:9380/api/v1/datasets?name=agent-memory::<user id>" | jq '.data|length'` prints `0` (the dataset lives only in the new tenant). `am workspaces list --json | jq '.workspaces[0].ragflow_status'` prints `"ready"`.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_index.py extensions/memory/ragflow_documents.py extensions/memory/repo_documents.py extensions/memory/server_tools_documents.py extensions/memory/server_tools_annotations.py extensions/memory/server_tools_workspaces.py extensions/memory/retention_documents.py extensions/memory/move_projections.py extensions/memory/error_catalog.py extensions/memory/_ragflow_test_fake.py extensions/memory/test_server_corpus_tenants.py docs/plans/2026-11-19-release-rescue/interface-contract.md && git commit -m "feat(memory): route document calls through the workspace's RAGFlow tenant"`

### Task P10-7: Agent retrieval through the workspace index; delete ragflow_mcp.py
**Findings:** none   **Depends on:** P10-6, P4-7, P4-12, P8-8

**Files:**
- Modify: `extensions/custom_services/langchain_agent/agent_graph.py` (`_reply_with_ragflow_tools` drops its `dataset_id` parameter and the `ragflow_mcp` import; its default `retrieve` becomes `lambda q: {"chunks": repo.search_corpus(workspace_id, q, top_k=5)["results"]}`; `recall` drops the `corpus_dataset_id` lookup, and `respond` enters tool mode when corpus retrieval was not degraded)
- Delete: `extensions/custom_services/langchain_agent/ragflow_mcp.py`, `tests/test_ragflow_mcp.py`
- Modify: `extensions/custom_services/langchain_agent/error_handlers.py` (delete the ImportError-tolerant `ragflow_mcp` mapping branch)
- Modify: `tests/test_orchestrator_slice_e2e.py` (the `ragflow_mcp.retrieve_for_dataset` monkeypatch becomes a recording `repo.search_corpus`)
- Modify: `scripts/acceptance/scenarios/assistant.py` (the retrieval leg asserts citations come from the workspace tenant's dataset), `scripts/acceptance/stack.py` (`child_env("platform")` drops `AGENTS_MEMORY_RAGFLOW_MCP_URL`)
- Modify: `docker-compose.platform.yml`, `secrets.env.example`, `tests/test_compose_env.py` (drop the platform's `AGENTS_MEMORY_RAGFLOW_MCP_URL` / `AM_PLATFORM_RAGFLOW_MCP_URL`; see Deviations)
- Modify: `docs/architecture/ragflow-capability-layer.md` (agent retrieval uses `search_corpus` with the workspace token; RAGFlow MCP stays operator-only per P4-12), and every other hit of `git grep -n ragflow_mcp -- extensions docs/architecture docs/usage scripts tests` (`extensions/custom_services/langchain_agent/README.md`, `docs/architecture/agent-services.md`, `docs/architecture/orchestrator.md`, `docs/architecture/component-status.md`)

**Interfaces:**
- Consumes: `repo_documents._Documents.search_corpus(tenant, question, *, top_k=5) -> {"results", "degraded"?, "reason"?}` routed by `for_scope` (P10-6); P8-6's `RAGFLOW_UNAVAILABLE` warning on degraded retrieval; P4-7 `run_agent_step`.
- Produces: `_reply_with_ragflow_tools(message: str, memories: list[dict], corpus: list[dict], *, retrieve: Callable[[str], dict], system_prompt: str | None = None) -> tuple[str, list[dict]]`. The model-callable `ragflow_retrieval` tool keeps its schema (`question` only); the workspace is fixed server-side.

- [x] **Step 1: Write the failing test**
```python
# tests/test_orchestrator_slice_e2e.py (replaces the ragflow_mcp patch)
def test_tool_retrieval_uses_workspace_search(monkeypatch, llm_tool_call_once):
    calls = []
    repo = StubRepo(
        search_corpus=lambda t, q, top_k=5: calls.append((t, q, top_k)) or {"results": [CHUNK]}
    )
    run_graph_step(principal("team_a"), "th1", "what changed?", repo)
    assert calls[-1] == ("team_a", "<model question>", 5)


def test_degraded_retrieval_is_a_warning_not_a_failure(): ...  # search_corpus -> {"degraded": True, ...}: reply returned, warnings == [RAGFLOW_UNAVAILABLE]
def test_ragflow_mcp_module_is_gone():
    assert (
        importlib.util.find_spec("extensions.custom_services.langchain_agent.ragflow_mcp") is None
    )
    assert "ragflow_mcp" not in Path(error_handlers.__file__).read_text()
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_orchestrator_slice_e2e.py -k "workspace_search or degraded_retrieval or module_is_gone"`. Expected: the first test fails because the graph still calls `retrieve_for_dataset` (no `search_corpus` call recorded), and `test_ragflow_mcp_module_is_gone` fails on `find_spec`.
- [x] **Step 3: Implement** the edits under Files. Retrieval errors keep P8-6's behavior: a degraded result yields the `RAGFLOW_UNAVAILABLE` warning and a memory-only answer.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_orchestrator_slice_e2e.py tests/test_orchestrator_slice_e2e_keys.py tests/test_error_envelope.py extensions/custom_services/langchain_agent tests/test_compose_env.py -m "not e2e"`. Expected: `0 failed`. `git grep -n ragflow_mcp -- extensions scripts tests docs/architecture docs/usage` prints nothing.
- [x] **Step 5: Live check.** `bash scripts/acceptance/run.sh --fleet existing --only assistant | tail -1` ends `ACCEPTANCE PASS ... scenarios=1/1`, and the evidence shows at least one `C<n>` citation whose `dataset_id` equals the native dataset of the persona workspace.
- [x] **Step 6: Commit.** `git rm extensions/custom_services/langchain_agent/ragflow_mcp.py tests/test_ragflow_mcp.py && git add extensions/custom_services/langchain_agent/agent_graph.py extensions/custom_services/langchain_agent/error_handlers.py extensions/custom_services/langchain_agent/README.md tests/test_orchestrator_slice_e2e.py scripts/acceptance/scenarios/assistant.py scripts/acceptance/stack.py docker-compose.platform.yml secrets.env.example tests/test_compose_env.py docs/architecture && git commit -m "refactor(agent): retrieve through the workspace index; delete the RAGFlow MCP adapter"`

### Task P10-8: Gateway native mode
**Findings:** none   **Depends on:** P10-5, P10-6, P0-4, P5-2, P6-8; owner decisions 12 and 14

**Files:**
- Create: `extensions/custom_services/langchain_agent/gateway/tenant_tokens.py`
- Modify: `extensions/custom_services/langchain_agent/gateway/policy.py` (new scope `tenant`; the rows below; `DENIED_FAMILIES` keeps the always-denied pairs and the Agents, Memories, Files and Messages pairs move to `TENANT_FAMILIES`)
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py` (lifespan builds `TenantTokens`; `route()` resolves the workspace route after the membership check; `/healthz` keeps its P4-5 checks)
- Modify: `extensions/custom_services/langchain_agent/gateway/proxy.py` (`forward` takes the bearer token from the route, never from `state.ragflow_api_key` in native mode)
- Modify: `extensions/custom_services/langchain_agent/gateway/ownership.py` (`authorize_tenant`; in native mode the owner markers apply only in team sessions, including the body ids)
- Modify: `extensions/custom_services/langchain_agent/gateway/sessions.py` (`current_workspace_session` takes `dataset_id` from the live directory row, so a rebind never drops the session; `PgSessionStore.engine` is public for `TenantTokens`)
- Modify: `docs/architecture/ragflow-workspace-route-audit.md` (section "Native mode": the mode table, the `tenant` rows with their RAGFlow tenant-check evidence, the denied families, and the `tag_kb_ids` note from O1)
- Test: create `tests/test_gateway_native.py`, `tests/test_gateway_native_inventory.py`; modify `tests/test_gateway_policy.py` (`EXPECTED_ALLOWED` gains the tenant pairs), `tests/test_gateway_scopes.py` (the P0-3 denied test runs over `DENIED_FAMILIES + TENANT_FAMILIES` in a legacy session)

**Interfaces:**
- Consumes: `policy.{RouteRule, RULES, classify, api_path_for, ScopeResult, DENIED_FAMILIES}` (P0-2, P0-3); `authorize_<scope>` (P0-4); `PgSessionStore`, `WorkspaceSession` (P5-1); the directory row `{workspace_id, kind, dataset_id}` from `GET /am/v1/workspaces` (P5-2, P10-6); `ragflow_error` (P0-3); `log_decision` (P6-8); `TokenVault.from_env` (P10-2).
- Produces:
  - `gateway/tenant_tokens.py`: `@dataclass(frozen=True) class WorkspaceRoute: mode: Literal["native", "legacy", "preparing"]; token: str | None`; `class TenantTokens: __init__(self, engine: sa.Engine, vault: TokenVault | None)`; `async def route_for(self, workspace_id: str, *, dataset_id: str | None, method: str) -> WorkspaceRoute`. One primary-key select of `status, token_sealed` per request, never cached; decrypted tokens are cached by `sha256(token_sealed)` (1024 entries).

    | Status | Directory `dataset_id` | GET/HEAD | Other methods |
    |---|---|---|---|
    | `active` | any | native | native |
    | `migrating` | set | legacy | preparing |
    | other or no row | set | legacy | legacy |
    | other or no row | null | preparing | preparing |
    | `retiring`, `retired` | any | preparing | preparing |

    `preparing` answers `ragflow_error(503, "WORKSPACE_PREPARING")` with `Retry-After: 5` and no upstream call. An `active` row with no key ring answers 503 `RAGFLOW_UNAVAILABLE` (`details.reason = "token_keys_missing"`); the service key is never used for it.
  - `policy.TENANT_FAMILIES: tuple[tuple[str, str], ...]` (the pairs below) and `RouteRule.scope` gains `"tenant"`.
  - `ownership.authorize_tenant(state, request, session: dict, match: re.Match, route: WorkspaceRoute) -> ScopeResult`: denied with `ROUTE_NOT_ALLOWED` unless `route.mode == "native"`; for `POST /messages` the forwarded body's `user_id` is replaced by the session `account_id`.
  - Rows added to `RULES` ahead of `DENY_RULE` (first match wins):

    | Methods | `path_regex` | Scope |
    |---|---|---|
    | any | `/agents/ID/webhook(?:/.*)?` | deny |
    | POST | `/agents/test_db_connection` | deny |
    | GET, POST, PUT, DELETE | `/agents(?:/.+)?` | tenant |
    | GET, POST, PUT, DELETE | `/memories(?:/.+)?` | tenant |
    | GET, POST, PUT, DELETE | `/messages(?:/.+)?` | tenant |
    | GET, POST, DELETE | `/files(?:/.+)?` | tenant |
    | GET | `/workspace-files/ID/versions` | tenant |

    `POST /datasets`, `DELETE /datasets` and `DELETE /datasets/ID` stay denied (no allow row), as do `PATCH /users/me/models`, `/system/tokens*`, `/tenants*`, `/providers*`, `/connectors*`, `/mcp*`, `/langfuse*`, `/tasks*`, `/chatbots/*`, `/agentbots/*`, `/searchbots/*`, `/agents_openai/*`, `/chats_openai/*`, `/v1/*` and `?type=web` uploads. `PATCH /users/me` stays local (P0-3).
  - In native mode the `dataset`, `owned_doc` and `retrieval` scopes forward with the workspace token without the shared-tenant pins; `owned_chat` and `owned_search` keep the owner-marker check only when `session["workspace_kind"] == "team"`, over path ids and the body ids `chat_id` (`/chat/completions`) and `search_id` (`/chat/mindmap`, `/chat/recommendation`). Legacy mode is unchanged until P10-12.

- [x] **Step 1: Write the failing test**
```python
# tests/test_gateway_native.py (P0-2/P5-1 `entered` harness on the QA Postgres; rows seeded in ragflow_tenants; test key ring)
def test_active_forwards_workspace_token(native):
    native.client.get("/api/v1/datasets")
    assert native.ragflow_calls[-1].headers["authorization"] == "Bearer tok-a"


def test_tenant_families_native_only(entered, native):
    assert entered.client.get("/api/v1/agents").json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    assert (
        native.client.get("/api/v1/agents").status_code == 200
        and native.ragflow_calls[-1].url.path == "/api/v1/agents"
    )


@pytest.mark.parametrize(
    "method,path",
    policy.DENIED_FAMILIES
    + [
        ("POST", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets/ds-a"),
        ("PATCH", "/api/v1/users/me/models"),
        ("POST", "/api/v1/agents/a1/webhook"),
        ("POST", "/api/v1/agents/test_db_connection"),
        ("POST", "/api/v1/tasks/t1/cancel"),
    ],
)
def test_denied_in_native_never_reaches_ragflow(native, method, path):
    n = len(native.ragflow_calls)
    r = native.client.request(method, path, headers=ORIGIN)
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
        and len(native.ragflow_calls) == n
    )


def test_users_me_mass_assignment_denied(
    native,
): ...  # PATCH /users/me {"access_token": ""} -> 403, no upstream call
def test_messages_user_id_overwritten(native):
    native.client.post(
        "/api/v1/messages",
        json={"memory_id": ["m1"], "user_id": "other", "agent_id": "a", "session_id": "s"},
        headers=ORIGIN,
    )
    assert json.loads(native.ragflow_calls[-1].content)["user_id"] == native.account_id


def test_team_body_ids_need_owner_marker(
    native_team,
): ...  # /chat/completions {chat_id: teammate} -> 403 OUTSIDE_WORKSPACE; own chat -> forwarded; /chat/mindmap and /chat/recommendation {search_id: teammate} -> 403
def test_personal_native_needs_no_marker(
    native,
): ...  # unmarked chat in a personal native session -> forwarded
def test_migrating_get_legacy_post_503(native, conn):
    _set_status(conn, "team_a", "migrating")
    assert native.client.get("/api/v1/datasets/ds-a/documents").status_code == 200
    assert native.ragflow_calls[-1].headers["authorization"] == "Bearer service-key"
    r = native.client.post("/api/v1/datasets/ds-a/documents", files=FILE, headers=ORIGIN)
    assert (
        r.status_code == 503
        and r.json()["error"]["code"] == "WORKSPACE_PREPARING"
        and r.headers["retry-after"] == "5"
    )


def test_status_flip_seen_next_request(
    native, conn
): ...  # active POST forwarded -> UPDATE migrating -> next POST 503, no sleep
def test_unbound_inactive_scope_503_never_service_key(
    entered_unbound,
): ...  # directory dataset_id None, no row -> 503 WORKSPACE_PREPARING, ragflow_calls unchanged
def test_dataset_rebind_keeps_session(
    native,
): ...  # directory dataset_id ds-a -> ds-n; next GET 200, session kept
def test_removed_member_first_request(native):
    native.directory.clear()
    assert native.client.get("/api/v1/datasets").json()["error"]["code"] == "OUTSIDE_WORKSPACE"
    assert native.client.get("/api/v1/datasets").json()["error"]["code"] == "NO_SESSION"


def test_missing_key_ring_fails_closed(
    native, monkeypatch
): ...  # vault None + active row -> 503 RAGFLOW_UNAVAILABLE, no upstream call
# tests/test_gateway_native_inventory.py
def test_every_vendored_route_classified(): ...  # each (method, path) from the P0-2 route inventory maps to exactly one rule
def test_tenant_rows_have_audit_evidence():
    audit = (ROOT / "docs/architecture/ragflow-workspace-route-audit.md").read_text()
    for r in policy.RULES:
        if r.scope == "tenant":
            assert f"`{r.path_regex.pattern}`" in audit.split("## Native mode", 1)[1]


def test_denied_families_denied_in_both_modes(): ...  # classify(...).scope == "deny" for every DENIED_FAMILIES pair
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_gateway_native.py tests/test_gateway_native_inventory.py`. Expected: `ModuleNotFoundError: ...gateway.tenant_tokens`, then (with an empty module) `assert 'Bearer service-key' == 'Bearer tok-a'` and the agents and messages cases returning 403.
- [x] **Step 3: Implement.** Check order in `route()` after P0-3's steps 1-4 (classify, public, session, membership): resolve `WorkspaceRoute`; answer `preparing` with 503; run `authorize` with the route; `forward` with `route.token` in native mode or the service key in legacy mode. `log_decision` records `scope=tenant` and the mode in `code` for 503 answers. `tenant_tokens.py` stays under 120 lines.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_gateway_native.py tests/test_gateway_native_inventory.py tests/test_gateway_policy.py tests/test_gateway_scopes.py tests/test_web_gateway.py tests/test_web_gateway_sessions.py tests/test_web_gateway_identity.py tests/test_gateway_hardening.py tests/test_docs_truth.py`. Expected: `0 failed`.
- [x] **Step 5: Live check.** Restart the gateway on :18081. With a browser-entered member cookie for an `active` team (jarA): `GET /api/v1/agents`, `/api/v1/memories` and `/api/v1/files` return `code 0`; `POST /api/v1/system/tokens`, `POST /api/v1/datasets` and `PATCH /api/v1/users/me/models` return 403; a teammate's `POST /api/v1/chat/completions {"chat_id": "<other member's chat>"}` returns 403. Gateway log lines for these requests show `decision=allow scope=tenant` and `decision=deny code=ROUTE_NOT_ALLOWED`, and none contains a token.
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/gateway/ docs/architecture/ragflow-workspace-route-audit.md tests/test_gateway_native.py tests/test_gateway_native_inventory.py tests/test_gateway_policy.py tests/test_gateway_scopes.py && git commit -m "feat(gateway): forward with the workspace's RAGFlow token; reopen Agents, Memories and Files natively"`

### Task P10-9: Resumable two-pass document migration
**Findings:** none   **Depends on:** P10-6, P10-8, P3-3, P3-4; owner decisions 11 and 13 (the `--apply` step)

**Files:**
- Create: `extensions/memory/ragflow_migrate.py`
- Modify: `extensions/memory/ragflow_tenants_cli.py` (`migrate (--scope S | --all) [--apply] [--json] [--settle-s 10]`, `rollback --scope S [--apply]`, `purge-legacy (--scope S | --all) [--apply]`; every command is a dry run without `--apply`)
- Modify: `docs/usage/operations.md` (section "Migrating workspaces to their own tenants": deploy order, dry run first and publish its counts in the rc1 changelog (owner decision 11), the write freeze, rollback, `purge-legacy` only after acceptance)
- Test: create `extensions/memory/test_ragflow_migrate.py`, `tests/extensions/test_ragflow_migrate_live.py`

**Interfaces:**
- Consumes: `RagflowTenants.{ensure_tenant, token_for, status_of}`, `scope_lock` (P10-5); `RagflowIndex.for_scope`, `_client_for_token` (P10-6); `DocumentOps.{list_corpus_documents, download_document, upload_document, parse_document, delete_dataset}` (P3-1..P3-3); `scope_datasets.bound_dataset_id`; the projection-name filter of `move_projections` (`<uuid>.txt`).
- Produces:
  - `@dataclass class MigrationPlan: scope_id: str; legacy_dataset_id: str; documents: int; bytes: int; projections_skipped: int; chats: int; searches: int`
  - `def plan_scope(ctx: MigrateCtx, scope_id: str) -> MigrationPlan`, where `MigrateCtx(store, index, tenants)` bundles the repo, the service index and the tenants.
  - `def copy_documents(ctx: MigrateCtx, scope_id: str, source_ds: str, target_ds: str, *, pass_no: int) -> dict[str, int]`: keys `copied`, `skipped`, `failed`, `deleted`. Pass 2 also deletes target documents whose source is gone (item `deleted`).
  - `def migrate_scope(ctx: MigrateCtx, scope_id: str, *, apply: bool, settle_s: float = 10.0) -> dict`
  - `def rollback_scope(ctx: MigrateCtx, scope_id: str, *, apply: bool, settle_s: float = 10.0) -> dict` with key `stranded: list[{kind, id, name}]`.
  - `def purge_legacy(ctx: MigrateCtx, scope_id: str, *, apply: bool) -> dict` (deletes the legacy documents dataset only when the scope is `active` and every document item is `copied`, `skipped` or `deleted`).

`migrate_scope` steps (binding):
1. `ensure_tenant(scope, activate=False)`; the scope must be `ready`.
2. Create the target dataset through the token with the legacy name (`agent-memory::<scope>`), the source `chunk_method` and `parser_config`; `tag_kb_ids` is remapped through items or dropped. Record a `dataset` item.
3. Pass 1, with live traffic still on legacy: for each source document (projection files skipped), reuse a same-name same-size target document or download, upload, copy `meta_fields`, document `parser_config` and the enabled flag, then parse. Each document item is written before its upload and updated after. Parse polling times out at 10 minutes per document (item `failed`).
4. Set `migrating`, then wait `settle_s` so in-flight legacy writes finish.
5. Pass 2: copy documents created since pass 1, delete targets whose source is gone, wait for parses. Any `failed` item refuses cutover and leaves the scope `migrating`, so a re-run resumes.
6. One transaction: compare-and-set `scope_datasets` (`UPDATE ... SET dataset_id = :target WHERE scope_id = :s AND purpose = 'documents' AND dataset_id = :legacy`, exactly one row), remap `document_annotations.dataset_id` and `document_id` through the document items, and set `active`.

`rollback_scope` sets `migrating`, waits `settle_s`, copies documents created natively after cutover back to legacy as items, then in one transaction re-binds the legacy id, reverses the annotation remap (including annotations on copied-back documents) and sets `ready`. Native agents, memories, files, chats and extra objects are listed in `stranded`, never deleted.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_ragflow_migrate.py (QA Postgres; service and tenant FakeHttpClients)
def test_dry_run_writes_nothing(
    mig,
): ...  # plan counts documents=2, projections_skipped=1; no item rows, no POST anywhere, status stays 'ready'
def test_two_pass_cutover(mig):
    mig.legacy_docs(["a.pdf", "b.pdf", f"{uuid4()}.txt"])
    out = migrate_scope(mig.ctx, "team_m", apply=True, settle_s=0)
    assert out["status"] == "active" and mig.repo.bound_dataset_id("team_m") == "ds-native"
    assert mig.tenant_uploads() == ["a.pdf", "b.pdf"]


def test_pass2_applies_source_deletions(
    mig,
): ...  # a.pdf deleted in source after pass 1 -> absent in target, item status 'deleted'
def test_settle_wait_before_pass2(
    mig,
): ...  # a legacy upload injected during the settle window is copied in pass 2
def test_meta_fields_and_enabled_copied(
    mig,
): ...  # target PUT carries meta_fields and enabled from the source document
def test_tag_kb_ids_remapped_or_dropped(mig): ...
def test_annotations_remapped_in_cutover_transaction(
    mig,
): ...  # annotation on (ds-legacy, doc-a) -> (ds-native, doc-a2)
def test_cas_refuses_changed_binding(
    mig,
): ...  # binding changed under us -> cutover refused, status 'migrating', annotations untouched
def test_failed_parse_refuses_cutover_and_resumes(
    mig,
): ...  # timeout -> item failed, status 'migrating'; re-run copies only that doc, then active
def test_rollback_freezes_and_remaps_post_cutover_annotations(mig): ...
def test_rollback_lists_stranded_native_objects(
    mig,
): ...  # stranded includes the native agent and file; nothing deleted
def test_purge_legacy_requires_active_and_clean_items(
    mig,
): ...  # dry run lists ds-legacy; --apply deletes it only when every item is copied/skipped/deleted
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_ragflow_migrate.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.ragflow_migrate'`.
- [x] **Step 3: Implement** the steps above. Items are upserted on `(scope_id, kind, source_id)`, and `copied`, `skipped` and `deleted` items are skipped on a re-run. The CLI prints counts only. `ragflow_migrate.py` stays at 500 lines or fewer.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_ragflow_migrate.py extensions/memory/test_ragflow_tenants.py extensions/memory/test_annotations.py`. Expected: `0 failed`.
- [x] **Step 5: Live check.** `env $DBENV $LIVE $PY -m pytest -q -m e2e tests/extensions/test_ragflow_migrate_live.py`: a seeded legacy team (2 documents, 1 annotation, 1 projection) migrates with one document deleted between passes; afterwards the native dataset holds 1 document, the annotation points at it, `list_annotations` returns it, and a rollback followed by a second migrate ends `active` again. Expected: `2 passed`. Then on the local stack: `$PY -m extensions.memory.ragflow_tenants_cli migrate --all --json` (dry run) prints per-scope counts, `--apply` follows inside the announced window (owner decision 13), and `status --json | jq .legacy` prints `0`.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_migrate.py extensions/memory/ragflow_tenants_cli.py extensions/memory/test_ragflow_migrate.py tests/extensions/test_ragflow_migrate_live.py docs/usage/operations.md && git commit -m "feat(memory): resumable two-pass document migration into workspace tenants"`

### Task P10-10: Chats, searches and history export
**Findings:** none   **Depends on:** P10-9; owner decision 11

**Files:**
- Create: `extensions/memory/ragflow_migrate_chats.py`
- Modify: `extensions/memory/ragflow_tenants_cli.py` (`migrate` runs `migrate_chats` after the documents step for every scope it touches; a re-run on an `active` scope runs only the chats step)
- Modify: `extensions/memory/error_catalog.py` (`LABELS = {"MIGRATED_CHAT_HISTORY": ("Chat history (migrated)", "聊天记录（已迁移）")}`; see Deviations)
- Modify: `docs/usage/operations.md` (what migrates, what is unattributed, and the report fields)
- Test: create `extensions/memory/test_ragflow_migrate_chats.py`

**Interfaces:**
- Consumes: `MigrateCtx`, the `dataset` and `document` items (P10-9); the gateway owner-marker format from `gateway/ownership.py` (`[agents-memory-owner:<sha256>]`), imported, not copied; `memberships` (current members only, never `membership_events`); `RagflowTenants.token_for` for each member's personal scope.
- Produces:
  - `def migrate_chats(ctx: MigrateCtx, scope_id: str, old_ds: str, new_ds: str, *, apply: bool) -> dict`: keys `chats`, `searches`, `exported`, `unattributed`, `skipped: list[{id, reason}]`. Reasons: `spans_workspaces` (the chat reads datasets of more than one scope), `personal_tenant_not_active` (the member's personal tenant is not `active`; a later re-run exports it).
  - `def export_history(ctx: MigrateCtx, chat: dict, member_scope: str, *, apply: bool) -> str | None`: uploads one Markdown file per conversation into the member's personal Files folder named `"<en> <zh>"` from `LABELS["MIGRATED_CHAT_HISTORY"]`, and returns the file id.
  - Recreated chats keep the team owner marker; personal chats lose it. `llm_id` falls back to the tenant default. Searches get `kb_ids` remapped. Items use kinds `chat`, `search` and `chat_history`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_ragflow_migrate_chats.py
def test_team_chat_recreated_with_marker(
    mig,
): ...  # chat over ds-legacy marked for a current member -> recreated over ds-native, marker kept
def test_personal_chat_loses_marker(mig): ...
def test_past_member_chat_not_exported(mig):
    out = migrate_chats(mig.ctx, "team_m", "ds-legacy", "ds-native", apply=True)
    assert (
        out["unattributed"] == 1
        and mig.files_uploaded_for("u_removed") == []
        and "chat-removed" not in mig.recreated_chats()
    )


def test_history_exported_to_current_member_only(
    mig,
): ...  # one .md in u_member's personal tenant, folder "Chat history (migrated) 聊天记录（已迁移）"
def test_mixed_workspace_chat_skipped_with_reason(
    mig,
): ...  # skipped == [{"id": "chat-mixed", "reason": "spans_workspaces"}]
def test_inactive_personal_tenant_defers_export(
    mig,
): ...  # reason personal_tenant_not_active; re-run after activation exports it once
def test_rerun_is_idempotent(mig): ...  # second apply: chats == 0, exported == 0
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_ragflow_migrate_chats.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.ragflow_migrate_chats'`.
- [x] **Step 3: Implement** the interface above. The marker of each current member is computed once per scope; a chat whose marker matches no current member counts as `unattributed` and is neither recreated nor exported.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_ragflow_migrate_chats.py extensions/memory/test_ragflow_migrate.py tests/test_error_catalog.py`. Expected: `0 failed`.
- [x] **Step 5: Live check.** On the seeded legacy team of P10-9's live test plus one chat per member and one for a removed member: `migrate --scope <team> --apply --json | jq '{chats, unattributed, exported}'` prints `{"chats": 2, "unattributed": 1, "exported": 2}`, and each current member sees the Markdown file in RAGFlow Files under the gateway; the removed member's account has none.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_migrate_chats.py extensions/memory/ragflow_tenants_cli.py extensions/memory/error_catalog.py extensions/memory/test_ragflow_migrate_chats.py docs/usage/operations.md && git commit -m "feat(memory): migrate chats and searches; export history to current members only"`

### Task P10-11: Acceptance tenancy scenario
**Findings:** none   **Depends on:** P10-8, P10-9, P10-10, P8-13

**Files:**
- Create: `scripts/acceptance/scenarios/tenancy.py`
- Modify: `scripts/acceptance/cleanup.py` (`SWEEP_ORDER` gains a tenants step before `teams`; `residue` gains `ragflow_tenants`)
- Modify: `scripts/acceptance/stack.py` (preflight: the admin server answers `GET /api/v1/admin/ping` on `RAGFLOW_ADMIN_URL`, `RagflowTenants.from_env` is not None, and `ragflow_tenants_cli status --json` shows `migrating == 0`)
- Modify: `secrets.env.example`, `tests/test_compose_env.py` (optional `AM_ACCEPT_ES_URL`)
- Modify: `docs/usage/acceptance.md` (the tenancy scenario, its requirements and the ES index note)
- Test: modify `tests/acceptance/test_cleanup.py`

**Interfaces:**
- Consumes: the P8-1 kit (`Ctx`, `check`, `http`), `stack.preflight`, `personas.setup`, `personas.remove_member`, `cleanup.{Registry, sweep, residue}` (P8-3); `RagflowTenants.{on_purge, retire}` (P10-5); `ragflow_migrate.migrate_scope` (P10-9); `policy.DENIED_FAMILIES` (P10-8).
- Produces:
  - `scenarios/tenancy.py`: `REQUIRES = ("RAGFLOW_PROVISIONER_EMAIL", "RAGFLOW_PROVISIONER_PASSWORD", "AM_RAGFLOW_TOKEN_KEYS", "AM_RAGFLOW_TENANT_SALT", "RAGFLOW_API_KEY")` and `run(ctx, env)`.
  - Checks, in order: `tenancy.provision` (the owner persona's new team reaches `active`, `ragflow_status == "ready"`); `tenancy.cross_tenant` (a member of team A gets no team B dataset in `GET /api/v1/datasets`, and `POST /api/v1/chat/mindmap {kb_ids:[B_kb]}` returns `code != 0`); `tenancy.denied` (`POST /api/v1/system/tokens`, `POST /api/v1/datasets`, `PATCH /api/v1/users/me/models` → 403); `tenancy.families` (`/agents`, `/memories`, `/files` → `code 0`); `tenancy.migrating_503` (with the owner DSN the team's row is set to `migrating`: a GET answers 200, a document POST answers 503 `WORKSPACE_PREPARING`; the row is restored); `tenancy.removal` (the first request after `remove_member` → 403 `OUTSIDE_WORKSPACE`, the next → 401 `NO_SESSION`); `tenancy.migrate_legacy` (a team seeded on the service tenant with a document and an annotation, through the owner DSN and the service key, migrates with `migrate_scope(apply=True)`, and the annotation lists against the native document).
  - `cleanup.retire_tenants(engine, registry) -> int`: `on_purge` then `retire(delete_user=True)` for every registered scope with a row, deletes those rows with the owner DSN, and drops `ragflow_<ragflow_user_id>` through `AM_ACCEPT_ES_URL` only when that variable is set.
  - `run.sh` lists 9 scenarios; `--only tenancy` selects this one.

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_cleanup.py (append; QA Postgres)
def test_residue_counts_ragflow_tenants(qa_engine, registry):
    registry.add_team("team_acc", qa_engine)
    _insert_tenant(qa_engine, "team_acc", "active")
    assert cleanup.residue(qa_engine, registry)["ragflow_tenants"] == 1


def test_retire_tenants_deletes_rows_and_skips_es_without_url(
    qa_engine, registry, recording_tenants, monkeypatch
):
    monkeypatch.delenv("AM_ACCEPT_ES_URL", raising=False)
    assert cleanup.retire_tenants(qa_engine, registry) == 1 and recording_tenants.retired == [
        "team_acc"
    ]
    assert (
        cleanup.residue(qa_engine, registry)["ragflow_tenants"] == 0
        and recording_tenants.es_calls == []
    )


def test_tenancy_scenario_listed():
    assert (
        "tenancy"
        in subprocess.run(
            ["bash", "scripts/acceptance/run.sh", "--dry-run"], capture_output=True, text=True
        ).stdout
    )
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/acceptance/test_cleanup.py tests/acceptance/test_kit.py`. Expected: `KeyError: 'ragflow_tenants'`, `AttributeError: module 'scripts.acceptance.cleanup' has no attribute 'retire_tenants'`, and `AssertionError` on the dry-run listing.
- [x] **Step 3: Implement** the scenario and cleanup step above. Every created scope, RAGFlow user and document is written to the registry before it is created. The scenario writes HTTP codes and counts to the evidence, never a token.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/acceptance tests/test_compose_env.py`. Expected: `0 failed`. `bash scripts/acceptance/run.sh --dry-run` lists 9 scenarios and makes no network call.
- [x] **Step 5: Live check.** `bash scripts/acceptance/run.sh --fleet up --only tenancy | tail -1` ends `ACCEPTANCE PASS ... scenarios=1/1 ... residue=0`; `$PY -m scripts.acceptance.kit --scan .acceptance/latest` prints `redaction ok`.
- [x] **Step 6: Commit.** `git add scripts/acceptance/scenarios/tenancy.py scripts/acceptance/cleanup.py scripts/acceptance/stack.py tests/acceptance/test_cleanup.py secrets.env.example tests/test_compose_env.py docs/usage/acceptance.md && git commit -m "test(acceptance): tenancy scenario and tenant cleanup"`

### Task P10-12: Retire the legacy shared-tenant path
**Findings:** ARCH-02   **Depends on:** P10-11; owner decision 13 (`status --json` shows `legacy` 0 on every deployment before this lands)

**Files:**
- Modify: `extensions/memory/ragflow_index.py` (`for_scope`: any status other than `active` raises `WORKSPACE_PREPARING` for the documents purpose; delete the service-view documents path and the legacy-name backfill; the memory purpose keeps the service key)
- Modify: `extensions/custom_services/langchain_agent/gateway/policy.py` (delete `RETRIEVAL_PIN_FIELDS`; the `owned_doc` and `retrieval` rows become `tenant`; the `dataset` scope remains only for the P0-4 `PUT /datasets/ID` strip and the `?type=web` deny; `TENANT_FAMILIES` merges into the allowlist)
- Modify: `extensions/custom_services/langchain_agent/gateway/datasets.py` (delete the shared-tenant pin helpers: `_workspace_retrieval_body`, `_workspace_dataset_ids_query`, `referenced_dataset_ids`, `dataset_document_ids` and its cache; keep the PUT strip and the web-upload deny)
- Modify: `extensions/custom_services/langchain_agent/gateway/ownership.py` (delete the cross-account marker paging and the personal-session marker requirement; team sessions keep the owner markers over the team tenant's chats and searches, including body ids)
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py` (no `RAGFLOW_API_KEY` read, no `state.ragflow_api_key`; `/healthz` replaces `ragflow_api_key` with `token_keys`, which fails when `AM_RAGFLOW_TOKEN_KEYS` is missing or does not parse)
- Modify: `extensions/custom_services/langchain_agent/app.py` (`/ready` also answers 503 when `RagflowTenants.from_env` is None)
- Modify: `docker-compose.platform.yml` (the gateway loses `RAGFLOW_API_KEY`), `scripts/platform_deploy.py` (`check_prerequisites` errors when `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_PROVISIONER_EMAIL` or `RAGFLOW_PROVISIONER_PASSWORD` is empty)
- Modify: `docs/architecture/ragflow-workspace-route-audit.md` (the ARCH-02 decision becomes "per-workspace tenants"; the shared-tenant tables move under "History"), `docs/architecture/ragflow-capability-layer.md`, `docs/architecture/component-status.md` (tenancy row: per-workspace tenants, the service key only for memory datasets, the retire index-drop step, the provisioner superuser)
- Test: create `tests/test_gateway_no_service_key.py`; modify `tests/test_gateway_policy.py`, `tests/test_gateway_scopes.py` (pin and variant cases now assert forwarding with the workspace token; deny-family and path-canonicalization cases stay; P10-8's legacy-session case over `DENIED_FAMILIES + TENANT_FAMILIES` becomes a native-session case over `DENIED_FAMILIES` only, because legacy sessions and `TENANT_FAMILIES` are gone), `tests/test_compose_env.py`, `tests/test_api_v1.py` (`healthz` names `token_keys`), `tests/test_platform_deploy.py`

**Interfaces:**
- Consumes: `TenantTokens.route_for` (P10-8); `RagflowTenants.from_env` (P10-5); `parse_key_ring` (P10-2); `check_prerequisites` (P6-2).
- Produces: `WorkspaceRoute.mode` is `native` or `preparing` only; the gateway's `create_app()` reads no RAGFlow service key; `RouteRule.scope` is one of `public, session, tenant, dataset, owned_chat, owned_search, deny`. `ragflow_tenants_cli rollback` keeps working on data, and a rolled-back scope answers `WORKSPACE_PREPARING` until it is migrated again.

- [x] **Step 1: Write the failing test**
```python
# tests/test_gateway_no_service_key.py
GW = ROOT / "extensions/custom_services/langchain_agent/gateway"


def test_gateway_never_reads_the_service_key():
    assert not [p.name for p in GW.glob("*.py") if "RAGFLOW_API_KEY" in p.read_text()]


def test_no_service_key_on_state(gateway):
    assert not hasattr(gateway.app.state, "ragflow_api_key")


def test_every_forward_uses_a_workspace_token(native):
    for path in ("/api/v1/datasets", "/api/v1/agents", "/api/v1/thumbnails?doc_ids=d1"):
        native.client.get(path)
    assert {c.headers["authorization"] for c in native.ragflow_calls} == {"Bearer tok-a"}


def test_legacy_binding_is_preparing(
    entered_legacy,
): ...  # non-active row with a directory dataset_id -> 503 WORKSPACE_PREPARING for GET and POST
def test_compose_gateway_has_no_service_key():
    gw = yaml.safe_load((ROOT / "docker-compose.platform.yml").read_text())["services"]["gateway"][
        "environment"
    ]
    assert "RAGFLOW_API_KEY" not in gw and "AM_RAGFLOW_TOKEN_KEYS" in gw


def test_healthz_checks_key_ring(gateway_factory):
    assert (
        "token_keys"
        in gateway_factory(token_keys="")
        .client.get("/healthz")
        .json()["error"]["details"]["failed"]
    )


# extensions/memory (append to test_server_corpus_tenants.py)
def test_legacy_scope_no_longer_served(
    srv,
): ...  # 'ready' row + legacy binding -> list_documents warning WORKSPACE_PREPARING; service_fake.calls == []
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_gateway_no_service_key.py extensions/memory/test_server_corpus_tenants.py -k "service_key or workspace_token or preparing or compose_gateway or healthz or no_longer_served"`. Expected: `AssertionError: ['app.py']` (it still reads the key), the legacy GET answers 200 with the service key, and the compose test fails on `RAGFLOW_API_KEY`.
- [x] **Step 3: Implement** the deletions under Files. Before editing, confirm the precondition on every deployment: `$PY -m extensions.memory.ragflow_tenants_cli status --json | jq .legacy` prints `0`, and record each result in the rc1 gate block.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_gateway_no_service_key.py tests/test_gateway_native.py tests/test_gateway_native_inventory.py tests/test_gateway_policy.py tests/test_gateway_scopes.py tests/test_web_gateway.py tests/test_api_v1.py tests/test_compose_env.py tests/test_platform_deploy.py extensions/memory/test_server_corpus_tenants.py tests/test_docs_truth.py`. Expected: `0 failed`. `wc -l extensions/custom_services/langchain_agent/gateway/*.py` shows every module at 500 lines or fewer and `datasets.py` smaller than before.
- [x] **Step 5: Live check.** `docker compose -f docker-compose.platform.yml up -d gateway`, then `docker compose -f docker-compose.platform.yml exec gateway printenv RAGFLOW_API_KEY; echo $?` prints `1`. `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18081/healthz` prints `200`. The exit-check curl loop (step 5 of the header) passes.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_index.py extensions/custom_services/langchain_agent/gateway/ extensions/custom_services/langchain_agent/app.py docker-compose.platform.yml scripts/platform_deploy.py tests/test_gateway_no_service_key.py tests/test_gateway_policy.py tests/test_gateway_scopes.py tests/test_compose_env.py tests/test_api_v1.py tests/test_platform_deploy.py extensions/memory/test_server_corpus_tenants.py docs/architecture/ragflow-workspace-route-audit.md docs/architecture/ragflow-capability-layer.md docs/architecture/component-status.md && git commit -m "feat!: retire the shared RAGFlow tenant; the gateway holds no service key (ARCH-02)"`

### Task P10-13: Re-enable Agents, Memories and Files for members; docs; 0.3.0-rc1
**Findings:** none   **Depends on:** P10-12, P10-8, P5-3, P0-6; owner decisions 14 and 18

**Files:**
- Modify (vendored, each with its notice line and ledger row): `ragflow/web/src/layouts/components/global-navbar.tsx` (delete P0-6's `visibleMenuItems` filter for `Routes.Agents`, `Routes.Memories` and `Routes.Files`; keep the Workbench and Guide links), `ragflow/web/src/pages/home/applications.tsx` (delete P0-6's member-mode removal of the Agents and Memories options), `ragflow/web/src/pages/agent/index.tsx` (the "Embed into site" menu item renders only when `!appConf.workbenchUrl`; see Deviations), `ragflow/UPSTREAM.md`
- Modify: `ragflow/web/src/layouts/components/__tests__/global-navbar.test.tsx`
- Modify: `extensions/memory/web/screens/team.js`, `extensions/memory/web/locales/en.json`, `extensions/memory/web/locales/zh.json` (key `team.sharedRagflowNote`)
- Modify: `extensions/memory/web/guide.html` (replace P0-6's "these navigation items are hidden" sentence in both languages)
- Create: `docs/usage/upgrading-to-0.3.md`; `docs/changelogs/<tag-date>-workspace-tenants-0.3.0-rc1.md`
- Modify: `docs/architecture/component-status.md`, `docs/architecture/overview.md`, `docs/usage/README.md`, `docs/changelogs/README.md`, `docs/plans/2026-11-17-github-refresh.md` (`### 0.3.0-rc1` gate block), `pyproject.toml` (`version = "0.3.0rc1"`), `uv.lock`

**Interfaces:**
- Consumes: `appConf.workbenchUrl` (the member-mode flag, unchanged); P0-6 test ids `nav-memory` and `nav-files`; P5-3 i18n and `tests/test_memory_web_i18n.py` parity; the P6-11 gate-block format.
- Produces:
  - In member mode the navbar shows Agents, Memories and Files; Settings stays Profile-only (P0-6 sidebar), and the API-token and embed dialogs stay unreachable.
  - Locale key `team.sharedRagflowNote`: EN "Agents, Memories and Files in a team workspace are shared by all members. Agents created by former members keep running until an owner deletes them." ZH 「团队空间中的智能体、记忆和文件由所有成员共享。前成员创建的智能体会继续运行，直到所有者将其删除。」
  - `guide.html` sentence: EN "Inside a workspace, Agents, Memories and Files belong to that workspace only." ZH 「在空间内，智能体、记忆和文件只属于该空间。」, followed by the shared-note sentence above.
  - `upgrading-to-0.3.md` (started here; P11-P13 extend it): owner decisions 11-14, deploy order (back up with `pg_dump -n agents_memory` and keep `AM_RAGFLOW_TENANT_SALT` with the backup; set the provisioner and the key ring; `platform_deploy.py up` applies 0015; `ragflow_tenants_cli reconcile`; `migrate --all --json` dry run; `--apply` in the window; `status` shows `legacy` 0; deploy rc1; `purge-legacy --all --apply` after acceptance), what is lost (manual chunk edits and disabled-chunk flags; chat history becomes Markdown for current members only), the ES shard cost, and the index-drop step after `retire`.

- [x] **Step 1: Write the failing test**
```tsx
// global-navbar.test.tsx (P0-6 file; member-mode expectations flip)
it('shows Agents, Memories and Files in member mode', () => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' };
  render(<GlobalNavbar />);
  expect(screen.getByTestId('nav-memory')).toBeInTheDocument();
  expect(screen.getByTestId('nav-files')).toBeInTheDocument();
  expect(screen.getByText('header.flow')).toBeInTheDocument();
});
```
```python
# tests/test_memory_web_i18n.py (append)
def test_shared_ragflow_note_in_both_locales():
    for lang in ("en", "zh"):
        assert _d(lang)["team.sharedRagflowNote"]  # P5-3 loader
    assert "team.sharedRagflowNote" in (WEB / "screens" / "team.js").read_text()


def test_guide_no_longer_says_hidden():
    g = (WEB / "guide.html").read_text()
    assert "are hidden" not in g and "已隐藏" not in g


# presence checks for the release record
#   .venv/bin/am --version | grep -E '^am 0\.3\.0rc1 '
#   grep -c '^### 0\.3\.0-rc1' docs/plans/2026-11-17-github-refresh.md
```
- [x] **Step 2: Run it to verify it fails.** Run `cd ragflow/web && npx jest --no-coverage src/layouts`, then `$PYTEST tests/test_memory_web_i18n.py -k "shared_ragflow or no_longer_says"`. Expected: `Unable to find an element by: [data-testid="nav-memory"]`, `KeyError: 'team.sharedRagflowNote'`, and the guide assertion failing; the version check prints nothing.
- [ ] **Step 3: Implement** the edits under Files. The embed item gate is one expression, like P0-6's filters. Rebuild `dist` through the Docker web stage (P1-4). Write the changelog with the rc1 dry-run counts (owner decision 11), the lost-data callouts, team-shared agents and the provisioner requirement; add the gate block with the P6-11 checkboxes plus two acceptance run ids (owner decision 18).
- [ ] **Step 4: Run to verify it passes.** Run `cd ragflow/web && npx jest --no-coverage src/layouts src/pages/home && npx tsc --noEmit`, `$PYTEST tests/test_memory_web_i18n.py tests/test_memory_web_api.py tests/test_vendored_ragflow.py`, `.venv/bin/ruff check .`, the full `env $DBENV $PY -m pytest -q -p no:cacheprovider -m "not e2e"` and `bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`, and `.venv/bin/am --version` prints `am 0.3.0rc1 (<short sha>)`.
- [ ] **Step 5: Live check.** As a member through :18081, the navbar shows Agents, Memories and Files, an agent created there appears for a second member of the same team and not for a member of another team, and the agent page has no "Embed into site" item. The Workbench team screen shows the shared note in EN and ZH. Then run `bash scripts/acceptance/run.sh --fleet up --require all` twice; both end `ACCEPTANCE PASS ... scenarios=9/9 not_configured=0 ... residue=0`, and both run ids go into the gate block. CI is green on the exact commit.
- [x] **Step 6: Commit.** `git add ragflow/web/src/layouts/components/global-navbar.tsx ragflow/web/src/pages/home/applications.tsx ragflow/web/src/pages/agent/index.tsx ragflow/web/src/layouts/components/__tests__/global-navbar.test.tsx ragflow/UPSTREAM.md extensions/memory/web/screens/team.js extensions/memory/web/locales/en.json extensions/memory/web/locales/zh.json extensions/memory/web/guide.html tests/test_memory_web_i18n.py docs/architecture/component-status.md docs/architecture/overview.md docs/usage/upgrading-to-0.3.md docs/usage/README.md docs/changelogs docs/plans/2026-11-17-github-refresh.md pyproject.toml uv.lock && git commit -m "feat(ui): members get Agents, Memories and Files in their workspace tenant; 0.3.0-rc1 notes"`. The owner ticks the gate and pushes `v0.3.0-rc1`; the worker does not tag.

## Phase exit

Exit run 2026-11-21 on the main QA database (owner decision 23: no 0.3.0-rc1 version, tag,
two-pass acceptance or gate block; those belong to the 0.3.0 release, so P10-13 Steps 3-5 and the
first box below stay open). Evidence, fixes and open items:
[`../../changelogs/2026-11-20-rescue-p10.md`](../../changelogs/2026-11-20-rescue-p10.md). The
targeted sets of P10-6, P10-7 and P10-9 Step 4 passed when they ran; today they share files with
the row-level-security test debt that the 0.3.0 release exit owns (see the changelog).

- [ ] Exit check items 1-6 above pass on the execution branch, and their output is pasted (secrets redacted) into the `### 0.3.0-rc1` gate block.
- [x] `tests/test_migrate_packaging.py` passes: 0011-0016 are contiguous and every one of them ships its `rollback/<name>.down.sql`.
- [x] `ragflow/UPSTREAM.md` has a row for every vendored file changed in P10-1 and P10-13, each code file carries the notice line, and `tests/test_vendored_ragflow.py` passes.
- [x] Every new or touched product file is 500 lines or fewer (`tests/test_repository_layout.py` passes with no new `KNOWN_EXCEPTIONS`).
- [x] `ragflow_tenants_cli status --json` reports `legacy` 0, `failed` 0 and `migrating` 0 on every deployment, and `purge-legacy --all` was run after acceptance (its counts are in the changelog).
- [x] `docs/architecture/component-status.md`, `ragflow-workspace-route-audit.md`, `ragflow-capability-layer.md`, `docs/usage/operations.md` and `docs/usage/upgrading-to-0.3.md` match the behavior, and the changelog is indexed in `docs/changelogs/README.md`.
- [x] The tracker marks P10 done, a history line is appended, and `docs/plans/README.md` shows Phase 10 done.

## Deviations from skeleton
1. **P10-1 also edits `ragflow/docker/docker-compose.yml`.** A server bound to `127.0.0.1` inside the RAGFlow container cannot be reached through the published port, so the container sets `ADMIN_SVR_HOST=0.0.0.0` while P6-3's `RAGFLOW_BIND_HOST` keeps the host side on loopback. The native default stays `127.0.0.1`. The cross-tenant live test registers its two throwaway users with P8-2's helpers and deletes them through the admin API with the provisioner credentials, so it needs owner decision 12 before it can pass.
2. **Compose wiring for every tenancy variable lands in P10-5**, the first task that owns `docker-compose.platform.yml`. P10-2 and P10-3 add their names to `secrets.env.example`, `gen_secrets.sh` (secrets only) and `tests/test_compose_env.py`. The gateway gets `AM_RAGFLOW_TOKEN_KEYS` in P10-5 and starts reading it in P10-8. `RAGFLOW_ADMIN_URL` is a new name (O1) added in P10-3.
3. **P10-4 owns the `MODEL_UNAVAILABLE` row**, as the alignment table fixes. If P8-6 already added a row with that code for the assistant's model failure, Step 3 keeps that row and adds only the reasons used here; Step 1's assertions hold either way.
4. **No `WorkspacePreparing` or `TenantBusy` classes.** Preparing scopes raise `MemoryError(code="WORKSPACE_PREPARING")`, and lock contention uses `pg_try_advisory_lock`, answered as preparing. `request_tenant` provisions synchronously once and never raises on an admin outage.
5. **P10-6 also edits `interface-contract.md` §9** for the `ragflow_status` field and the two new codes, because the skeleton's §9 owner list names P10-6 but its file list omits the contract. The documents-binding cache is keyed by `(scope_id, purpose, mode)`, because P3-2's "binding rows never change" no longer holds at cutover and rollback.
6. **P10-7 also removes the platform's `AGENTS_MEMORY_RAGFLOW_MCP_URL`** from `docker-compose.platform.yml`, `secrets.env.example` and `tests/test_compose_env.py`, and fixes every remaining `ragflow_mcp` reference in `extensions/custom_services/langchain_agent/README.md` and `docs/architecture/`. The variable has no reader once `ragflow_mcp.py` is gone.
7. **P10-8 also edits `tests/test_gateway_policy.py` and `tests/test_gateway_scopes.py`.** The P0-2 inventory test pins the exact allowlist, and the P0-3 denied test must keep covering the reopened families in legacy sessions. `DENIED_FAMILIES` keeps only the always-denied pairs, so P8-12's live repro list stays valid in native mode, and the reopened pairs move to `TENANT_FAMILIES`. `classify` keeps its signature: the `tenant` scope's authorizer denies outside native mode. Following the alignments, no session columns and no re-entry are added; the session takes `dataset_id` from the live directory row.
8. **P10-9's settle wait is a CLI flag (`--settle-s`, default 10)**, not O1's `AM_MIGRATE_SETTLE_S`, so no environment variable is added.
9. **P10-10 runs the chats step from the CLI `migrate` command, after the documents cutover**, because its file list excludes `ragflow_migrate.py`. The step is resumable through its own items. The export folder label is an EN/ZH pair in `error_catalog.LABELS`, the sanctioned string table, which P11 can reuse for the default dataset label.
10. **P10-11 adds `AM_ACCEPT_ES_URL`** to `secrets.env.example` and `tests/test_compose_env.py`, per the tenancy env alignment. The suite now has 9 scenarios, so the rc1 gate expects `scenarios=9/9`.
11. **P10-12 reads "the marker-string ownership" as the shared-tenant marker machinery**: paging every account's chats and requiring markers in personal sessions. Team sessions keep the owner markers over their own tenant's chats and searches (including body ids), because O1 keeps chats private per account inside a team. P10-12 also edits `tests/test_api_v1.py` (the P4-5 `/healthz` test names `ragflow_api_key`) and `tests/test_platform_deploy.py` (the preflight requires the tenancy variables). After P10-12 a rolled-back scope answers `WORKSPACE_PREPARING` instead of being served on the shared tenant.
12. **P10-13 also edits `ragflow/web/src/pages/agent/index.tsx`.** Reopening Agents exposes the agent page's "Embed into site" item, which needs `/system/tokens` (denied). Gating it on `appConf.workbenchUrl` keeps the embed dialog hidden as the skeleton requires. The chat page's embed button was outside this phase and was not checked here.
13. **Dropped from O1:** `list_datasets` and `dataset_ids` (O1-7; P11 owns datasets), `native_policy.py`, the `nativeWorkspace` flag, the `ragflow_scope`/`ragflow_mode` session columns, forced closing of open streams, the account-deletion and team-restore hooks, and the `DATASET_PROTECTED` code. Dataset create and delete stay denied at the gateway.
