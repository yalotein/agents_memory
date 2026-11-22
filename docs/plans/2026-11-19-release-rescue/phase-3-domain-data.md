# Phase 3: Domain and data model

**Release:** 0.1.3

**Goal:** Build the domain and data model that the 0.2.0 surfaces need:
- bind each workspace to its RAGFlow dataset by id
- move memory projections out of the team library
- make Postgres the owner of annotations
- apply one moderation rule to destructive actions
- add the membership lifecycle: leave, transfer, invite expiry and a revoke reason
- make retention safe by default
- implement team delete as an archive followed by a purge
- complete invites (list, idempotent responses) and add-by-email against native accounts
- replace Supabase identity with native accounts in `agents_memory` (0014), invite-only sign-up and an operator `am admin users` CLI (P3-10)
- send invites, password-reset and magic-link email through one mail adapter (resend, smtp or none) with Postgres-backed rate limits (P3-11)
- provision database, roles and schema on any Postgres with one script (P3-12)

**Why this order:** The 0.2.0 surfaces (Phase 4 HTTP/MCP/CLI/Skill, Phase 5 UI) expose these capabilities, so the data model and domain rules must exist and be tested first. This phase also closes the data-integrity findings (ARCH-03, SECU-03, FEAT-05, ARCH-05, FEAT-09, CRIT-05, CRIT-06, FEAT-08, TEST-08, CODE-07).

**Depends on phases:**
- Phase 0: P0-9 created `team_invites.py`, `test_team_lifecycle.py` and migration 0011, and made `teams.remove_member` revoke the member's team keys. P0-7 created `app_routes_teams.py`. P0-4 strips `name` and `permission` from gateway PUTs on the bound dataset.
- Phase 1: P1-2 added `AGENTS_MEMORY_REQUIRE_DB`. P1-3 created `test_server_annotations.py`, `test_annotations.py` and `test_server_membership_gate.py`.
- Phase 2: P2-1 created `server_tools_{investigations,memory,documents,annotations,workspaces}.py`, where each tool reads `deps.repo`, `deps.index`, `deps.resolver` and `deps.keyring`. P2-2 split `repo.py` into `repo_base._Base` (with `__init__`, `_connect`, `_begin`, `_caller_role`), `repo_documents._Documents` (with `search_index`, `search_corpus`, `corpus_dataset_id`), `repo_memories._Memories` and `repo_redact._Redact`. P2-3 created `cli/local.py`.

**Exit check:**
```bash
# 1) migrations
AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate --status | tail -3
#   [applied] 0011_revoke_removed_member_keys.sql
#   [applied] 0012_scope_datasets.sql
#   [applied] 0013_membership_lifecycle.sql
#   [applied] 0014_native_accounts.sql
# 2) gates, with no silent skips
AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh            # 0 failed
# 3) file size
wc -l extensions/memory/ragflow_*.py extensions/memory/retention*.py extensions/memory/team*.py   # every product file <= 500
# 4) projection move (local stack, platform DSN)
$PY -m extensions.memory.move_projections --json          # dry run; nothing is written
$PY -m extensions.memory.move_projections --apply --json  # "failures": 0
$PY -m extensions.memory.move_projections --apply --json  # "moved": 0, "deleted_stale": 0
# 5) live: rename the bound dataset in RAGFlow :9380, then restart the platform
#    -> corpus_documents returns the same dataset_id and documents; no new dataset appears
# 6) live: with RAGFlow stopped -> list_annotations returns rows with no degraded flag;
#    create_annotation writes nothing
# 7) live
$PY scripts/ci/gate_team_corpus_retention.py              # passes
#    a dry run of a policy created before 0013 reports "documents": 0
# 8) live: read -rs AM_PW; printf '%s\n' "$AM_PW" | am admin users create --email owner@example.test --password-stdin; POST /login with it -> 200 and an ams_ token; wrong password -> 401
# 9) AM_PG_OWNER_DSN=<owner dsn> $PY scripts/provision_postgres.py --database am_prov_live_test   # "created" all true, then all false on a re-run
```

**Conventions used below**
- `$PY` is `.venv/bin/python`. Every command runs from the root of the execution worktree, which is cut from `0e8de3a` plus Phases 0-2. Never run them in `/Users/frankji/Projects/Yalotein/am-release`.
- `DBENV` is `AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1`. The QA database is loopback and its name contains `qa` or `test`. Migrations are applied with `AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate`.
- `PYTEST` is `env $DBENV $PY -m pytest -p no:cacheprovider -q`.
- `SKILL` is `$PY extensions/claude-code-skills/memory/memory_client.py`. Live checks run `source scripts/secrets.sh` first and use only env vars (`$AGENTS_MEMORY_API_KEY`, `$RAGFLOW_API_KEY`, `$AGENTS_MEMORY_DSN`) and placeholders. They never print a secret.
- Local stack: the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing), RAGFlow runs natively on :9380, the platform on :8009 and the gateway on :18081.
- Line numbers are from `0e8de3a`. Code that Phase 2 moved is named by symbol and new module (`server_tools_documents.search_corpus`, originally `server.py:1352-1435`).
- Domain errors in this phase use the existing `MemoryError`/`ValidationError` codes and named domain exceptions. P4-2 maps them to catalog codes (`OWNER_REQUIRED`, `USER_NOT_FOUND`, `LAST_OWNER`, `AUTH_PROVIDER_NOT_CONFIGURED`, `RAGFLOW_UNAVAILABLE`).
- RAGFlow is faked only by the recording `FakeHttpClient` from P3-1. Our own database is always the real QA Postgres.

## Tasks

### Task P3-1: One HTTP transport for RagflowIndex; split documents ops
**Findings:** CODE-07   **Depends on:** P2-1, P2-2

**Files:**
- Create: `extensions/memory/ragflow_noop.py`. It holds `_NoOpRagflowIndex`, moved from `ragflow_index.py:46-122`. Its `rebuild_from_events` (`:123-130`) is deleted.
- Create: `extensions/memory/ragflow_documents.py`. It holds `class DocumentOps`, which takes `search_corpus` (`:416-497`) and `upload_document`, `parse_document`, `_poll_document`, `_get_document_status`, `list_documents`, `_normalize_document`, `_find_dataset_httpx`, `list_corpus_documents` and `delete_corpus_document` (`:683-949`). The `_using_httpx()` guards and `assert self._client is not None` lines are removed. `search_corpus` calls `self._client.post("/retrieval", ...)` and `self._client.get(f"/datasets/{ds}/documents", ...)`.
- Create: `extensions/memory/_ragflow_test_fake.py`. It holds `FakeResponse` and `FakeHttpClient`, moved from `tests/extensions/test_ragflow_index_corpus.py:38-80`. The task adds `put`, `on_call` and a `content` payload. The module name starts with `_`, so it is not collected.
- Modify: `extensions/memory/ragflow_index.py:1-976`, which becomes the core:
  - Delete the import dance at `:15-38` and replace it with `import httpx`.
  - Delete the SDK init branch at `:162-177`. The client is always `httpx.Client(base_url=f"{base}/api/v1", headers={"Authorization": f"Bearer {api_key}"}, timeout=30.0)`.
  - Delete `_using_sdk`/`_using_httpx` (`:210-218`), every `if self._using_sdk()` branch, `_upsert_memory_sdk` (`:530-554`), `_delete_memory_sdk` (`:636-644`) and `rebuild_from_events` (`:951-976`).
  - `class RagflowIndex(DocumentOps)`. Re-export `_NoOpRagflowIndex` from `ragflow_noop`.
  - `search` drops its try/except, so transport and RAGFlow errors raise.
- Modify: `extensions/memory/server_tools_documents.py`, tool `search_corpus` (originally `server.py:1352-1435`). Delete the `RAGFLOW_API_KEY`/`RAGFLOW_BASE_URL` reads and the inline `httpx.post`. Keep `_corpus_gate` and `_corpus_bound_dataset`, which gives NOT_FOUND for a foreign `dataset_id`.
- Test (modify):
  - `extensions/memory/test_ragflow_index.py:150-184`: replace `monkeypatch.setattr(ragflow_index_module, "_httpx", client)` with `idx._client = FakeHttpClient()...`.
  - `tests/extensions/test_ragflow_index.py:170-353`: replace its private `_FakeClient` and the `ragflow_index._httpx.post` patch at `:259` with the shared fake.
  - `tests/extensions/test_ragflow_index_corpus.py:38-80`: import the shared fake.
  - `extensions/memory/test_server_corpus_binding.py:231-241,351-372,480-490` and `extensions/memory/test_server_corpus_teams.py:214-224,280,350`: the stub index gains a recording `search_corpus(tenant, question, top_k=5)`. It replaces `monkeypatch.setattr("httpx.post", ...)`.

**Interfaces:**
- Consumes: `server_auth.ToolDeps.index` (P2-1); `repo_documents._Documents.search_index`, which already maps an exception to `{"degraded": True, "reason": "ragflow_search_failed", "results": []}` (P2-2).
- Produces:
  - Unchanged import path: `extensions.memory.ragflow_index.{RagflowIndex, _NoOpRagflowIndex}`, with `RagflowIndex.from_env()`.
  - `RagflowIndex._client: httpx.Client`, which is always set.
  - `RagflowIndex.search(tenant, question, top_k=3, threshold=0.0, metadata_condition=None) -> list[dict]` raises `RuntimeError` or `httpx.HTTPError` on failure. Every other method keeps its never-raise contract, where `None` or `False` means degraded.
  - `extensions.memory.ragflow_documents.DocumentOps`.
  - `extensions.memory._ragflow_test_fake`:
    - `FakeResponse(payload: dict, status_code: int = 200, content: bytes = b"")`, with `.json()`, `.content` and `.raise_for_status()`, which raises `RuntimeError` at status 400 and above.
    - `FakeHttpClient()`, with `.script(method, path, responses) -> FakeHttpClient`, `.on_call(method, path, fn) -> FakeHttpClient` (where `fn()` runs before the scripted response is returned), `.calls: list[tuple[str, str, dict]]`, and `get/post/put/request`.
  - MCP `search_corpus` keeps its result shape `{query, source: "ragflow_corpus", results: [{rank, source_ref, document_id, dataset_id, snippet, score}]}`. Memory projections are now filtered out of it.

- [x] **Step 1: Write the failing test**
```python
# tests/extensions/test_ragflow_index.py
from extensions.memory._ragflow_test_fake import FakeHttpClient, FakeResponse


def test_single_httpx_transport():
    assert not hasattr(ragflow_index, "_SDK_AVAILABLE")
    assert not hasattr(ragflow_index.RagflowIndex, "_upsert_memory_sdk")
    assert not hasattr(ragflow_index.RagflowIndex, "rebuild_from_events")
    assert isinstance(ragflow_index.RagflowIndex("k", "http://rf")._client, httpx.Client)


def test_search_corpus_uses_instance_client():
    idx = ragflow_index.RagflowIndex("k", "http://rf")
    idx._datasets["team-1"] = "ds-team"
    idx._client = FakeHttpClient().script(
        "POST",
        "/retrieval",
        [FakeResponse({"code": 0, "data": {"chunks": [{"content": "x", "document_id": "d1"}]}})],
    )
    assert idx.search_corpus("team-1", "q")["results"][0]["document_id"] == "d1"


def test_search_raises_on_transport_error():
    idx = ragflow_index.RagflowIndex("k", "http://rf")
    idx._datasets["team-1"] = "ds-1"
    idx._client = FakeHttpClient().script("POST", "/retrieval", [FakeResponse({}, 503)])
    with pytest.raises(RuntimeError):
        idx.search("team-1", "q")


def test_ragflow_modules_bounded():
    for p in Path(ragflow_index.__file__).parent.glob("ragflow_*.py"):
        assert len(p.read_text().splitlines()) <= 500, p.name
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/extensions/test_ragflow_index.py -k "single_httpx or instance_client or raises_on_transport or bounded"`. Expected:
  - `AssertionError` (`_SDK_AVAILABLE` exists)
  - `IndexError` (module-level `_httpx.post` to `http://rf` degrades to `results: []`)
  - `DID NOT RAISE` (`search` swallows to `[]`)
  - `AssertionError: ragflow_index.py` (976 lines)
- [x] **Step 3: Implement.** Do the split and deletions under Files. Move code by symbol name and keep the logger name `extensions.memory.ragflow_index` in every new module. In the MCP tool:
  - Call `deps.index.search_corpus(ident.tenant, query, top_k=top_k)`.
  - A `degraded` result passes through as `{query, source, degraded, reason, results: []}`.
  - Otherwise map each hit `h` with index `i` to `{rank: i + 1, source_ref, document_id, dataset_id, snippet: h["content"][:400], score}`.
  - The `ragflow_sdk` wheel is installed by hand for the RAGFlow live tests only (`docs/usage/ragflow-live-tests.md`); the local gate has no SDK step (owner decision 4).
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/extensions/test_ragflow_index.py tests/extensions/test_ragflow_index_corpus.py extensions/memory/test_ragflow_index.py extensions/memory/test_server_corpus_binding.py extensions/memory/test_server_corpus_teams.py extensions/memory/test_repo_index.py tests/test_ragflow_mcp.py`. Expected: `0 failed`. `.venv/bin/ruff check extensions/memory tests/extensions` prints `All checks passed!`. `wc -l extensions/memory/ragflow_*.py` shows every file at 500 lines or fewer.
- [x] **Step 5: Live check.** Run `$SKILL search-corpus --workspace-id <team_id> --query "<phrase from an uploaded document>"`. Expected: `degraded` is absent, there is at least 1 result with a `source_ref`, and no result's `source_ref` matches `^[0-9a-f-]{36}\.txt$`.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_index.py extensions/memory/ragflow_noop.py extensions/memory/ragflow_documents.py extensions/memory/_ragflow_test_fake.py extensions/memory/server_tools_documents.py extensions/memory/test_ragflow_index.py tests/extensions/test_ragflow_index.py tests/extensions/test_ragflow_index_corpus.py extensions/memory/test_server_corpus_binding.py extensions/memory/test_server_corpus_teams.py && git commit -m "refactor(memory): single httpx transport for RagflowIndex; split documents ops (CODE-07)"`

### Task P3-2: Bind each workspace to its RAGFlow dataset by id (0012)
**Findings:** ARCH-03, SECU-03, FEAT-05   **Depends on:** P3-1, P2-3

**Files:**
- Create: `extensions/memory/migrations/0012_scope_datasets.sql`
- Create: `extensions/memory/migrations/rollback/0011_revoke_removed_member_keys.down.sql`. It only deletes 0011's `schema_migrations` row, because re-activating revoked keys would be a security regression.
- Create: `extensions/memory/migrations/rollback/0012_scope_datasets.down.sql`. It drops `scope_datasets`, recreates `document_annotations_lookup_idx`, drops `document_annotations_doc_idx` and deletes 0012's `schema_migrations` row.
- Modify: `pyproject.toml` package data and `tests/test_migrate_packaging.py`, so both rollback files ship with the package and sit outside `_discover`'s top-level glob (asserted: they are packaged and never discovered as migrations).
- Create: `extensions/memory/scope_datasets.py`, with conn-level SQL only (about 60 lines)
- Modify: `extensions/memory/migrations/README.md`. Add the row `| [0012_scope_datasets.sql](0012_scope_datasets.sql) | Workspace-to-RAGFlow dataset binding by id; annotation document index |`, plus a note: every migration from 0011 has a hand-run `rollback/<name>.down.sql`, run with the owner DSN and never applied automatically.
- Modify: `extensions/memory/repo_documents.py`. Add two thin wrappers. `corpus_dataset_id` is unchanged.
- Modify: `extensions/memory/repo_base.py`, `_Base.__init__`, by 2 lines (see Deviations): `attach = getattr(index, "attach_bindings", None)`, then `if attach: attach(self)`.
- Modify: `extensions/memory/ragflow_index.py`. Replace `ensure_dataset`/`find_dataset` (originally `:220-277`) and `_ensure_dataset_httpx` (`:278-302`) with `attach_bindings`, `_resolve_dataset`, `_lookup_legacy_dataset` and `_create_dataset`. The cache becomes `_datasets: dict[tuple[str, str], str]`, keyed on `(scope_id, purpose)`. `from_env(cls, *, bindings=None)` attaches `bindings` when it is given.
- Modify: `extensions/memory/ragflow_documents.py`.
  - Delete `_find_dataset_httpx`. `list_corpus_documents` resolves through `self.find_dataset(tenant)`. It adds `"meta_fields": d.get("meta_fields") or {}` to each document and `"complete": len(documents) >= total` to the result.
  - Add `delete_dataset`.
  - `search_corpus` uses `self.find_dataset(tenant)`, so a search no longer creates a dataset.
- Modify the sites that build an index without a repo, so each one attaches the binding store:
  - `extensions/custom_services/langchain_agent/app_routes_teams.py`, the retention enforce route: `RagflowIndex.from_env(bindings=MemoryRepo(engine=engine))`, using the engine the handler already opens.
  - `extensions/memory/cli/local.py`, `_cmd_teams_retention_enforce`: `RagflowIndex.from_env(bindings=MemoryRepo(engine))` inside the `with _local_engine() as engine:` block.
  - `scripts/ci/gate_team_corpus_retention.py:342`: the same, with the gate's engine.
  - `scripts/ci/run_workbench_model_session_e2e.py:211`: the inline probe builds `RagflowIndex.from_env(bindings=MemoryRepo.from_env())`.
  - `tests/extensions/test_ragflow_index_live.py`: the fixture attaches `MemoryRepo.from_env()`, or skips when `AGENTS_MEMORY_DSN` is unset.
- Modify: `docs/architecture/memory-and-persistence.md:51` and `docs/architecture/component-status.md:72`. The binding is by id in `agents_memory.scope_datasets`. The name `agent-memory::<scope>` is read once, as a legacy backfill. A squatted name is never reused.
- Test: `extensions/memory/test_migration_0012.py` (the recipe from `test_migration_0009.py`), `extensions/memory/test_repo_scope_datasets.py` (the `repo` fixture from `extensions/memory/conftest.py:69`) and `extensions/memory/test_ragflow_dataset_binding.py` (the `repo` fixture plus `FakeHttpClient`)

