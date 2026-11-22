# Phase 5: Human surfaces: sessions, task screens, bilingual, RAGFlow member mode

- **Release:** 0.2.0-rc2.
- **Goal:** deliver the human-facing surfaces.
  - Gateway sessions are stored in Postgres, sealed, and never mint a key.
  - The Workbench is a set of task screens: Sign in, Workspaces, Team, Annotations, Memory and
    Access keys. Every screen ships in EN and ZH, with light and dark themes.
  - One CSP-safe bilingual guide.
  - Two-way language sync with RAGFlow.
  - A workspace chip in RAGFlow member mode.
- **Why this order:** the UI consumes `/am/v1` (P4-5, P4-6), `message_zh` (P4-2), the renamed
  tools (P4-4) and the session API (P5-1, P5-2). Built after those, it is built once, on the
  final contract.
- **Depends on phases:** P0 (P0-3, P0-5, P0-6), P1 (P1-1), P3 (P3-6, P3-9), P4 (P4-2, P4-4,
  P4-5, P4-6).
- **Conventions for this phase:**
  - Commands run from the execution-worktree root with the project venv active.
  - `<qa dsn>` is a loopback database named `qa` or `test`. DB suites run with
    `AGENTS_MEMORY_REQUIRE_DB=1`.
  - The live stack is the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing),
    RAGFlow native on :9380, the platform on :8009 and the gateway on :18081. Credentials come
    from `source scripts/secrets.sh`. Transcripts show `<personal-key>` and `<session-token>`, never a value.
  - Line references are to `0e8de3a`. Files created or split by earlier phases are named by
    their owning task.
- **Exit check:**

  ```bash
  AGENTS_MEMORY_REQUIRE_DB=1 AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> pytest -q \
    tests/test_memory_web_api.py tests/test_memory_web_i18n.py tests/test_web_gateway_sessions.py \
    tests/test_web_gateway_identity.py tests/test_web_gateway_workbench.py \
    extensions/custom_services/langchain_agent/gateway/test_sessions.py
  # -> all passed, 0 skipped
  for f in $(git ls-files 'extensions/memory/web/*.js' 'extensions/memory/web/screens/*.js'); do node --check $f || exit 1; done
  # -> exit 0
  (cd ragflow/web && npx jest src/layouts/components/__tests__ src/locales/__tests__ && npm run build)
  # -> all suites pass; build exits 0
  # Live 4: sign in by email at http://127.0.0.1:18081/workbench
  #   -> the GET /am/v1/keys count is the same before and after
  # Live 5: restart the gateway (container or process)
  #   -> the old cookie still gets 200 on GET /workbench/session
  psql "<qa dsn>" -tc "select count(*) from agents_memory.gateway_sessions where position(convert_to('sk_am_','UTF8') in sealed_credential) > 0"
  # -> 0
  AM_UI_E2E=1 pytest -m e2e tests/ui
  # -> passes in EN and ZH and in light and dark; PNGs land under docs/review/<date>-ui-rescue/
  ```

## Shared vocabulary for this phase

These labels come from the contract glossary and are binding on every screen, the guide and
the RAGFlow chip. A test in P5-3 rejects the retired words.

| Concept | EN | ZH |
|---|---|---|
| App | agents-memory | agents-memory |
| Workspace / Personal / Team | Workspace / Personal workspace / Team workspace | 空间 / 个人空间 / 团队空间 |
| Dataset / Document | Dataset / Document | 知识库 / 文档 |
| Owner / Member / Account | Owner / Member / Account | 所有者 / 成员 / 账户 |
| Access key / Pinned key | Access key / Pinned key | 访问密钥 / 固定空间密钥 |
| Annotation / Memory | Annotation / Memory | 批注 / 记忆 |
| Sign in / Sign out | Sign in / Sign out | 登录 / 退出登录 |

Retired in human text (EN or ZH values): `工作空间`, `工作区`, `文档集`, `调查工作台`, `corpus`,
`Workbench`, `Space` as a standalone word, `Disconnect`, and any invite wording (`invite`,
`邀请`) on the UI.

## Tasks

### Task P5-1: Postgres gateway session store with sealed credentials (0015)
**Findings:** PROJ-11, ARCH-07, USER-07, TEST-07, SECU-06, CODE-12   **Depends on:** P0-5, P3-6, P4-5, P3-10

**Files:**
- Create: `extensions/memory/migrations/0015_gateway_sessions.sql`
- Create: `extensions/memory/migrations/rollback/0015_gateway_sessions.down.sql` (drops `gateway_sessions` and deletes 0015's `schema_migrations` row; every open gateway session ends; hand-run with the owner DSN, asserted packaged by `tests/test_migrate_packaging.py`)
- Modify: `extensions/memory/migrations/README.md` (add the 0015 row after the 0014 row)
- Modify: `extensions/custom_services/langchain_agent/gateway/sessions.py` (replace
  `InMemorySessionStore` from P0-2 with `PgSessionStore`, plus the seal helpers)
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py` (lifespan: store, sweeper
  task, dispose; every session read and write goes through the store; 503 without a store)
- Modify: `extensions/custom_services/langchain_agent/gateway/datasets.py` (`dataset_document_ids`
  cache bound, from `web_gateway.py:383-418` at 0e8de3a)
- Modify: `extensions/memory/web_api.py:70-81` (`call`: ToolError and unexpected errors)
- Modify: `tests/conftest.py` (the P0-2 `gateway` and `entered` fixtures build
  `create_app(session_store=PgSessionStore(qa_engine))` and carry `requires_db`)
- Modify: `pyproject.toml`, `uv.lock` (declare `cryptography` directly; it is already locked at
  50.0.2 through PyJWT, so the lock only gains the root edge)
- Modify: `docker-compose.platform.yml:71-81` (gateway env adds
  `AGENTS_MEMORY_DSN: postgresql://am_app:${AM_APP_PASSWORD}@postgres:5432/agents_memory` and
  `depends_on: postgres: condition: service_healthy`)