**Interfaces:**
- Consumes: `MemoryRepo._connect/_begin` (`repo_base`); `ValidationError` (`extensions/memory/errors.py`); `FakeHttpClient.on_call` (P3-1).
- Produces:
  - `scope_datasets.PURPOSES = ("documents", "memory")`
  - `scope_datasets.bound_dataset_id(conn, scope_id: str, purpose: str = "documents") -> str | None`
  - `scope_datasets.bind_dataset(conn, scope_id: str, dataset_id: str, purpose: str = "documents") -> None`. The first writer wins on either unique key. It raises `ValidationError` for an empty value, a `scope_id` over 300 characters, a `dataset_id` over 256 characters or an unknown purpose.
  - `MemoryRepo.bound_dataset_id(scope_id: str, purpose: str = "documents") -> str | None` and `MemoryRepo.bind_dataset(scope_id: str, dataset_id: str, purpose: str = "documents") -> None`
  - `RagflowIndex.attach_bindings(store) -> None`. `store` is any object with the two `MemoryRepo` methods above.
  - `RagflowIndex.from_env(*, bindings=None) -> RagflowIndex | _NoOpRagflowIndex`
  - `RagflowIndex._resolve_dataset(scope_id: str, *, purpose: str = "documents", create: bool, bind: bool = True) -> str | None`
  - `RagflowIndex.ensure_dataset(tenant: str) -> str | None` (creates on a miss) and `RagflowIndex.find_dataset(tenant: str, *, bind: bool = True) -> str | None` (never creates). Both use the documents purpose.
  - `DocumentOps.delete_dataset(dataset_id: str) -> bool`
  - `list_corpus_documents(tenant) -> {"dataset_id", "documents": [{document_id, name, run, chunk_count, create_time, meta_fields}], "complete": bool} | None`

- [x] **Step 1: Write the failing test**
```python
# test_repo_scope_datasets.py
T = "team_" + "a" * 32


def test_first_writer_wins(repo):
    repo.bind_dataset(T, "ds-1")
    repo.bind_dataset(T, "ds-2")
    assert repo.bound_dataset_id(T) == "ds-1"


def test_dataset_owned_by_other_scope_is_refused(repo):
    repo.bind_dataset("u_victim", "ds-1")
    repo.bind_dataset("u_attacker", "ds-1")
    assert repo.bound_dataset_id("u_attacker") is None


def test_purposes_are_independent(repo):
    repo.bind_dataset(T, "ds-doc")
    repo.bind_dataset(T, "ds-mem", purpose="memory")
    assert (repo.bound_dataset_id(T), repo.bound_dataset_id(T, "memory")) == ("ds-doc", "ds-mem")


def test_validates(repo):
    for args in [("", "ds"), ("u_a", "x" * 257), ("u_a", "ds", "corpus")]:
        with pytest.raises(ValidationError):
            repo.bind_dataset(*args)


# test_migration_0012.py
def test_dataset_id_unique(conn): ...  # 2nd INSERT ('u_b','documents','ds-1') -> IntegrityError
def test_purpose_check(conn): ...  # purpose 'corpus' -> IntegrityError
def test_lookup_index_swapped(conn): ...  # document_annotations_doc_idx present, _lookup_idx absent
def test_reapply_is_noop(migrate_conn): ...  # exec_driver_sql(MIGRATION) twice


# test_ragflow_dataset_binding.py
MISS = FakeResponse(
    {"code": 102, "message": f"User 'x' lacks permission for dataset 'agent-memory::{T}'"}
)


def _index(repo, fake):
    i = RagflowIndex("k", "http://rf")
    i._client = fake
    i.attach_bindings(repo)
    return i


def test_rename_after_binding_keeps_id(repo):
    repo.bind_dataset(T, "ds-1")
    fake = FakeHttpClient()
    assert _index(repo, fake).ensure_dataset(T) == "ds-1" and fake.calls == []


def test_legacy_name_backfilled_once(repo):
    fake = FakeHttpClient().script(
        "GET", "/datasets", [FakeResponse({"code": 0, "data": [{"id": "ds-legacy"}]})]
    )
    assert _index(repo, fake).find_dataset(T) == "ds-legacy" == repo.bound_dataset_id(T)
    assert _index(repo, FakeHttpClient()).find_dataset(T) == "ds-legacy"  # no HTTP


def test_find_bind_false_writes_nothing(
    repo,
): ...  # legacy hit returned, repo.bound_dataset_id(T) is None
def test_new_scope_creates_and_binds(
    repo,
): ...  # GET -> MISS; POST /datasets -> {"code":0,"data":{"id":"ds-new"}}
def test_find_never_creates(repo): ...  # GET -> MISS; None; no ("POST","/datasets") call
def test_squatted_legacy_name_not_reused(repo):
    repo.bind_dataset("team_" + "c" * 32, "ds-x")  # GET -> [{"id":"ds-x"}]; POST -> ds-fresh
    assert ensure(T) == "ds-fresh" and repo.bound_dataset_id("team_" + "c" * 32) == "ds-x"


def test_lost_create_race_deletes_own_dataset(repo):
    # on_call("POST", "/datasets", lambda: repo.bind_dataset(T, "ds-winner")); POST returns "ds-loser"
    assert ensure(T) == "ds-winner"
    assert ("DELETE", "/datasets", {"json": {"ids": ["ds-loser"]}}) in fake.calls


def test_lookup_error_never_creates(
    repo,
): ...  # GET -> FakeResponse({}, 500): None, unbound, no POST
def test_ambiguous_legacy_name_fails_closed(repo): ...  # GET -> 2 rows: None, unbound, no POST
def test_unattached_index_fails_closed():
    assert RagflowIndex("k", "http://rf").ensure_dataset(T) is None


def test_corpus_listing_reports_complete(
    repo,
): ...  # total 3, page returns 3 docs -> complete True, meta_fields {}
```
- [x] **Step 2: Run it to verify it fails.** First apply the migrations to the QA database (0012 is missing). Then run `$PYTEST extensions/memory/test_repo_scope_datasets.py extensions/memory/test_migration_0012.py extensions/memory/test_ragflow_dataset_binding.py`. Expected: `FileNotFoundError` for `0012_scope_datasets.sql`, `AttributeError: 'MemoryRepo' object has no attribute 'bind_dataset'` and `AttributeError: 'RagflowIndex' object has no attribute 'attach_bindings'`.
- [x] **Step 3: Implement.**
  Migration (the DDL is the contract):
  ```sql
  -- No SQL backfill: SQL cannot reach RAGFlow. The first resolution of a scope does one
  -- legacy-name lookup and pins the id; move_projections (P3-3) does it for every scope.
  -- No teams trigger: teams are archived, never hard-deleted (P3-8).
  CREATE TABLE IF NOT EXISTS agents_memory.scope_datasets (
      scope_id   text NOT NULL CHECK (length(scope_id) BETWEEN 1 AND 300),
      purpose    text NOT NULL DEFAULT 'documents' CHECK (purpose IN ('documents', 'memory')),
      dataset_id text NOT NULL UNIQUE CHECK (length(dataset_id) BETWEEN 1 AND 256),
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (scope_id, purpose)
  );
  CREATE INDEX IF NOT EXISTS document_annotations_doc_idx
      ON agents_memory.document_annotations (tenant, document_id, created_at DESC);
  DROP INDEX IF EXISTS agents_memory.document_annotations_lookup_idx;
  ```
  `bind_dataset` is `INSERT ... ON CONFLICT DO NOTHING` with no conflict target. The wrappers read through `_connect` and write through `_begin`. `_resolve_dataset(scope_id, *, purpose, create, bind)` is wrapped in try/except, where an exception logs a warning and returns `None`. Its rules, in order:
  1. An empty `scope_id` or an unattached index returns `None` (fail closed).
  2. A cached `(scope_id, purpose)` hit is returned; binding rows never change. The rest runs under `self._datasets_lock`.
  3. Read `bound_dataset_id(scope_id, purpose)`.
  4. Only for `purpose="documents"` with no row: `_lookup_legacy_dataset(name)`. With `bind=False` a hit is returned unwritten (dry run). Otherwise bind it and re-read; if the re-read is still `None`, the name is squatted by another scope: log a warning and do not reuse it.
  5. Still unbound and `create=True`: `_create_dataset(name)`, bind, re-read; if the re-read differs from the fresh id, this process lost a race and calls `delete_dataset(fresh)`.
  6. Cache only a non-`None` result, and return it.
  - `_dataset_name(scope_id, purpose="documents")` returns `f"{prefix}::{scope_id}"`. For the memory purpose (P3-3) it returns the same string with `"::memory"` appended.
  - `_lookup_legacy_dataset(name)` sends `GET /datasets?name=`:
    - Code 0 with exactly 1 row returns that row's id.
    - Code 0 with 0 rows returns `None`. So does a non-zero code whose message contains `lacks permission for dataset`.
    - More than 1 row raises `RuntimeError("ambiguous")`. Any other error raises too.
  - `_create_dataset(name)` sends `POST /datasets {name, chunk_method, permission: "me"}` (the body the old `_ensure_dataset_httpx` sends) and returns the id. There is no `embedding_model`: the tenant's default model applies, and P10-4 sets each tenant's default model profile. It raises on a non-zero code.
  - `delete_dataset(ds)` sends `request("DELETE", "/datasets", json={"ids": [ds]})` and returns `True` on code 0. On any other result it logs and returns `False`.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command, then `$PYTEST tests/extensions/test_ragflow_index.py tests/extensions/test_ragflow_index_corpus.py extensions/memory/test_ragflow_index.py extensions/memory/test_retention_corpus.py extensions/memory/test_server_corpus_binding.py extensions/memory/test_server_corpus_teams.py extensions/memory/test_cli.py tests/test_ragflow_mcp.py tests/test_migrate_packaging.py`. Expected: `0 failed`, and `test_migrate_packaging` passes the contiguity check with 0012. Ruff is clean.
- [x] **Step 5: Live check.**
  ```bash
  AGENTS_MEMORY_MIGRATE_DSN=<migrate dsn> $PY -m extensions.memory.migrate     # applies 0012
  $SKILL corpus-documents --workspace-id <team_id>                              # binds; note dataset_id
  DS=$(psql "$AGENTS_MEMORY_DSN" -Atc "select dataset_id from agents_memory.scope_datasets where scope_id='<team_id>' and purpose='documents'")
  curl -s -X PUT -H "Authorization: Bearer $RAGFLOW_API_KEY" -H 'Content-Type: application/json' \
    -d '{"name":"renamed-probe"}' http://127.0.0.1:9380/api/v1/datasets/$DS          # {"code":0,...}
  bash scripts/stop_all.sh && bash scripts/start_all.sh
  $SKILL corpus-documents --workspace-id <team_id>   # same dataset_id == $DS, same documents
  curl -s -H "Authorization: Bearer $RAGFLOW_API_KEY" "http://127.0.0.1:9380/api/v1/datasets?name=agent-memory::<team_id>"
  #   no new dataset under the old name
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0012_scope_datasets.sql extensions/memory/migrations/rollback/0011_revoke_removed_member_keys.down.sql extensions/memory/migrations/rollback/0012_scope_datasets.down.sql extensions/memory/migrations/README.md pyproject.toml tests/test_migrate_packaging.py extensions/memory/scope_datasets.py extensions/memory/repo_documents.py extensions/memory/repo_base.py extensions/memory/ragflow_index.py extensions/memory/ragflow_documents.py extensions/custom_services/langchain_agent/app_routes_teams.py extensions/memory/cli/local.py scripts/ci/gate_team_corpus_retention.py scripts/ci/run_workbench_model_session_e2e.py tests/extensions/test_ragflow_index_live.py extensions/memory/test_migration_0012.py extensions/memory/test_repo_scope_datasets.py extensions/memory/test_ragflow_dataset_binding.py docs/architecture/memory-and-persistence.md docs/architecture/component-status.md && git commit -m "fix(memory): resolve workspace datasets by stored id, not mutable name (ARCH-03, SECU-03, FEAT-05)"`

### Task P3-3: Hidden memory dataset per workspace and one-shot projection move
**Findings:** ARCH-05, FEAT-09   **Depends on:** P3-2

**Files:**
- Modify: `extensions/memory/ragflow_index.py`.
  - `search` resolves `_resolve_dataset(tenant, purpose="memory", create=False)`. If no memory dataset exists, it returns `[]` without making a call.
  - `upsert_memory` uses `purpose="memory", create=True`.
  - `delete_memory` removes `<event_id>.txt` from the memory dataset and from `find_dataset(tenant)`, the location used before 0.1.3. It returns `True` only if both deletes succeed or find nothing.
  - For the memory purpose, `_resolve_dataset` skips the legacy lookup, because no legacy name existed.
- Modify: `extensions/memory/ragflow_documents.py`.
  - Add `download_document(dataset_id, document_id) -> bytes | None`. It sends `GET /datasets/{ds}/documents/{doc}` and returns `None` on a non-200 response or an error.
  - In `search_corpus`, keep the `wedge_tenant`/`event_id` chunk filter with a one-line comment: legacy projections remain in document datasets until move_projections runs.
- Create: `extensions/memory/move_projections.py`. Run it with `python -m extensions.memory.move_projections [--apply] [--json]`.
- Modify the live gates:
  - `scripts/ci/gate_team_shared_reads.py:236-262`. Assert that the projection `<event_id>.txt` is in the dataset bound to `(<team>, 'memory')` and is not in the dataset bound to `(<team>, 'documents')`. Read both ids from `agents_memory.scope_datasets` instead of the name lookup.
  - Cleanup in `gate_team_corpus.py:300-331`, `gate_four_surface_matrix.py:349-353`, `gate_team_shared_reads.py:330-333`, `smoke_live_stdio.py:795-815,973` and `realuser/harness.py:292-305,378,404-415`:
    - Read `SELECT dataset_id FROM agents_memory.scope_datasets WHERE scope_id = ANY(:ids)`, delete those datasets by id, then `DELETE FROM agents_memory.scope_datasets WHERE scope_id = ANY(:ids)`. All of this happens before the existing teams delete.
    - The residue report counts `scope_datasets` rows and bound datasets that still exist.
- Modify: `docs/usage/operations.md`. Add a new section, "Upgrading to 0.1.3", with these steps: migrate, then `move_projections --json` (a dry run), then `--apply --json`, then restart the platform and the gateway, then rerun `--apply` and expect `moved: 0`.
- Modify: `docs/architecture/overview.md:43-55` and `docs/architecture/memory-and-persistence.md`. "Memory ≠ Artifact" is now enforced: projections live in a hidden per-workspace dataset that the gateway never pins and `list_workspaces` never returns.
- Test: `extensions/memory/test_move_projections.py` (real Postgres plus a recording fake index object, the same style as `CorpusStubIndex` in `extensions/memory/test_retention_corpus.py:75-133`) and `extensions/memory/test_ragflow_dataset_binding.py` (new cases)

**Interfaces:**
- Consumes: `_resolve_dataset`, `find_dataset(bind=)`, `list_corpus_documents` with `meta_fields`/`complete`, and `delete_dataset` (P3-2). Also `delete_corpus_document` and `upsert_memory`.
- Produces:
  - `move_projections.move_projections(bind: sa.Engine | sa.Connection, index, *, apply: bool) -> dict[str, Any]`. Its keys are `scopes`, `bound`, `moved`, `deleted_stale`, `failures` (ints) and `unbound_with_annotations: list[str]`.
  - `move_projections.main(argv: list[str] | None = None) -> int`. It returns 1 if `failures > 0` or the index is a no-op.
  - `DocumentOps.download_document(dataset_id: str, document_id: str) -> bytes | None`.
  - Dataset naming: memory datasets are named `agent-memory::<scope>::memory`, and nothing reads that name back.
  - The gateway needs no code change. It pins the dataset that `corpus_documents` returns, which is the documents purpose.

- [x] **Step 1: Write the failing test**
```python
# test_ragflow_dataset_binding.py
def test_upsert_memory_targets_memory_dataset(repo):
    repo.bind_dataset(
        T, "ds-doc"
    )  # POST /datasets -> ds-mem; upload/meta/parse/poll scripted on ds-mem
    assert idx.upsert_memory(T, "e1", "hello") is True
    assert all("ds-doc" not in path for _, path, _ in fake.calls)
    assert repo.bound_dataset_id(T, "memory") == "ds-mem"


def test_search_never_creates_memory_dataset(repo):
    assert idx.search(T, "q") == [] and fake.calls == []


def test_delete_memory_purges_legacy_copy(repo):
    repo.bind_dataset(T, "ds-doc")
    repo.bind_dataset(T, "ds-mem", purpose="memory")
    # GET ds-mem docs?name=e1.txt -> []; GET ds-doc docs?name=e1.txt -> [{"id":"d9"}]; DELETE ds-doc
    assert idx.delete_memory(T, "e1") is True
    assert ("DELETE", "/datasets/ds-doc/documents", {"json": {"ids": ["d9"]}}) in fake.calls


# test_move_projections.py  (seeded pre-0012 upgrade: no scope_datasets rows exist)
def test_apply_moves_live_deletes_stale_keeps_user_files(conn):
    e1 = remember(TEAM, "text-e1")
    e2 = remember(TEAM, "gone")
    forget(e2)
    index = FakeIndex(
        legacy={TEAM: "ds-legacy"},
        docs=[
            doc("d-e1", f"{e1}.txt", meta={"wedge_tenant": TEAM, "event_id": e1}),
            doc("d-e2", f"{e2}.txt"),
            doc("d-user", "report.txt"),
            doc("d-rand", f"{uuid4()}.txt"),
        ],
        blobs={"d-e1": b"text-e1"},
    )
    s = move_projections(conn, index, apply=True)
    assert index.upserts == [(TEAM, e1, "text-e1", {"wedge_tenant": TEAM, "event_id": e1})]
    assert set(index.deleted) == {"d-e1", "d-e2"}
    assert (s["moved"], s["deleted_stale"], s["failures"]) == (1, 1, 0)
    assert _bound(conn, TEAM) == "ds-legacy"  # apply binds
    assert move_projections(conn, index, apply=True)["moved"] == 0  # rerun is a no-op


def test_dry_run_writes_nothing(conn):
    s = move_projections(conn, index, apply=False)
    assert (
        s["moved"] == 1
        and index.upserts == []
        and index.deleted == []
        and _bound(conn, TEAM) is None
    )


def test_upsert_failure_keeps_document_copy(conn):
    index.upsert_ok = False
    s = move_projections(conn, index, apply=True)
    assert "d-e1" not in index.deleted and s["failures"] == 1 and main(["--apply"]) == 1


def test_reports_annotations_without_legacy_dataset(conn):
    _insert_annotation(conn, tenant=TEAM2)  # TEAM2 has no dataset
    assert TEAM2 in move_projections(conn, index, apply=False)["unbound_with_annotations"]


def test_squatted_legacy_name_is_not_bound_on_upgrade(conn):
    scope_datasets.bind_dataset(conn, TEAM, "ds-legacy")  # TEAM already resolved
    e3 = remember(TEAM3, "text-e3")
    index = FakeIndex(
        legacy={TEAM3: "ds-legacy"}, docs=[doc("d-e3", f"{e3}.txt")], blobs={"d-e3": b"text-e3"}
    )
    s = move_projections(conn, index, apply=True)
    assert _bound(conn, TEAM3) is None and _bound(conn, TEAM) == "ds-legacy"
    assert index.upserts == [] and index.deleted == [] and s["moved"] == 0
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_move_projections.py extensions/memory/test_ragflow_dataset_binding.py -k "memory or legacy or move or dry or upsert_failure or annotations or squatted"`. Expected: `ModuleNotFoundError: extensions.memory.move_projections`, and uploads that land on `ds-doc`.
- [x] **Step 3: Implement.**
  Scopes are `SELECT tenant FROM agents_memory.teams UNION SELECT tenant FROM agents_memory.api_keys UNION SELECT DISTINCT tenant FROM agents_memory.memories UNION SELECT DISTINCT tenant FROM agents_memory.document_annotations`. For each scope:
  - Run `ds = index.find_dataset(scope, bind=apply)`. A legacy hit already bound to another scope is squatted, so `find_dataset` returns `None` for it (the P3-2 rule) and the scope's documents are never touched.
  - If `ds` is `None` and the scope has annotations, append the scope to `unbound_with_annotations`.
  - If `ds` is set, list the documents. The candidates are names matching `^[0-9a-f-]{36}\.txt$` whose stem is an `investigation_events.id` with `tenant = scope`. Everything else is never touched.

  Live events (the query is the contract):
  ```sql
  SELECT e.id FROM unnest(CAST(:ids AS uuid[])) AS e(id)
  WHERE EXISTS (SELECT 1 FROM agents_memory.memories m WHERE m.event_id = e.id AND m.tenant = :t AND m.status = 'active')
     OR EXISTS (SELECT 1 FROM agents_memory.findings f WHERE f.event_id = e.id AND f.tenant = :t)
     OR EXISTS (SELECT 1 FROM agents_memory.ruled_out r WHERE r.event_id = e.id AND r.tenant = :t)
     OR EXISTS (SELECT 1 FROM agents_memory.claim_provenance p
                LEFT JOIN agents_memory.claim_content c ON c.id = p.content_id
                WHERE p.event_id = e.id AND p.tenant = :t AND NOT COALESCE(c.redacted, false))
  ```
  - A live document is moved in three steps: `download_document`, then `upsert_memory(scope, event_id, text, meta_fields)`, then `delete_corpus_document`, but only if the upsert returned `True`.
  - A candidate that is not live is deleted only.
  - The dry run counts the same work and calls no write method.
  - `main` builds the engine from `AGENTS_MEMORY_DSN` and the index with `RagflowIndex.from_env(bindings=MemoryRepo(engine))`. With a no-op index it prints `RAGFLOW_API_KEY is not set` and returns 1. Human output is one EN line of counts. `--json` prints the dict.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_move_projections.py extensions/memory/test_ragflow_dataset_binding.py extensions/memory/test_ragflow_index.py tests/extensions/test_ragflow_index.py tests/extensions/test_ragflow_index_corpus.py extensions/memory/test_repo_index.py extensions/memory/test_server_forget_purge.py extensions/memory/test_retention.py`. Expected: `0 failed`. Ruff is clean and `wc -l extensions/memory/ragflow_*.py extensions/memory/move_projections.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check.**
  ```bash
  $PY -m extensions.memory.move_projections --json            # dry run; scope_datasets row count unchanged
  $PY -m extensions.memory.move_projections --apply --json    # "failures": 0
  $PY -m extensions.memory.move_projections --apply --json    # "moved": 0, "deleted_stale": 0
  $SKILL remember --workspace-id <team_id> --text "probe-$(date +%s)"
  curl -s -c /tmp/am.jar -H "Authorization: Bearer $AGENTS_MEMORY_API_KEY" -H 'Content-Type: application/json' \
    -d '{"workspace_id":"<team_id>"}' http://127.0.0.1:18081/workbench/session
  curl -s -b /tmp/am.jar "http://127.0.0.1:18081/api/v1/datasets/<documents_ds>/documents?page=1&page_size=100" \
    | jq '[.data.docs[].name | select(test("^[0-9a-f-]{36}\\.txt$"))] | length'           # 0
  $SKILL search-memory --workspace-id <team_id> --query probe                            # finds it
  $PY scripts/ci/gate_team_shared_reads.py                                               # passes, residue 0
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_index.py extensions/memory/ragflow_documents.py extensions/memory/move_projections.py extensions/memory/test_move_projections.py extensions/memory/test_ragflow_dataset_binding.py scripts/ci/gate_team_shared_reads.py scripts/ci/gate_team_corpus.py scripts/ci/gate_four_surface_matrix.py scripts/ci/smoke_live_stdio.py scripts/ci/realuser/harness.py docs/usage/operations.md docs/architecture/overview.md docs/architecture/memory-and-persistence.md && git commit -m "fix(memory): project memories into a hidden per-workspace dataset; move legacy projections (ARCH-05, FEAT-09)"`

### Task P3-4: Annotations read and delete from Postgres only; verify documents on create
**Findings:** CRIT-05   **Depends on:** P3-2

**Files:**
- Modify: `extensions/memory/annotations.py:1-6` (docstring) and `:242-299`. The new signature is `list_annotations(conn, identity, *, document_id: str | None = None, limit: int = 100)`:
  - It filters on `tenant`, plus `document_id` when one is given, and keeps the visibility predicate.
  - It drops the `dataset_id` filter and the top-level `dataset_id` key. Each row keeps `dataset_id` as information only.
  - The result is `{"document_id": document_id or None, "annotations": [...]}`.
- Modify: `extensions/memory/server_tools_annotations.py`.
  - `list_annotations` (originally `server.py:1488-1526`) takes `document_id: str | None = None`. It drops `_corpus_gate`/`_corpus_bound_dataset` and every index call. An explicit `dataset_id` that differs from `deps.repo.bound_dataset_id(ident.tenant)` gives `MemoryError(NOT_FOUND, details={"dataset_id": ...})`.
  - `create_annotation` (`:1439-1486`) keeps `_corpus_gate`. A no-op index still returns today's degraded shape. Then it runs `ds = deps.index.find_dataset(ident.tenant)`, and its outcomes are:
    - `ds` is `None`: NOT_FOUND with `details={"reason": "workspace has no documents"}`.
    - An explicit `dataset_id` that is not `ds`: NOT_FOUND.
    - `deps.index.document_exists(ds, document_id)` returns `False`: NOT_FOUND with `details={"object": "document"}`.
    - It returns `None`: `{"degraded": True, "reason": "ragflow_unavailable: document could not be verified"}`, with no write. P4-2 turns this into `RAGFLOW_UNAVAILABLE`.
    - It returns `True`: insert.
  - `delete_annotation`: no code change. A test pins that it never touches the index.
- Modify: `extensions/memory/ragflow_documents.py`. Add `document_exists`. It reuses the `_get_document_status` request, `GET /datasets/{ds}/documents?id=`:
  - Code 0 with a document returns `True`.
  - Code 0 with no documents, or a message containing `don't own`/`not own`, returns `False`.
  - An HTTP error or any other error returns `None`.
- Modify tests: `extensions/memory/test_server_membership_gate.py`. The `list_annotations` gate lambda drops `document_id`, because the tool is now callable with no arguments. Add cases to `extensions/memory/test_server_annotations.py` and `extensions/memory/test_annotations.py`.
- Modify: `docs/usage/workspaces-and-annotations.md:58-82`.
  - Listing works while RAGFlow is down.
  - Create needs RAGFlow to confirm that the document exists.
  - A list without `document_id` returns every annotation visible to you in the workspace.
  - A dataset rebind never hides annotations.
  - The Skill keeps `--document-id` required on `annotation-list` until P4-11.

**Interfaces:**
- Consumes: `MemoryRepo.bound_dataset_id` and `RagflowIndex.find_dataset` (P3-2).
- Produces:
  - `annotations.list_annotations(conn, identity, *, document_id: str | None = None, limit: int = 100) -> dict`
  - `DocumentOps.document_exists(dataset_id: str, document_id: str) -> bool | None`, plus `_NoOpRagflowIndex.document_exists -> None`
  - MCP `list_annotations(document_id=None, dataset_id=None, limit=100, ...)`, which RAGFlow can never degrade

- [x] **Step 1: Write the failing test**
```python
# test_server_annotations.py  (team-key fixture from _server_test_support; stub index records calls)
def test_list_works_when_ragflow_down(team_key, conn, repo):
    _insert_annotation(conn, tenant=TEAM, dataset_id="ds-old", document_id="doc-1", body="note")
    res = _tools(repo, index=_DownIndex())["list_annotations"](document_id="doc-1", api_key=team_key)
    assert [a["body"] for a in res["annotations"]] == ["note"] and "degraded" not in res
def test_list_survives_dataset_rebind(...): ...         # repo.bind_dataset(TEAM, "ds-new"); "ds-old" row still listed
def test_list_without_document_id(...): ...             # 2 documents -> 2 rows
def test_list_foreign_dataset_id_not_found(...): ...    # res["error"]["code"] == "NOT_FOUND"
def test_create_unknown_document_not_found(...): ...    # document_exists -> False; NOT_FOUND; 0 rows
def test_create_ragflow_unreachable_writes_nothing(...): ...  # -> None; res["degraded"] is True; 0 rows
def test_create_never_creates_dataset(...): ...         # find_dataset -> None; NOT_FOUND; stub.ensure_calls == []
def test_delete_needs_no_index(...): ...                # tools built with _NoOpRagflowIndex(); deleted
# tests/extensions/test_ragflow_index_corpus.py
def test_document_exists_tristate(): ...                # code 0 docs -> True; docs [] -> False; 503 -> None
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_server_annotations.py tests/extensions/test_ragflow_index_corpus.py -k "list_ or create_ or delete_needs or tristate"`. Expected: the list tests get `degraded`/`ragflow_dataset_unavailable`, `list_annotations()` without a document raises `TypeError: missing ... 'document_id'`, and `AttributeError: ... 'document_exists'`.
- [x] **Step 3: Implement** as listed. Annotations are scoped by `tenant` only, and the visibility predicate `visibility = 'team' OR author_user_id = :user` is unchanged.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_server_annotations.py extensions/memory/test_annotations.py extensions/memory/test_server_membership_gate.py tests/extensions/test_ragflow_index_corpus.py extensions/claude-code-skills/memory/test_memory_skill.py`. Expected: `0 failed`. Ruff is clean.
- [x] **Step 5: Live check.**
  - Stop native RAGFlow (`bash scripts/stop_all.sh --with-ragflow`, then restart the platform only with `bash scripts/start_all.sh`). Then `$SKILL annotation-list --workspace-id <team_id> --document-id <doc_id>` lists the rows with `degraded` absent. `$SKILL annotation-create --workspace-id <team_id> --document-id <doc_id> --body x` returns `degraded: true`, and `psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.document_annotations where tenant='<team_id>'"` is unchanged.
  - Start RAGFlow again. `$SKILL annotation-create --workspace-id <team_id> --document-id does-not-exist --body x` returns error code `NOT_FOUND`.
- [x] **Step 6: Commit.** `git add extensions/memory/annotations.py extensions/memory/server_tools_annotations.py extensions/memory/ragflow_documents.py extensions/memory/ragflow_noop.py extensions/memory/test_server_annotations.py extensions/memory/test_annotations.py extensions/memory/test_server_membership_gate.py tests/extensions/test_ragflow_index_corpus.py docs/usage/workspaces-and-annotations.md && git commit -m "fix(memory): annotations read and delete without RAGFlow; verify the document on create (CRIT-05)"`

### Task P3-5: One moderation rule for destructive actions
**Findings:** IX-MCP-09, IX-DOMA-04   **Depends on:** P3-4, P2-1

**The rule:**
- Authors delete their own objects.
- Owners moderate team-visible annotations, team prompt templates, team memories and team provenance quotes. Each override is audited as `<verb>_owner_override`, with the caller's role re-read inside the same transaction (`SELECT role FROM agents_memory.memberships WHERE tenant=:t AND user_id=:u FOR SHARE`).
- Private items (private annotations, personal templates) return NOT_FOUND to everyone except the author.
- Every delete is idempotent. A repeat delete by someone who could see the object returns `already_deleted: true` instead of NOT_FOUND.

**Files:**
- Modify: `extensions/memory/annotations.py:302-334`, `delete_annotation`:
  - Lock the row with `SELECT ... FOR UPDATE` on `(annotation_id, tenant)`. The caller may delete it if they are the author, or if the row is `visibility='team'` and the caller's in-transaction role is `owner`. Otherwise the result is NOT_FOUND.
  - The DELETE appends a ledger row through the existing writer `retention._append_audit`:
    - verb `annotation_deleted`, or `annotation_deleted_owner_override` for an owner override
    - `investigation_id = annotation_id`, `user_id` = the caller
    - payload `{annotation_id, document_id, author_user_id, visibility}`
    - `idempotency_key = f"annotation_delete:{annotation_id}"`
  - On a miss, look up that ledger row by `tenant` and `idempotency_key`. If it exists and its payload has `visibility == 'team'` or `author_user_id == caller`, the result is `already_deleted`. Otherwise NOT_FOUND.
- Modify: `extensions/memory/prompt_templates.py:139-196`. `delete_template` follows the same pattern, through `_editable`, which already reads the owner role on the connection:
  - verb `prompt_template_deleted` or `prompt_template_deleted_owner_override`
  - `idempotency_key = f"prompt_template_delete:{template_id}"`
  - payload `{template_id, scope, owner_user_id}`
  - An already-deleted personal template is visible only to `owner_user_id`.
  - `update_template` by a non-author owner appends `prompt_template_updated_owner_override`.
- Modify: `extensions/memory/repo_memories.py` (`forget_memory`) and `extensions/memory/repo_redact.py` (`redact_claim_content`). Keep the existing soft-delete and owner-override logic. Add `deleted` and `already_deleted` to the returned dict. `forget` returns `deleted = (status changed now)` and `already_deleted = (was already forgotten)`, and redact does the same with `redacted`.
- Modify: `extensions/memory/server_tools_annotations.py`, `server_tools_workspaces.py` (the prompt-template delete tool), `server_tools_memory.py` (`forget`, originally `server.py:1084-1088`, which today pops `owner_override` when it is false) and `server_tools_investigations.py` (`redact_quote`). Pass the domain result through unchanged, so `owner_override` is always a bool. Change one sentence of the `delete_annotation` description: delete "Even a team owner cannot delete another member's annotation" and use "Owners may delete team-visible annotations; this is audited." The full rewrite of every description is in P4-3.
- Create: `extensions/memory/test_annotations_moderation.py`
- Modify: `extensions/memory/test_annotations.py`. Flip the P1-3 test that pinned "an owner cannot delete a member's annotation".

**Interfaces:**
- Consumes: `retention._append_audit(conn, *, tenant, user_id, investigation_id, verb, payload, idempotency_key) -> None`; `prompt_templates._editable`; `repo_base._Base._caller_role`.
- Produces:
  - `annotations.delete_annotation(conn, identity, *, annotation_id: str) -> {"annotation_id", "deleted": bool, "already_deleted": bool, "owner_override": bool}`
  - `prompt_templates.delete_template(conn, identity, template_id) -> {"template_id", "deleted", "already_deleted", "owner_override"}`
  - `forget_memory(...)` gains `deleted` and `already_deleted`. `redact_claim_content(...)` gains the same two keys.
  - New ledger verbs: `annotations.VERB_ANNOTATION_DELETED = "annotation_deleted"`, `VERB_ANNOTATION_DELETED_OWNER_OVERRIDE = "annotation_deleted_owner_override"`, `prompt_templates.VERB_TEMPLATE_DELETED = "prompt_template_deleted"`, `VERB_TEMPLATE_DELETED_OWNER_OVERRIDE = "prompt_template_deleted_owner_override"` and `VERB_TEMPLATE_UPDATED_OWNER_OVERRIDE = "prompt_template_updated_owner_override"`.

- [x] **Step 1: Write the failing test**
```python
# test_annotations_moderation.py  (real Postgres; owner, member and stranger in one team)
def test_owner_deletes_member_team_annotation_audited(conn):
    a = annotations.create_annotation(
        conn, member, dataset_id="ds", document_id="d", body="x", visibility="team"
    )
    r = annotations.delete_annotation(conn, owner, annotation_id=a["annotation_id"])
    assert r == {
        "annotation_id": a["annotation_id"],
        "deleted": True,
        "already_deleted": False,
        "owner_override": True,
    }
    assert _verbs(conn, TEAM) == ["annotation_deleted_owner_override"]


def test_owner_cannot_see_private_annotation(conn):
    a = create(member, visibility="private")
    with pytest.raises(MemoryError) as e:
        annotations.delete_annotation(conn, owner, annotation_id=a["annotation_id"])
    assert e.value.code is MemoryErrorCode.NOT_FOUND


def test_delete_idempotent_already_deleted(conn):
    a = create(member, visibility="team")
    annotations.delete_annotation(conn, member, annotation_id=a["annotation_id"])
    assert (
        annotations.delete_annotation(conn, member, annotation_id=a["annotation_id"])[
            "already_deleted"
        ]
        is True
    )


def test_demoted_owner_is_refused(
    conn,
): ...  # change_role(owner -> member) first -> NOT_FOUND, row kept
def test_template_owner_override_audited(
    conn,
): ...  # delete_template(owner, member's team template)
def test_forget_and_redact_report_already_deleted(
    repo,
): ...  # second call -> already_deleted True, deleted False
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_annotations_moderation.py`. Expected: `MemoryError NOT_FOUND` for the owner delete, and `KeyError: 'already_deleted'`.
- [x] **Step 3: Implement** as listed. All checks and writes happen on the caller's connection, inside one transaction.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_annotations_moderation.py extensions/memory/test_annotations.py extensions/memory/test_server_annotations.py extensions/memory/test_server_memory_tools.py extensions/memory/test_server_forget_purge.py extensions/memory/test_repo_provenance.py extensions/memory/test_migration_0009.py extensions/memory/test_prompt_templates_cli.py extensions/custom_services/langchain_agent/test_prompt_templates_api.py`. Expected: `0 failed`. Ruff is clean.
- [x] **Step 5: Live check.** Use two keys in one team, `$OWNER_KEY` and `$MEMBER_KEY`, both personal keys used with `--workspace-id <team_id>`:
  1. The member creates a team annotation.
  2. `AGENTS_MEMORY_API_KEY=$OWNER_KEY $SKILL annotation-delete --workspace-id <team_id> --annotation-id <id>` returns `owner_override: true`.
  3. Repeating it returns `already_deleted: true`.
  4. `psql "$AGENTS_MEMORY_DSN" -Atc "select verb from agents_memory.investigation_events where tenant='<team_id>' and verb like '%owner_override'"` lists `annotation_deleted_owner_override`.