- Docs: `docs/usage/platform-deployment.md` (a "Sessions" paragraph after line 31: Postgres,
  survive restarts, 5 per account, 8 h, sweeper, 503 without a DSN);
  `docs/architecture/component-status.md:44` (replace "Sessions are process-local and require
  one gateway worker.")
- Test: `extensions/custom_services/langchain_agent/gateway/test_sessions.py` (new),
  `tests/test_web_gateway_sessions.py` (new), `tests/test_memory_web_api.py`

**Interfaces:**
- Consumes: P0-2 `gateway/app.py create_app()`, the `state`-first session helpers and the
  `gateway`/`entered` harness; `extensions.memory.db.create_engine`;
  `extensions.memory._dsn.resolve_dsn(APP_DSN_ENV, required=False)`; P4-2
  `error_body(code, lang="en", details=None, request_id=None)` and the codes `STORE_UNAVAILABLE`,
  `VALIDATION_ERROR`, `INTERNAL_ERROR`; `requires_db` from `extensions/memory/_repo_test_support.py`.
- Produces (in `gateway/sessions.py`):
  - `SESSION_TTL_S = 8 * 60 * 60`, `MAX_SESSIONS_PER_ACCOUNT = 5`, `DOCUMENT_CACHE_LIMIT = 256`
    (the last one in `gateway/datasets.py`).
  - `class WorkspaceSession(TypedDict)`: `account_id: str`, `account_label: str`,
    `workspace_id: str`, `workspace_name: str`, `workspace_kind: Literal["personal","team"]`,
    `dataset_id: str | None`, `credential_kind: Literal["personal_key","session"]`,
    `credential: str`, `expires_at: float`. `credential` is plaintext in process only and is
    never persisted unsealed. This
    replaces P0-2's `key_ref`.
  - `def session_hash(session_id: str) -> str` (sha256 hex).
  - `def seal(session_id: str, plaintext: str) -> bytes` and
    `def unseal(session_id: str, sealed: bytes) -> str`. `unseal` raises `ValueError` on a wrong
    id or tampering.
  - `class PgSessionStore(engine: sa.Engine, *, max_per_account: int = MAX_SESSIONS_PER_ACCOUNT)`
    with:
    - `classmethod from_env() -> PgSessionStore | None`
    - `put(session_id: str, session: WorkspaceSession, ttl_s: int = SESSION_TTL_S) -> None`
    - `get(session_id: str) -> WorkspaceSession | None`
    - `delete(session_id: str) -> None`
    - `sweep() -> int`
    - `dispose() -> None`
  - `async def sweep_loop(store: PgSessionStore, interval_s: float = 300.0) -> None`
  - `create_app(session_store: PgSessionStore | None = None) -> FastAPI`. `None` means
    `PgSessionStore.from_env()`. If that is also `None`, every `/workbench/session*` route and
    every cookie-carrying `/api`/`/v1` request returns 503 `STORE_UNAVAILABLE`.

Migration table (binding; idempotent, no GRANTs because `ALTER DEFAULT PRIVILEGES` covers
`am_app`, as noted in 0008):

| Column | Type |
|---|---|
| `session_hash` | `text PRIMARY KEY CHECK (session_hash ~ '^[0-9a-f]{64}$')` |
| `account_id`, `account_label` | `text NOT NULL` (label = email, else user_id) |
| `workspace_id`, `workspace_name` | `text NOT NULL` |
| `workspace_kind` | `text NOT NULL CHECK (workspace_kind IN ('personal','team'))` |
| `dataset_id` | `text NULL` |
| `credential_kind` | `text NOT NULL CHECK (credential_kind IN ('personal_key','session'))` |
| `sealed_credential` | `bytea NOT NULL` |
| `created_at` | `timestamptz NOT NULL DEFAULT now()` |
| `expires_at` | `timestamptz NOT NULL` |
| indexes | `(account_id, created_at)`, `(expires_at)` |

- [x] **Step 1: Write the failing test**

```python
# extensions/custom_services/langchain_agent/gateway/test_sessions.py
def test_seal_round_trip_binds_to_session_id():
    sealed = seal("sid-A" * 8, "sk_am_" + "a" * 40)
    assert b"sk_am_" not in sealed and unseal("sid-A" * 8, sealed) == "sk_am_" + "a" * 40
    with pytest.raises(ValueError):
        unseal("sid-B" * 8, sealed)


@requires_db
def test_put_get_survives_a_new_store_instance(engine):  # a fresh instance == restart
    sid = secrets.token_urlsafe(32)
    PgSessionStore(engine).put(sid, _session(account="acct_t1"), ttl_s=60)
    got = PgSessionStore(engine).get(sid)
    assert got["dataset_id"] == "ds_1" and got["credential"] == "sk_am_" + "k" * 40
    row = _raw(engine, "acct_t1")
    assert (
        row.session_hash == hashlib.sha256(sid.encode()).hexdigest()
        and b"sk_am_" not in row.sealed_credential
    )


@requires_db
def test_per_account_cap_keeps_the_newest_five(engine):
    store = PgSessionStore(engine)
    sids = [secrets.token_urlsafe(32) for _ in range(6)]
    for s in sids:
        store.put(s, _session(account="acct_cap"), ttl_s=60)
    assert store.get(sids[0]) is None and store.get(sids[5]) is not None


@requires_db
def test_expired_rows_go_on_get_and_on_sweep(engine):
    store = PgSessionStore(engine)
    store.put("e1" * 22, _session(account="acct_exp"), ttl_s=-1)
    store.put("e2" * 22, _session(account="acct_exp"), ttl_s=-1)
    assert store.get("e1" * 22) is None and store.sweep() >= 1
```

```python
# tests/test_web_gateway_sessions.py (recording fake platform/RAGFlow; real QA Postgres)
@requires_db
def test_session_survives_gateway_restart(make_gateway):
    with make_gateway() as g1:
        cookie = g1.enter("team_a").cookies["am_workspace_session"]
    with make_gateway() as g2:
        g2.client.cookies.set("am_workspace_session", cookie)
        assert g2.client.get("/workbench/session").status_code == 200


def test_without_a_dsn_session_routes_fail_closed(gateway_without_store):
    r = gateway_without_store.get("/workbench/session")
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"


@requires_db
def test_document_cache_is_bounded(entered):  # 300 distinct dataset ids
    for i in range(300):
        entered.run(dataset_document_ids(entered.state, f"ds-{i}"))
    assert len(entered.state.dataset_document_cache) <= 256
```

```python
# tests/test_memory_web_api.py
def test_tool_error_is_400_validation_error():  # fake server raises ToolError("bad")
    assert _call_with(ToolError("bad")).json()["error"]["code"] == "VALIDATION_ERROR"


def test_unexpected_failure_is_500_and_logged(caplog):  # fake server raises KeyError("x")
    r = _call_with(KeyError("x"))
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "memory tool" in caplog.text and r.json()["error"]["request_id"] in caplog.text
```

- [x] **Step 2: Run it to verify it fails.**
  `AGENTS_MEMORY_REQUIRE_DB=1 AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> pytest -q extensions/custom_services/langchain_agent/gateway/test_sessions.py tests/test_web_gateway_sessions.py tests/test_memory_web_api.py -k "seal or survives or cap or expired or fail_closed or bounded or tool_error or unexpected"`.
  Expected: ImportError for `PgSessionStore`/`seal`, and the 500 test receives 400.
- [x] **Step 3: Implement.**
  - `0015_gateway_sessions.sql` creates the table above with `CREATE TABLE IF NOT EXISTS` and
    `CREATE INDEX IF NOT EXISTS`.
  - `seal` derives the key with
    `HKDF(SHA256(), 32, salt=None, info=b"agents-memory gateway session v1").derive(session_id.encode())`,
    uses AES-GCM with a 12-byte random nonce and AAD = `session_hash(session_id).encode()`, and
    stores `nonce || ciphertext`. `unseal` maps `InvalidTag` to `ValueError`.
  - `put` runs one transaction: upsert, then
    `DELETE ... WHERE account_id = :a AND session_hash NOT IN (SELECT session_hash ... ORDER BY created_at DESC LIMIT :cap)`.
  - `get` deletes and returns `None` for an expired row, and returns `None` for a row that will
    not unseal.
  - `sweep` is `DELETE ... WHERE expires_at <= now()`.
  - Every store call from async code goes through `run_in_threadpool`.
  - In the lifespan, start `sweep_loop` only when a store exists. Cancel it and call `dispose()`
    on shutdown. Delete `InMemorySessionStore` and the "intentionally process-local" comment.
  - After an insert into `dataset_document_cache`, evict the entry with the smallest
    `expires_at` while `len > DOCUMENT_CACHE_LIMIT`.
  - `web_api.call` catches errors in this order:
    1. `ToolError` returns 400 `VALIDATION_ERROR`.
    2. `RuntimeError` keeps returning 503, now as `STORE_UNAVAILABLE`.
    3. Any other `Exception` runs `logger.exception("memory tool %s failed request_id=%s", name, rid)`
       and returns 500 `INTERNAL_ERROR` carrying the same `request_id`.
  - No gate edit: `bash scripts/gate_local.sh --only platform-db` runs `extensions/custom_services/langchain_agent/gateway`, `tests/test_web_gateway.py`, `tests/test_web_gateway_sessions.py`, `tests/test_gateway_scopes.py` and `tests/test_gateway_hardening.py` against the QA Postgres, including the P0-3 warm-cache removal test (`test_gateway_scopes.py::test_first_request_after_removal_is_denied_even_when_warm`).
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command without `-k`, plus
  `tests/test_gateway_scopes.py tests/test_web_gateway.py`, and then `bash scripts/ci/run_memory_gates.sh`.
  Expected: all pass, 0 skipped, and the gates apply 0015.
- [x] **Step 5: Live check.**
  - `python -m extensions.memory.migrate` lists `0015_gateway_sessions.sql` as applied on the
    platform DB.
  - Start the gateway on :18081 with `AGENTS_MEMORY_DSN` set. Enter a workspace in the browser
    and copy `am_workspace_session` from DevTools as `$C`.
  - Restart the gateway. `curl -s -o /dev/null -w '%{http_code}\n' -b "am_workspace_session=$C" http://127.0.0.1:18081/workbench/session`
    prints `200`.
  - `psql "$AGENTS_MEMORY_DSN" -tc "select count(*) from agents_memory.gateway_sessions where position(convert_to('sk_am_','UTF8') in sealed_credential) > 0"`
    prints `0`.
  - Start the gateway without `AGENTS_MEMORY_DSN`. The same curl prints `503`.
- [x] **Step 6: Commit.**
  `git add extensions/memory/migrations/0015_gateway_sessions.sql extensions/memory/migrations/rollback/0015_gateway_sessions.down.sql tests/test_migrate_packaging.py extensions/memory/migrations/README.md extensions/custom_services/langchain_agent/gateway extensions/memory/web_api.py tests/conftest.py tests/test_web_gateway_sessions.py tests/test_memory_web_api.py pyproject.toml uv.lock docker-compose.platform.yml docs/usage/platform-deployment.md docs/architecture/component-status.md`
  then `git commit -m "feat(gateway): Postgres session store with sealed credentials (0015)"`.

### Task P5-2: Gateway sessions without key minting (session token or personal key); remove GoTrue and Supabase
**Findings:** IX-UI-U-05, IX-HTTP-10, FULL-07, USER-11, owner decision 7   **Depends on:** P5-1, P4-5, P3-10, P3-11

**Files:**
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py` (`/workbench/session`
  GET/PUT/DELETE plus the POST alias; the conf.json branch, from `web_gateway.py:1025-1034`)
- Modify: `extensions/custom_services/langchain_agent/gateway/sessions.py` (credential lookup;
  a platform 401 ends the session; the directory check moves to `GET /am/v1/workspaces`)
- Modify: `extensions/custom_services/langchain_agent/gateway/proxy.py` (identity injection
  guard on the `/am/` forward, from `web_gateway.py:787-797` at 0e8de3a)
- Delete: `extensions/custom_services/langchain_agent/auth/gotrue.py`, `auth/jwt_verify.py`,
  `auth/provisioning.py`, `scripts/supabase_login.py`, `scripts/verify_supabase.sh`,
  `docs/SUPABASE_PIGSTY_INTEGRATION.md`, `docs/architecture/supabase-stack.md`
- Modify: `auth/__init__.py` (docstring: native accounts and keys only); `auth/live_principal.py`
  (the JWT branch goes: any bearer that is not `sk_am_` or `ams_` is 401 `UNAUTHORIZED` with no
  network call); `extensions/auth/principal.py` (delete `principal_from_claims`;
  `AuthMethod = Literal["session", "api_key"]`); `app_routes_auth.py` (delete root `/refresh`;
  `/me` reports `session|key`); `app_aliases.py`; `error_handlers.py`/`error_catalog.py` (drop
  the `jwt_verify.AuthError` mapping)
- Modify: `docker-compose.platform.yml` (delete `SUPABASE_URL`, `SUPABASE_ANON_KEY`);
  `secrets.env.example` (delete the HOSTED SUPABASE block at :174-190 and the removed
  self-hosted note at :54-56); `scripts/secrets.sh:129`; `scripts/gen_secrets.sh:12-13,144`;
  `scripts/start_all.sh:49-50`; `scripts/chat_with_agent.py` (bearer from
  `AGENTS_MEMORY_API_KEY` instead of `SUPABASE_USER_JWT`)
- Modify: `pyproject.toml`/`uv.lock` (drop `pyjwt` when
  `git grep -nE "^\s*(import|from) jwt" -- extensions scripts tests` is empty)
- Modify the tests that patch GoTrue or set `SUPABASE_*`: `tests/test_auth_lib.py` (GoTrue
  cases deleted), `tests/test_a2a_boundary.py:215-250`, `tests/test_chat_session_store.py:104`,
  `tests/test_cli_auth_e2e.py`, `tests/test_orchestrator_slice_e2e.py`,
  `tests/test_d06_soak_runner.py`, `tests/test_auth_app.py`, `test_provision_key.py`,
  `test_teams_api.py`, `extensions/memory/test_cli_login.py`, `scripts/ci/run_workbench_*.py`
- Docs: `docs/architecture/ragflow-workspace-route-audit.md` (an "Identity injection"
  paragraph with the path table below, and the XSS residual risk);
  `docs/usage/workspaces-and-annotations.md:10-45` (sign in by email, access keys are for agents,
  sessions survive restarts, no key is created at sign-in)
- Docs (Supabase removal): `CLAUDE.md` and `AGENTS.md` ("What this is": Postgres with native
  accounts, not "fronted by Supabase"; the `supabase_login.py` and `SUPABASE_USER_JWT` lines in
  Common commands go), `README.md`, `README_zh.md`, `SECRETS.md`, `docs/index.md`,
  `docs/README.md`, `docs/usage/README.md`, `docs/usage/platform-deployment.md`, and every
  `docs/architecture/*.md` that names Supabase or GoTrue (`overview.md`, `orchestrator.md`,
  `agent-services.md`, `shared-memory-fit.md`, `repository-layout.md`,
  `memory-and-persistence.md`, `component-status.md`, `team-shared-memory.md`,
  `testing-and-development.md`, `README.md`)
- Test: `tests/test_web_gateway_sessions.py`, `tests/test_web_gateway_identity.py` (new),
  `tests/test_no_supabase.py` (new)

**Interfaces:**
- Consumes:
  - P5-1 store and `WorkspaceSession`.
  - P4-5 `GET /am/v1/me` → `{user_id, email, auth_method, key_kind, pinned_workspace_id}`.
  - P4-5 `GET /am/v1/workspaces` → `{workspaces: [{workspace_id, kind, name, role, dataset_id, is_default}]}`.
  - P4-5 `POST /am/v1/tools/list_documents {workspace_id, limit}` → `{workspace_id, dataset_id, ...}`,
    which lazily binds the dataset (P3-2).
  - P4-2 codes: `NO_SESSION`, `PINNED_KEY_NOT_ALLOWED`, `WORKSPACE_NOT_AVAILABLE`,
    `VALIDATION_ERROR`, `RAGFLOW_UNAVAILABLE`.
  - P0-5's same-origin check and SameSite=Strict cookie.
- Produces:
  - `PUT /workbench/session`. Body: `{workspace_id?: str}`.
    Headers: `Authorization: Bearer <personal key | session token>`, or no Authorization
    plus the current cookie and `X-AM-Workbench: 1`, which re-uses the sealed credential to
    switch workspaces.
    - Credential kind: `personal_key` for `sk_am_`, `session` for `ams_`; anything else is
      401 `UNAUTHORIZED` before any platform call.
    - Returns 200 `{workspace_id, workspace_name, dataset_id, expires_at, language}`, rotates
      the cookie id and deletes the old row.
    - When `workspace_id` is omitted, the session opens the personal workspace and skips dataset
      preparation (sign-in). When it is given, the gateway prepares the dataset and returns
      503 `RAGFLOW_UNAVAILABLE` if it cannot.
    - A pinned key returns 403
      `PINNED_KEY_NOT_ALLOWED`. A workspace outside the directory returns 404
      `WORKSPACE_NOT_AVAILABLE`.
  - `GET /workbench/session` returns the same shape, or 401 `NO_SESSION`. It returns 404
    `WORKSPACE_NOT_AVAILABLE` when the session's workspace left the directory; the session is
    kept, so a PUT can switch. `language` is the `am_ui_language` cookie value or `null`.
  - `DELETE /workbench/session` returns 204 and clears the cookie. When
    `credential_kind == "session"` it also calls platform `DELETE /am/v1/auth/session` with the
    credential (failures are logged, the cookie is still cleared).
  - A 401 from the platform on any call made with the session credential deletes the row and
    answers 401 `NO_SESSION`.
  - PUT keeps P0-5's checks for the old POST: the same-origin check and `Content-Type:
    application/json` (415 otherwise).
  - `POST /workbench/session` is an alias of PUT, sending `Deprecation: true` and
    `Link: </workbench/session>; rel="successor-version"`.
  - `async def credential_for(state, session_id: str, session: WorkspaceSession) -> str`
    only unseals the credential.
  - `WORKBENCH_HEADER = "x-am-workbench"`, `IDENTITY_PATH_RE`, and
    `def may_inject_identity(method: str, url_path: str, headers: Mapping[str, str]) -> bool`.
  - conf.json gains `workspaceName` and `workspaceKind` when a valid session cookie is present.

Identity injection allowlist (binding; anything else never receives the session credential):

```python
IDENTITY_PATH_RE = re.compile(
    r"^/am/v1/(me|workspaces|keys(/[^/]+(/rotate)?)?"
    r"|teams(/[^/]+(/(members(/[^/]+)?|transfer|retention(/runs)?))?)?"
    r"|tools/[a-z_]+)$"
)
# inject iff headers[WORKBENCH_HEADER] == "1" and IDENTITY_PATH_RE.fullmatch(path)
# and the caller sent no Authorization header (a caller's own header always wins).
```

- [x] **Step 1: Write the failing test**

```python
# tests/test_web_gateway_sessions.py
SO = {"Origin": "http://testserver"}  # P0-5 same-origin check for cookie-bearing writes


@requires_db
def test_session_sign_in_mints_no_key(
    entered_by_session,
):  # Bearer ams_…, fake /am/v1/me auth_method "session"
    r = entered_by_session.response
    assert r.status_code == 200 and set(r.json()) == {
        "workspace_id",
        "workspace_name",
        "dataset_id",
        "expires_at",
        "language",
    }
    assert (
        r.json()["workspace_id"] == "u_a" and r.json()["dataset_id"] is None
    )  # personal, no preparation
    assert not [
        c
        for c in entered_by_session.platform_calls
        if c.url.path in ("/am/v1/keys", "/provision-key")
    ]


@requires_db
def test_pinned_key_cannot_open_a_session(
    make_gateway,
):  # fake /am/v1/me: pinned_workspace_id="team_a"
    r = make_gateway().put_session(bearer="sk_am_pinned", body={"workspace_id": "team_a"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "PINNED_KEY_NOT_ALLOWED"


@requires_db
def test_platform_401_ends_the_session(entered_by_session):
    entered_by_session.on("/am/v1/workspaces", answer_401)
    sid = entered_by_session.client.cookies["am_workspace_session"]
    r = entered_by_session.client.get("/workbench/session")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NO_SESSION"
    assert entered_by_session.store.get(sid) is None


@requires_db
def test_delete_revokes_the_platform_session(entered_by_session):
    bearer = entered_by_session.bearer
    assert entered_by_session.client.delete("/workbench/session", headers=SO).status_code == 204
    last = entered_by_session.platform_calls[-1]
    assert (last.method, last.url.path) == ("DELETE", "/am/v1/auth/session")
    assert last.headers["authorization"] == f"Bearer {bearer}"


@requires_db
def test_row_swept_mid_request_is_401_no_session(entered_by_session):  # a sweep during a request
    entered_by_session.on("/am/v1/workspaces", delete_session_row_then_answer_200)
    r = entered_by_session.client.get("/workbench/session")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NO_SESSION"


@requires_db
def test_switch_reuses_the_sealed_credential_and_rotates_the_cookie(entered):
    old = entered.client.cookies["am_workspace_session"]
    r = entered.client.put(
        "/workbench/session", json={"workspace_id": "team_a"}, headers={"X-AM-Workbench": "1", **SO}
    )
    assert r.status_code == 200 and r.json()["dataset_id"] == "ds-a"
    assert entered.client.cookies["am_workspace_session"] != old and entered.store.get(old) is None


@requires_db
def test_delete_is_204_and_post_alias_is_deprecated(entered):
    r = entered.client.post(
        "/workbench/session", json={"workspace_id": "team_a"}, headers={"X-AM-Workbench": "1", **SO}
    )
    assert r.status_code == 200 and r.headers["deprecation"] == "true"
    assert (
        entered.client.put(
            "/workbench/session", content="{}", headers={"Content-Type": "text/plain", **SO}
        ).status_code
        == 415
    )
    assert entered.client.delete("/workbench/session", headers=SO).status_code == 204
    assert entered.client.get("/workbench/session").json()["error"]["code"] == "NO_SESSION"
```

```python
# tests/test_web_gateway_identity.py
@pytest.mark.parametrize(
    "path,hdr,expected",
    [
        ("/am/v1/teams/team_a/members", {"x-am-workbench": "1"}, True),
        ("/am/v1/tools/list_annotations", {"x-am-workbench": "1"}, True),
        ("/am/v1/teams", {}, False),  # cross-site form or the RAGFlow SPA
        ("/am/v1/auth/session", {"x-am-workbench": "1"}, False),
        ("/am/v1/tools/../keys", {"x-am-workbench": "1"}, False),
        ("/teams", {"x-am-workbench": "1"}, False),  # root aliases never get the session
    ],
)
def test_may_inject_identity(path, hdr, expected):
    assert may_inject_identity("POST", path, hdr) is expected


@requires_db
def test_cookie_without_header_forwards_no_credential(entered):
    n = len(entered.platform_calls)
    entered.client.post("/am/v1/teams", json={"name": "x"}, headers={"Origin": "http://testserver"})
    assert (
        len(entered.platform_calls) == n + 1
        and "authorization" not in entered.platform_calls[-1].headers
    )


@requires_db
def test_conf_json_names_the_workspace(entered):
    conf = entered.client.get("/conf.json").json()
    assert conf.items() >= {"workspaceName": "Team A", "workspaceKind": "team"}.items()
```

```python
# tests/test_no_supabase.py (new)
AUTH = "extensions.custom_services.langchain_agent.auth"


@pytest.mark.parametrize("mod", ["gotrue", "jwt_verify", "provisioning"])
def test_gotrue_modules_are_gone(mod):
    assert importlib.util.find_spec(f"{AUTH}.{mod}") is None


def test_root_refresh_is_gone(app_client):
    assert app_client.post("/refresh", json={}).status_code == 404


def test_no_supabase_reference_outside_history():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-n",
            "-i",
            "-E",
            "gotrue|supabase|jwt_verify",
            "--",
            ".",
            ":!ragflow",
            ":!docs/changelogs",
            ":!docs/review",
            ":!docs/plans",
            ":!docs/issues",
            ":!docs/learning",
            ":!docs/usage/20*",
            ":!tests/security",
            ":!scripts/security",
            ":!tests/test_no_supabase.py",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert out.stdout == ""
```

- [x] **Step 2: Run it to verify it fails.**
  `AGENTS_MEMORY_REQUIRE_DB=1 AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> pytest -q tests/test_web_gateway_sessions.py tests/test_web_gateway_identity.py tests/test_no_supabase.py`.
  Expected: PUT is 405, `may_inject_identity` raises ImportError, conf.json has no `workspaceName`,
  and `tests/test_no_supabase.py` finds the GoTrue modules and Supabase references.
- [x] **Step 3: Implement.**
  - The PUT handler, in `gateway/app.py`:
    1. The credential kind is `personal_key` when the token starts with `sk_am_`, `session`
       when it starts with `ams_`; anything else is 401 `UNAUTHORIZED` before any platform call.
    2. `GET /am/v1/me` sets `account_id` = `user_id` and `account_label` = `email or user_id`.
       A non-null `pinned_workspace_id` returns 403.
    3. Resolve the workspace from `GET /am/v1/workspaces`. Omitted means the entry with
       `kind == "personal"`.
    4. When `workspace_id` was given, call `list_documents {workspace_id, limit: 1}` and read
       `dataset_id`. A warning or a null `dataset_id` returns 503 `RAGFLOW_UNAVAILABLE`.
    5. Mint the cookie with `secrets.token_urlsafe(32)` and `put` the session. The cookie flags
       stay P0-5's.
  - `credential_for` unseals the credential; the platform verifies it on every call. A
    missing row, or a platform 401 on a call made with it, deletes the session and returns 401
    `NO_SESSION`.
  - Delete the GoTrue modules, scripts and docs listed under Files, and every `SUPABASE_*`
    setting; `auth/live_principal.py` rejects any bearer that is neither `sk_am_` nor `ams_`
    with 401 `UNAUTHORIZED` and no network call.
  - The directory check that guards each RAGFlow call presents `credential_for(...)` to
    `GET /am/v1/workspaces` through P0-3's single-flight live lookup (no TTL; a cached
    membership answer is never reused).
  - `proxy.py` injects `Authorization: Bearer <credential_for(...)>` only when
    `may_inject_identity` holds. Root alias paths never receive the session credential.
  - The conf.json branch adds `workspaceName` and `workspaceKind` from `store.get(cookie)`
    when the cookie is valid. It adds nothing otherwise.
  - The Workbench-side per-login key mint (`app.js:255-282`) is deleted by P5-3's rewrite;
    this task removes nothing client-side.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus
  `tests/test_web_gateway.py tests/test_gateway_scopes.py tests/test_gateway_hardening.py`.
  Expected: all pass, 0 skipped.
- [x] **Step 5: Live check.**
  - Run `curl -s -H "Authorization: Bearer $AM_KEY" http://127.0.0.1:8009/am/v1/keys | jq '.keys | length'`
    and note N.
  - `POST /am/v1/auth/session` with a native account gives `<session-token>`, then
    `curl -si -X PUT http://127.0.0.1:18081/workbench/session -H "Authorization: Bearer <session-token>" -H 'Content-Type: application/json' -d '{}'`
    returns 200 and a `Set-Cookie: am_workspace_session=`.
  - The key count is still N.
  - `am admin users disable --email <qa email> --yes`, then
    `curl -s -b "am_workspace_session=$C" http://127.0.0.1:18081/workbench/session | jq -r .error.code`
    prints `NO_SESSION`.
  - `git grep -c SUPABASE_ -- secrets.env.example docker-compose.platform.yml scripts` prints nothing.
  - With the cookie and no `X-AM-Workbench` header,
    `curl -s -b "am_workspace_session=$C" -X POST http://127.0.0.1:18081/am/v1/teams -H 'Content-Type: application/json' -d '{"name":"csrf"}' | jq .error.code`
    prints `"UNAUTHORIZED"`.
- [x] **Step 6: Commit.**
  `git add -A extensions/custom_services/langchain_agent extensions/auth extensions/memory/test_cli_login.py tests scripts docker-compose.platform.yml secrets.env.example pyproject.toml uv.lock CLAUDE.md AGENTS.md README.md README_zh.md SECRETS.md docs/index.md docs/README.md docs/SUPABASE_PIGSTY_INTEGRATION.md docs/usage docs/architecture`
  then `git commit -m "feat(gateway): native session or personal-key sessions without key minting; remove GoTrue and Supabase (D7)"`.

### Task P5-3: Workbench shell: modules, EN/ZH dictionaries, theme, shared UI pieces
**Findings:** UI-U-06, UI-U-07, UI-U-08, UI-U-10, INTE-12, USER-10, FULL-10, IX-UI-U-09, IX-UI-U-10, IX-UI-U-12   **Depends on:** P1-1, P4-2

**Files:**
- Modify: `extensions/memory/web/index.html` (rewrite: `lang="en"`, title `agents-memory`,
  `<script type="module" src="/workbench/app.js"></script>`, header, `<main id="screen">`, toast
  region at the top of `<main>`)
- Modify: `extensions/memory/web/app.js` (rewrite as the boot and hash router; P1-1 left the
  connect, create-key, workspace-card and team-panel code, which this rewrite deletes,
  including the `/provision-key` mint, `amUiLanguage` and the boot language POST)
- Create: `extensions/memory/web/api.js`, `i18n.js`, `theme.js`, `ui.js`,
  `locales/en.json`, `locales/zh.json`, `package.json` (`{"type":"module","private":true}`;
  used by `node --check`, not served)
- Modify: `extensions/memory/web/style.css` (rewrite: RAGFlow-like tokens, light and dark)
- Modify: `extensions/memory/web_api.py:87-91` (`GET /workbench/{asset:path}` against
  `WORKBENCH_ASSETS`)
- Test: `tests/test_memory_web_api.py` (replace the app.js-internals assertions at :120-137),
  `tests/test_memory_web_i18n.py` (new)

**Interfaces:**
- Consumes:
  - P4-2: every error is `{error: {code, message, message_zh, request_id, details}}`.
  - P4-5: `/am/v1/me`, `/am/v1/workspaces`, `/am/v1/tools/{name}`.
  - P5-2: `/workbench/session`.
- Produces:
  - `web_api.WORKBENCH_ASSETS: frozenset[str]`, which equals every file under `web/` except
    `index.html` and `package.json`. Subfolder paths are relative, e.g. `"locales/zh.json"`.
  - `api.js`:
    - `state = {gateway: null|boolean, credential: null|string, me: null|object, workspaces: [], workspaceId: null|string, session: null|object}`
    - `class ApiError extends Error {code, status, messageZh, requestId}`
    - `async api(path, {method='GET', body}={}) -> any` always sends
      `X-AM-Workbench: 1`. It sends `Authorization` only when `state.credential` is set
      (gateway-absent mode). A non-JSON error becomes `ApiError('INTERNAL_ERROR', status)` with
      the local `error.unavailable` text. A 204 response returns `null`.
    - `async callTool(name, args={}) -> object` POSTs `/am/v1/tools/<name>` and adds
      `workspace_id: state.workspaceId` when the args carry none.
    - `async probeGateway() -> boolean` returns `false` when `GET /workbench/session` answers
      404 or 405 with no `error.code`.
  - `i18n.js`:
    - `resolveLanguage({cookie, lng, navigatorLanguage}) -> 'en'|'zh'` is pure. Order: the
      `am_ui_language` cookie (`en`|`zh`), then `lng` (`zh*` → zh, `en*` → en, anything else is
      skipped), then `navigatorLanguage` by the same rule, then `en`.
    - `currentLanguage()`, `async initI18n()` (fetches `/workbench/locales/<lang>.json`),
      `t(key, params?) -> string` (substitutes `{name}`; returns the key when missing),
      `applyI18n(root=document)` (`data-i18n`, `data-i18n-placeholder`, `data-i18n-aria-label`;
      sets `<html lang>` to `en` or `zh-CN`).
    - `async setLanguage(lang)` writes `localStorage.lng` (`en`|`zh-Hans`), POSTs
      `/workbench/language` (P5-7 switches this to PUT), applies, and dispatches
      `am:languagechange` on `document`.
    - `errorText(error: ApiError) -> string` returns `messageZh` in zh and `message` otherwise.
  - `theme.js`: `THEME_KEY = 'ragflow-ui-theme'`, `initTheme()`,
    `setTheme(value: 'light'|'dark'|'system')`, `currentTheme()`. An unset key means `dark`,
    matching RAGFlow's `defaultTheme={ThemeEnum.Dark}` at `ragflow/web/src/app.tsx:97-98`.
    `system` follows `prefers-color-scheme`. The value is applied as
    `document.documentElement.dataset.theme`.
  - `ui.js`:
    - `el(tag, {text, className, attrs, on}={}, children=[])` sets text through `textContent`
      only.
    - `confirmDialog({title, body, confirmLabel, requireText=null}) -> Promise<boolean>` opens
      a native `<dialog>` with Cancel first and focused. Escape returns `false`. With
      `requireText`, Confirm stays disabled until the input equals it exactly.
    - `toast(message)` uses `role=status` and closes after 5 s.
    - `showAlert(container, error)` renders inline `role=alert` text through `errorText`.
    - `emptyState(text)`, `table(columns, rows)` where columns are `[{label, render(row)}]`,
      `workspaceSelect(onChange) -> HTMLSelectElement` (personal first, labelled by kind and
      name), and `setTitle(key)` (sets `document.title = "agents-memory · " + t(key)`).
  - `app.js`: the `ROUTES` table below, `navigate(hash)` and `render()`. It re-renders on
    `hashchange` and `am:languagechange`. On `ApiError` with `WORKSPACE_NOT_AVAILABLE` for
    `state.workspaceId`, or a 403 that is not `OWNER_REQUIRED`, it shows `error.lostAccess`
    and navigates to `#/workspaces`.
  - Only `app.js` and `guide.js` touch `document`, `window` or `localStorage` at import time,
    so `node` can import every other module in tests.

```js
// app.js: the router table (screen modules arrive in P5-4 and P5-5)
const ROUTES = [
  [/^#\/signin$/, './screens/signin.js', { public: true }],
  [/^#\/password(\?.*)?$/, './screens/password.js', { public: true }],
  [/^#\/workspaces$/, './screens/workspaces.js'],
  [/^#\/teams\/([^/]+)$/, './screens/team.js'],
  [/^#\/annotations$/, './screens/annotations.js'],
  [/^#\/memory$/, './screens/memory.js'],
  [/^#\/keys$/, './screens/keys.js'],
];
// each module exports `async function render(main, params)`; an unknown hash goes to
// #/workspaces; a non-public route without a session or credential goes to #/signin
```

Shell strings (both files carry every key):

| Key | EN | ZH |
|---|---|---|
| `app.name` | agents-memory | agents-memory |
| `nav.workspaces` / `nav.annotations` / `nav.memory` / `nav.keys` | Workspaces / Annotations / Memory / Access keys | 空间 / 批注 / 记忆 / 访问密钥 |
| `nav.guide` / `nav.signOut` | Guide / Sign out | 使用指南 / 退出登录 |
| `lang.label` / `theme.label` | Language / Theme | 语言 / 主题 |
| `theme.light` / `theme.dark` / `theme.system` | Light / Dark / System | 浅色 / 深色 / 跟随系统 |
| `workspace.personal` / `workspace.team` | Personal workspace / Team workspace | 个人空间 / 团队空间 |
| `role.owner` / `role.member` | Owner / Member | 所有者 / 成员 |
| `common.cancel` / `common.close` / `common.details` / `common.copy` | Cancel / Close / Details / Copy | 取消 / 关闭 / 详情 / 复制 |
| `common.loading` / `common.empty` | Loading… / Nothing here yet. | 加载中… / 暂无内容。 |
| `error.unavailable` | The service is unavailable. Try again shortly. | 服务暂时不可用，请稍后重试。 |
| `error.lostAccess` | You no longer have access to this workspace | 你已无权访问此空间 |
| `error.screenLoad` | This screen could not be loaded. Reload the page. | 无法加载此页面，请刷新。 |

CSS rules:
- Light and dark token sets on `:root[data-theme=...]`: background, card, border, text,
  muted, accent, danger, radius 12px.
- Text contrast is at least 4.5:1.
- One `.primary` button per card. Every other button is outline or a text link.
- `.cards { align-items: start; }`.
- The toast region is `position: sticky; top: 0`.
- `dialog::backdrop` is styled.
- No duplicated selectors.

- [x] **Step 1: Write the failing test**

```python
# tests/test_memory_web_i18n.py
WEB = Path("extensions/memory/web")
JS = sorted(p for p in WEB.rglob("*.js"))


def _d(lang):
    return json.loads((WEB / "locales" / f"{lang}.json").read_text())


def test_locale_key_parity_and_no_empty_values():
    en, zh = _d("en"), _d("zh")
    assert en.keys() == zh.keys() and all(v.strip() for v in [*en.values(), *zh.values()])


def test_every_t_key_and_data_i18n_key_exists():
    used = set(re.findall(r"""\bt\(\s*'([\w.-]+)'""", "".join(p.read_text() for p in JS)))
    used |= set(
        re.findall(
            r'data-i18n(?:-placeholder|-aria-label)?="([\w.-]+)"', (WEB / "index.html").read_text()
        )
    )
    assert used and used <= _d("en").keys(), sorted(used - _d("en").keys())


def test_glossary_holds():
    assert not re.search(r"工作空间|工作区|文档集|调查工作台|邀请", " ".join(_d("zh").values()))
    assert not re.search(
        r"corpus|Workbench|\bSpace\b|Disconnect|[Ii]nvite", " ".join(_d("en").values())
    )


def test_js_has_no_cjk_no_html_sinks_and_stays_small():
    for p in JS:
        src = p.read_text()
        assert not re.search(r"[㐀-鿿]", src), p
        assert not re.search(
            r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|srcdoc|eval\(|new Function",
            src,
        ), p
        assert len(src.splitlines()) <= 500, p


def test_modules_pass_node_check():
    node = shutil.which("node") or pytest.fail("node is required")
    for p in JS:
        subprocess.run([node, "--check", str(p)], check=True)


def test_language_resolution_order():
    cases = [
        ({"cookie": "am_ui_language=en", "lng": "zh-Hans"}, "en"),
        ({"cookie": "", "lng": "zh-Hant"}, "zh"),
        ({"cookie": "", "lng": "ja", "navigatorLanguage": "zh-CN"}, "zh"),
        ({"cookie": "", "lng": None, "navigatorLanguage": "fr"}, "en"),
    ]
    assert _node_eval("i18n.js", "resolveLanguage", [c for c, _ in cases]) == [
        want for _, want in cases
    ]
```

```python
# tests/test_memory_web_api.py
def test_workbench_assets_are_exactly_the_shipped_files():
    shipped = {p.relative_to(WEB).as_posix() for p in WEB.rglob("*") if p.is_file()} - {
        "index.html",
        "package.json",
    }
    assert set(WORKBENCH_ASSETS) == shipped
    c, _ = client()
    assert all(c.get(f"/workbench/{a}").status_code == 200 for a in shipped)
    assert (
        c.get("/workbench/package.json").status_code == 404
        and c.get("/workbench/../secrets.env").status_code == 404
    )
    assert '<script type="module" src="/workbench/app.js"></script>' in c.get("/workbench").text


def test_workbench_never_mints_keys_and_marks_its_calls():
    src = "".join(p.read_text() for p in WEB.rglob("*.js"))
    assert "/provision-key" not in src and "amUiLanguage" not in src
    assert "'X-AM-Workbench': '1'" in (WEB / "api.js").read_text()
```

- [x] **Step 2: Run it to verify it fails.**
  `pytest -q tests/test_memory_web_i18n.py tests/test_memory_web_api.py`. Expected:
  FileNotFoundError for `locales/en.json`, a CJK match in `app.js`, and `WORKBENCH_ASSETS`
  missing.
- [x] **Step 3: Implement** the modules and signatures above.
  - The header holds, in order: the brand, the four nav links, the identity chip
    (`me.email || me.user_id`), a language `<select>` (English / 中文), a theme `<select>`,
    Guide and Sign out.
  - Sign out sends `DELETE /workbench/session` in gateway mode and clears `state` in
    gateway-absent mode, then goes to `#/signin`. There is no confirmation, because no data is
    lost.
  - Boot order: `initTheme()`, `initI18n()`, `probeGateway()`, then `GET /workbench/session`
    (gateway mode) to set `state.session`/`state.workspaceId`, then `GET /am/v1/me`, then
    `render()`.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command (all pass), then the
  phase exit-check `node --check` loop (exit 0).
- [x] **Step 5: Live check.** Restart the platform on :8009 and open
  `http://127.0.0.1:18081/workbench` in en-US Chrome.
  - The header is English, `<html lang="en">`, and the console shows no CSP or module error.
  - Pick 中文: `document.documentElement.lang === 'zh-CN'` and `localStorage.lng === 'zh-Hans'`.
  - Pick 浅色: the page turns light. Open `/datasets` in the same browser: RAGFlow is light too,
    because both share `ragflow-ui-theme`.
  - `curl -sI http://127.0.0.1:8009/workbench/locales/zh.json | grep -i content-security-policy`
    prints the CSP line.
- [x] **Step 6: Commit.** `git add extensions/memory/web extensions/memory/web_api.py tests/test_memory_web_api.py tests/test_memory_web_i18n.py`
  then `git commit -m "feat(workbench): module shell with EN/ZH dictionaries, shared theme and UI pieces"`.

### Task P5-4: Sign in, Workspaces and Team screens
**Findings:** IX-UI-U-02, IX-UI-U-06, IX-UI-U-07, IX-UI-U-08, UI-U-02, UI-U-03, UI-U-11, USER-03, USER-12, FULL-09   **Depends on:** P5-2, P5-3, P4-6

**Files:**
- Create: `extensions/memory/web/screens/signin.js`, `screens/workspaces.js`, `screens/team.js`,
  `extensions/memory/web/screens/password.js`
- Modify: `extensions/memory/web/app.js` (the background refresh with its focus guard)
- Modify: `extensions/memory/web/locales/en.json`, `locales/zh.json` (the keys below)
- Modify: `extensions/memory/web/style.css` (cards, roster table, retention form)
- Modify: `extensions/memory/web_api.py` (the `WORKBENCH_ASSETS` test forces the three screens in)
- Create: `tests/ui/conftest.py`, `tests/ui/test_workbench_team.py`
- Docs: `docs/usage/workspaces-and-annotations.md:3-56` (sign in, Workspaces, Team screen,
  add by email, leave, transfer, delete team, gateway-absent mode)
- Test: `tests/test_memory_web_api.py`

**Interfaces:**
- Consumes:
  - P4-5: `POST /am/v1/auth/session {email, password}` → `{access_token, expires_at, user_id, email}` (native `ams_` token, no refresh token); `POST /am/v1/auth/password {token, password}` → 204, or 400 `TOKEN_INVALID`.
  - P4-5: `POST /am/v1/auth/magic-link`, `/magic-link/redeem`, `/password-reset`, `/password-reset/confirm`.
  - P4-5: `GET /am/v1/workspaces`, `GET /am/v1/me`.
  - P4-6 with P3-6, P3-8 and P3-9:
    - `POST /am/v1/teams {name}` → 201.
    - `GET /am/v1/teams/{team_id}/members` → `{members: [{user_id, email, status, role, added_at}]}`.
    - `POST .../members {email | user_id, role: "member"}` → 201 `{user_id, role, account_status}`, or 404 `USER_NOT_FOUND` for an unknown user_id.
    - `PATCH .../members/{user_id} {role}`, `DELETE .../members/{user_id}` → 204,
      `DELETE .../members/me` → 204 or 409 `LAST_OWNER`.
    - `POST .../transfer {user_id}`.
    - `GET`/`PUT .../retention {retention_days, document_retention_days}` and
      `POST .../retention/runs {dry_run, confirm_team_id}` → `{dry_run, cutoff, memories, documents, annotations_purged, failures}`.
    - `DELETE /am/v1/teams/{team_id} {confirm_name}` → 204.
  - P5-2 PUT and GET `/workbench/session`, and P5-3 `api`, `t`, `ui.*`.
- Produces:
  - Each screen module exports `async function render(main, params)`.
  - `signin.js` exports `async function signInWithPassword(email, password)` and
    `async function signInWithKey(key)`. Both end at `#/workspaces`. It also exports
    `async function renderLink(main, params)`.
  - Playwright fixtures in `tests/ui/conftest.py`:
    - `ui_base_url`: `AM_UI_BASE_URL`, default `http://127.0.0.1:18081`.
    - `owner_key`, `member_key`: from `AM_UI_OWNER_KEY` and `AM_UI_MEMBER_KEY`, personal keys
      minted with `am --profile local --as <name> keys create`.
    - `seeded_team(owner_key, member_key) -> {team_id, name, member_user_id, member_label}`, where `member_label` is the roster text for the member (`email || user_id`): seeded through
      `/am/v1` with httpx and deleted with `confirm_name` afterwards.
    - `ui_page(lang: 'en'|'zh', theme: 'light'|'dark', key)`: a new context with
      `locale`, plus `localStorage.lng` and `ragflow-ui-theme` set, signed in through the
      access-key disclosure.
    - `operator_link(purpose) -> str`: with `MAIL_BACKEND=none`, the one-time link printed by
      `am accounts link <email> --purpose <purpose> --local`.
    - `shot(page, name)`: saves a PNG under `AM_UI_SHOT_DIR`, default
      `docs/review/<today>-ui-rescue/`.
    - The module is skipped unless `AM_UI_E2E=1`. It uses
      `pytest.importorskip("playwright.sync_api")` and every test is marked `e2e`.

Behavior (binding):
- **Sign in:**
  - Email and password are the primary path. In gateway mode it calls `POST /am/v1/auth/session`,
    then `PUT /workbench/session` with `Authorization: Bearer <access_token>` and an empty JSON
    body, then drops the token from memory. In gateway-absent mode the token is kept in
    `state.credential` for its 8 h; a 401 returns to Sign in.
  - Below the form, two links: "Forgot password" and "Email me a sign-in link". Each swaps the
    password field for one email field and posts to `POST /am/v1/auth/password-reset` or
    `POST /am/v1/auth/magic-link`. A 202 shows the neutral text `signin.linkSent` whether or not
    the account exists; 503 `MAIL_NOT_CONFIGURED` and 429 `RATE_LIMITED` render the catalog
    message inline (`role=alert`).
  - `app.js` routes `#/auth/magic`, `#/auth/reset` and `#/auth/invite` to `signin.js`
    `renderLink(main, params)`. It reads `token` from the hash query, immediately calls
    `history.replaceState` to drop it from the URL, then: magic → `POST /am/v1/auth/magic-link/redeem`;
    reset and invite → a Set password form (password + confirm, must match) →
    `POST /am/v1/auth/password-reset/confirm`. Both continue exactly like the password path
    (`PUT /workbench/session` with the returned access_token and refresh_token, drop both, go to
    `#/workspaces`). `LINK_INVALID` shows its catalog message with a Back to sign in link.
  - "Use an access key instead" is a `<details>` disclosure. It takes the same PUT with the
    key, or `state.credential` in gateway-absent mode. `INVALID_CREDENTIALS`,
    `ACCOUNT_DISABLED` and `RATE_LIMITED` show the catalog message inline; there is no sign-up
    link.
- **Set password** (`#/password?token=`): two password fields (12..256 characters, must match),
  `POST /am/v1/auth/password`, then `#/signin` with the toast `password.done`; `TOKEN_INVALID`
  shows the catalog message and a link to Sign in. The token is read from the hash and never
  stored.
- **Workspaces:**
  - One card per workspace, personal first. A card shows the name (personal:
    `workspace.personal`), "kind · role", the member count (team only, from
    `GET .../members` fetched in parallel) and the dataset state.
  - One primary Open per card. Open sends PUT `{workspace_id}` with `X-AM-Workbench: 1`, then
    `location.assign('/dataset/files/' + dataset_id)`.
  - Team cards also have a Manage team link (`#/teams/<id>`).
  - In gateway-absent mode, Open is hidden and the `workspaces.gatewayRequired` note shows.
  - The screen header has Create team (a dialog asking for the name).
- **Team:**
  - The roster is a table: Account (`email || user_id`, plus "(you)"),
    Role, Added, Actions.
  - Owners see a role `<select>` on other rows. Choosing Owner opens the transfer dialog and
    calls `/transfer`; choosing Member on another owner calls PATCH.
  - Owners see Remove… on other rows. Every member sees Leave team on their own row only.
  - Owners get "Add member" (email field; "Details" reveals an Account ID field that posts
    `user_id`), editable retention, Run cleanup… and Delete team…. Members see retention
    read-only.
  - Add member by email to an unknown email shows the toast `team.invited`; pending members
    show the badge `team.pending`.
- **Refresh:** every 20 s and on `visibilitychange`, the Workspaces and Team screens reload
  their data. They skip the reload while `document.querySelector('dialog[open]')` exists or
  `document.activeElement` is inside a `<form>`.
- No string, route or call uses invites.

| Key | EN | ZH |
|---|---|---|
| `signin.title` | Sign in to agents-memory | 登录 agents-memory |
| `signin.email` / `signin.password` / `signin.submit` | Email / Password / Sign in | 邮箱 / 密码 / 登录 |
| `signin.useKey` / `signin.key` / `signin.keySubmit` | Use an access key instead / Access key / Continue | 改用访问密钥 / 访问密钥 / 继续 |
| `signin.forgot` / `signin.magic` / `signin.sendLink` | Forgot password / Email me a sign-in link / Send link | 忘记密码 / 通过邮件发送登录链接 / 发送链接 |
| `signin.linkSent` | If an account uses this email, we sent a link. Check your inbox. | 如果该邮箱已注册，我们已发送链接。请查收邮件。 |
| `signin.setPassword` / `signin.newPassword` / `signin.confirmPassword` / `signin.mismatch` | Set password / New password / Confirm password / Passwords do not match | 设置密码 / 新密码 / 确认密码 / 两次输入的密码不一致 |
| `signin.back` | Back to sign in | 返回登录 |
| `password.title` / `password.new` / `password.confirm` / `password.submit` | Set your password / New password / Confirm password / Set password | 设置密码 / 新密码 / 确认密码 / 设置密码 |
| `password.done` / `password.mismatch` | Password set. Sign in to continue. / The passwords do not match. | 密码已设置，请登录。 / 两次输入的密码不一致。 |
| `workspaces.title` | Workspaces | 空间 |
| `workspaces.kindRole` | {kind} · {role} | {kind} · {role} |
| `workspaces.members` | {n} members | {n} 位成员 |
| `workspaces.datasetReady` / `workspaces.datasetLater` | Dataset ready / Dataset is created when you open it | 知识库已就绪 / 首次打开时创建知识库 |
| `workspaces.open` / `workspaces.manage` / `workspaces.createTeam` | Open / Manage team / Create team | 打开 / 管理团队 / 创建团队 |
| `workspaces.teamName` / `workspaces.created` | Team name / Created {name} | 团队名称 / 已创建 {name} |
| `workspaces.gatewayRequired` | Opening a workspace in RAGFlow needs the web gateway (port 18081). | 在 RAGFlow 中打开空间需要通过 Web 网关（端口 18081）。 |
| `team.members` / `team.account` / `team.role` / `team.added` / `team.you` | Members / Account / Role / Added / (you) | 成员 / 账户 / 角色 / 加入时间 / （你） |
| `team.pending` / `team.invited` | Pending / Invitation sent to {email}. | 待激活 / 已向 {email} 发送邀请。 |
| `team.add` / `team.addEmail` / `team.addUserId` / `team.added.toast` | Add member / Email / Account ID / Added {who} to {team} | 添加成员 / 邮箱 / 账户 ID / 已将 {who} 加入 {team} |
| `team.remove` / `team.removeTitle` / `team.removeBody` | Remove… / Remove {who} from {team}? / They lose access at once, and their pinned keys for this workspace are revoked. | 移除… / 将 {who} 移出 {team}？ / 对方将立即失去访问权限，其在此空间的固定空间密钥将被撤销。 |
| `team.leave` / `team.leaveTitle` / `team.leaveBody` | Leave team / Leave {team}? / You lose access to its memories, documents and annotations. | 退出团队 / 退出 {team}？ / 你将无法再访问其中的记忆、文档和批注。 |
| `team.transferTitle` / `team.transferBody` / `team.transferConfirm` | Make {who} the owner? / You become a member. / Transfer ownership | 将 {who} 设为所有者？ / 你将成为成员。 / 转让所有权 |
| `team.retention` / `team.retentionDays` / `team.documentDays` / `team.save` | Data retention / Memories (days) / Documents (days; empty keeps them) / Save | 数据保留期限 / 记忆（天） / 文档（天；留空则保留） / 保存 |
| `team.cleanup` / `team.cleanupBody` / `team.cleanupConfirm` | Run cleanup… / Irreversible. {memories} memories and {documents} documents older than the limit will be deleted. / Delete now | 立即清理… / 不可撤销。将删除超过期限的 {memories} 条记忆和 {documents} 个文档。 / 立即删除 |
| `team.delete` / `team.deleteTitle` / `team.deleteBody` / `team.deleteType` / `team.deleteConfirm` | Delete team… / Delete {team}? / Irreversible. The team is archived now; its memories, annotations and datasets are purged at the next cleanup. / Type the team name to confirm / Delete team | 删除团队… / 删除 {team}？ / 不可撤销。团队会立即归档，其记忆、批注和知识库将在下次清理时永久删除。 / 输入团队名称以确认 / 删除团队 |

Destructive confirmations:
- **Remove…**, **Leave team** and **transfer:** `confirmDialog` with the copy above, Cancel
  focused.
- **Run cleanup…:** first calls `runs {dry_run: true}` and shows its counts in the dialog. The
  real run sends `{dry_run: false, confirm_team_id: team_id}`.
- **Delete team…:** `confirmDialog({requireText: team.name})`, then
  `DELETE {confirm_name: team.name}`.

Every success shows a toast that names the object. Errors render inline under the submitting
form through `showAlert`.

- [x] **Step 1: Write the failing test**

```python
# tests/test_memory_web_api.py (browser-free)
def test_team_screens_ship_and_use_no_invite_flow():
    src = "".join(
        (WEB / "screens" / n).read_text() for n in ("signin.js", "workspaces.js", "team.js")
    )
    assert "/invites" not in src and "/provision-key" not in src and "confirmDialog(" in src
```

```python
# tests/ui/test_workbench_team.py
def test_console_is_absent(ui_page):
    page = ui_page("en", "light", OWNER)
    assert page.locator("#workspace-tools, [data-group], [name=api_key]").count() == 0


def test_remove_dialog_names_the_member(ui_page, seeded_team):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/teams/{seeded_team['team_id']}")
    page.get_by_role("button", name="Remove…").click()
    assert seeded_team["member_label"] in page.get_by_role("dialog").inner_text()
    assert page.evaluate("document.activeElement.textContent") == "Cancel"


def test_leave_shows_only_on_own_row(ui_page, seeded_team):  # member's view: exactly one Leave team
    page = ui_page("en", "dark", MEMBER)
    page.goto(f"{BASE}/workbench#/teams/{seeded_team['team_id']}")
    assert page.get_by_role("button", name="Leave team").count() == 1


def test_last_owner_message_in_zh(ui_page, seeded_team):
    page = ui_page("zh", "light", OWNER)
    page.goto(f"{BASE}/workbench#/teams/{seeded_team['team_id']}")
    page.get_by_role("button", name="退出团队").click()
    page.get_by_role("dialog").get_by_role("button", name="退出").click()
    assert page.get_by_role("alert").inner_text() == CATALOG["LAST_OWNER"]["zh"]


def test_document_title_in_zh(ui_page, shot):
    page = ui_page("zh", "dark", OWNER)
    assert page.title() == "agents-memory · 空间"
    shot(page, "workspaces-zh-dark")


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_reset_link_sets_password_en_zh(ui_page, operator_link, lang):  # MAIL_BACKEND=none
    page = ui_page(lang, "light", None)
    page.goto(operator_link("reset"))
    assert "token=" not in page.url  # replaceState dropped it
    page.get_by_label(T[lang]["signin.newPassword"]).fill(PW)
    page.get_by_label(T[lang]["signin.confirmPassword"]).fill(PW)
    page.get_by_role("button", name=T[lang]["signin.setPassword"]).click()
    page.wait_for_url("**#/workspaces")
```

- [x] **Step 2: Run it to verify it fails.** `pytest -q tests/test_memory_web_api.py -k team_screens`
  fails with FileNotFoundError on `screens/signin.js`. With the live stack up,
  `AM_UI_E2E=1 pytest -m e2e tests/ui/test_workbench_team.py` fails because the
  `#/workspaces` route cannot load its module.
- [x] **Step 3: Implement** the three screens, the behavior list and the copy tables above.
  `app.js` gains only the refresh timer and its guard.
- [x] **Step 4: Run to verify it passes.**
  `pytest -q tests/test_memory_web_api.py tests/test_memory_web_i18n.py` passes, and so does
  `AM_UI_E2E=1 pytest -m e2e tests/ui/test_workbench_team.py`.
- [x] **Step 5: Live check.** Use two browser profiles on :18081 (alice and bob, signed in by email).
  - Alice creates "Review Team" and adds bob by email. Bob's Workspaces screen shows the team
    within 20 s.
  - Alice adds `bob@example.test` by email; bob appears with Pending until he opens the
    set-password link (printed by `am admin users reset-password` when `MAIL_BACKEND=none`) and
    signs in.
  - With `MAIL_BACKEND=none`, open the link printed by
    `am accounts link <bob email> --purpose reset --local`, set a password, and land on
    `#/workspaces` with the address bar showing no token; open the same link again → the
    `LINK_INVALID` message.
  - With `MAIL_BACKEND=resend`, Forgot password for a `delivered+<n>@resend.dev` account shows
    `signin.linkSent`, and Resend lists the email as Delivered.
  - Alice clicks Remove… on bob and then Cancel: bob stays. Remove… then Remove: bob loses the
    card within 20 s.
  - Open :8009/workbench (no gateway), sign in with `<personal-key>`. The cards show no Open
    button and show the gateway note.
- [x] **Step 6: Commit.** `git add extensions/memory/web extensions/memory/web_api.py tests/test_memory_web_api.py tests/ui docs/usage/workspaces-and-annotations.md`
  then `git commit -m "feat(workbench): sign in, workspaces and team screens"`.

### Task P5-5: Annotations, Memory and Access keys screens; replace the old browser e2e
**Findings:** IX-UI-U-01, IX-UI-U-04, USER-02, USER-08, FULL-02, FEAT-03, FEAT-07 (Workbench part; viewer in P9-6)   **Depends on:** P5-4, P4-4, P4-5

**Files:**
- Create: `extensions/memory/web/screens/annotations.js`, `screens/memory.js`, `screens/keys.js`
- Modify: `extensions/memory/web/locales/en.json`, `locales/zh.json`
- Modify: `extensions/memory/web_api.py` (assets)
- Create: `tests/ui/test_workbench_content.py`
- Modify: `tests/ui/conftest.py` (P5-4): add `seeded_document` (uploads one file to the seeded team's dataset through `/am/v1/tools/upload_document`; returns `{document_id, name}`), `seeded_annotations` (one owner team row, one member team row and one member private row on that document; returns `{member_private_body}`), `EMPTY_KEY` (from `AM_UI_EMPTY_KEY`, a personal key of an account with no notes and no documents) and `LOCALE` (the parsed `locales/{en,zh}.json`).
- Delete: `scripts/ci/run_workbench_browser_e2e.py`. Also delete
  `scripts/ci/run_workbench_model_session_e2e.py`: it imports `ROOT`, `_free_port` and `_run`
  from the deleted file (`:28`) and clicks the removed "Ask the assistant" button (`:67`).
- Docs:
  - `docs/architecture/component-status.md:34-44`: the Workbench row lists the six task
    screens.
  - `docs/architecture/tool-surface-parity.md`: the Workbench column maps operations to
    screens, or "—" for agent-only operations.
  - `docs/usage/workspaces-and-annotations.md:53-108`: Annotations, Memory and Access keys,
    and the intentional absences. There is no tool console and no agent, A2A or prompt screens;
    chat lives in RAGFlow Chats.
- Test: `tests/test_memory_web_api.py`

**Interfaces:**
- Consumes:
  - P4-4 tools through `callTool`:
    - `list_documents {limit: 200}` → `{documents: [{document_id, name}]}`
    - `list_annotations {document_id?, limit: 50}` → rows with `author_user_id`, `visibility`
    - `create_annotation {document_id, quote?, body?, locator?, visibility}`
    - `delete_annotation {annotation_id}` → `{deleted, already_deleted, owner_override}`
    - `search_memory {query, top_k: 5}`, `recall_memory {limit: 20}`, `remember {text, kind}`,
      `forget {memory_id}`
    - `list_investigations {limit: 20}`, `recall_investigation {investigation_id}`
  - P4-5 `GET/POST /am/v1/keys {label, workspace_id?}` → 201 `{key_id, api_key, label, pinned_workspace_id}`,
    `DELETE /am/v1/keys/{key_id}` → 204, `POST /am/v1/keys/{key_id}/rotate` → 201.
  - P5-3 `ui.workspaceSelect`, `confirmDialog`, `table`, `toast`.
- Produces: `annotations.js` exports
  `buildLocator({page, start_offset, end_offset}) -> {page?, start_offset?, end_offset?} | null`.
  Values are integers. It throws `Error('annotations.offsetsTogether')` when exactly one offset
  is set, and `Error('annotations.offsetsOrder')` unless `start_offset < end_offset`.

Behavior (binding):
- **Content-screen scope:** Annotations and Memory act in `state.workspaceId`. It defaults to
  the session's workspace, or the personal one, and the screen-top `workspaceSelect` changes it
  without touching the gateway session.
- **Annotations:**
  - The document `<select>` shows file names. A list follows.
  - New annotation opens a dialog with: document, quoted text, comment, visibility
    (Team workspace only; default `team`), and an optional "Position" fieldset with page,
    start and end offset, assembled by `buildLocator`.
  - No input ever shows raw ids or JSON.
  - Delete… is shown when `author_user_id === state.me.user_id`, or when the row is
    `visibility === 'team'` and the caller's role is owner.
- **Memory:**
  - The Notes tab has search, "Add note" (text and kind) and Delete… on each row. The server
    enforces own-or-moderator; rows carry no author, so a refused delete shows the catalog
    message inline.
  - The Investigations tab is a read-only list with a detail view (Findings, Ruled out,
    Sources) and has no form.
- **Access keys:**
  - A table with Name, Pinned workspace and Created.
  - Create key… opens a dialog with a required name and a workspace select ("Not pinned"
    first). The plaintext then shows once in a read-only field with Copy, and the panel stays
    until "Saved it" clears the field and the variable.
  - Rotate shows a new plaintext the same way.
  - Revoke… asks for confirmation.
  - Details shows the account ID (`me.user_id`) with Copy.

| Key | EN | ZH |
|---|---|---|
| `annotations.title` / `annotations.document` / `annotations.new` | Annotations / Document / New annotation | 批注 / 文档 / 新建批注 |
| `annotations.quote` / `annotations.comment` / `annotations.visibility` | Quoted text / Comment / Visibility | 引用文本 / 评论 / 可见范围 |
| `annotations.private` / `annotations.team` | Only me / Team members | 仅自己 / 团队成员 |
| `annotations.position` / `annotations.page` / `annotations.start` / `annotations.end` | Position (optional) / Page / Start character / End character | 位置（可选） / 页码 / 起始字符 / 结束字符 |
| `annotations.offsetsTogether` / `annotations.offsetsOrder` | Fill in both start and end, or neither. / The end must come after the start. | 起始与结束需同时填写或同时留空。 / 结束位置必须在起始位置之后。 |
| `annotations.noDocuments` / `annotations.empty` | No documents in this workspace's dataset yet. / No annotations yet. | 此空间的知识库中还没有文档。 / 暂无批注。 |
| `annotations.deleteTitle` / `annotations.deleteBody` | Delete this annotation? / Irreversible. | 删除这条批注？ / 不可撤销。 |
| `memory.title` / `memory.notes` / `memory.investigations` | Memory / Notes / Investigations | 记忆 / 记忆条目 / 调查 |
| `memory.search` / `memory.add` / `memory.text` / `memory.kind` | Search memory / Add note / Text / Kind | 搜索记忆 / 添加记忆 / 内容 / 类型 |
| `memory.kind.preference` … `memory.kind.summary` | Preference / Fact / Episode / Decision / Note / Summary | 偏好 / 事实 / 经历 / 决定 / 笔记 / 摘要 |
| `memory.deleteTitle` / `memory.deleteBody` | Delete this note? / Soft: the content is removed and an audit record is kept. | 删除这条记忆？ / 软删除：内容将被移除，审计记录会保留。 |
| `memory.readOnly` / `memory.findings` / `memory.ruledOut` / `memory.sources` | Agents record investigations; this view is read-only. / Findings / Ruled out / Sources | 调查由智能体记录，此处仅供查看。 / 发现 / 已排除方向 / 主张出处 |
| `memory.status.open` … `memory.status.resolved` | Open / Decided / Closed / Resolved | 进行中 / 已决定 / 已关闭 / 已解决 |
| `memory.empty` | No notes yet. | 暂无记忆。 |
| `keys.title` / `keys.intro` | Access keys / Access keys let agents, the MCP server and the CLI act as you. People sign in with email. | 访问密钥 / 访问密钥供智能体、MCP 服务和命令行以你的身份操作。人员请使用邮箱登录。 |
| `keys.name` / `keys.pinned` / `keys.notPinned` / `keys.created` | Name / Pinned workspace / Not pinned / Created | 名称 / 固定空间 / 不固定 / 创建时间 |
| `keys.create` / `keys.once` / `keys.saved` | Create key… / Copy this key now. It is shown only once. / Saved it | 创建密钥… / 请立即复制此密钥，它只显示一次。 / 已保存 |
| `keys.rotate` / `keys.rotateTitle` / `keys.rotateBody` | Rotate / Rotate {name}? / A new key replaces it, and the old key stops working now. | 轮换 / 轮换 {name}？ / 新密钥将替换它，旧密钥立即失效。 |
| `keys.revoke` / `keys.revokeTitle` / `keys.revokeBody` | Revoke… / Revoke {name}? / Agents using this key stop working at once. | 撤销… / 撤销 {name}？ / 使用此密钥的智能体将立即停止工作。 |
| `keys.accountId` / `keys.empty` | Account ID / No access keys yet. | 账户 ID / 暂无访问密钥。 |

- [x] **Step 1: Write the failing test**

```python
# tests/test_memory_web_api.py (browser-free)
def test_build_locator_assembles_page_and_offsets():
    script = (
        "import { buildLocator } from './screens/annotations.js';"
        "const out = [buildLocator({}), buildLocator({page: '2'}), buildLocator({page: '2', start_offset: '15', end_offset: '28'})];"
        "for (const bad of [{start_offset: '3'}, {start_offset: '9', end_offset: '3'}]) {"
        " try { buildLocator(bad); out.push('accepted'); } catch (e) { out.push(e.message); } }"
        "console.log(JSON.stringify(out));"
    )
    run = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=WEB,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(run.stdout) == [
        None,
        {"page": 2},
        {"page": 2, "start_offset": 15, "end_offset": 28},
        "annotations.offsetsTogether",
        "annotations.offsetsOrder",
    ]


def test_old_browser_e2e_is_gone():
    assert not Path("scripts/ci/run_workbench_browser_e2e.py").exists()
```

```python
# tests/ui/test_workbench_content.py
def test_annotation_form_has_no_raw_id_or_json_inputs(ui_page, seeded_document):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/annotations")
    page.get_by_role("button", name="New annotation").click()
    dlg = page.get_by_role("dialog")
    assert seeded_document["name"] in dlg.locator("select[name=document]").inner_text()
    assert dlg.locator("[name=document_id], [name=locator], textarea[name=json]").count() == 0


def test_delete_only_on_own_rows_and_owner_sees_team_rows(ui_page, seeded_annotations):
    # seeded: owner team row, member team row, member private row
    member = ui_page("en", "light", MEMBER)
    member.goto(f"{BASE}/workbench#/annotations")
    owner = ui_page("en", "dark", OWNER)
    owner.goto(f"{BASE}/workbench#/annotations")
    assert member.get_by_role("button", name="Delete…").count() == 2  # own team + own private
    assert owner.get_by_role("button", name="Delete…").count() == 2  # own + member's team row
    assert seeded_annotations["member_private_body"] not in owner.content()


def test_key_plaintext_shown_once_behind_saved_it(ui_page):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/keys")
    page.get_by_role("button", name="Create key…").click()
    page.get_by_label("Name").fill("ui-once")
    page.get_by_role("dialog").get_by_role("button", name="Create key…").click()
    assert page.locator("input[readonly]").input_value().startswith("sk_am_")
    page.get_by_role("button", name="Saved it").click()
    assert "sk_am_" not in page.content()


def test_forget_by_id_removes_the_note(ui_page):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/memory")
    page.get_by_role("button", name="Add note").click()
    page.get_by_label("Text").fill("ui-forget-probe")
    page.get_by_role("dialog").get_by_role("button", name="Add note").click()
    page.get_by_role("row", name=re.compile("ui-forget-probe")).get_by_role(
        "button", name="Delete…"
    ).click()
    page.get_by_role("dialog").get_by_role("button", name="Delete…").click()
    assert page.get_by_text("ui-forget-probe").count() == 0


def test_investigations_tab_is_read_only(ui_page):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/memory")
    page.get_by_role("tab", name="Investigations").click()
    assert page.get_by_role("tabpanel").locator("form, input, textarea").count() == 0


@pytest.mark.parametrize(
    "lang,theme", [("en", "light"), ("en", "dark"), ("zh", "light"), ("zh", "dark")]
)
def test_empty_states_are_localized(ui_page, shot, lang, theme):  # a fresh personal workspace
    page = ui_page(lang, theme, EMPTY_KEY)
    page.goto(f"{BASE}/workbench#/annotations")
    assert page.get_by_text(LOCALE[lang]["annotations.noDocuments"]).count() == 1
    page.goto(f"{BASE}/workbench#/memory")
    assert page.get_by_text(LOCALE[lang]["memory.empty"]).count() == 1
    shot(page, f"memory-empty-{lang}-{theme}")
```

- [x] **Step 2: Run it to verify it fails.** `pytest -q tests/test_memory_web_api.py -k "locator or old_browser"`.
  Expected: node exits with a "Cannot find module" error, and the e2e file still exists.
- [x] **Step 3: Implement** the screens, rules and copy above. Delete the two e2e scripts.
  `buildLocator` is pure, and only `render` touches the DOM.
- [x] **Step 4: Run to verify it passes.**
  `pytest -q tests/test_memory_web_api.py tests/test_memory_web_i18n.py` and
  `AM_UI_E2E=1 pytest -m e2e tests/ui/test_workbench_content.py`. Expected: all pass.
- [x] **Step 5: Live check.** RAGFlow on :9380, with a document uploaded to Review Team.
  - An agent runs `create_annotation` over MCP with `visibility=team`. Bob's Annotations screen
    shows it under the file name.
  - Alice, the owner, deletes it. The toast names the annotation.
  - `curl -s -X POST http://127.0.0.1:8009/am/v1/tools/list_annotations -H "Authorization: Bearer <personal-key>" -H 'Content-Type: application/json' -d '{"workspace_id":"<team id>"}' | jq '.annotations | length'`
    drops by one.
  - Create a key on Access keys, then `curl` `/am/v1/me` with it: 200. Revoke it: the same
    curl returns 401.
- [x] **Step 6: Commit.** `git add extensions/memory/web extensions/memory/web_api.py tests/test_memory_web_api.py tests/ui docs/architecture/component-status.md docs/architecture/tool-surface-parity.md docs/usage/workspaces-and-annotations.md`
  and `git rm scripts/ci/run_workbench_browser_e2e.py scripts/ci/run_workbench_model_session_e2e.py`,
  then `git commit -m "feat(workbench): annotations, memory and access-key screens; retire the console e2e"`.

### Task P5-6: One bilingual, CSP-safe guide
**Findings:** FULL-08, FEAT-12, IX-UI-U-11   **Depends on:** P5-3, P5-5

**Files:**
- Modify: `extensions/memory/web/guide.html:1-120` (rewrite: `#guide-en` and `#guide-zh`, the
  same eight sections each, no inline script, `<script type="module" src="/workbench/guide.js"></script>`)
- Create: `extensions/memory/web/guide.js`
- Modify: `extensions/memory/web_api.py` (asset; the equality test forces it)
- Test: `tests/test_memory_web_api.py:106-117` (the old `"多个账户共享记忆和文档"` assertion
  goes), `tests/test_memory_web_i18n.py`

**Interfaces:**
- Consumes: P5-3 `currentLanguage()` and `initTheme()`.
- Produces: `guide.js`, with no exports. It shows `#guide-<lang>`, hides the other section,
  and sets `<html lang>` and `document.title` ("agents-memory · Guide" / "agents-memory · 使用指南").
  The section ids are `guide-<lang>-<s>` for `s` in
  `signin, workspaces, team, ragflow, annotations, memory, keys, language`. The `ragflow`
  section names the chip, says that Agents, Memories and Files are hidden in a workspace, and
  links to RAGFlow's user guides (`https://ragflow.io/docs/dev/category/user-guides`), because
  the `?` button now opens this guide (P5-8).

- [x] **Step 1: Write the failing test**

```python
SECTIONS = ["signin", "workspaces", "team", "ragflow", "annotations", "memory", "keys", "language"]


def test_guide_is_csp_safe_bilingual_and_matches_the_screens():
    html = (WEB / "guide.html").read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert '<script type="module" src="/workbench/guide.js"></script>' in html
    for lang in ("en", "zh"):
        assert re.findall(rf'id="guide-{lang}-([a-z]+)"', html) == SECTIONS
    assert not re.search(
        r"MCP tools|更多 MCP|console|控制台|[Ii]nvite|邀请|工作空间|工作区|文档集|Workbench", html
    )
```

- [x] **Step 2: Run it to verify it fails.** `pytest -q tests/test_memory_web_i18n.py -k guide`
  fails on the inline `<script>`.
- [x] **Step 3: Implement.** Write the eight sections in both languages from the shipped
  screens and the glossary. Every claim must match P5-2 to P5-5: sign-in creates no key,
  sessions survive restarts, and RAGFlow chats are private to the account.
- [x] **Step 4: Run to verify it passes.**
  `pytest -q tests/test_memory_web_i18n.py tests/test_memory_web_api.py` passes.
- [x] **Step 5: Live check.** With `am_ui_language=en`, open `http://127.0.0.1:18081/workbench/guide.html`:
  the English guide shows and the console reports no CSP violation. Switch to 中文 in the
  Workbench and reload the guide: Chinese shows, with `<html lang="zh-CN">`.
  `curl -s http://127.0.0.1:18081/workbench/guide.html | grep -c '<script>'` prints `0`.
- [x] **Step 6: Commit.** `git add extensions/memory/web/guide.html extensions/memory/web/guide.js extensions/memory/web_api.py tests/test_memory_web_api.py tests/test_memory_web_i18n.py`
  then `git commit -m "fix(guide): one CSP-safe bilingual guide matching the task screens"`.

### Task P5-7: Two-way language sync between Workbench and RAGFlow
**Findings:** UI-U-12   **Depends on:** P5-3, P0-3

**Files:**
- Modify: `extensions/memory/web/i18n.js` (`setLanguage` uses PUT; a `storage` listener)
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py` (`/workbench/language`,
  from `web_gateway.py:165-187`: PUT returns 204; POST is a deprecated alias with the same
  effect)
- Docs: `docs/usage/workspaces-and-annotations.md:29-30` (the language follows the last choice
  made in either UI; other RAGFlow languages fall back to the browser language in the Workbench)
- Test: `tests/test_web_gateway.py`, `tests/test_memory_web_i18n.py`

**Interfaces:**
- Consumes:
  - P0-3's local `PATCH /api/v1/users/me {language}`. It sets the cookie for `en` and
    `zh-Hans` and deletes it for any other value.
  - P5-3 `resolveLanguage` and `setLanguage`.
- Produces:
  - `PUT /workbench/language {language: "en"|"zh"}` → 204 plus `Set-Cookie: am_ui_language`.
    Anything else returns 400 `VALIDATION_ERROR`.
  - `POST /workbench/language` → the same 204, plus `Deprecation: true` and
    `Link: </workbench/language>; rel="successor-version"`.
  - i18n.js re-resolves on `window` `storage` events for the key `lng` and dispatches
    `am:languagechange` when the result changes.
  - The gateway index bootstrap (`web_gateway.py:1041-1047` at 0e8de3a) stays.

- [x] **Step 1: Write the failing test**

```python
# tests/test_web_gateway.py
def test_put_language_sets_cookie_and_post_is_a_deprecated_alias(gateway):
    client, _ = gateway
    r = client.put("/workbench/language", json={"language": "zh"})
    assert r.status_code == 204 and "am_ui_language=zh" in r.headers["set-cookie"]
    r = client.post("/workbench/language", json={"language": "en"})
    assert r.status_code == 204 and r.headers["deprecation"] == "true"


@pytest.mark.parametrize("language", ["ja", "zh-Hant"])
def test_other_ragflow_languages_delete_the_cookie_so_the_workbench_falls_through(
    gateway, language
):
    client, requests = gateway
    client.cookies.set("am_ui_language", "zh")
    r = client.patch("/api/v1/users/me", json={"language": language})
    assert "Max-Age=0" in r.headers["set-cookie"] and requests == []
```

```python
# tests/test_memory_web_i18n.py
def test_ragflow_choice_survives_a_workbench_reload():
    # RAGFlow picked English: the cookie says en, and the Workbench never overwrites it at boot
    assert _node_eval(
        "i18n.js", "resolveLanguage", [{"cookie": "am_ui_language=en", "lng": "en"}]
    ) == ["en"]
    # after the cookie is deleted: zh-Hant reads as zh; ja falls through to the browser language
    assert _node_eval(
        "i18n.js",
        "resolveLanguage",
        [
            {"cookie": "", "lng": "zh-Hant", "navigatorLanguage": "en-US"},
            {"cookie": "", "lng": "ja", "navigatorLanguage": "en-US"},
        ],
    ) == ["zh", "en"]
    src = (WEB / "app.js").read_text() + (WEB / "i18n.js").read_text()
    assert (
        "method: 'PUT'" in src
        and "method: 'POST'" not in src
        and "addEventListener('storage'" in src
    )
```

- [x] **Step 2: Run it to verify it fails.**
  `pytest -q tests/test_web_gateway.py tests/test_memory_web_i18n.py -k "language or reload"`.
  Expected: PUT is 405, and i18n.js still POSTs.
- [x] **Step 3: Implement.** Register one handler for PUT and POST that sets the cookie and
  returns 204; only POST adds the deprecation headers. In i18n.js, switch the fetch to PUT and
  add the `storage` listener.
- [x] **Step 4: Run to verify it passes.** Run the full `tests/test_web_gateway.py` and
  `tests/test_memory_web_i18n.py`: all pass.
- [x] **Step 5: Live check** on :18081.
  1. Pick English in the Workbench. Enter a workspace: RAGFlow is English.
  2. In RAGFlow, pick 简体中文. Reload `/workbench`: it is Chinese, with `<html lang="zh-CN">`.
  3. Pick 繁體中文 in RAGFlow: the Workbench shows zh.
  4. Pick 日本語 in RAGFlow and reload RAGFlow: it stays Japanese. The Workbench follows the
     browser language.
  5. With two Workbench tabs open, switching language in one switches the other without a
     reload.
- [x] **Step 6: Commit.** `git add extensions/memory/web/i18n.js extensions/custom_services/langchain_agent/gateway/app.py tests/test_web_gateway.py tests/test_memory_web_i18n.py docs/usage/workspaces-and-annotations.md`
  then `git commit -m "fix(i18n): two-way language sync between the Workbench and RAGFlow"`.

### Task P5-8: RAGFlow member mode: workspace chip, menu, Begin-node labels
**Findings:** UI-U-04, UI-U-05, IX-UI-U-03   **Depends on:** P5-2, P0-6, P5-6

**Files:**
- Create: `ragflow/web/src/layouts/components/workspace-chip.tsx`
- Modify: `ragflow/web/src/layouts/components/global-navbar.tsx:140-161, 217-240, 338-359`.
  Delete the six `workbench` and `workspace-guide` `<li>` blocks. In each of the three renderers,
  render `<WorkspaceChip />` in an `<li key="workspace">` directly after the `Routes.Root`
  item, only when `appConf.workbenchUrl` is set.
- Modify: `ragflow/web/src/layouts/components/header.tsx:159-169` (when `appConf.workbenchUrl`
  is set, the `?` button links to `${workbenchUrl}/guide.html`; otherwise it keeps the upstream
  docs URL)
- Modify: `ragflow/web/src/hooks/logic-hooks.ts:245-248` (`AppConf` gains
  `workspaceName?: string; workspaceKind?: 'personal' | 'team'`)
- Modify: `ragflow/web/src/locales/en.ts`, `zh.ts`, `zh-traditional.ts`:
  - Delete `header.workbench` (`en.ts:140`, `zh.ts:122`, `zh-traditional.ts:81`) and
    `header.workspaceGuide` (`en.ts:141`, `zh.ts:123`).
  - Move `*ModeShort` from `knowledgeDetails` (`en.ts:485-487`, `zh.ts:432-434`) into `flow`,
    and add the same three keys to `zh-traditional.ts` `flow`.
  - Add the chip keys below.
- Modify: `ragflow/web/src/pages/agent/form/begin-form/index.tsx:11, 28-38, 117`. Drop
  `import { t } from 'i18next'` and the module-level `ModeOptions`, and build
  `modeOptions = useMemo(() => [...], [t])` inside `BeginForm` with the hook `t` from `:41`.
- Modify: `ragflow/web/src/layouts/components/__tests__/global-navbar.test.tsx` (P0-6's test:
  `nav-workbench`/`nav-workspace-guide` expectations become `nav-workspace-chip`)
- Create: `ragflow/web/src/layouts/components/__tests__/workspace-chip.test.tsx`,
  `ragflow/web/src/locales/__tests__/agents-memory-keys.test.ts`
- Modify: `ragflow/UPSTREAM.md` (section "agents-memory member mode: workspace chip (P5-8)"
  listing every file above, the keys added and removed, and that upstream behavior is
  unchanged without `workbenchUrl`)
- Modify: `extensions/custom_services/langchain_agent/gateway/proxy.py` (the `/users/me` rewrite,
  from `web_gateway.py:956-984`)
- Create: `tests/test_web_gateway_workbench.py`
- Create: `docs/changelogs/<execution-date>-human-surfaces.md` (the phase entry: sessions in
  Postgres, no key minting, the task screens, the guide, language sync and the chip), and
  update its row in `docs/changelogs/README.md`
- Create: `docs/review/<date>-ui-rescue/README.md`, indexing the screenshot run (command, date,
  pass counts); add its row to `docs/review/README.md`

**Interfaces:**
- Consumes:
  - P5-2 conf.json `workspaceName`/`workspaceKind`, `PUT /workbench/session {workspace_id}`
    with `X-AM-Workbench: 1`, and `GET /am/v1/workspaces` through the injection allowlist.
  - P5-1 `WorkspaceSession.account_label`, `workspace_kind` and `workspace_name`.
  - P5-6 guide URL.
- Produces:
  - `export function WorkspaceChip()` with `data-testid="nav-workspace-chip"`. It renders
    nothing without `appConf.workbenchUrl` and uses RAGFlow's `DropdownMenu`.
    - The label is `${t('header.workspaceTeam')} · ${workspaceName} ▾` for a team, and
      `t('header.workspacePersonal')` for personal.
    - Opening the menu fetches `/am/v1/workspaces` (`credentials: 'same-origin'`,
      `X-AM-Workbench: 1`) and lists the workspaces with the current one checked. Picking one
      calls PUT and then `location.assign('/dataset/files/' + dataset_id)`.
    - The menu also links to `${workbenchUrl}#/annotations`, `#/memory` and `#/workspaces`.
  - The gateway `/users/me` nickname is `"<account_label> · <workspace name>"`. For a
    personal workspace, the name part is "Personal workspace" or "个人空间", chosen by the
    `am_ui_language` cookie.

| Key | en.ts | zh.ts | zh-traditional.ts |
|---|---|---|---|
| `header.workspaceTeam` | Team | 团队 | 團隊 |
| `header.workspacePersonal` | Personal workspace | 个人空间 | 個人空間 |
| `header.workspaceSwitch` | Switch workspace | 切换空间 | 切換空間 |
| `header.workspaceAnnotations` | Annotations | 批注 | 批註 |
| `header.workspaceMemory` | Memory | 记忆 | 記憶 |
| `header.workspaceManage` | Manage workspaces | 管理空间 | 管理空間 |
| `flow.conversationalModeShort` | person-to-agent chat | 人与 Agent 对话 | 人與 Agent 對話 |
| `flow.taskModeShort` | one-time input/output | 一次性输入与输出 | 一次性輸入與輸出 |
| `flow.webhookModeShort` | HTTP request from an app | 应用通过 HTTP 调用 | 應用透過 HTTP 呼叫 |

- [x] **Step 1: Write the failing test**

```ts
// src/locales/__tests__/agents-memory-keys.test.ts
import en from '../en'; import zh from '../zh'; import zhTw from '../zh-traditional';
const KEYS = ['header.workspaceTeam', 'header.workspacePersonal', 'header.workspaceSwitch', 'header.workspaceAnnotations',
  'header.workspaceMemory', 'header.workspaceManage', 'flow.conversationalModeShort', 'flow.taskModeShort', 'flow.webhookModeShort'];
const get = (o: any, k: string) => k.split('.').reduce((v, p) => v?.[p], o.translation);
it.each([['en', en], ['zh', zh], ['zh-traditional', zhTw]])('%s carries the agents-memory keys', (_, loc) => {
  for (const k of KEYS) expect(get(loc, k)).toBeTruthy();
  for (const k of ['header.workbench', 'header.workspaceGuide', 'knowledgeDetails.conversationalModeShort']) expect(get(loc, k)).toBeUndefined();
});
```

```tsx
// src/layouts/components/__tests__/workspace-chip.test.tsx
it('labels a team workspace as "Team · <name>"', async () => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench', workspaceName: 'Review Team', workspaceKind: 'team' };
  render(<WorkspaceChip />);
  expect(await screen.findByTestId('nav-workspace-chip')).toHaveTextContent('Team · Review Team');
});
it('shows 个人空间 for personal in zh', ...);          // i18n.changeLanguage('zh')
it('renders nothing without workbenchUrl', ...);
it('menu links to annotations, memory and manage', ...); // hrefs '/workbench#/annotations', '#/memory', '#/workspaces'
```

```python
# tests/test_web_gateway_workbench.py
@requires_db
def test_profile_names_the_account_and_the_workspace(
    entered,
):  # account_label "alice@example.invalid"
    data = entered.client.get("/api/v1/users/me").json()["data"]
    assert data["nickname"] == "alice@example.invalid · Team A" and data["email"] == ""
```

- [x] **Step 2: Run it to verify it fails.**
  `cd ragflow/web && npx jest src/layouts/components/__tests__ src/locales/__tests__` fails
  because the module is not found and the flow keys are undefined.
  `AGENTS_MEMORY_REQUIRE_DB=1 AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> pytest -q tests/test_web_gateway_workbench.py`
  fails with the nickname `Team A`.
- [x] **Step 3: Implement** the edits listed above. The chip is one component of about 80
  lines; no other component changes. Ledger every vendored file in `ragflow/UPSTREAM.md` in this
  commit.
- [x] **Step 4: Run to verify it passes.**
  `cd ragflow/web && npx jest src/layouts/components/__tests__ src/locales/__tests__ && npm run build`
  passes, and so does the pytest command.
- [x] **Step 5: Live check.** Rebuild the dist through the Docker web stage
  (`python scripts/platform_deploy.py up`), or locally with `npm run build` and a gateway
  restart.
  - Open Review Team. The navbar reads "Home · 团队 · Review Team ▾" in ZH, and shows no
    Workspace or Workspace guide pill.
  - The chip menu switches to the personal workspace and lands on its dataset page.
    Annotations opens `/workbench#/annotations` in that workspace.
  - `?` opens the guide.
  - Begin node, Mode: "Conversational · person-to-agent chat" in EN and "对话式 · 人与 Agent 对话"
    in ZH, with no raw `flow.` key.
  - The avatar nickname reads "<email> · Review Team".
  - Run the phase exit check, `AM_UI_E2E=1 pytest -m e2e tests/ui`, to produce the screenshot
    set.
- [x] **Step 6: Commit.** `git add ragflow/web/src/layouts/components ragflow/web/src/hooks/logic-hooks.ts ragflow/web/src/locales ragflow/web/src/pages/agent/form/begin-form/index.tsx ragflow/UPSTREAM.md extensions/custom_services/langchain_agent/gateway tests/test_web_gateway_workbench.py docs/changelogs docs/review`
  (PNG files stay untracked; see the deviations) then
  `git commit -m "feat(ragflow-ui): workspace chip in member mode, guide in the help button, Begin-node labels"`.

## Phase exit

Exit record: [Rescue Phase 5 closed](../../changelogs/2026-11-20-rescue-p5.md) (all items pass;
full gate PASS on `4ca71fa`).

- [x] Exit check 1 (the pytest set, `AGENTS_MEMORY_REQUIRE_DB=1`) passes with 0 skipped.
- [x] Exit check 2 (`node --check` loop) exits 0, and every file under `extensions/memory/web/` is
      500 lines or fewer (P5-3 test).
- [x] Exit check 3 (`jest` plus `npm run build` in `ragflow/web`) passes.
- [x] Live 4: signing in by email leaves the `GET /am/v1/keys` count unchanged.
- [x] Live 5: after a gateway restart, the old cookie gets 200 on `GET /workbench/session`.
- [x] Exit check 6 (`sk_am_` inside `sealed_credential`) prints 0.
- [x] Exit check 7 (`AM_UI_E2E=1 pytest -m e2e tests/ui`) passes for EN and ZH, light and dark.
      Screenshots are in `docs/review/<date>-ui-rescue/`, and its `README.md` is committed.
- [x] `bash scripts/gate_local.sh` prints `result: PASS` (mode full), and its `platform-db` log includes the gateway session suites.
- [x] `docs/architecture/component-status.md` and `docs/usage/workspaces-and-annotations.md`
      describe sessions, task screens, sync and the chip. The phase changelog row is in
      `docs/changelogs/README.md`.
- [x] No human-facing file contains a retired word (P5-3 and P5-6 tests). `ragflow/UPSTREAM.md`
      lists every vendored file this phase changed.

## Deviations from skeleton

1. **P5-1 table columns.** `gateway_sessions` adds the non-secret columns `account_label`,
   `workspace_name`, `workspace_kind` and a nullable `dataset_id`. They are needed for the GET
   `/workbench/session` shape, the conf.json fields, the `/users/me` nickname and the
   dataset-binding check. A session token expires with the gateway session (both 8 h), so it needs no column.
2. **P5-1 extra files.**
   - `tests/conftest.py`: the P0-2 harness must switch to `PgSessionStore`, because
     `InMemorySessionStore` is deleted and the rules forbid faking our own DB.
   - `pyproject.toml` and `uv.lock`: `cryptography` is imported directly. Today it arrives only
     transitively through PyJWT, which P5-2 removes.
   - The gateway policy suites become DB-backed; the gate's `platform-db` step runs them with no script edit.
3. **P5-2 deletes GoTrue.** Native session tokens (P3-10) have no refresh, so the single-flight
   refresh, `replace_credential` and the `refresh_sealed` column are dropped; a platform 401
   ends the gateway session instead. GoTrue removal sits here because this is where the last
   JWT consumer (the Workbench sign-in path) switches to native sessions.
   - A PUT without `workspace_id` (sign-in) opens the personal workspace and skips dataset
     preparation, so sign-in works while RAGFlow is down.
   - The per-login key mint is client code (`app.js:255-282`) and is deleted by P5-3's rewrite.
4. **P5-3 removes the boot POST and the `amUiLanguage` key** as part of the app.js rewrite. Its
   `setLanguage` still POSTs. P5-7 switches it to PUT and pins the absence of both with a test.
5. **Theme default.** An unset `ragflow-ui-theme` means dark, matching RAGFlow's
   `defaultTheme={ThemeEnum.Dark}` (`ragflow/web/src/app.tsx:97-98`), rather than
   `prefers-color-scheme`; `system` follows the OS.
6. **P5-4 member count.** `list_workspaces` carries no member count, so each team card fetches
   its members list (one request per team).
7. **P5-5 memory delete.** Delete… is shown on every note: memory rows carry no author
   (`repo.py:1780-1792`), and the server enforces own-or-moderator.
8. **P5-5 also deletes `scripts/ci/run_workbench_model_session_e2e.py`.** It imports the deleted
   e2e module and drives the removed assistant console.
9. **P5-8 extra files.**
   - `ragflow/web/src/layouts/components/header.tsx`: the `?` button is a link today
     (`header.tsx:159-169`), not a menu, so "the guide moves into the `?` menu" is done by
     pointing that link at the guide in member mode.
   - `ragflow/web/src/hooks/logic-hooks.ts`: the `AppConf` fields.
   - P0-6's `global-navbar.test.tsx`: its workbench-pill expectation is replaced.
   - `zh-traditional.ts` gains the `flow.*ModeShort` keys so the parity test covers all three
     locales.
   - The phase changelog and the `docs/review/<date>-ui-rescue/README.md` index are committed
     here. Screenshot PNGs stay untracked, following the media policy enforced in P6-10.