- [x] **Step 6: Commit.** `git add extensions/memory/annotations.py extensions/memory/prompt_templates.py extensions/memory/repo_memories.py extensions/memory/repo_redact.py extensions/memory/server_tools_annotations.py extensions/memory/server_tools_workspaces.py extensions/memory/server_tools_memory.py extensions/memory/server_tools_investigations.py extensions/memory/test_annotations_moderation.py extensions/memory/test_annotations.py && git commit -m "feat(memory): one moderation rule; idempotent audited deletes (IX-MCP-09, IX-DOMA-04)"`

### Task P3-6: Membership lifecycle: leave, transfer, invite expiry, revoke reason (0013)
**Findings:** IX-DOMA-03   **Depends on:** P0-9, P3-2

**Files:**
- Create: `extensions/memory/migrations/0013_membership_lifecycle.sql`
- Create: `extensions/memory/migrations/rollback/0013_membership_lifecycle.down.sql`. It refuses (raises) while any team is archived; otherwise it drops the 0013 columns and constraints and deletes 0013's `schema_migrations` row. `tests/test_migrate_packaging.py` asserts it is packaged.
- Modify: `extensions/memory/migrations/README.md`. Add the row `| [0013_membership_lifecycle.sql](0013_membership_lifecycle.sql) | Key revoke reason, invite expiry, document retention window, team archive columns |`.
- Modify: `extensions/memory/teams.py`.
  - Add `class OwnerRequiredError(Exception)` with the args `(team, user_id)`.
  - `remove_member` (originally `:315-357`, plus the P0-9 key UPDATE) sets `revoked_reason = 'membership_removed'` and returns `{"removed": True, "keys_revoked": int}`. Today it returns `None`, and no caller reads the return value.
- Modify: `extensions/memory/team_invites.py`.
  - `respond_invite` and `revoke_invite` add `AND expires_at > now()` to their pending-row UPDATE, so an expired invite raises the same `InviteNotFoundError`.
  - Before its duplicate check, `create_invite` sets any expired pending invite for the same `(tenant, invitee_sub)` to `status='revoked', responded_at=now()`, so the partial unique index does not block a new invite.
- Create: `extensions/memory/team_lifecycle.py`, with `leave_team` and `transfer_ownership` (about 90 lines).
- Modify: `extensions/memory/keymint.py:101-165`. `revoke_key` sets `revoked_reason = 'user'`, and `list_keys` returns `revoked_reason`.
- Test: `extensions/memory/test_migration_0013.py` and `extensions/memory/test_team_lifecycle.py` (extend the P0-9 file)

**Interfaces:**
- Consumes: `teams._set_actor`, `teams.remove_member` with the P0-9 key revocation, `teams.LastOwnerError`, `teams.MembershipNotFoundError` and `teams.TeamNotFoundError`.
- Produces:
  - Columns:
    - `api_keys.revoked_reason text`, which is NULL or one of `membership_removed`, `rotated`, `team_deleted`, `user`
    - `team_invites.expires_at timestamptz NOT NULL DEFAULT now() + interval '14 days'`
    - `team_policies.document_retention_days integer NULL CHECK (> 0)`
    - `teams.archived_at timestamptz`, `teams.archived_by text`
  - `teams.OwnerRequiredError(team: str, user_id: str)`, which maps to 403 `OWNER_REQUIRED` in P4-2
  - `teams.remove_member(conn, *, team, user_id, actor) -> {"removed": True, "keys_revoked": int}`
  - `team_lifecycle.leave_team(conn, *, team: str, user_id: str) -> {"team_id", "user_id", "keys_revoked": int}`. It raises `LastOwnerError` (409 `LAST_OWNER`) for the last owner. A non-member gets `TeamNotFoundError` (the closed 404).
  - `team_lifecycle.transfer_ownership(conn, *, team: str, from_user: str, to_user: str) -> {"team_id", "owner": to_user, "previous_owner": from_user}`. It raises:
    - `OwnerRequiredError` if `from_user` is a member
    - `TeamNotFoundError` if `from_user` is not a member
    - `MembershipNotFoundError` if `to_user` is not a member
    - `ValidationError` if `to_user == from_user`

- [x] **Step 1: Write the failing test**
```python
# test_team_lifecycle.py
def test_member_can_leave_and_team_keys_are_revoked(conn):
    _, k = keymint.mint_key(conn, sub=BOB, tenant=team, user=BOB, tenant_origin="team")
    assert team_lifecycle.leave_team(conn, team=team, user_id=BOB) == {
        "team_id": team,
        "user_id": BOB,
        "keys_revoked": 1,
    }
    assert _key(conn, k) == ("revoked", "membership_removed")


def test_last_owner_cannot_leave(conn):
    with pytest.raises(teams.LastOwnerError):
        team_lifecycle.leave_team(conn, team=team, user_id=OWNER)


def test_non_member_leave_is_closed(conn):
    with pytest.raises(teams.TeamNotFoundError):
        team_lifecycle.leave_team(conn, team=team, user_id="sub-x")


def test_transfer_atomic(conn):
    out = team_lifecycle.transfer_ownership(conn, team=team, from_user=OWNER, to_user=BOB)
    assert out == {"team_id": team, "owner": BOB, "previous_owner": OWNER}
    assert _roles(conn, team) == {OWNER: "member", BOB: "owner"}


def test_member_cannot_transfer(conn):
    with pytest.raises(teams.OwnerRequiredError):
        team_lifecycle.transfer_ownership(conn, team=team, from_user=BOB, to_user=OWNER)


def test_expired_invite_is_not_found_and_can_be_reissued(conn):
    inv = teams.create_invite(conn, team=team, invitee_sub="sub-c", role="member", invited_by=OWNER)
    conn.execute(
        sa.text(
            "UPDATE agents_memory.team_invites SET expires_at = now() - interval '1 second' WHERE id = :i"
        ),
        {"i": inv["invite_id"]},
    )
    with pytest.raises(teams.InviteNotFoundError):
        teams.respond_invite(conn, invite_id=inv["invite_id"], responder_sub="sub-c", accept=True)
    assert (
        teams.create_invite(conn, team=team, invitee_sub="sub-c", role="member", invited_by=OWNER)[
            "invite_id"
        ]
        != inv["invite_id"]
    )


def test_user_revoke_records_reason(conn): ...  # keymint.revoke_key -> revoked_reason == "user"
# test_migration_0013.py
def test_columns_and_checks(
    conn,
): ...  # revoked_reason 'bogus' -> IntegrityError; document_retention_days 0 -> IntegrityError
def test_pending_invites_backfilled(
    migrate_conn,
): ...  # a pre-0013 row gets expires_at = created_at + 14 days
def test_reapply_is_noop(migrate_conn): ...
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_team_lifecycle.py extensions/memory/test_migration_0013.py`. Expected: `FileNotFoundError` for 0013, `ModuleNotFoundError: extensions.memory.team_lifecycle` and `AttributeError: OwnerRequiredError`.
- [x] **Step 3: Implement.** Migration:
  ```sql
  ALTER TABLE agents_memory.api_keys ADD COLUMN IF NOT EXISTS revoked_reason text;
  ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
  ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
      OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user'));
  -- Historical revoked rows keep NULL: their reason is unknown.
  ALTER TABLE agents_memory.team_invites ADD COLUMN IF NOT EXISTS expires_at timestamptz;
  UPDATE agents_memory.team_invites SET expires_at = created_at + interval '14 days' WHERE expires_at IS NULL;
  ALTER TABLE agents_memory.team_invites ALTER COLUMN expires_at SET DEFAULT now() + interval '14 days',
                                         ALTER COLUMN expires_at SET NOT NULL;
  ALTER TABLE agents_memory.team_policies ADD COLUMN IF NOT EXISTS document_retention_days integer;
  ALTER TABLE agents_memory.team_policies DROP CONSTRAINT IF EXISTS team_policies_document_days_chk;
  ALTER TABLE agents_memory.team_policies ADD CONSTRAINT team_policies_document_days_chk
      CHECK (document_retention_days IS NULL OR document_retention_days > 0);
  ALTER TABLE agents_memory.teams ADD COLUMN IF NOT EXISTS archived_at timestamptz,
                                  ADD COLUMN IF NOT EXISTS archived_by text;
  ```
  - `leave_team` calls `teams.remove_member(conn, team=team, user_id=user_id, actor=user_id)`, which reuses its last-owner guard and key revocation, and maps `MembershipNotFoundError` to `TeamNotFoundError`.
  - `transfer_ownership`:
    1. `_assert_team_exists`.
    2. Read both memberships `FOR UPDATE`.
    3. Run the role checks listed under Interfaces.
    4. `_set_actor(conn, from_user)`.
    5. Run `UPDATE ... role='owner'` for `to_user`, then `role='member'` for `from_user`.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_team_lifecycle.py extensions/memory/test_migration_0013.py extensions/memory/test_teams.py extensions/memory/test_teams_invites.py extensions/memory/test_keymint.py tests/test_migrate_packaging.py`. Then run `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`, with 0013 applied on the throwaway Postgres. `wc -l extensions/memory/team*.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check.** Run `AGENTS_MEMORY_MIGRATE_DSN=<migrate dsn> $PY -m extensions.memory.migrate --status | tail -1`. Expected: `[applied] 0013_membership_lifecycle.sql`. Then `psql "$AGENTS_MEMORY_DSN" -c '\d agents_memory.team_invites'` shows `expires_at ... not null default (now() + '14 days'::interval)`.
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0013_membership_lifecycle.sql extensions/memory/migrations/rollback/0013_membership_lifecycle.down.sql tests/test_migrate_packaging.py extensions/memory/migrations/README.md extensions/memory/teams.py extensions/memory/team_invites.py extensions/memory/team_lifecycle.py extensions/memory/keymint.py extensions/memory/test_migration_0013.py extensions/memory/test_team_lifecycle.py && git commit -m "feat(teams): leave, transfer, invite expiry and key revoke reason (migration 0013, IX-DOMA-03)"`

### Task P3-7: Retention safety: dry run by default, documents opt-in, annotation purges
**Findings:** IX-DOMA-08, FEAT-08, TEST-08   **Depends on:** P3-6, P3-4, P3-2

**Files:**
- Modify: `extensions/memory/retention.py` (546 lines).
  - **Start with a pure split, in the same commit, before any behavior edit.** Move the corpus half of `enforce_team_retention` (`:458-511`) and `_purge_corpus_document` (`:303-316`) into `retention_documents.py`. Cut the 88-line module docstring to a 12-line summary that links to `docs/usage/operations.md`.
  - Prove the split is pure: the collected node ids of `extensions/memory/test_retention*.py` are identical, and the suite passes before any behavior edit.
  - Then add the behavior edits listed below.
- Create: `extensions/memory/retention_documents.py`
- Modify: `extensions/custom_services/langchain_agent/app_routes_teams.py`.
  - The root `POST /teams/{tenant}/retention/enforce` calls `enforce_team_retention(..., dry_run=False)` explicitly.
  - The root `POST /teams/{tenant}/retention` body accepts an optional `document_days: int | None` (≥ 1) and passes it to `set_team_retention`.
- Modify: `extensions/memory/cli/local.py`.
  - `teams retention enforce` passes `dry_run=False` until P4-8 renames it `teams retention run` and P4-10 adds `--dry-run`/`--yes`.
  - `teams retention set` gains `--document-days N`.
  - The human line adds `documents {documents}, annotations purged {annotations_purged}`.
- Modify: `scripts/ci/gate_team_corpus_retention.py`.
  - Set the policy with `document_days=DAYS` so the documents are opted in.
  - Seed one annotation on the expired document A and one on the fresh document B. After the run, A's annotation is gone and B's is kept.
  - Add a dry-run check: on a team whose policy row has `document_retention_days` NULL, the dry run reports `documents == 0` and writes no ledger rows.
- Modify: `docs/usage/operations.md:8-32`.
  - Enforce semantics: documents are purged only with `--document-days`, and annotations are purged by age, with their document, and as orphans.
  - The cron line is unchanged.
- Create: `docs/changelogs/<exec-date>-0.1.3-domain-data.md`, the phase changelog, with this callout: "Behavior change: team retention no longer deletes documents unless `document_retention_days` is set. Policies created before 0.1.3 keep documents." Add a row to `docs/changelogs/README.md`. (See Deviations.)
- Test: `extensions/memory/test_retention.py` (dry-run default, pre-0013 policy, setter) and `extensions/memory/test_retention_corpus.py` (document opt-in, annotation purges). Every existing call adds `dry_run=False` and keeps its assertions. `CorpusStubIndex.list_corpus_documents` (`:108`) returns `complete`.

**Interfaces:**
- Consumes:
  - `team_policies.document_retention_days` (P3-6)
  - `list_corpus_documents(...)["complete"]` (P3-2)
  - the `annotations` delete path (P3-4: annotations are tenant-scoped and need no RAGFlow)
- Produces:
  - `retention.enforce_team_retention(bind, index, *, team, actor=None, dry_run: bool = True, batch_size=DEFAULT_BATCH_SIZE, reference_time=None) -> dict`. Its keys:
    - `team`, `actor`, `dry_run`
    - `cutoff`: an ISO string, or `None` with no policy
    - `retention_days`, `document_retention_days`
    - `memories`: expired memory rows matched
    - `documents`: expired documents matched; 0 when `document_retention_days` is NULL
    - `annotations_purged`: in a dry run, the number that would be purged
    - `failures`: index failures plus document failures
    - the existing `purged`, `index_failures`, `batches`, `index_noop`, `corpus_purged` and `corpus_failures`, which count actual deletions and are 0 in a dry run
  - A dry run writes nothing: no deletes and no ledger rows, not even the summary event.
  - `retention.set_team_retention(conn, *, team, days, actor, document_days: int | None = None) -> {team, retention_days, document_retention_days, set_by}`. `None` means keep documents.
  - `retention.get_team_retention(...)` adds `document_retention_days`.
  - `retention_documents.enforce_documents(bind, index, *, team: str, actor: str | None, document_cutoff: datetime | None, run_investigation_id: str, dry_run: bool) -> dict`. Its keys are `documents`, `corpus_purged`, `corpus_failures`, `annotations_purged` and `live_document_ids: list[str] | None`, where `None` means the listing is incomplete or unavailable.
  - `retention_documents.sweep_annotations(bind, *, team: str, dataset_id: str, cutoff: datetime, live_document_ids: list[str] | None, dry_run: bool) -> int`. `dataset_id` is the dataset whose listing produced `live_document_ids`.
  - The `memory_retention_enforced` event payload adds `memories`, `documents` and `annotations_purged`.

- [x] **Step 1: Write the failing test**
```python
# test_retention.py
def test_default_is_dry_run_no_writes(conn):
    _seed_old_memory(conn, team)
    s = retention.enforce_team_retention(conn, NoopCorpusIndex(), team=team, actor=OWNER)
    assert s["dry_run"] is True and s["memories"] == 1 and s["purged"] == 0
    assert _count_memories(conn, team) == 1 and _ledger(conn, team) == []


def test_pre_0013_policy_keeps_documents(
    conn,
):  # policy row written by the 0008-era INSERT (no document column)
    s = retention.enforce_team_retention(
        conn,
        CorpusStubIndex(documents=[_doc("d-old", name="a", create_time=_expired_epoch())]),
        team=team,
        actor=OWNER,
        dry_run=False,
    )
    assert s["documents"] == 0 and s["corpus_purged"] == 0 and s["document_retention_days"] is None


def test_set_document_days(conn):
    assert (
        retention.set_team_retention(conn, team=team, days=30, actor=OWNER, document_days=90)[
            "document_retention_days"
        ]
        == 90
    )


# test_retention_corpus.py
def test_purges_annotations_of_expired_document(conn):
    _seed_policy(conn, team=team, document_days=DAYS)
    _annotation(conn, team, "doc-old")
    _annotation(conn, team, "doc-new")
    s = retention.enforce_team_retention(
        conn,
        CorpusStubIndex(
            documents=[
                _doc("doc-old", ..., create_time=_expired_epoch()),
                _doc("doc-new", ..., create_time=_fresh_epoch()),
            ]
        ),
        team=team,
        actor=OWNER,
        dry_run=False,
    )
    assert s["annotations_purged"] == 1 and _annotation_docs(conn, team) == ["doc-new"]


def test_aged_annotations_purged_with_noop_index(
    conn,
): ...  # created_at = now() - 40 days -> purged == 1
def test_orphan_sweep_only_when_listing_complete(
    conn,
): ...  # 'doc-gone' unlisted: complete True -> purged; False -> kept
def test_orphan_sweep_keeps_other_dataset_annotations(
    conn,
): ...  # annotation on 'doc-x' with dataset_id 'ds-other' survives a complete listing of 'ds-a'
def test_no_policy_keeps_annotations(conn): ...  # annotations_purged == 0, row kept
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_retention.py extensions/memory/test_retention_corpus.py -k "dry_run or pre_0013 or document_days or annotations or orphan"`. Expected: `TypeError: unexpected keyword 'dry_run'` and `KeyError: 'annotations_purged'`.
- [x] **Step 3: Implement.**
  - `_fetch_policy` returns `(retention_days, document_retention_days)`.
  - `cutoff = reference - retention_days`. `document_cutoff = reference - document_retention_days`, or `None`.
  - In a dry run, the memory half runs `SELECT count(*) ... created_at < :cutoff` and calls no index method.
  - The corpus half runs only for a live index. It always lists, read-only, so the orphan sweep has the live ids, and it purges only when `document_cutoff` is set.
  - After each successful document delete and its audit row, it runs `DELETE FROM agents_memory.document_annotations WHERE tenant=:team AND document_id=:doc` and adds the rowcount.
  - `sweep_annotations` runs even with a no-op index:
    - an age sweep, `DELETE ... WHERE tenant=:team AND created_at < :cutoff`
    - when `live_document_ids` is not `None`, an orphan sweep for the listed dataset only, `DELETE ... WHERE tenant=:team AND dataset_id = :dataset_id AND document_id <> ALL(:live)`, so annotations in other datasets survive (P11-7 adds the multi-dataset regression tests)
  - In a dry run both sweeps run as `SELECT count(*)` with the same predicates.
  - This is a behavior change for document purges, so it is recorded in the changelog callout.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_retention.py extensions/memory/test_retention_corpus.py extensions/memory/test_cli.py tests/test_auth_app.py tests/test_cli_auth_e2e.py extensions/custom_services/langchain_agent/test_teams_api.py`. Expected: `0 failed`. `wc -l extensions/memory/retention*.py` shows each file at 500 lines or fewer. Ruff is clean.
- [x] **Step 5: Live check.**
  - Run `$PY scripts/ci/gate_team_corpus_retention.py`. It passes, including the annotation checks and the pre-0013 dry run that reports `documents: 0`.
  - Run `$PY -m extensions.memory.cli teams retention enforce <team_id> --local --by ops --json | jq '{dry_run, memories, documents, annotations_purged}'`. Expected: `dry_run: false` with integer counts.
- [x] **Step 6: Commit.** `git add extensions/memory/retention.py extensions/memory/retention_documents.py extensions/custom_services/langchain_agent/app_routes_teams.py extensions/memory/cli/local.py extensions/memory/test_retention.py extensions/memory/test_retention_corpus.py scripts/ci/gate_team_corpus_retention.py docs/usage/operations.md docs/changelogs && git commit -m "fix(memory): retention dry-run by default, documents opt-in, annotation purges (IX-DOMA-08, FEAT-08, TEST-08)"`

### Task P3-8: Team delete: archive now, purge on the next retention run
**Findings:** CRIT-06   **Depends on:** P3-7

**Destructive-action behavior:**
- The caller must type the team's name, `confirm_name`. Whitespace and Unicode normalization are tolerated, but nothing else is.
- Archiving is immediate and final for access.
- Data is purged on the next retention run, which an operator can preview as a dry run.
- There is no hard delete and no trigger.

**Files:**
- Modify: `extensions/memory/team_lifecycle.py`. Add `archive_team`.
- Modify: `extensions/memory/teams.py`.
  - `_assert_team_exists` (`:130-136`) adds `AND archived_at IS NULL`.
  - `list_teams` (`:171`) and `list_teams_for_user` (`:555`) skip archived teams.
- Modify: `extensions/memory/retention.py`.
  - If the team row has `archived_at` set, `cutoff = document_cutoff = reference`, so everything is purged.
  - After the memory, document and annotation halves, it calls `retention_documents.purge_archived_team`.
- Modify: `extensions/memory/retention_documents.py`. Add `purge_archived_team`:
  - Capture the `claim_provenance.content_id` values.
  - In one transaction, delete `WHERE tenant=:team` from `claim_provenance`, `sources`, `findings`, `ruled_out`, `prompt_templates` and `document_annotations`, in that order. Then run `_CLAIM_CONTENT_ORPHAN_SWEEP` on the captured ids.
  - Only when `failures == 0` and the document listing was complete: for each `(purpose, dataset_id)` in `scope_datasets.bound_datasets(conn, team)`, call `index.delete_dataset(dataset_id)`. On `True`, call `scope_datasets.unbind_dataset(conn, team, purpose)`.
  - The `investigation_events` ledger survives by design, because its payloads are structure only.
- Modify: `extensions/memory/ragflow_documents.py`. `delete_dataset` treats a non-zero code whose message contains `lacks permission` or `not found` as already gone (`True`), so a retried purge converges.
- Modify: `extensions/memory/scope_datasets.py`. Add `bound_datasets` and `unbind_dataset`.
- Modify: `docs/usage/operations.md`. Add two sections:
  - "Team deletion and purge":
    - what archiving does
    - preview with `am --profile local --as ops teams retention run <team-id> --dry-run --json` after P4-8 and P4-10; until then use `dry_run=True` from Python
    - the real run deletes both RAGFlow datasets and their bindings
  - "Backup and restore":
    - take `pg_dump -n agents_memory` in the same window as a RAGFlow MySQL plus MinIO snapshot
    - restore Postgres first, then RAGFlow, then rerun `move_projections --apply`
- Modify: `docs/usage/README.md` (index both sections) and `docs/architecture/component-status.md:74` (team lifecycle: archive plus purge; the route arrives in P4-6).
- Test: `extensions/memory/test_team_lifecycle.py` and `extensions/memory/test_retention_corpus.py`. `CorpusStubIndex` gains a recording `delete_dataset(dataset_id) -> bool`.

**Interfaces:**
- Consumes:
  - `teams.OwnerRequiredError`, the 0013 `teams.archived_*` columns, `team_policies.document_retention_days` and `api_keys.revoked_reason` (P3-6)
  - `enforce_team_retention` and `retention_documents` (P3-7)
  - `delete_dataset` (P3-2)
- Produces:
  - `team_lifecycle.archive_team(conn, *, team_id: str, confirm_name: str, by: str) -> {"team_id", "archived": True, "archived_at", "revoked_keys", "revoked_invites", "removed_members", "retention_days": 1, "document_retention_days": 1}`. It raises:
    - `TeamNotFoundError` for an unknown team, an archived team or a non-member
    - `OwnerRequiredError` for a member
    - `ValidationError(details={"field": "confirm_name"})` for a name mismatch
  - `team_lifecycle.normalize_confirm_name(value: str) -> str`, which does NFC normalization and strips `" \t\n\r\f\v　"`.
  - `scope_datasets.bound_datasets(conn, scope_id: str) -> dict[str, str]` (purpose to dataset_id) and `scope_datasets.unbind_dataset(conn, scope_id: str, purpose: str) -> None`
  - `retention_documents.purge_archived_team(bind, index, *, team: str, complete_listing: bool, failures: int, dry_run: bool) -> {"rows_purged": int, "datasets_deleted": int}`
  - The `enforce_team_retention` summary adds `archived: bool`, `rows_purged` and `datasets_deleted`.

- [x] **Step 1: Write the failing test**
```python
# test_team_lifecycle.py
def test_archive_revokes_access_and_schedules_purge(conn):
    team = teams.create_team(conn, display_name="Acme Pilot", created_by=OWNER)["tenant"]
    teams.add_member(conn, team=team, user_id=BOB, created_by=OWNER, account_verified=True)
    _, bob_key = keymint.mint_key(conn, sub=BOB, tenant=team, user=BOB, tenant_origin="team")
    teams.create_invite(conn, team=team, invitee_sub="sub-carol", role="member", invited_by=OWNER)
    out = team_lifecycle.archive_team(conn, team_id=team, confirm_name=" Acme Pilot　", by=OWNER)
    assert {
        k: out[k]
        for k in (
            "archived",
            "revoked_keys",
            "revoked_invites",
            "removed_members",
            "retention_days",
        )
    } == {
        "archived": True,
        "revoked_keys": 1,
        "revoked_invites": 1,
        "removed_members": 2,
        "retention_days": 1,
    }
    assert (
        _key(conn, bob_key) == ("revoked", "team_deleted")
        and teams.list_teams_for_user(conn, BOB) == []
    )
    assert _membership_events(conn, team, verb="revoked", actor=OWNER) == 2
    with pytest.raises(teams.TeamNotFoundError):
        teams.add_member(conn, team=team, user_id="sub-d", created_by=OWNER, account_verified=True)


def test_confirm_name_nfd_input_matches(
    conn,
): ...  # display_name "Café"; confirm "Café" -> archived
def test_wrong_confirm_name_changes_nothing(conn):
    with pytest.raises(ValidationError):
        team_lifecycle.archive_team(conn, team_id=team, confirm_name="acme pilot", by=OWNER)
    assert _archived_at(conn, team) is None and len(teams.list_members(conn, team)) == 2


def test_member_cannot_archive(conn):
    with pytest.raises(teams.OwnerRequiredError):
        team_lifecycle.archive_team(conn, team_id=team, confirm_name="Acme Pilot", by=BOB)


# test_retention_corpus.py
def test_archived_team_purged_completely(conn):
    # archived team with a fresh memory, a fresh document, an annotation, a template, a finding, both datasets bound
    s = retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)
    assert s["archived"] and s["datasets_deleted"] == 2 and s["failures"] == 0
    assert _tenant_rows(conn, team) == 0 and scope_datasets.bound_datasets(conn, team) == {}
    assert index.deleted_datasets == ["ds-doc", "ds-mem"]
    assert (
        retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)[
            "datasets_deleted"
        ]
        == 0
    )


def test_archived_dry_run_touches_nothing(
    conn,
): ...  # counts > 0; rows, bindings and datasets intact
def test_dataset_delete_failure_keeps_binding(
    conn,
): ...  # delete_dataset -> False: binding row kept for the next run
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_team_lifecycle.py extensions/memory/test_retention_corpus.py -k "archive or archived or confirm_name or dataset_delete"`. Expected: `AttributeError: module 'extensions.memory.team_lifecycle' has no attribute 'archive_team'`.
- [x] **Step 3: Implement.** `archive_team` runs in one transaction, in this order:
  1. `SELECT display_name FROM teams WHERE tenant=:t AND archived_at IS NULL FOR UPDATE`. No row raises `TeamNotFoundError`.
  2. Read the caller's role `FOR SHARE`. No membership raises `TeamNotFoundError`, and `member` raises `OwnerRequiredError`.
  3. `normalize_confirm_name(confirm_name)` must equal `normalize_confirm_name(display_name)` or `team_id`. Otherwise raise `ValidationError`.
  4. `UPDATE teams SET archived_at=now(), archived_by=:by`.
  5. `UPDATE api_keys SET status='revoked', revoked_at=now(), revoked_reason='team_deleted' WHERE tenant=:t AND status='active'`.
  6. `UPDATE team_invites SET status='revoked', responded_at=now() WHERE tenant=:t AND status='pending'`.
  7. `_set_actor(conn, by)`, then `DELETE FROM memberships WHERE tenant=:t`. The 0006 trigger writes one `membership_events` row per member.
  8. Upsert `team_policies (retention_days=1, document_retention_days=1, set_by=:by)`.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_team_lifecycle.py extensions/memory/test_retention_corpus.py extensions/memory/test_retention.py extensions/memory/test_teams.py extensions/memory/test_migration_0009.py`, then `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`. `wc -l extensions/memory/retention*.py extensions/memory/team*.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check.** Use a throwaway team on the local stack, with one uploaded document and one `remember`:
  ```bash
  $PY - <<'PY'
  from extensions.memory.repo import MemoryRepo
  from extensions.memory import team_lifecycle
  repo = MemoryRepo.from_env()
  with repo._begin() as c:
      print(team_lifecycle.archive_team(c, team_id="<team_id>", confirm_name="<team name>", by="<owner user_id>"))
  PY
  $PY -m extensions.memory.cli teams retention enforce <team_id> --local --by ops --json \
    | jq '{archived, datasets_deleted, failures}'      # {"archived": true, "datasets_deleted": 2, "failures": 0}
  curl -s -H "Authorization: Bearer $RAGFLOW_API_KEY" "http://127.0.0.1:9380/api/v1/datasets?id=<documents_ds>" | jq .code  # non-zero: gone
  psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.scope_datasets where scope_id='<team_id>'"       # 0
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/team_lifecycle.py extensions/memory/teams.py extensions/memory/retention.py extensions/memory/retention_documents.py extensions/memory/ragflow_documents.py extensions/memory/scope_datasets.py extensions/memory/test_team_lifecycle.py extensions/memory/test_retention_corpus.py docs/usage/operations.md docs/usage/README.md docs/architecture/component-status.md docs/changelogs && git commit -m "feat(teams): owner archive with confirm-name; next retention run purges data and both datasets (CRIT-06)"`

### Task P3-9: Invites completion: list, idempotent responses
**Findings:** FEAT-10 (invite half; P3-10 closes FEAT-10 with add by email against native accounts)   **Depends on:** P3-6

**Files:**
- Modify: `extensions/memory/team_invites.py`.
  - Add `list_invites_for_user` and `list_team_invites`.
  - `respond_invite` becomes idempotent for the same caller and decision. When the UPDATE matches no row, re-read the invite by `id` and `invitee_sub`. If its status already equals the requested decision, return the same result with `already_responded: True`. Otherwise raise `InviteNotFoundError` as today.
- Test: `extensions/memory/test_teams_invites.py` (extend) and `extensions/memory/test_team_lifecycle.py`

**Interfaces:**
- Consumes: `team_invites.*` (P0-9) and `team_invites.expires_at` (P3-6).
- Produces:
  - `team_invites.list_invites_for_user(conn, *, user_id: str) -> list[dict]`. It returns pending invites with `expires_at > now()`, ordered by `created_at`. Each row is `{invite_id, team_id, team_name, role, invited_by, created_at, expires_at}`.
  - `team_invites.list_team_invites(conn, *, team_id: str, actor: str, include_closed: bool = False) -> list[dict]`. Each row is `{invite_id, user_id, role, invited_by, status, created_at, expires_at}`. A member caller raises `teams.OwnerRequiredError`, and a non-member raises `teams.TeamNotFoundError`.
  - `team_invites.respond_invite(...)` adds `already_responded: bool` to its result.

- [x] **Step 1: Write the failing test**
```python
# test_teams_invites.py
def test_invitee_lists_only_own_pending_unexpired(conn):
    teams.create_invite(conn, team=t1, invitee_sub=B, role="member", invited_by=A)
    teams.create_invite(conn, team=t1, invitee_sub=C, role="member", invited_by=A)
    rows = team_invites.list_invites_for_user(conn, user_id=B)
    assert [(r["team_id"], r["role"], r["invited_by"]) for r in rows] == [(t1, "member", A)]


def test_owner_lists_team_invites_member_is_refused(conn):
    assert len(team_invites.list_team_invites(conn, team_id=t1, actor=A)) == 2
    with pytest.raises(teams.OwnerRequiredError):
        team_invites.list_team_invites(conn, team_id=t1, actor=MEMBER)


def test_accept_twice_is_idempotent(conn):
    inv = teams.create_invite(...)
    teams.respond_invite(conn, invite_id=inv["invite_id"], responder_sub=B, accept=True)
    assert (
        teams.respond_invite(conn, invite_id=inv["invite_id"], responder_sub=B, accept=True)[
            "already_responded"
        ]
        is True
    )
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_teams_invites.py -k "lists or idempotent"`. Expected: `AttributeError: ... 'list_invites_for_user'` and `InviteNotFoundError` on the second accept.
- [x] **Step 3: Implement** as listed.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_teams_invites.py extensions/memory/test_team_lifecycle.py extensions/memory/test_teams.py extensions/custom_services/langchain_agent/test_teams_api.py extensions/memory/test_cli.py`. Expected: `0 failed`. Ruff is clean, and `wc -l extensions/memory/team*.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check.** As the invitee, run `curl -s -X POST http://127.0.0.1:8009/invites/<invite_id>/accept -H "Authorization: Bearer <invitee personal-key>"` twice. Expected: the second answer carries `"already_responded": true`.
- [x] **Step 6: Commit.** `git add extensions/memory/team_invites.py extensions/memory/test_teams_invites.py docs/changelogs && git commit -m "feat(teams): list invites and idempotent responses (FEAT-10, invite half)"`

### Task P3-10: Native accounts, invite-only sign-up and operator user admin (0014)
**Findings:** FEAT-10 (add by email; P3-9 ships the invite half), owner decisions 7 and 21   **Depends on:** P3-9, P3-6, P2-3, P0-8

**Files:**
- Create: `extensions/memory/migrations/0014_native_accounts.sql`
- Create: `extensions/memory/migrations/rollback/0014_native_accounts.down.sql`. It refuses (raises) while any `accounts.password_hash` is not null (dropping it would lock every person out) or any `api_keys.revoked_reason = 'account_disabled'` exists; otherwise it drops `auth_mail_log`, `auth_tokens` and `accounts`, restores 0013's `api_keys_revoked_reason_chk`, and deletes 0014's `schema_migrations` row. `tests/test_migrate_packaging.py` asserts it is packaged and that 0011-0014 are contiguous.
- Modify: `extensions/memory/migrations/README.md`. Add `| [0014_native_accounts.sql](0014_native_accounts.sql) | Native accounts, one-time auth tokens, session tokens and the mail rate-limit log; pending accounts backfilled from memberships and api_keys |`.
- Create: `extensions/memory/accounts.py` (about 250 lines): email normalization, `hashlib.scrypt` password hashing, account create/claim/disable, login and session tokens, one-time tokens, links.
- Modify: `extensions/memory/keymint.py`. `mint_key` calls `accounts.ensure_pending(conn, user)` in the same transaction, so every key holder has an account row (the invariant the 0014 backfill establishes).
- Modify: `extensions/memory/teams.py`. Add `class UserNotFoundError(Exception)` with the arg `(user_id)`. `add_member` raises it unless `accounts.exists(conn, user_id)` (status `active` or `pending`). A disabled account also raises `UserNotFoundError`.
- Create: `extensions/custom_services/langchain_agent/auth/throttle.py` (about 40 lines): `KeyedWindow`, used for login failures here and for mail requests in P3-11.
- Modify: `extensions/custom_services/langchain_agent/auth/live_principal.py`. A bearer starting with `ams_` resolves through `accounts.verify_session` before the JWT branch; an unknown, expired, revoked or disabled session is 401.
- Modify: `extensions/auth/principal.py`. `AuthMethod = Literal["session", "jwt", "api_key"]` and new `principal_from_account(user_id: str) -> Principal` (`auth_method="session"`, tenant = user = principal id).
- Modify: `extensions/custom_services/langchain_agent/app_routes_auth.py`.
  - `POST /login` calls `accounts.login` instead of `gotrue.password_login` and keeps today's response keys (`access_token`, `refresh_token` = `null`, `token_type`, `expires_in`, `user`), so the 0.1.x Workbench and `am login` keep working unchanged.
  - New root `POST /auth/password {token, password}` → 204 (P4-5 aliases it to `/am/v1/auth/password`).
  - `/refresh` and `/magic-link` are left on GoTrue here; P3-11 replaces the magic link and P5-2 deletes `/refresh` with the rest of GoTrue.
- Modify: the root add-member route in `app_routes_teams.py` and `cli/local.py` (`_cmd_teams_add_member`): `UserNotFoundError` maps to 404 `account not found` (HTTP) and `error: account not found`, exit 1 (CLI).
- Create: `extensions/memory/cli/admin_users.py` (about 130 lines) with `_add_admin_users_parser(sub, common)`; Modify: `extensions/memory/cli/tree.py` (registers the `admin users` subtree after `teams`).
- Modify test fixtures that add members with no account: `extensions/memory/test_teams.py`, `test_teams_invites.py`, `test_migration_0009.py` and `tests/test_auth_app.py` call `accounts.ensure_pending(conn, user_id)` first.
- Docs:
  - Create `docs/usage/accounts.md`: first account (`am admin users create`), invites and resets (one-time links), disabling, and moving Supabase users: every pre-0014 `user_id` is a `pending` account with no email; the operator runs `am admin users create --user-id <id> --email <email>` per person, and the person sets a password through the printed link. Supabase sign-in stops working at 0.1.3; Supabase JWTs are still accepted as bearers until P5-2. Index it in `docs/usage/README.md`.
  - `docs/architecture/team-shared-memory.md`: add the section "Membership flow (0.1.3)": owners add members by email; an email with no account creates a `pending` account (the invite mail is P3-11); adding by `user_id` sits under Details and needs an existing, non-disabled account; invites exist only in the HTTP API and CLI; roles do not gate documents; expired invites behave as missing.
  - `docs/architecture/component-status.md`: an "Identity" row: native accounts in `agents_memory.accounts` (0014), scrypt hashes, `ams_` session tokens; GoTrue still accepted for bearers until P5-2.
- Test: `extensions/memory/test_accounts.py` (new), `extensions/memory/test_migration_0014.py` (new), `extensions/memory/test_cli_admin_users.py` (new), `extensions/custom_services/langchain_agent/test_login_native.py` (new), `extensions/memory/test_team_lifecycle.py` (extend)

**Interfaces:**
- Consumes: `teams.add_member` and the P3-9 invite functions; `keymint.mint_key`; 0013's `api_keys_revoked_reason_chk`; P0-8 `require_live_principal`; P2-3 `cli.local._local_store()`; `apikey.hash_key` (sha256 for high-entropy tokens) and `apikey.compare_secret`.
- Produces:
  - Tables (binding):

| Table | Columns |
|---|---|
| `accounts` | `user_id text PRIMARY KEY CHECK (user_id <> '')`, `email text UNIQUE NULL` (stored normalized; NULL only for backfilled pending rows), `password_hash text NULL`, `status text NOT NULL DEFAULT 'pending' CHECK (status IN ('active','pending','disabled'))`, `created_at timestamptz NOT NULL DEFAULT now()`, `password_set_at timestamptz NULL`, `CHECK (status <> 'active' OR (email IS NOT NULL AND password_hash IS NOT NULL))` |
| `auth_tokens` | `token_hash text PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$')` (sha256 hex; the plaintext is never stored), `user_id text NOT NULL REFERENCES accounts ON DELETE CASCADE`, `purpose text NOT NULL CHECK (purpose IN ('invite','reset','magic','session'))` (`session` per Deviation 13), `created_at timestamptz NOT NULL DEFAULT now()`, `expires_at timestamptz NOT NULL`, `consumed_at timestamptz NULL` (one-time tokens: consumed; sessions: revoked); indexes `(user_id, purpose) WHERE consumed_at IS NULL` and `(expires_at)` |
| `auth_mail_log` | `email_norm text NOT NULL`, `ip inet NULL`, `purpose text NOT NULL`, `created_at timestamptz NOT NULL DEFAULT now()`; indexes `(email_norm, created_at)` and `(ip, created_at)`; the app role gets INSERT, SELECT and DELETE (P3-11 writes and prunes it) |

  - `api_keys_revoked_reason_chk` gains `'account_disabled'`.
  - In `accounts.py` (`normalize_email` and `find_by_email` are consumed by P3-11):
```python
SESSION_TTL_S = 8 * 3600; INVITE_TTL_S = 7 * 86400; RESET_TTL_S = 3600; MAGIC_TTL_S = 900
MAX_SESSIONS_PER_ACCOUNT = 10; PASSWORD_MIN, PASSWORD_MAX = 12, 256
class InvalidCredentials(Exception): ...   # unknown email, pending account, wrong password: one answer (no enumeration)
class AccountDisabled(Exception): ...      # raised only after the password verified
class InvalidToken(Exception): ...         # unknown, expired, used or wrong-purpose one-time token
class EmailTaken(Exception): ...
class WeakPassword(ValueError): ...        # length outside 12..256
def normalize_email(email: str) -> str     # NFC + casefold, strip; ValueError unless exactly one '@' with text on both sides and <= 254 chars
def hash_password(password: str) -> str    # "scrypt$32768$8$3$<b64 salt16>$<b64 dk32>"
def verify_password(password: str, stored: str | None) -> bool   # None verifies against a fixed dummy hash, then returns False
def create_account(conn, *, email: str, password: str | None = None, user_id: str | None = None) -> dict   # {user_id, email, status}
def ensure_pending(conn, user_id: str) -> None
def ensure_by_email(conn, email: str) -> tuple[str, bool]   # (user_id, created); unknown email -> new pending account
def exists(conn, user_id: str) -> bool     # active or pending
def find_by_email(conn, email: str) -> dict | None   # {user_id, email, status}
def lookup(conn, user_ids: list[str]) -> dict[str, dict]   # {user_id: {email, status}}; one query
def authenticate(conn, email: str, password: str) -> dict  # {user_id, email}
def open_session(conn, user_id: str) -> tuple[str, datetime]   # ("ams_" + token_urlsafe(32), expires_at)
def login(conn, email: str, password: str) -> dict   # {access_token, token_type: "bearer", expires_in, expires_at, user_id, email, user: {id, email}}
def verify_session(conn, token: str) -> dict | None  # {user_id, email}; active accounts only
def revoke_session(conn, token: str) -> bool
def issue_token(conn, user_id: str, purpose: Literal["invite", "reset", "magic"]) -> str   # "amt_" + token_urlsafe(32)
def consume_token(conn, token: str, purposes: tuple[str, ...]) -> str   # user_id; one atomic UPDATE ... RETURNING
def set_password(conn, user_id: str, password: str) -> None   # activates; revokes sessions and open invite/reset tokens
def set_password_with_token(conn, token: str, password: str) -> str   # invite or reset; returns user_id
def disable(conn, user_id: str) -> dict    # {user_id, sessions_revoked, keys_revoked}
def link_for(token: str) -> str            # f"{AM_PUBLIC_URL}/workbench#/password?token={token}"; AM_PUBLIC_URL defaults to http://127.0.0.1:18081
```
  - `throttle.KeyedWindow(limit: int, window_s: float, max_keys: int = 10_000)` with `blocked(key) -> int | None` (seconds to wait) and `record_failure(key) -> None`. Login uses 10 failures per normalized email per 900 s; a blocked email gets 429 with `Retry-After` even with the right password.
  - CLI (local DB through `cli.local._local_store()`, operator only, never over HTTP):
    - `am admin users create --email E [--user-id U] [--password-stdin] [--json]`: `--user-id` claims an existing pending row whose email is NULL; otherwise a new `uuid4` id. Without `--password-stdin` it issues an invite token and prints `Set-password link (valid 7 days, shown once): <link>`; with it the account is `active`.
    - `am admin users disable (--email E | --user-id U) --yes`: without `--yes` exits 3 and changes nothing.
    - `am admin users reset-password (--email E | --user-id U) [--password-stdin]`: prints a reset link (valid 1 hour), or sets the password and revokes the account's sessions.
    - Passwords are read only from stdin (first line) or a `getpass` prompt; never a flag, never echoed. Unknown account: `error: account not found`, exit 1.
  - Root HTTP: `POST /login {email, password}`: 200 session shape; 401 `invalid email or password` for `InvalidCredentials`; 403 `account disabled`; 429 with `Retry-After` when throttled. `POST /auth/password {token, password}`: 204; 400 `invalid or expired link` for `InvalidToken`; 400 for `WeakPassword`. P4-2 maps these to `INVALID_CREDENTIALS`, `ACCOUNT_DISABLED`, `RATE_LIMITED`, `TOKEN_INVALID` and `VALIDATION_ERROR`.

Design notes (binding):
- Hashing uses stdlib `hashlib.scrypt(n=2**15, r=8, p=3, dklen=32, maxmem=64 * 2**20)` with a 16-byte `os.urandom` salt per password and `hmac.compare_digest`; this is OWASP's scrypt baseline and adds no dependency. The parameters are stored in the hash string so they can be raised later. A process-wide `threading.BoundedSemaphore(4)` bounds concurrent hashes (32 MiB each).
- Session tokens are `auth_tokens` rows with `purpose='session'`: server-side revocation, no signing secret and no third token table. `open_session` revokes the oldest beyond `MAX_SESSIONS_PER_ACCOUNT` and deletes the account's tokens that expired or were consumed more than a day ago. There is no refresh token: a session lasts 8 hours, the gateway session TTL.
- `email` is plain `text` with app-side normalization and a unique constraint instead of `citext`, so provisioning (P3-12) needs no extension and works on any Postgres. Normalization matches P3-9's NFC + casefold rule.
- `ACCOUNT_PENDING` is not a login answer: a pending account has no password, and a distinct answer would reveal which emails were invited. Pending, unknown and wrong-password logins all raise `InvalidCredentials`.
- `disable` sets `status='disabled'`, revokes every unconsumed `auth_tokens` row and every active `api_keys` row of the user (`revoked_reason='account_disabled'`) in one transaction. There is no re-enable command; the operator creates a new account.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_accounts.py  (real QA Postgres)
def test_hash_is_salted_scrypt_and_verifies():
    a, b = accounts.hash_password("correct horse 12"), accounts.hash_password("correct horse 12")
    assert a != b and a.startswith("scrypt$32768$8$3$") and "correct horse" not in a
    assert accounts.verify_password("correct horse 12", a) and not accounts.verify_password(
        "wrong horse 12", a
    )
    assert accounts.verify_password("anything at all", None) is False


@requires_db
def test_login_opens_a_session_token_that_verifies(conn):
    u = accounts.create_account(conn, email="Üser@Example.COM", password="pw-0123456789")
    out = accounts.login(conn, "üser@example.com", "pw-0123456789")
    assert (
        out["access_token"].startswith("ams_")
        and out["user_id"] == u["user_id"]
        and out["expires_in"] == 8 * 3600
    )
    assert accounts.verify_session(conn, out["access_token"]) == {
        "user_id": u["user_id"],
        "email": "üser@example.com",
    }
    assert (
        _raw_token_rows(conn, u["user_id"])[0].token_hash != out["access_token"]
    )  # only the sha256 is stored


@requires_db
def test_unknown_pending_and_wrong_password_are_one_error(conn):
    accounts.create_account(conn, email="p@example.com")  # pending, invite issued later
    accounts.create_account(conn, email="a@example.com", password="pw-0123456789")
    for email, pw in (
        ("nobody@example.com", "x" * 12),
        ("p@example.com", "x" * 12),
        ("a@example.com", "y" * 12),
    ):
        with pytest.raises(accounts.InvalidCredentials):
            accounts.authenticate(conn, email, pw)


@requires_db
def test_disable_revokes_sessions_and_keys(conn):
    u = accounts.create_account(conn, email="d@example.com", password="pw-0123456789")
    tok = accounts.login(conn, "d@example.com", "pw-0123456789")["access_token"]
    _, key = keymint.mint_key(conn, sub=u["user_id"], tenant=u["user_id"], user=u["user_id"])
    assert accounts.disable(conn, u["user_id"]) == {
        "user_id": u["user_id"],
        "sessions_revoked": 1,
        "keys_revoked": 1,
    }
    assert accounts.verify_session(conn, tok) is None and _key(conn, key) == (
        "revoked",
        "account_disabled",
    )
    with pytest.raises(accounts.AccountDisabled):
        accounts.authenticate(conn, "d@example.com", "pw-0123456789")


@requires_db
def test_invite_token_is_one_time_and_activates(conn):
    u = accounts.create_account(conn, email="i@example.com")
    t = accounts.issue_token(conn, u["user_id"], "invite")
    assert accounts.set_password_with_token(conn, t, "pw-0123456789") == u["user_id"]
    assert accounts.find_by_email(conn, "i@example.com")["status"] == "active"
    with pytest.raises(accounts.InvalidToken):
        accounts.set_password_with_token(conn, t, "pw-9876543210")


@requires_db
def test_expired_and_magic_tokens_cannot_set_passwords(
    conn,
): ...  # expires_at in the past -> InvalidToken; a 'magic' token -> InvalidToken
@requires_db
def test_password_change_revokes_sessions(
    conn,
): ...  # login, set_password -> verify_session(old) is None
@requires_db
def test_claim_backfilled_pending_row(conn):
    accounts.ensure_pending(conn, "sub-legacy-1")
    assert (
        accounts.create_account(conn, email="l@example.com", user_id="sub-legacy-1")["user_id"]
        == "sub-legacy-1"
    )
    with pytest.raises(accounts.EmailTaken):
        accounts.create_account(conn, email="L@example.com")


@requires_db
def test_ensure_by_email_creates_pending_once(conn):
    uid, created = accounts.ensure_by_email(conn, "new@example.com")
    assert created and accounts.ensure_by_email(conn, "NEW@example.com") == (uid, False)


@requires_db
def test_session_cap_keeps_newest_ten(conn): ...  # 11 logins -> the first token no longer verifies
def test_weak_password_rejected():
    with pytest.raises(accounts.WeakPassword):
        accounts.hash_password("short")


# extensions/memory/test_team_lifecycle.py (append)
@requires_db
def test_add_member_requires_an_account(conn):
    with pytest.raises(teams.UserNotFoundError):
        teams.add_member(conn, team=team, user_id="nobody-xyz", created_by=OWNER)
    keymint.mint_key(
        conn, sub="sub-known", tenant="sub-known", user="sub-known"
    )  # mint_key ensures a pending account
    assert (
        teams.add_member(conn, team=team, user_id="sub-known", created_by=OWNER)["role"] == "member"
    )


# extensions/memory/test_migration_0014.py
@requires_db
def test_backfill_makes_every_member_and_key_holder_pending(
    migrate_conn,
): ...  # seeded pre-0014 rows -> accounts rows, status 'pending', email NULL
@requires_db
def test_checks(
    conn,
): ...  # active with NULL password_hash -> IntegrityError; purpose 'bogus' -> IntegrityError; revoked_reason 'account_disabled' accepted
@requires_db
def test_auth_tokens_rejects_unknown_purpose(conn, pending_user):
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.auth_tokens (token_hash, user_id, purpose, expires_at) "
                "VALUES (:h, :u, 'login', now() + interval '1 hour')"
            ),
            {"h": "0" * 64, "u": pending_user},
        )


@requires_db
def test_reapply_is_noop(migrate_conn): ...
# extensions/memory/test_cli_admin_users.py
@requires_db
def test_create_prints_link_once_and_no_password(capsys, qa_env):
    assert main(["admin", "users", "create", "--email", "op@example.com"]) == 0
    out = capsys.readouterr().out
    assert out.count("#/password?token=amt_") == 1 and "Created account" in out


@requires_db
def test_create_with_password_stdin_is_active(
    qa_env, monkeypatch
): ...  # stdin "pw-0123456789\n" -> status active; the password is not in stdout or stderr
@requires_db
def test_disable_needs_yes(qa_env):
    assert main(["admin", "users", "disable", "--email", "op@example.com"]) == 3


@requires_db
def test_unknown_account_exits_1(qa_env):
    assert main(["admin", "users", "reset-password", "--email", "x@example.com"]) == 1


# extensions/custom_services/langchain_agent/test_login_native.py  (TestClient(create_app()), real QA Postgres, no GoTrue)
@requires_db
def test_login_returns_session_shape_and_bearer_works(client, account):
    r = client.post("/login", json={"email": account.email, "password": account.password})
    assert (
        r.status_code == 200
        and r.json()["refresh_token"] is None
        and r.json()["access_token"].startswith("ams_")
    )
    assert (
        client.get(
            "/tenant", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
        ).status_code
        == 200
    )


@requires_db
def test_wrong_password_401_without_detail_leak(
    client, account
): ...  # 401; body has no email and no "pending"
@requires_db
def test_eleventh_failure_is_429_with_retry_after(
    client, account
): ...  # 10 bad posts -> 401; the 11th, with the right password -> 429 and Retry-After
@requires_db
def test_set_password_route(
    client, pending_account_with_invite
): ...  # POST /auth/password -> 204; reuse -> 400
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_accounts.py extensions/memory/test_migration_0014.py extensions/memory/test_cli_admin_users.py extensions/memory/test_team_lifecycle.py extensions/custom_services/langchain_agent/test_login_native.py`. Expected: `ModuleNotFoundError: extensions.memory.accounts`, `FileNotFoundError` for 0014, `AttributeError: UserNotFoundError`, argparse `invalid choice: 'admin'`, and `/login` answering 500 (no `SUPABASE_URL`).
- [x] **Step 3: Implement.** `def create_account(conn, *, email, password=None, user_id=None) -> dict:` one transaction that either claims `UPDATE accounts SET email=:e WHERE user_id=:u AND email IS NULL AND status='pending'` or inserts a new `uuid4` row (a unique violation becomes `EmailTaken`), then `set_password` when a password is given. Migration:
  ```sql
  CREATE TABLE IF NOT EXISTS agents_memory.accounts (...);      -- the table above
  CREATE TABLE IF NOT EXISTS agents_memory.auth_tokens (...);   -- the table above
  CREATE INDEX IF NOT EXISTS auth_tokens_user_open_idx ON agents_memory.auth_tokens (user_id, purpose) WHERE consumed_at IS NULL;
  CREATE INDEX IF NOT EXISTS auth_tokens_expires_idx ON agents_memory.auth_tokens (expires_at);
  CREATE TABLE IF NOT EXISTS agents_memory.auth_mail_log (
      email_norm text NOT NULL, ip inet NULL, purpose text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
  CREATE INDEX IF NOT EXISTS auth_mail_log_email_idx ON agents_memory.auth_mail_log (email_norm, created_at);
  CREATE INDEX IF NOT EXISTS auth_mail_log_ip_idx ON agents_memory.auth_mail_log (ip, created_at);
  INSERT INTO agents_memory.accounts (user_id)
  SELECT user_id FROM agents_memory.memberships UNION SELECT user_id FROM agents_memory.api_keys
  ON CONFLICT (user_id) DO NOTHING;
  ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
  ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
      OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user', 'account_disabled'));
  ```
  No GRANT: `ALTER DEFAULT PRIVILEGES` gives `am_app` DML (including INSERT, SELECT and DELETE on `auth_mail_log`) on the three tables. `consume_token` is `UPDATE auth_tokens SET consumed_at = now() WHERE token_hash = :h AND purpose = ANY(:p) AND consumed_at IS NULL AND expires_at > now() RETURNING user_id`. `authenticate` normalizes the email, checks the throttle in the route (not in the domain function), runs `verify_password` even when the row is missing, and only then looks at `status`.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `extensions/memory/test_teams.py extensions/memory/test_teams_invites.py extensions/memory/test_migration_0009.py extensions/memory/test_keymint.py tests/test_auth_app.py tests/test_migrate_packaging.py extensions/custom_services/langchain_agent/test_teams_api.py extensions/memory/test_cli.py`, then `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`, 0014 applied on the throwaway Postgres. Ruff is clean; `wc -l extensions/memory/accounts.py extensions/memory/cli/admin_users.py` shows each at 500 lines or fewer.
- [x] **Step 5: Live check.** On the QA stack (platform on :8009), with the password typed into a shell variable and never echoed:
  ```bash
  AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate --status | tail -1      # [applied] 0014_native_accounts.sql
  psql "$AGENTS_MEMORY_DSN" -tc "select count(*) from agents_memory.accounts where status='pending' and email is null"   # = distinct user_ids in memberships + api_keys
  read -rs AM_PW; printf '%s\n' "$AM_PW" | .venv/bin/am admin users create --email owner@example.test --password-stdin   # Created account <uuid>
  T=$(curl -s -X POST http://127.0.0.1:8009/login -H 'content-type: application/json' \
      -d "{\"email\":\"owner@example.test\",\"password\":\"$AM_PW\"}" | jq -r .access_token)
  curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $T" http://127.0.0.1:8009/tenant                   # 200
  curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8009/login -H 'content-type: application/json' -d '{"email":"owner@example.test","password":"wrong-password-1"}'   # 401
  .venv/bin/am admin users disable --email owner@example.test --yes
  curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $T" http://127.0.0.1:8009/tenant                   # 401
  .venv/bin/am admin users create --email invitee@example.test | grep -c '#/password?token='                               # 1
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0014_native_accounts.sql extensions/memory/migrations/rollback/0014_native_accounts.down.sql extensions/memory/migrations/README.md tests/test_migrate_packaging.py extensions/memory/accounts.py extensions/memory/keymint.py extensions/memory/teams.py extensions/memory/cli/admin_users.py extensions/memory/cli/tree.py extensions/memory/cli/local.py extensions/auth/principal.py extensions/custom_services/langchain_agent/auth/throttle.py extensions/custom_services/langchain_agent/auth/live_principal.py extensions/custom_services/langchain_agent/app_routes_auth.py extensions/custom_services/langchain_agent/app_routes_teams.py extensions/memory/test_accounts.py extensions/memory/test_migration_0014.py extensions/memory/test_cli_admin_users.py extensions/memory/test_team_lifecycle.py extensions/memory/test_teams.py extensions/memory/test_teams_invites.py extensions/memory/test_migration_0009.py tests/test_auth_app.py extensions/custom_services/langchain_agent/test_login_native.py docs/usage/accounts.md docs/usage/README.md docs/architecture/team-shared-memory.md docs/architecture/component-status.md docs/changelogs && git commit -m "feat(auth): native Postgres accounts, invite-only sign-up, scrypt passwords and operator user admin (0014, D7, D21)"`

### Task P3-11: Mail adapter, one-time auth links and mail rate limits
**Findings:** none (owner decision 22; serves owner decisions 7 and 21)   **Depends on:** P3-10

**Files:**
- Create: `extensions/memory/mail.py` (transport only, about 130 lines).
  - `BACKENDS = {"resend": _send_resend, "smtp": _send_smtp}`; each backend takes one stdlib `email.message.EmailMessage`.
  - `_send_resend`: one `httpx.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {RESEND_API_KEY}"}, json={"from", "to": [to], "subject", "text"}, timeout=10)` through the module seam `_TRANSPORT: httpx.BaseTransport | None = None`. httpx is already a dependency.
  - `_send_smtp`: stdlib `smtplib.SMTP(SMTP_HOST, SMTP_PORT or 587, timeout=10)`, `starttls(context=ssl.create_default_context())` before `login(SMTP_USERNAME, SMTP_PASSWORD)` (login skipped when the username is empty), then `send_message`. Plain-text SMTP is never used. `# shortcut: STARTTLS only, no implicit TLS on 465; add it when an operator's relay needs it.`
  - A `--test-send <to>` entry point (`python -m extensions.memory.mail`) renders the `magic` template with the link `https://example.invalid/test-link` and prints `sent via <backend>`; `MailNotConfigured` prints `error: mail is not configured [MAIL_NOT_CONFIGURED]` and exits 4.
- Create: `extensions/memory/mail_templates/{invite,reset,magic}.{en,zh}.txt`. Line 1 is `Subject: <fixed text>` (subjects take no params, so no header injection), then a blank line, then a plain-text body using `string.Template` placeholders `$link` and `$minutes`, plus `$team` and `$inviter` in `invite`. Plain text only: no HTML to escape.
- Create: `extensions/memory/auth_links.py` (tokens, rate limits, link flows; about 170 lines).
- Modify: `pyproject.toml` (`[tool.setuptools.package-data]` `"extensions.memory"` gains `"mail_templates/*.txt"`).
- Modify: the P3-10 operator `accounts` CLI group in `extensions/memory/cli/` (gains `accounts link <email> --purpose {invite,reset,magic} --local`).
- Modify: `secrets.env.example` (section 6 becomes `### 6. ACCOUNTS AND MAIL: invites, password reset, magic-link sign-in`, replacing the Supabase block that P3-10 removes):
  ```
  # [DEFAULT OK] [NOT SECRET] resend | smtp | none. With none no email is sent and the
  # operator prints a one-time link: `am accounts link <email> --purpose reset --local`.
  MAIL_BACKEND=none
  # [YOU PROVIDE for resend|smtp] [NOT SECRET] Sender on a domain verified with the provider.
  MAIL_FROM="agents-memory <noreply@your-domain.example>"
  # [YOU PROVIDE for resend] [SECRET] Runbook: docs/usage/keys/resend/README.md
  RESEND_API_KEY=
  # [YOU PROVIDE for smtp] [NOT SECRET] STARTTLS on SMTP_PORT is required.
  SMTP_HOST=
  SMTP_PORT=587
  SMTP_USERNAME=
  # [YOU PROVIDE for smtp] [SECRET]
  SMTP_PASSWORD=
  # [DEFAULT OK] [NOT SECRET] Public Workbench base URL used in emailed links (the gateway).
  AM_PUBLIC_URL=http://127.0.0.1:18081
  ```
- Create: `docs/usage/keys/resend/README.md` (runbook, English): (1) Resend dashboard > Domains > Add domain; add the SPF and DKIM DNS records it shows; wait for `Verified` (without a verified domain Resend only delivers to the account owner's own address). (2) API Keys > Create, permission `Sending access`, restricted to that domain. (3) Write it to `secrets.env` without echoing: `read -rs K && printf 'RESEND_API_KEY=%s\n' "$K" >> secrets.env && unset K`, set `MAIL_BACKEND=resend` and `MAIL_FROM`. (4) Check set/unset with the shared snippet in `docs/usage/keys/README.md`. (5) Test send: `bash -c 'set -a; . ./secrets.env; .venv/bin/python -m extensions.memory.mail --test-send delivered@resend.dev'` → `sent via resend`; the email appears under Emails in the dashboard as Delivered. (6) Rotate: create the new key, replace it in `secrets.env`, restart the platform, delete the old key in the dashboard. Add a Resend row to `docs/usage/keys/README.md` (create that index from `main` if the execution branch lacks it) and link it from `docs/usage/README.md`.
- Modify: `docs/architecture/component-status.md` (mail adapter row: resend, smtp, none; Postgres-backed limits).
- Modify: the phase changelog `docs/changelogs/<exec-date>-0.1.3-domain-data.md` (append: MAIL_* variables, `none` fallback, rate limits).
- Test: `extensions/memory/test_mail.py`, `extensions/memory/test_auth_links.py` (both created)

**Rate-limit decision.** Limits are counted in Postgres in `agents_memory.auth_mail_log` (created by migration 0014 in P3-10), not with the existing `extensions/custom_services/langchain_agent/rate_limit.py`. That module keeps its state in one process's memory (its docstring says so): limits multiply by the worker count and reset on every restart, which is not good enough for a limit that guards a paid sender's reputation and stops address enumeration. Postgres is already the store, so no dependency is added. The log row is written for every request, known email or not, so a known address and an unknown one hit 429 at the same count and the limit does not reveal which emails have accounts.

**Interfaces:**
- Consumes (P3-10): `agents_memory.auth_tokens (token_hash text PRIMARY KEY, user_id text NOT NULL, purpose text CHECK (purpose IN ('invite','reset','magic')), created_at, expires_at timestamptz NOT NULL, consumed_at timestamptz NULL)`; `agents_memory.auth_mail_log (email_norm text NOT NULL, ip inet NULL, purpose text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())` with indexes on `(email_norm, created_at)` and `(ip, created_at)`; `accounts.normalize_email(email) -> str` (NFC, casefold); `accounts.find_by_email(conn, email) -> dict | None` (`{user_id, email, status}`, status `pending|active|disabled`).
- Env: `MAIL_BACKEND`, `MAIL_FROM`, `RESEND_API_KEY`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `AM_PUBLIC_URL` (default `http://127.0.0.1:18081`).
- Produces:
```python
# mail.py
class MailNotConfigured(Exception): code = "MAIL_NOT_CONFIGURED"   # maps to 503 in P4-2
class MailSendError(Exception): ...                                   # provider non-2xx or SMTP error; logged, never shown to callers
BACKENDS: dict[str, Callable[[EmailMessage], None]]
def mail_configured() -> bool                     # MAIL_BACKEND in BACKENDS and MAIL_FROM set
def render(template: str, lang: str, params: dict) -> EmailMessage   # lang zh* -> zh, else en; missing param -> KeyError
def send_mail(to: str, template: str, lang: str, params: dict) -> None  # none/unset/unknown backend -> MailNotConfigured

# auth_links.py
TTL_MINUTES = {"magic": 15, "reset": 60, "invite": 14 * 24 * 60}   # invite matches the P3-6 invite expiry
PER_ADDRESS_PER_HOUR, PER_IP_PER_HOUR = 5, 20
class RateLimited(Exception): code = "RATE_LIMITED"; retry_after: int   # P8-11 renders Retry-After from details.retry_after
class LinkInvalid(Exception): code = "LINK_INVALID"                     # unknown, used, expired or wrong-purpose token
def issue_token(conn, *, user_id: str, purpose: str) -> str   # secrets.token_urlsafe(32); stores sha256 hex only; marks older open tokens of the same user and purpose consumed
def consume_token(conn, *, token: str, purposes: tuple[str, ...]) -> dict   # one UPDATE ... SET consumed_at=now() WHERE token_hash=$h AND purpose = ANY($p) AND consumed_at IS NULL AND expires_at > now() RETURNING user_id, purpose
def link_for(purpose: str, token: str) -> str   # f"{AM_PUBLIC_URL}/workbench#/auth/{purpose}?token={token}"; fragment, so the token never reaches server logs or Referer
def check_and_log(conn, *, email: str, ip: str | None, purpose: str) -> None   # pg_advisory_xact_lock(hashtext(email_norm)); counts the last hour; raises RateLimited; inserts the log row; deletes log rows older than 1 day; ip None (operator CLI) skips the IP count
def request_link(conn, *, email: str, purpose: Literal["magic", "reset"], ip: str | None, lang: str) -> None
def send_invite(conn, *, email: str, team_name: str, inviter: str, ip: str | None, lang: str) -> bool   # mail_sent
def operator_link(conn, *, email: str, purpose: str, lang: str = "en") -> str | None   # sends and returns None when mail is configured; otherwise returns the link for the CLI to print
```
- `request_link` order (binding): `mail_configured()` false raises `MailNotConfigured` before any DB access; `check_and_log`; then an unknown email, or a non-`active` account, returns silently (no token, no mail); otherwise `issue_token`, commit, `send_mail(..., params={"link": link_for(...), "minutes": TTL})`. A `MailSendError` is logged (without the link) and swallowed, because only known emails can fail and an error would reveal the account.
- `send_invite`: a `pending` account gets an `invite` token link; an `active` one gets `f"{AM_PUBLIC_URL}/workbench#/workspaces"`. Returns `False` on `MailNotConfigured` or `MailSendError`; `RateLimited` propagates.
- Links and tokens are never logged and never returned over HTTP. Only `operator_link` (local CLI, DB access) returns one.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_mail.py   (no DB; providers are external)
def test_every_template_renders_in_both_languages():
    for t in ("invite", "reset", "magic"):
        for lang in ("en", "zh-CN"):
            m = mail.render(
                t, lang, {"link": "https://x/l", "minutes": 15, "team": "T", "inviter": "a@b.c"}
            )
            assert "https://x/l" in m.get_content() and m["Subject"] and "$" not in m.get_content()
    assert (
        mail.render("magic", "zh-TW", {"link": "l", "minutes": 15})["Subject"]
        == mail.render("magic", "zh", {"link": "l", "minutes": 15})["Subject"]
    )


def test_recording_backend_receives_message(monkeypatch):
    sent = []
    monkeypatch.setitem(mail.BACKENDS, "record", sent.append)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")
    mail.send_mail("u@x.example", "reset", "en", {"link": "https://x/r", "minutes": 60})
    assert [(m["To"], m["From"]) for m in sent] == [("u@x.example", "am <no@x.example>")]


def test_none_raises_mail_not_configured(monkeypatch):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    with pytest.raises(mail.MailNotConfigured) as e:
        mail.send_mail("u@x.example", "magic", "en", {"link": "l", "minutes": 15})
    assert e.value.code == "MAIL_NOT_CONFIGURED"


def test_resend_posts_json_with_bearer(
    monkeypatch,
):  # recording httpx.MockTransport through mail._TRANSPORT
    calls = _resend_recorder(monkeypatch, status=200, body={"id": "e1"})
    mail.send_mail("u@x.example", "magic", "en", {"link": "l", "minutes": 15})
    req = calls[-1]
    assert str(req.url) == "https://api.resend.com/emails"
    assert req.headers["authorization"] == "Bearer re_test" and json.loads(req.content)["to"] == [
        "u@x.example"
    ]


def test_resend_error_raises(monkeypatch):
    _resend_recorder(monkeypatch, status=422, body={"message": "domain not verified"})
    with pytest.raises(mail.MailSendError):
        mail.send_mail("u@x.example", "magic", "en", {"link": "l", "minutes": 15})


def test_smtp_starttls_before_login(monkeypatch):  # fake smtplib.SMTP class records the call order
    order = _fake_smtp(monkeypatch)
    mail.send_mail("u@x.example", "reset", "en", {"link": "l", "minutes": 60})
    assert order == ["starttls", "login", "send_message"]


# extensions/memory/test_auth_links.py   (real QA Postgres, migrated to 0014)
def test_token_is_single_use_and_purpose_bound(conn, active_account):
    t = auth_links.issue_token(conn, user_id=active_account, purpose="magic")
    with pytest.raises(auth_links.LinkInvalid):
        auth_links.consume_token(conn, token=t, purposes=("reset",))
    assert auth_links.consume_token(conn, token=t, purposes=("magic",))["user_id"] == active_account
    with pytest.raises(auth_links.LinkInvalid):
        auth_links.consume_token(conn, token=t, purposes=("magic",))
    assert (
        conn.execute(
            sa.text("SELECT count(*) FROM agents_memory.auth_tokens WHERE token_hash = :t"),
            {"t": t},
        ).scalar()
        == 0
    )  # only the hash is stored


def test_expired_and_superseded_tokens_are_invalid(
    conn, active_account
): ...  # expires_at moved to the past -> LinkInvalid; a second reset token voids the first
def test_request_link_sends_only_for_active_accounts(conn, rec_mail, active_account_email):
    auth_links.request_link(
        conn, email=active_account_email.upper(), purpose="magic", ip="203.0.113.9", lang="en"
    )
    auth_links.request_link(
        conn, email="nobody@x.example", purpose="magic", ip="203.0.113.9", lang="en"
    )
    assert [m["To"] for m in rec_mail] == [active_account_email]
    assert "#/auth/magic?token=" in rec_mail[0].get_content()


def test_address_limit_is_the_same_for_unknown_emails(conn, rec_mail, active_account_email):
    for email in (active_account_email, "nobody@x.example"):
        for i in range(5):
            auth_links.request_link(
                conn, email=email, purpose="reset", ip=f"203.0.113.{i}", lang="en"
            )
        with pytest.raises(auth_links.RateLimited) as e:
            auth_links.request_link(
                conn, email=email, purpose="reset", ip="203.0.113.99", lang="en"
            )
        assert 0 < e.value.retry_after <= 3600


def test_ip_limit(
    conn, rec_mail
): ...  # 20 different unknown addresses from one IP pass; the 21st raises RateLimited
def test_unconfigured_writes_nothing(conn, monkeypatch, active_account_email):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    with pytest.raises(mail.MailNotConfigured):
        auth_links.request_link(
            conn, email=active_account_email, purpose="magic", ip="203.0.113.9", lang="en"
        )
    assert conn.execute(sa.text("SELECT count(*) FROM agents_memory.auth_mail_log")).scalar() == 0


def test_send_failure_is_swallowed(
    conn, failing_mail, active_account_email
): ...  # MailSendError -> returns None; one open magic token exists
def test_invite_link_for_pending_plain_link_for_active(
    conn, rec_mail, pending_email, active_account_email
): ...
def test_operator_link_prints_when_unconfigured(conn, monkeypatch, active_account_email):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    assert auth_links.operator_link(conn, email=active_account_email, purpose="reset").startswith(
        "http://127.0.0.1:18081/workbench#/auth/reset?token="
    )
```
`rec_mail` registers the recording backend as in `test_recording_backend_receives_message`; `active_account`, `pending_email` and `active_account_email` are created through the P3-10 `accounts` functions and deleted afterwards.
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_mail.py extensions/memory/test_auth_links.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.mail'` and `... 'extensions.memory.auth_links'`.
- [x] **Step 3: Implement** `send_mail(to: str, template: str, lang: str, params: dict) -> None`: `BACKENDS[os.environ.get("MAIL_BACKEND", "none")](render(...))` behind the `mail_configured()` check, and the `auth_links` functions as listed, the templates, the CLI subcommand, `secrets.env.example`, the runbook and the package data.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_mail.py extensions/memory/test_auth_links.py extensions/memory/test_cli.py tests/test_migrate_packaging.py`. Expected: `0 failed`. Ruff is clean, and `wc -l extensions/memory/mail.py extensions/memory/auth_links.py` shows each at 500 lines or fewer. `$PY -m build --wheel` then `unzip -l dist/*.whl | grep -c mail_templates/` → `6`.
- [x] **Step 5: Live check**, one line per backend the operator has configured (`source scripts/secrets.sh` first; never print a key or a token; redact `token=` to `token=<redacted>` in the changelog transcript):
  ```bash
  MAIL_BACKEND=resend $PY -m extensions.memory.mail --test-send delivered@resend.dev    # sent via resend; Delivered in the Resend dashboard
  MAIL_BACKEND=smtp $PY -m extensions.memory.mail --test-send <operator mailbox>        # sent via smtp; the message arrives with the zh/en subject
  MAIL_BACKEND=none $PY -m extensions.memory.mail --test-send delivered@resend.dev; echo $?   # error: mail is not configured [MAIL_NOT_CONFIGURED], 4
  env $DBENV MAIL_BACKEND=none $PY -m extensions.memory.cli accounts link <qa account email> --purpose magic --local | sed 's/token=.*/token=<redacted>/'   # one http://127.0.0.1:18081/workbench#/auth/magic?token=<redacted> line
  ```
  A backend that is not configured on the machine is recorded as `skipped: not configured` in the changelog, never as a pass.
- [x] **Step 6: Commit.** `git add extensions/memory/mail.py extensions/memory/auth_links.py extensions/memory/mail_templates extensions/memory/cli extensions/memory/test_mail.py extensions/memory/test_auth_links.py pyproject.toml secrets.env.example docs/usage/keys docs/usage/README.md docs/architecture/component-status.md docs/changelogs && git commit -m "feat(accounts): mail adapter (resend, smtp, none), one-time auth links and Postgres mail rate limits"`

### Task P3-12: One Postgres provisioning script for any Postgres
**Findings:** owner decision 7 ("provisioning works against any Postgres, with database, role and schema created by one script")   **Depends on:** P3-10, P1-2

**Files:**
- Create: `extensions/memory/provision.py` (about 170 lines). It lives in the package so the platform image runs it as `python -m extensions.memory.provision` without copying `scripts/`.
- Create: `scripts/provision_postgres.py` (5 lines): `from extensions.memory.provision import main` and `raise SystemExit(main())`.
- Delete: `scripts/provision_schema.sql`, `scripts/ci/provision_test_db.sql` and `docker/postgres-init.sh` (the `docker/` folder is then empty and goes too).
- Modify: `docker-compose.platform.yml`.
  - `postgres`: drop the two init volume mounts, `AM_APP_PASSWORD`, `AM_MIGRATE_PASSWORD` and `POSTGRES_DB` (the script creates the dedicated database); the healthcheck uses `-d postgres`.
  - New one-shot service `provision` (same `Dockerfile.platform` build, `command: ["python", "-m", "extensions.memory.provision"]`, environment `AM_PG_OWNER_DSN: postgresql://am_admin:${AM_POSTGRES_PASSWORD}@postgres:5432/postgres`, `AM_APP_PASSWORD`, `AM_MIGRATE_PASSWORD`; `depends_on: postgres: condition: service_healthy`; `restart: "no"`).
  - `migrate` depends on `provision: condition: service_completed_successfully`.
- Modify: `scripts/ci/run_memory_gates.sh`. The `psql ... -f scripts/ci/provision_test_db.sql` block becomes `AM_PG_OWNER_DSN="$SUPERUSER_DSN" AM_APP_PASSWORD="$AM_APP_PW" AM_MIGRATE_PASSWORD="$AM_MIGRATE_PW" python -m extensions.memory.provision --database "$(python -c 'import os,sqlalchemy as sa; print(sa.engine.make_url(os.environ["AGENTS_MEMORY_DSN"]).database)')" --reset-passwords`; it exports `AGENTS_MEMORY_TEST_OWNER_DSN="$SUPERUSER_DSN"` and adds `tests/test_provision_postgres.py` to its pytest line. `scripts/gate_local.sh` (P1-2b) is unchanged because it calls this script.
- Docs: `README.md:179-187` and `README_zh.md:162-169` (the provisioning command becomes `AM_PG_OWNER_DSN=... python scripts/provision_postgres.py`), `SECRETS.md:105`, `docs/usage/operations.md:44`, `docs/usage/accounts.md` (a "Provision the database" section before "First account"), `docs/architecture/testing-and-development.md:129`, `docs/architecture/team-shared-memory.md:234` and `scripts/ci/README.md:11` (rows for the deleted SQL files removed; the new script described once).
- Test: `tests/test_provision_postgres.py` (new)

**Interfaces:**
- Consumes: an owner DSN with `CREATEDB` and `CREATEROLE` (a superuser, Pigsty's `dbuser_dba`, or Supabase's `postgres`); `psycopg` (installed); the migrations through P3-10.
- Produces:
```python
DB_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")          # database and role names
def scram_sha256(password: str, *, salt: bytes | None = None, iterations: int = 4096) -> str
    # "SCRAM-SHA-256$4096:<b64 salt>$<b64 StoredKey>:<b64 ServerKey>" (RFC 5802/7677), stdlib only
def provision(owner_dsn: str, *, database: str = "agents_memory", app_role: str = "am_app",
              migrate_role: str = "am_migrate", app_password: str, migrate_password: str,
              reset_passwords: bool = False) -> dict
    # {"database": str, "created": {"database", "app_role", "migrate_role", "schema": bool}, "warnings": [str]}
def main(argv: list[str] | None = None) -> int
    # flags: --database, --app-role, --migrate-role, --reset-passwords; secrets only from env:
    # AM_PG_OWNER_DSN, AM_APP_PASSWORD, AM_MIGRATE_PASSWORD. Prints the result as JSON; exit 2 names a missing env var.
```

Behavior (binding; every step is idempotent):
1. Validate names with `DB_NAME_RE` and passwords as printable ASCII of 16..128 characters (SASLprep is then the identity) before any connection. Strip `+psycopg` from the DSN scheme.
2. As the owner: require `server_version_num >= 130000` (`gen_random_uuid()` is core from 13, so no extension is created). Create each role `LOGIN PASSWORD <scram verifier>` when absent. Set the password of an existing role only with `--reset-passwords`, so re-running never changes a live password by accident. `ALTER ROLE <app> SET search_path = agents_memory`.
3. As the owner: `CREATE DATABASE` when absent. Only for a database it created: `REVOKE CONNECT ON DATABASE ... FROM PUBLIC`. Always: `GRANT CONNECT ON DATABASE ... TO <app>, <migrate>` and `GRANT CREATE ON DATABASE ... TO <migrate>`. A pre-existing shared database (for example Supabase's `postgres`) is never locked down.
4. As the migrate role on the target database (proves its password; on failure the error says to pass `--reset-passwords`): `CREATE SCHEMA IF NOT EXISTS agents_memory`; an existing schema owned by another role is an error naming the owner; `GRANT USAGE ON SCHEMA agents_memory TO <app>`; `ALTER DEFAULT PRIVILEGES IN SCHEMA agents_memory GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO <app>` and `GRANT SELECT, USAGE ON SEQUENCES TO <app>`. Running this as the migrate role works without superuser membership in it.
5. As the owner on the target database: `REVOKE CREATE ON SCHEMA public FROM PUBLIC` only when the owner owns `public` or is superuser; otherwise add the warning `public schema CREATE not revoked (not owner)`.
6. Statements are composed with `psycopg.sql.Identifier` and `sql.Literal`. A plaintext password never leaves the process: Postgres stores the precomputed SCRAM verifier, so statement logs cannot capture it.

- [x] **Step 1: Write the failing test**
```python
# tests/test_provision_postgres.py
# owner_dsn: AGENTS_MEMORY_TEST_OWNER_DSN (loopback, superuser of the throwaway Postgres); requires_owner_db fails
# under AGENTS_MEMORY_REQUIRE_DB=1 when unset (P1-2). names: unique am_prov_test_<hex> database and roles; a finalizer
# runs DROP DATABASE ... WITH (FORCE) and DROP ROLE for both roles.
def test_scram_verifier_shape_and_no_plaintext():
    v = provision.scram_sha256("pw-0123456789abcdef", salt=b"\0" * 16)
    assert re.fullmatch(r"SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+", v)
    assert "pw-0123456789abcdef" not in v and v == provision.scram_sha256(
        "pw-0123456789abcdef", salt=b"\0" * 16
    )


def test_bad_names_and_passwords_fail_before_connecting():
    with pytest.raises(ValueError):
        provision.provision(
            "postgresql://127.0.0.1:1/x",
            database="a;drop",
            app_password="a" * 20,
            migrate_password="m" * 20,
        )
    with pytest.raises(ValueError):
        provision.provision(
            "postgresql://127.0.0.1:1/x", app_password="short", migrate_password="m" * 20
        )


def test_missing_env_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("AM_PG_OWNER_DSN", raising=False)
    assert provision.main([]) == 2 and "AM_PG_OWNER_DSN" in capsys.readouterr().err


@requires_owner_db
def test_creates_then_is_idempotent(owner_dsn, names):
    first = provision.provision(
        owner_dsn,
        database=names.db,
        app_role=names.app,
        migrate_role=names.mig,
        app_password=names.app_pw,
        migrate_password=names.mig_pw,
    )
    assert first["created"] == {
        "database": True,
        "app_role": True,
        "migrate_role": True,
        "schema": True,
    }
    again = provision.provision(
        owner_dsn,
        database=names.db,
        app_role=names.app,
        migrate_role=names.mig,
        app_password=names.app_pw,
        migrate_password=names.mig_pw,
    )
    assert set(again["created"].values()) == {False}


@requires_owner_db
def test_roles_log_in_and_are_confined(provisioned):
    with provisioned.connect_as("app") as c:  # proves the SCRAM verifier
        assert c.execute("show search_path").fetchone()[0] == "agents_memory"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("create table agents_memory.x (i int)")
    with provisioned.connect_as("mig") as c:
        c.execute("create table agents_memory.t (i int)")
    with provisioned.connect_as("app") as c:
        c.execute("insert into agents_memory.t values (1)")
    assert provisioned.connect_public_role_denied()  # a fresh role without the grant cannot CONNECT


@requires_owner_db
def test_passwords_kept_unless_reset(provisioned):
    provisioned.rerun(app_password="other-0123456789abcd")
    assert provisioned.can_login("app", provisioned.app_pw) and not provisioned.can_login(
        "app", "other-0123456789abcd"
    )
    provisioned.rerun(app_password="other-0123456789abcd", reset_passwords=True)
    assert provisioned.can_login("app", "other-0123456789abcd")


@requires_owner_db
def test_migrations_apply_under_the_provisioned_roles(provisioned, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_MIGRATE_DSN", provisioned.dsn("mig"))
    assert "0014_native_accounts.sql" in migrate.apply_migrations(echo=False)
    with provisioned.connect_as("app") as c:
        assert c.execute("select count(*) from agents_memory.accounts").fetchone()[0] == 0
```
- [x] **Step 2: Run it to verify it fails.** Run `env $DBENV AGENTS_MEMORY_TEST_OWNER_DSN=<qa owner dsn> $PY -m pytest -q -p no:cacheprovider tests/test_provision_postgres.py`. Expected: `ModuleNotFoundError: extensions.memory.provision`.
- [x] **Step 3: Implement** `def provision(owner_dsn, *, database="agents_memory", app_role="am_app", migrate_role="am_migrate", app_password, migrate_password, reset_passwords=False) -> dict:` as the steps above, with `psycopg.connect(..., autocommit=True)` (needed for `CREATE DATABASE`) and `psycopg.conninfo.make_conninfo(owner_dsn, dbname=..., user=..., password=...)` for the second and third connections. Then the compose, gate-script and docs edits, and the three deletions.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command, then `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh` (it now provisions with the script) and `docker compose --env-file secrets.env.example -f docker-compose.platform.yml config --quiet` (only the known `AM_*_PASSWORD` init errors). Expected: `0 failed`. `git grep -n -E "provision_schema\.sql|provision_test_db\.sql|postgres-init\.sh" -- . ':!docs/changelogs' ':!docs/review' ':!docs/plans' ':!docs/issues' ':!docs/learning' ':!docs/usage/20*'` prints nothing.
- [x] **Step 5: Live check.**
  - Fresh compose volume: `docker compose -f docker-compose.platform.yml up -d` → `docker compose ... ps -a provision` shows `exited (0)`, `migrate` applied through 0014, and `/ready` on the platform answers 200.
  - Run it again (`docker compose ... run --rm provision`): the JSON shows every `created` value `false`.
  - Against the loopback QA cluster with an owner DSN from `secrets.env`: `AM_PG_OWNER_DSN=<owner dsn> $PY scripts/provision_postgres.py --database am_prov_live_test` prints `"database": true`; `psql "<am_app dsn for am_prov_live_test>" -c 'show search_path'` prints `agents_memory`; then drop that database.
- [x] **Step 6: Commit.** `git add -A extensions/memory/provision.py scripts/provision_postgres.py scripts/provision_schema.sql scripts/ci/provision_test_db.sql docker/postgres-init.sh docker-compose.platform.yml scripts/ci/run_memory_gates.sh scripts/ci/README.md tests/test_provision_postgres.py README.md README_zh.md SECRETS.md docs/usage/operations.md docs/usage/accounts.md docs/architecture/testing-and-development.md docs/architecture/team-shared-memory.md docs/changelogs && git commit -m "feat(ops): one Python provisioning script for database, roles and schema on any Postgres (D7)"`

## Phase exit
- [x] Exit check items 1-9 above pass on the execution branch, and their output is pasted (secrets redacted) into the phase changelog.
- [x] `env $DBENV $PY -m pytest -q -p no:cacheprovider -m "not e2e"` and `env $DBENV $PY -m pytest -q extensions/memory -m "not e2e"` both report `0 failed` with no DB skips.
- [x] `.venv/bin/ruff check .` prints `All checks passed!`.
- [x] `tests/test_migrate_packaging.py` passes: 0011, 0012, 0013 and 0014 are contiguous, each with its rollback file.
- [x] P3-11 live check recorded per backend: resend and smtp either pass or are recorded as skipped: not configured; none exits 4 with MAIL_NOT_CONFIGURED.
- [x] `docs/changelogs/<exec-date>-0.1.3-domain-data.md` covers:
  - the deploy order: migrate, `move_projections` dry run, `--apply`, restart
  - the retention behavior-change callout
  - archive semantics
  - native accounts (0014): every pre-0014 user_id is a pending account; Supabase sign-in stops at 0.1.3 and the operator gives each person a set-password link with `am admin users create --user-id <id> --email <email>` (Supabase bearers are still accepted until P5-2)
  - invite-only sign-up: no public sign-up; owners add by email, which creates a pending account and an invite
  - provisioning: `scripts/provision_postgres.py` replaces `provision_schema.sql`, the CI twin and the compose init hook
  - the MAIL_* variables, the MAIL_BACKEND=none fallback (operator prints links with am accounts link), and the mail rate limits (5 per address, 20 per IP per hour)
  
  It is indexed in `docs/changelogs/README.md`.
- [x] `docs/architecture/component-status.md` rows for dataset binding, annotations, retention and team lifecycle cite the changelog.
- [x] `docs/plans/README.md` marks Phase 3 done.

## Deviations from skeleton
1. **P3-2 also edits `extensions/memory/repo_base.py`.** `MemoryRepo.__init__` lives in `repo_base._Base` after P2-2. The two-line `attach_bindings(self)` hook is the single choke point that binds every index built with a repo. `RagflowIndex.from_env(bindings=...)` covers the four sites that build an index without a repo, instead of four copies of an attach call.
2. **`list_corpus_documents` gains `complete` and `meta_fields` in P3-2, not P3-3.** P3-7 needs `complete` but does not depend on P3-3, and P3-7's file list does not include `ragflow_documents.py`. `delete_dataset` is also created in P3-2, because the lost-race cleanup needs it. P3-8 only makes it treat already-gone as success.
3. **A `move_projections` dry run does not bind.** The skeleton note says "dry run by default; binds every scope", but exit check 4 requires that a dry run writes nothing. The dry run uses `find_dataset(scope, bind=False)` to count, and `--apply` binds. For the memory purpose, `_resolve_dataset` skips the legacy lookup, because no legacy memory name ever existed.
4. **Review focus 3 and owner decision 5** (master plan) are implemented as the seeded pre-0012 upgrade tests in P3-3 (`test_apply_moves_live_deletes_stale_keeps_user_files` with no `scope_datasets` rows, `test_squatted_legacy_name_is_not_bound_on_upgrade`, `test_reports_annotations_without_legacy_dataset`), the pre-0013 policy test in P3-7 (`test_pre_0013_policy_keeps_documents`), and the changelog callout for the document-retention behavior change.
5. **The phase changelog is folded into P3-7, P3-8 and P3-9.** The skeleton gives no task a `docs/changelogs` file, but every phase must end with a dated changelog entry. P3-7 creates it with the retention callout, and P3-8 and P3-9 append to it.
6. **P3-5 audits hard deletes through the existing ledger writer `retention._append_audit`,** and derives `already_deleted` from that audit row. Annotations and prompt templates are hard-deleted, so idempotency needs a record, and no new table or module is added. P3-5 also corrects the one now-false sentence in the `delete_annotation` tool description. The full description rewrite stays in P4-3.
7. **P3-7 keeps the existing summary keys alongside the new ones.** The existing keys are `purged`, `index_failures`, `corpus_purged`, `corpus_failures`, `batches` and `index_noop`. The new keys `memories` and `documents` count matches, while `purged` and `corpus_purged` count deletions. This avoids churn in `test_cli.py`, `tests/test_auth_app.py` and `tests/test_cli_auth_e2e.py`, which assert the old keys. The old keys leave with the root alias in 0.3.0 (P7-3).
8. **P3-7 also edits the root retention setter** in `app_routes_teams.py` and `cli/local.py` (`--document-days`), so 0.1.3 operators can opt documents in. Otherwise the gate could not exercise document purges.
9. **P3-8 purges more than memories, documents and annotations for an archived team.** It also deletes `claim_provenance`, `sources`, `findings`, `ruled_out` and `prompt_templates`, because CRIT-06 and the skeleton require a complete purge. `investigation_events` survives as the audit ledger, as documented in 0008. P3-8 does not otherwise change `ragflow_documents.py`.
10. **Add by email and the known-account rule moved from P3-9 to P3-10.** Owner decision 7 removes GoTrue, so the email lookup and the known-account check read `agents_memory.accounts` (0014), which P3-10 creates. P3-10 therefore maps `UserNotFoundError` in `app_routes_teams.py` and `cli/local.py` and updates the fixtures in `test_teams.py`, `test_teams_invites.py`, `test_migration_0009.py` and `tests/test_auth_app.py`. `keymint.mint_key` ensures a pending account, so the old "has a personal key" rule and the new "has an account" rule agree for every existing key holder.
11. **`extensions/memory/test_teams_invites.py` already exists** at `0e8de3a` (425 lines). P3-9 extends it instead of creating it.
12. **P3-6 changes the return value of `remove_member`** from `None` to `{"removed": True, "keys_revoked": int}`, following contract I-6. `leave_team` reports the count. No existing caller reads the old return value.
13. **P3-10 adds `session` to `auth_tokens.purpose`.** The owner decision lists invite, reset and magic; native sign-in also needs a server-verifiable, revocable bearer, and a fourth purpose avoids both a signing secret and a third table.
14. **P3-10 uses `text` plus app-side normalization for `accounts.email` instead of `citext`,** so P3-12 creates no extension and provisioning works on any Postgres. There is no `ACCOUNT_PENDING` login answer, to avoid revealing which emails were invited.
15. **P3-12 puts the logic in `extensions/memory/provision.py`** with a 5-line `scripts/provision_postgres.py`, because the platform image copies only `extensions/` and compose runs the step as a one-shot service.
