# Phase 11: Several datasets per workspace

**Release:** 0.3.0-rc2

**Goal:** Let each workspace hold one default document dataset plus up to 20 named ones (ARCH-09):
- One migration extends `scope_datasets` in place: named datasets become rows `('<ws>::ds::<key>', 'documents', id)`.
- Owners create, rename and delete named datasets through `/am/v1/workspaces/{workspace_id}/datasets`, the CLI and the Workbench Datasets dialog. Names are stored in Postgres only.
- The six MCP document and annotation tools accept an optional, validated `dataset_id`. When it is omitted, list and search cover every visible dataset of the workspace, and so does the agent's retrieval.
- Retention and the archived-team purge cover every dataset.
- The gateway shows the Postgres names inside RAGFlow, and members can open any visible dataset.

**Why this order:** O2 depends on O1. Deletes use the workspace token, and the gateway has no shared-tenant pins left after P10-12, so this phase follows P10. It comes before P12 so that the RLS policies (P12-1) are written over the final `scope_datasets` shape, using its `workspace_id` column. No vendored RAGFlow file changes: RAGFlow's own Datasets page is the in-RAGFlow picker, because each workspace tenant (P10) holds only that workspace's datasets.

**Depends on phases:**
- Phase 3: P3-2 created `scope_datasets` (PK `(scope_id, purpose)`, `dataset_id UNIQUE`, `bind_dataset`, `bound_dataset_id`) and `DocumentOps.delete_dataset`. P3-4 made annotations Postgres-owned and added `document_exists`. P3-5 added the in-transaction role read and `retention._append_audit`. P3-7 (with its earlier edit) added `retention_documents` and a per-dataset `sweep_annotations`. P3-8 added `purge_archived_team`, `bound_datasets`, `unbind_dataset` and `team_lifecycle.normalize_confirm_name`.
- Phase 4: P4-1 created `verbs.py`. P4-2 created `error_catalog.py` and `MemoryError(code=...)`. P4-3 and P4-4 built the 26-tool MCP surface, `IGNORED_ARGS` and `list_workspaces`. P4-5 and P4-6 created `/am/v1`, `require_owner` and the route-module pattern. P4-8 to P4-11 created the CLI package and the Skill driver.
- Phase 5: P5-2 created `PUT /workbench/session` and the identity-injection allowlist (`IDENTITY_PATH_RE`). P5-3 to P5-5 created the Workbench modules, `screens/workspaces.js`, `screens/annotations.js` and the `tests/ui` fixtures.
- Phase 8: the acceptance kit (`scripts/acceptance/`), its registry and cleanup, and the two-pass release gate (owner decision 18).
- Phase 10: P10-4 sets each tenant's default model profile. P10-6 added `RagflowIndex.for_scope(scope_id, *, write)`, `WORKSPACE_PREPARING` and the `_ragflow_test_fake.py` tenant seam. P10-7 moved agent retrieval to `repo.search_corpus`. P10-8 and P10-12 put the gateway in native mode: each request carries the workspace token, `POST /datasets` and `DELETE /datasets*` are denied, and `gateway/datasets.py` keeps only the P0-4 PUT strip. P10-11 added the tenancy scenario and tenant cleanup. P10-13 shipped 0.3.0-rc1 and started `docs/usage/upgrading-to-0.3.md`.

**Exit check:**
```bash
# 1) migration
AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate --status | tail -1
#   [applied] 0017_workspace_datasets.sql
# 2) phase suites, no DB skips
$PYTEST extensions/memory/test_migration_0017.py extensions/memory/test_scope_datasets_multi.py \
  extensions/memory/test_ragflow_datasets.py extensions/memory/test_workspace_datasets.py \
  extensions/custom_services/langchain_agent/test_datasets_api.py extensions/memory/test_server_schema.py \
  extensions/memory/test_server_datasets.py extensions/custom_services/langchain_agent/test_agent_graph_datasets.py \
  extensions/memory/test_cli_admin.py extensions/memory/test_cli_data.py extensions/memory/test_retention_datasets.py \
  tests/test_gateway_datasets.py extensions/custom_services/langchain_agent/test_route_table.py tests/test_api_v1.py
#   "N passed", 0 failed, no "skipped"
# 3) full suite and gates
$PYTEST -m "not e2e"                                   # 0 failed
AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh   # exit 0
# 4) live RAGFlow (native :9380, a native workspace tenant)
$PYTEST -m e2e tests/extensions/test_ragflow_index_live.py -k second_dataset   # 1 passed
# 5) Workbench UI (gateway :18081)
AM_UI_E2E=1 $PYTEST -m e2e tests/ui/test_workbench_datasets.py                # all passed
# 6) acceptance, twice in a row
bash scripts/acceptance/run.sh --fleet up --require all   # 10/10 PASS (the 8 P8 scenarios, tenancy, datasets), residue 0
bash scripts/acceptance/run.sh --fleet up --require all   # same
# 7) file size of every touched product file
wc -l extensions/memory/scope_datasets.py extensions/memory/workspace_datasets.py extensions/memory/ragflow_documents.py \
  extensions/memory/ragflow_index.py extensions/memory/repo_documents.py extensions/memory/server.py \
  extensions/memory/server_tools_documents.py extensions/memory/server_tools_annotations.py \
  extensions/memory/server_tools_workspaces.py extensions/memory/retention.py extensions/memory/retention_documents.py \
  extensions/memory/error_catalog.py extensions/memory/verbs.py extensions/memory/web_api.py extensions/memory/cli/*.py \
  extensions/custom_services/langchain_agent/app.py extensions/custom_services/langchain_agent/app_routes_datasets.py \
  extensions/custom_services/langchain_agent/agent_graph.py extensions/custom_services/langchain_agent/gateway/*.py \
  extensions/memory/web/screens/*.js \
  | awk '$2!="total" && $1>500 {bad=1; print "OVER 500:", $2} END {exit bad}'          # no output, exit 0
# 8) no vendored change in this phase
git diff --name-only v0.3.0-rc1 -- ragflow/ | wc -l     # 0
# 9) release
.venv/bin/am --version | grep -E '^am 0\.3\.0rc2 '     # one line
git tag --list v0.3.0-rc2                               # v0.3.0-rc2
```

**Conventions used below**
- `$PY` is `.venv/bin/python`. Every command runs from the root of the execution worktree, which holds phases 0-10. Never run them in `/Users/frankji/Projects/Yalotein/am-release`.
- `DBENV` is `AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1`. The QA database is loopback and its name contains `qa` or `test`. Migrations are applied with `AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate`.
- `PYTEST` is `env $DBENV $PY -m pytest -p no:cacheprovider -q`.
- Local stack: the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing), RAGFlow runs natively on :9380 with its admin server on 127.0.0.1:9381, the platform on :8009 and the gateway on :18081. The team used in live checks has an `active` tenant (`ragflow_tenants_cli status --json`).
- Live checks run `source scripts/secrets.sh` first and use only env vars and placeholders: `$AM_OWNER_KEY`, `$AM_MEMBER_KEY` and `$AM_OUTSIDER_KEY` are personal keys typed from the password manager, never echoed; `<team_id>`, `<named_ds>` and `<foreign_ds>` are ids read from earlier output. Transcripts record HTTP codes and counts only.
- Files and names created by earlier phases are cited by their owning task, not by `0e8de3a` line numbers.
- RAGFlow is faked only by the recording `FakeHttpClient` from P3-1, with the P10-6 tenant seam. Our own database is always the real QA Postgres.
- A "visible dataset" is a `purpose='documents'` row of the selected workspace: the default `(<ws>, 'documents')` plus every `('<ws>::ds::<key>', 'documents')`. The hidden memory dataset `(<ws>, 'memory')` is never visible.

## Tasks

### Task P11-1: Migration 0017: many document datasets per workspace
**Findings:** none (storage half of ARCH-09, which closes in P11-5)   **Depends on:** P10-13, P3-2, P3-7

**Files:**
- Create: `extensions/memory/migrations/0017_workspace_datasets.sql`
- Create: `extensions/memory/migrations/rollback/0017_workspace_datasets.down.sql`
- Modify: `extensions/memory/migrations/README.md`:
  - Add the row `| [0017_workspace_datasets.sql](0017_workspace_datasets.sql) | Named document datasets per workspace: generated workspace_id and is_default, name, created_by; key CHECK |`.
  - Add the pre-flight query and the rollback order (below).
- Modify: `extensions/memory/scope_datasets.py`. Add the multi-dataset SQL helpers listed under Interfaces; `bind_dataset` and `bound_dataset_id` are unchanged.
- Modify: `extensions/memory/repo_documents.py`. Add two thin wrappers.
- Modify: `tests/test_migrate_packaging.py`. `EXPECTED_MIGRATIONS` gains `0017_workspace_datasets.sql`, and the rollback-file assertion gains `rollback/0017_workspace_datasets.down.sql` (see Deviations).
- Test: `extensions/memory/test_migration_0017.py` (the `test_migration_0012.py` recipe) and `extensions/memory/test_scope_datasets_multi.py` (the `conn` and `repo` fixtures from `extensions/memory/conftest.py`)

**Interfaces:**
- Consumes: `scope_datasets.bind_dataset`, `bound_dataset_id`, `bound_datasets` and `unbind_dataset` (P3-2, P3-8); `MemoryRepo._connect` and `_begin` (`repo_base`); `MemoryError(code=...)` (P4-2).
- Produces:
  - Columns on `agents_memory.scope_datasets`: generated `workspace_id text`, generated `is_default boolean`, `name text NULL`, `created_by text NULL`. Constraint `scope_datasets_key_shape`, index `scope_datasets_workspace_idx (workspace_id, purpose)` and unique index `scope_datasets_name_uidx (workspace_id, lower(name)) WHERE name IS NOT NULL`.
  - `scope_datasets.DATASET_KEY_RE = re.compile(r"^[0-9a-f]{12}$")`
  - `scope_datasets.named_scope_id(workspace_id: str, key: str) -> str`, which returns `f"{workspace_id}::ds::{key}"` and raises `ValidationError` for an empty workspace or a key that fails `DATASET_KEY_RE`.
  - `scope_datasets.list_workspace_datasets(conn, workspace_ids: Sequence[str]) -> list[dict]`. Each row is `{workspace_id, scope_id, dataset_id, name, is_default, created_by, created_at}`, documents only, ordered by `workspace_id`, then `is_default DESC`, `lower(name)`, `created_at`.
  - `scope_datasets.get_workspace_dataset(conn, workspace_id: str, dataset_id: str) -> dict | None` (documents only; same row shape)
  - `scope_datasets.count_workspace_datasets(conn, workspace_id: str) -> int` (documents only, default included)
  - `scope_datasets.insert_workspace_dataset(conn, *, workspace_id: str, key: str, dataset_id: str, name: str, created_by: str) -> bool`. It runs `INSERT ... ON CONFLICT DO NOTHING` and returns `rowcount == 1`; a name clash, a `dataset_id` clash and a key clash all return `False`.
  - `scope_datasets.rename_workspace_dataset(conn, *, workspace_id: str, dataset_id: str, name: str) -> dict`. It returns the updated row. A missing row raises `MemoryError(code="NOT_FOUND", details={"object": "dataset"})`. A name clash raises `MemoryError(code="CONFLICT", details={"dataset_id": <holder>})`.
  - `scope_datasets.delete_workspace_dataset(conn, *, workspace_id: str, dataset_id: str) -> int`. It deletes `document_annotations WHERE tenant=:ws AND dataset_id=:ds`, then the row, and returns the number of annotations deleted. The default raises `MemoryError(code="CONFLICT", details={"reason": "default_dataset"})`, and a missing row raises `NOT_FOUND` with `details.object='dataset'`.
  - `MemoryRepo.workspace_datasets(workspace_ids: Sequence[str]) -> list[dict]` and `MemoryRepo.workspace_dataset(workspace_id: str, dataset_id: str) -> dict | None`

- [x] **Step 1: Write the failing test**
```python
# test_migration_0017.py  (DDL inside a rolled-back transaction on the QA database)
T = "team_" + "a" * 32
K = "0123456789ab"


def test_generated_columns(conn):
    _ins(conn, T, "documents", "ds-def")
    _ins(conn, T, "memory", "ds-mem")
    _ins(conn, f"{T}::ds::{K}", "documents", "ds-n")
    assert (
        _cols(conn, "ds-def") == (T, True)
        and _cols(conn, "ds-mem") == (T, False)
        and _cols(conn, "ds-n") == (T, False)
    )


def test_named_row_must_be_documents(conn):
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, f"{T}::ds::{K}", "memory", "ds-x")


@pytest.mark.parametrize(
    "scope_id",
    [f"{T}::memory", f"{T}::ds::NOTHEX123456", f"{T}::ds::{K}::x", f"::ds::{K}", f"{T}::xx::{K}"],
)
def test_key_shape_rejected(conn, scope_id):
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, scope_id, "documents", "ds-bad")


def test_single_colon_tenant_classified(conn):
    _ins(conn, "org:a", "documents", "d1")
    _ins(conn, f"org:a::ds::{K}", "documents", "d2")
    assert {_cols(conn, d)[0] for d in ("d1", "d2")} == {"org:a"}


@pytest.mark.parametrize("name", [" x", "x ", "", "a" * 65, "a\tb", "a\x00b"])
def test_name_check(conn, name):
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, f"{T}::ds::{K}", "documents", "ds-n", name=name)


def test_name_unique_per_workspace_case_insensitive(conn):
    _ins(conn, f"{T}::ds::{K}", "documents", "ds-1", name="Contracts")
    with pytest.raises(sa.exc.IntegrityError):
        _ins(conn, f"{T}::ds::ba9876543210", "documents", "ds-2", name="contracts")


def test_reapply_is_noop(migrate_conn):
    migrate_conn.exec_driver_sql(UP)
    migrate_conn.exec_driver_sql(UP)


def test_down_refuses_while_named_rows_exist(migrate_conn):
    _ins(migrate_conn, f"{T}::ds::{K}", "documents", "ds-n")
    with pytest.raises(sa.exc.DBAPIError, match="named datasets exist"):
        migrate_conn.exec_driver_sql(DOWN)


def test_down_is_rerunnable_and_reapplies(migrate_conn):
    migrate_conn.exec_driver_sql(DOWN)
    migrate_conn.exec_driver_sql(DOWN)
    migrate_conn.exec_driver_sql(UP)
    assert _has_column(migrate_conn, "workspace_id")


# test_scope_datasets_multi.py
def test_list_default_first_then_name_memory_hidden(conn):
    sd.bind_dataset(conn, T, "ds-def")
    sd.bind_dataset(conn, T, "ds-mem", purpose="memory")
    sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000bb", dataset_id="ds-b", name="beta", created_by="u"
    )
    sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000aa", dataset_id="ds-a", name="Alpha", created_by="u"
    )
    assert [r["dataset_id"] for r in sd.list_workspace_datasets(conn, [T])] == [
        "ds-def",
        "ds-a",
        "ds-b",
    ]


def test_insert_conflicts_return_false(
    conn,
): ...  # same name (any case) -> False; same dataset_id -> False
def test_count_includes_default(conn): ...  # default + 2 named -> 3; memory row not counted
def test_rename_clash_is_conflict(conn):
    with pytest.raises(MemoryError) as e:
        sd.rename_workspace_dataset(conn, workspace_id=T, dataset_id="ds-b", name="ALPHA")
    assert e.value.code == "CONFLICT" and e.value.details["dataset_id"] == "ds-a"


def test_default_can_be_renamed(conn): ...  # rename ds-def -> name set, is_default still True
def test_delete_default_refused(conn):
    with pytest.raises(MemoryError) as e:
        sd.delete_workspace_dataset(conn, workspace_id=T, dataset_id="ds-def")
    assert e.value.details["reason"] == "default_dataset"


def test_delete_removes_only_that_datasets_annotations(conn):
    _annotation(conn, T, "ds-a", "d1")
    _annotation(conn, T, "ds-b", "d2")
    _annotation(conn, T, "ds-def", "d3")
    assert sd.delete_workspace_dataset(conn, workspace_id=T, dataset_id="ds-a") == 1
    assert (
        _annotation_datasets(conn, T) == {"ds-b", "ds-def"}
        and sd.get_workspace_dataset(conn, T, "ds-a") is None
    )


def test_foreign_workspace_row_is_invisible(
    conn,
): ...  # get_workspace_dataset(OTHER, "ds-a") is None
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_migration_0017.py extensions/memory/test_scope_datasets_multi.py`. Expected: `FileNotFoundError` for `0017_workspace_datasets.sql` and `AttributeError: module 'extensions.memory.scope_datasets' has no attribute 'insert_workspace_dataset'`.
- [x] **Step 3: Implement.**
  Migration (the DDL is the contract):
  ```sql
  -- 0017 (P11-1, ARCH-09): a workspace binds its default documents dataset as (<ws>, 'documents')
  -- and up to 20 named ones as ('<ws>::ds::<12 hex>', 'documents'). Additive: rc1 readers keep
  -- using (scope_id, purpose). A new key form must change this CHECK and the generated columns together.
  SET LOCAL lock_timeout = '5s';
  ALTER TABLE agents_memory.scope_datasets
    ADD COLUMN IF NOT EXISTS workspace_id text GENERATED ALWAYS AS (split_part(scope_id, '::', 1)) STORED,
    ADD COLUMN IF NOT EXISTS is_default boolean
        GENERATED ALWAYS AS (strpos(scope_id, '::') = 0 AND purpose = 'documents') STORED,
    ADD COLUMN IF NOT EXISTS name text CHECK (name IS NULL OR (name = btrim(name)
        AND char_length(name) BETWEEN 1 AND 64 AND name !~ '[[:cntrl:]]')),
    ADD COLUMN IF NOT EXISTS created_by text;
  ALTER TABLE agents_memory.scope_datasets DROP CONSTRAINT IF EXISTS scope_datasets_key_shape;
  ALTER TABLE agents_memory.scope_datasets ADD CONSTRAINT scope_datasets_key_shape CHECK (
      strpos(scope_id, '::') = 0
      OR (purpose = 'documents'
          AND split_part(scope_id, '::', 1) <> ''
          AND split_part(scope_id, '::', 3) ~ '^[0-9a-f]{12}$'
          AND scope_id = split_part(scope_id, '::', 1) || '::ds::' || split_part(scope_id, '::', 3)));
  CREATE INDEX IF NOT EXISTS scope_datasets_workspace_idx ON agents_memory.scope_datasets (workspace_id, purpose);
  CREATE UNIQUE INDEX IF NOT EXISTS scope_datasets_name_uidx
      ON agents_memory.scope_datasets (workspace_id, lower(name)) WHERE name IS NOT NULL;
  ```
  Rollback file (run by hand with the owner DSN; rerunnable):
  ```sql
  DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0) THEN
      RAISE EXCEPTION '0017 rollback refused: named datasets exist; delete them through the owner route first';
    END IF;
  END $$;
  DROP INDEX IF EXISTS agents_memory.scope_datasets_name_uidx;
  DROP INDEX IF EXISTS agents_memory.scope_datasets_workspace_idx;
  ALTER TABLE agents_memory.scope_datasets DROP CONSTRAINT IF EXISTS scope_datasets_key_shape,
    DROP COLUMN IF EXISTS created_by, DROP COLUMN IF EXISTS name,
    DROP COLUMN IF EXISTS is_default, DROP COLUMN IF EXISTS workspace_id;
  DELETE FROM agents_memory.schema_migrations WHERE filename = '0017_workspace_datasets.sql';
  ```
  - README pre-flight: `SELECT count(*) FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0` must be 0 before 0017; otherwise the `ADD CONSTRAINT` fails and the whole migration run rolls back. README rollback order: delete every named dataset through `DELETE /am/v1/workspaces/{id}/datasets/{dataset_id}`, redeploy the rc1 platform and gateway (they ignore the extra columns), then run the down file. A renamed default dataset loses its name on rollback.
  - The helpers read and write on the caller's connection. `rename_workspace_dataset` runs the UPDATE inside a savepoint (`conn.begin_nested()`), maps a unique violation on `scope_datasets_name_uidx` to `CONFLICT` with the holder's `dataset_id`, and maps 0 rows to `NOT_FOUND`. `delete_workspace_dataset` reads the row `FOR UPDATE` first.
  - The wrappers read through `_connect`.
- [x] **Step 4: Run to verify it passes.** Apply the migrations to the QA database, then run the Step 2 command plus `$PYTEST extensions/memory/test_migration_0012.py extensions/memory/test_repo_scope_datasets.py extensions/memory/test_ragflow_dataset_binding.py extensions/memory/test_move_projections.py tests/test_migrate_packaging.py`. Expected: `0 failed`, with no skips. Then run `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh` (exit 0, 0017 applied on the throwaway Postgres). `wc -l extensions/memory/scope_datasets.py extensions/memory/repo_documents.py` shows each file at 500 lines or fewer. Ruff is clean.
- [x] **Step 5: Live check** on the local stack:
  ```bash
  psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.scope_datasets where strpos(scope_id,'::')>0"   # 0
  AGENTS_MEMORY_MIGRATE_DSN=<migrate dsn> $PY -m extensions.memory.migrate --status | tail -1   # [applied] 0017_workspace_datasets.sql
  psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) = count(*) filter (where is_default) from agents_memory.scope_datasets where purpose='documents'"   # t
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0017_workspace_datasets.sql extensions/memory/migrations/rollback/0017_workspace_datasets.down.sql extensions/memory/migrations/README.md extensions/memory/scope_datasets.py extensions/memory/repo_documents.py tests/test_migrate_packaging.py extensions/memory/test_migration_0017.py extensions/memory/test_scope_datasets_multi.py && git commit -m "feat(memory): scope_datasets holds named document datasets per workspace (migration 0017)"`

### Task P11-2: RAGFlow dataset create and multi-dataset search
**Findings:** none   **Depends on:** P11-1, P10-6, P10-4

**Files:**
- Modify: `extensions/memory/ragflow_documents.py`. Add `create_documents_dataset` and `delete_named_dataset`. `search_corpus` and `list_corpus_documents` gain dataset selection.
- Modify: `extensions/memory/ragflow_index.py`. Add `opaque_dataset_name`, and `_NoOpRagflowIndex` gains the two new methods, which return `None` and `False`.
- Modify: `extensions/memory/error_catalog.py`. Add the `MIXED_EMBEDDINGS` warning.
- Test: `extensions/memory/test_ragflow_datasets.py` (`FakeHttpClient` plus the P10-6 tenant seam) and `tests/extensions/test_ragflow_index_live.py` (new case `test_second_dataset_create_search_delete`, marker `e2e`)

**Interfaces:**
- Consumes: `RagflowIndex.for_scope(scope_id, *, write: bool)` (P10-6). It returns a `RagflowIndex` whose client carries the workspace token and which shares the parent's attached bindings store. It raises `MemoryError(code="WORKSPACE_PREPARING")` for a workspace that is not `active`. Also `MemoryRepo.workspace_dataset` (P11-1), `DocumentOps.delete_dataset(dataset_id) -> bool` (P3-2, P3-8), `error_catalog.warning` (P4-2), and the tenant's default model profile (P10-4).
- Produces:
  - `RagflowIndex.opaque_dataset_name(workspace_id: str, key: str) -> str`, which returns `f"{self._dataset_prefix}::{workspace_id}::ds::{key}"`. The name is never shown to people.
  - `DocumentOps.create_documents_dataset(workspace_id: str, key: str) -> str`. It sends `POST /datasets {"name": opaque_dataset_name(ws, key), "chunk_method": self._chunk_method, "permission": "me"}` with no `embedding_model`, so the dataset gets the tenant's default embedding (P10-4). It returns the new id. On a transport error or a non-zero code, it sends `GET /datasets?name=<exact opaque name>`, deletes every id found, then raises `RuntimeError("dataset_create_failed")`.
  - `DocumentOps.delete_named_dataset(workspace_id: str, dataset_id: str, *, created_key: str | None = None) -> bool`. It raises `ValueError` before any HTTP call when `dataset_id` is not a non-empty `str` (this includes lists), or when the id is neither bound as a named dataset of `workspace_id` (`self._bindings.workspace_dataset(...)` with `is_default` false) nor, with `created_key`, a dataset whose `GET /datasets?id=` name equals `opaque_dataset_name(ws, created_key)`. It sends `DELETE /datasets {"ids": [dataset_id]}` and never sends `delete_all`. Code 0 returns `True`, and any `errors` list is logged by type and count. A message containing `lacks permission` returns `True`, because the token is that workspace's own and the id came from its row. Anything else returns `False`.
  - `EMBEDDING_MISMATCH_PREFIXES = ("Cannot search across datasets where some have embedding models", "Datasets use different embedding models")`
  - `DocumentOps.search_corpus(tenant: str, question: str, top_k: int = 5, *, dataset_ids: list[str] | None = None, document_ids: list[str] | None = None) -> {"degraded": bool, "results": list[dict], "warnings": list[dict]}`. `None` means `[self.find_dataset(tenant)]`, as before. An empty list returns `results: []` with no call. The memory-chunk filter (`wedge_tenant`/`event_id` metadata) stays. Each hit keeps `dataset_id`.
  - `DocumentOps.list_corpus_documents(tenant: str, *, dataset_id: str | None = None) -> dict | None`. `None` means the default dataset; the result shape is P3-2's.
  - `error_catalog.WARNINGS["MIXED_EMBEDDINGS"] = ("Some datasets use different embedding models; each was searched separately and the scores are approximate.", "部分知识库使用不同的嵌入模型；已分别检索后合并，分数仅供参考。")`

- [x] **Step 1: Write the failing test**
```python
# test_ragflow_datasets.py
T, K = "team_" + "a" * 32, "0123456789ab"


def test_create_posts_opaque_name_and_default_chunk_method(tenant_index):
    idx, fake = tenant_index(
        script={("POST", "/datasets"): [FakeResponse({"code": 0, "data": {"id": "ds-n"}})]}
    )
    assert idx.create_documents_dataset(T, K) == "ds-n"
    body = fake.calls[0][2]["json"]
    assert body == {
        "name": f"agent-memory::{T}::ds::{K}",
        "chunk_method": idx._chunk_method,
        "permission": "me",
    }


def test_create_uses_workspace_token_not_service_key(
    tenant_index,
): ...  # the service-key client records no call
def test_create_lost_response_deletes_orphan_by_exact_name(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/datasets"): [FakeResponse({}, 504)],
            ("GET", "/datasets"): [FakeResponse({"code": 0, "data": [{"id": "ds-orphan"}]})],
            ("DELETE", "/datasets"): [FakeResponse({"code": 0, "data": {"success_count": 1}})],
        }
    )
    with pytest.raises(RuntimeError, match="dataset_create_failed"):
        idx.create_documents_dataset(T, K)
    assert fake.calls[1][2]["params"]["name"] == f"agent-memory::{T}::ds::{K}"
    assert fake.calls[2][2]["json"] == {"ids": ["ds-orphan"]}


@pytest.mark.parametrize("ds", ["", ["ds-a", "ds-b"], "ds-def", "ds-foreign"])
def test_delete_refuses_empty_list_default_or_unbound(bound_index, ds):
    idx, fake = bound_index  # T binds ds-def (default) and ds-n (named)
    with pytest.raises(ValueError):
        idx.delete_named_dataset(T, ds)
    assert fake.calls == []


def test_delete_partial_success_is_done(bound_index): ...  # code 0 + "errors": [...] -> True
def test_delete_just_created_needs_matching_name(
    bound_index,
): ...  # created_key K, GET name mismatch -> ValueError
def test_search_one_call_when_embeddings_match(tenant_index):
    idx, fake = tenant_index(
        script={
            ("POST", "/retrieval"): [
                FakeResponse(
                    {
                        "code": 0,
                        "data": {
                            "chunks": [
                                {
                                    "content": "a",
                                    "document_id": "d1",
                                    "dataset_id": "ds-def",
                                    "similarity": 0.4,
                                },
                                {
                                    "content": "b",
                                    "document_id": "d2",
                                    "dataset_id": "ds-n",
                                    "similarity": 0.9,
                                },
                            ]
                        },
                    }
                )
            ]
        }
    )
    out = idx.search_corpus(T, "q", dataset_ids=["ds-def", "ds-n"])
    assert (
        len(fake.calls) == 1
        and fake.calls[0][2]["json"]["dataset_ids"] == ["ds-def", "ds-n"]
        and out["warnings"] == []
    )


def test_mixed_embeddings_fall_back_per_dataset(tenant_index):
    # call 1 -> {"code": 102, "message": "Datasets use different embedding models: [...]"}; calls 2 and 3 per dataset
    out = idx.search_corpus(T, "q", top_k=2, dataset_ids=["ds-def", "ds-n"])
    assert [c[2]["json"]["dataset_ids"] for c in fake.calls[1:]] == [["ds-def"], ["ds-n"]]
    assert [h["document_id"] for h in out["results"]] == ["d2", "d1"] and out["warnings"][0][
        "code"
    ] == "MIXED_EMBEDDINGS"


def test_ownership_102_is_degraded_not_fallback(
    tenant_index,
): ...  # "You don't own the dataset x." -> degraded, 1 call
def test_no_chunk_found_counts_as_empty_in_fallback(
    tenant_index,
): ...  # per-dataset 102 "No chunk found!..." -> []
def test_memory_chunks_filtered_across_datasets(
    tenant_index,
): ...  # chunk with document_metadata.event_id dropped
def test_empty_selection_makes_no_call(
    tenant_index,
): ...  # dataset_ids=[] -> results [], fake.calls == []
# tests/extensions/test_ragflow_index_live.py
@pytest.mark.e2e
def test_second_dataset_create_search_delete(live_tenant_index, live_repo):
    ...
    # create (key from secrets.token_hex(6)), chunk_method equals the default's, upload + parse "o2.txt",
    # search over [default, named] returns a hit with dataset_id == named, delete -> GET /datasets?id= is non-zero
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_ragflow_datasets.py`. Expected: `AttributeError: 'RagflowIndex' object has no attribute 'create_documents_dataset'` and `TypeError: search_corpus() got an unexpected keyword argument 'dataset_ids'`.
- [x] **Step 3: Implement** as listed under Interfaces.
  - The fallback starts only when the first `/retrieval` answers code 102 and its message starts with one of `EMBEDDING_MISMATCH_PREFIXES`. It then sends one call per dataset, treats a per-dataset `No chunk found` as empty, merges by `similarity` descending, keeps `top_k`, and appends `warning("MIXED_EMBEDDINGS", {"datasets": len(dataset_ids)})`.
  - Any other non-zero code keeps today's degraded result (`reason: "ragflow_corpus_retrieval_failed"`).
  - If `ragflow_documents.py` goes over 500 lines, move `create_documents_dataset`, `delete_named_dataset` and the fallback into a new `extensions/memory/ragflow_datasets.py` mixin by a pure move in this commit.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `$PYTEST tests/extensions/test_ragflow_index.py tests/extensions/test_ragflow_index_corpus.py extensions/memory/test_ragflow_index.py extensions/memory/test_ragflow_dataset_binding.py extensions/memory/test_server_corpus_tenants.py extensions/memory/test_repo_index.py`. Expected: `0 failed`. `wc -l extensions/memory/ragflow_*.py` shows each file at 500 lines or fewer. Ruff is clean.
- [x] **Step 5: Live check.** Run `$PYTEST -m e2e tests/extensions/test_ragflow_index_live.py -k second_dataset`. Expected: `1 passed`. The test asserts that the new dataset's `chunk_method` equals the default dataset's, and that the deleted dataset is gone.
- [x] **Step 6: Commit.** `git add extensions/memory/ragflow_documents.py extensions/memory/ragflow_index.py extensions/memory/error_catalog.py extensions/memory/test_ragflow_datasets.py tests/extensions/test_ragflow_index_live.py && git commit -m "feat(memory): create and delete named RAGFlow datasets with the workspace token; search across datasets"`

### Task P11-3: Dataset lifecycle service
**Findings:** none   **Depends on:** P11-1, P11-2, P3-5, P3-8, P4-2

**Files:**
- Create: `extensions/memory/workspace_datasets.py` (about 220 lines)
- Modify: `extensions/memory/error_catalog.py`. Add the `DATASET_LIMIT_REACHED` row and the default-dataset label pair to P10-10's `LABELS` table.
- Test: `extensions/memory/test_workspace_datasets.py` (real Postgres, a team with an owner and a member, a recording fake index)

**Interfaces:**
- Consumes: the P11-1 helpers; `create_documents_dataset`, `delete_named_dataset`, `opaque_dataset_name` and `for_scope` (P11-2, P10-6); `RagflowIndex.ensure_dataset` (P3-2); `retention._append_audit` (P3-5); `team_lifecycle.normalize_confirm_name` (P3-8); `Identity(tenant, user)` (`scopes.py`).
- Produces:
  - `error_catalog.CATALOG["DATASET_LIMIT_REACHED"] = {http: 409, exit: 7, en: "This workspace already has 20 datasets.", zh: "此空间的知识库数量已达上限（20 个）。", hint_en: "Delete a dataset you no longer need, then retry.", hint_zh: "请先删除一个不再使用的知识库，然后重试。"}`
  - `error_catalog.LABELS["DEFAULT_DATASET"] = ("General", "通用")` (the P10-10 `(en, zh)` table) and `error_catalog.DEFAULT_DATASET_NAME = dict(zip(("en", "zh"), LABELS["DEFAULT_DATASET"]))`
  - `workspace_datasets.MAX_DATASETS_PER_WORKSPACE = 20`
  - `workspace_datasets.validate_name(name: str) -> str`. It applies NFC, strips the whitespace set from `normalize_confirm_name`, and requires 1..64 characters with no control characters; otherwise it raises `MemoryError(code="VALIDATION_ERROR", details={"fields": [{"field": "name", "reason": ...}]})`. A value whose `casefold()` equals any `DEFAULT_DATASET_NAME` value raises `MemoryError(code="CONFLICT", details={"reason": "reserved_name"})`.
  - `workspace_datasets.display_name(row: dict, lang: Lang) -> str`, which returns `row["name"]`, or `DEFAULT_DATASET_NAME[lang]` for an unnamed default.
  - `workspace_datasets.workspace_role(conn, identity: Identity) -> Literal["owner", "member"]`. The personal workspace (`identity.tenant == identity.user`) is `owner`. For a team it reads `memberships.role ... FOR SHARE` together with `teams.archived_at IS NULL`. No row raises `MemoryError(code="WORKSPACE_NOT_AVAILABLE")`.
  - `workspace_datasets.list_datasets(bind, identity: Identity) -> list[dict]`, with rows `{dataset_id, name, is_default}`, default first. Any role may call it.
  - `workspace_datasets.create_dataset(bind, index, identity: Identity, *, name: str) -> dict`, which returns `{workspace_id, dataset_id, name, is_default: False}`.
  - `workspace_datasets.rename_dataset(bind, identity: Identity, dataset_id: str, *, name: str) -> dict`
  - `workspace_datasets.delete_dataset(bind, index, identity: Identity, dataset_id: str, *, confirm_name: str) -> {"dataset_id", "deleted": True, "annotations_deleted": int}`
  - Ledger verbs `dataset_created`, `dataset_renamed` and `dataset_deleted`. The payload is `{dataset_id}`, plus `annotations_deleted` for deletes. Names are never written to the ledger. `investigation_id = uuid5(NAMESPACE_URL, f"dataset:{workspace_id}:{dataset_id}")`, and `idempotency_key = f"{verb}:{dataset_id}"` (rename adds the event id, so every rename is recorded).

- [x] **Step 1: Write the failing test**
```python
# test_workspace_datasets.py
def test_owner_creates_named_dataset(conn, team, fake_index):
    out = wd.create_dataset(conn.engine, fake_index, team.owner, name=" Contracts ")
    assert out["name"] == "Contracts" and out["is_default"] is False
    assert fake_index.created == [(team.id, ANY_HEX12)] and fake_index.ensured == [team.id]
    assert _verbs(conn, team.id) == ["dataset_created"] and "Contracts" not in json.dumps(
        _payloads(conn, team.id)
    )


def test_member_is_owner_required_and_ragflow_untouched(conn, team, fake_index):
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn.engine, fake_index, team.member, name="x")
    assert e.value.code == "OWNER_REQUIRED" and fake_index.created == []


def test_non_member_is_closed(conn, team, fake_index): ...  # outsider -> WORKSPACE_NOT_AVAILABLE
def test_personal_workspace_owner_is_the_user(conn, personal, fake_index): ...  # create succeeds
@pytest.mark.parametrize("name", ["General", "general", "通用"])
def test_reserved_names_conflict_without_ragflow(conn, team, fake_index, name):
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn.engine, fake_index, team.owner, name=name)
    assert e.value.details["reason"] == "reserved_name" and fake_index.created == []


def test_twenty_first_is_limit_reached(
    conn, team, fake_index
): ...  # default + 19 rows seeded -> DATASET_LIMIT_REACHED, no create
def test_limit_rechecked_under_lock(conn, team, fake_index, monkeypatch):
    _seed_named(conn, team.id, 18)  # default + 18 = 19: the pre-check passes
    fake_index.on_create = lambda: _seed_named(
        conn, team.id, 1
    )  # a concurrent insert lands before transaction 2
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn.engine, fake_index, team.owner, name="Twenty-one")
    assert e.value.code == "DATASET_LIMIT_REACHED" and fake_index.deleted == [
        (team.id, "ds-new-1", ANY_HEX12)
    ]


def test_owner_demoted_mid_create_is_refused_and_cleaned(
    conn, team, fake_index
): ...  # OWNER_REQUIRED; RAGFlow dataset deleted
def test_rename_is_postgres_only(
    conn, team, fake_index
): ...  # name changes; fake_index.calls == []
def test_delete_needs_matching_name_and_cleans_up(conn, team, fake_index):
    ds = wd.create_dataset(conn.engine, fake_index, team.owner, name="Café")["dataset_id"]
    _annotation(conn, team.id, ds, "d1")
    with pytest.raises(MemoryError) as e:
        wd.delete_dataset(conn.engine, fake_index, team.owner, ds, confirm_name="cafe")
    assert (
        e.value.code == "VALIDATION_ERROR"
        and e.value.details["fields"][0]["field"] == "confirm_name"
    )
    out = wd.delete_dataset(
        conn.engine, fake_index, team.owner, ds, confirm_name="Café"
    )  # NFD input matches
    assert out["annotations_deleted"] == 1 and sd.get_workspace_dataset(conn, team.id, ds) is None


def test_delete_default_is_conflict(
    conn, team, fake_index
): ...  # details.reason == "default_dataset", no RAGFlow call
def test_delete_foreign_id_is_not_found_without_ragflow(
    conn, team, other_team, fake_index
): ...  # details.object == "dataset"
def test_ragflow_failure_changes_nothing(
    conn, team, fake_index
): ...  # delete_named_dataset -> False: RAGFLOW_UNAVAILABLE, row and annotations kept
def test_retry_after_crash_window_completes(
    conn, team, fake_index
): ...  # RAGFlow already gone -> True -> row deleted
def test_preparing_tenant_is_503(
    conn, team, fake_index
): ...  # for_scope raises WORKSPACE_PREPARING; no row written
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_workspace_datasets.py`. Expected: `ModuleNotFoundError: No module named 'extensions.memory.workspace_datasets'`.
- [x] **Step 3: Implement.**
  - `create_dataset`:
    1. `validate_name`.
    2. Transaction 1: `workspace_role` must be `owner`, then take `pg_advisory_xact_lock(hashtextextended('am.datasets:' || :ws, 0))`. The count must be below `MAX_DATASETS_PER_WORKSPACE`, and the name must be free (`CONFLICT` with `details.dataset_id` of the holder).
    3. Outside any transaction, with `key = secrets.token_hex(6)` and `scoped = index.for_scope(ws, write=True)`: run `scoped.ensure_dataset(ws)` so the default exists first, then `scoped.create_documents_dataset(ws, key)`. A `RuntimeError` maps to `RAGFLOW_UNAVAILABLE`.
    4. Transaction 2: take the same lock, then re-check the role, the count and the name, insert the row and append `dataset_created`.
    5. If any re-check fails or the insert returns `False`, call `scoped.delete_named_dataset(ws, new_id, created_key=key)` and raise the matching code.
  - `rename_dataset`: in one transaction, require the `owner` role, `validate_name`, `rename_workspace_dataset`, and append `dataset_renamed`.
  - `delete_dataset`:
    1. Transaction A: require the `owner` role. The row comes from `get_workspace_dataset`, and only this id is ever sent to RAGFlow. A missing row is `NOT_FOUND`, and the default is `CONFLICT`. `normalize_confirm_name(confirm_name)` must equal `normalize_confirm_name(row["name"])`.
    2. `index.for_scope(ws, write=True).delete_named_dataset(ws, dataset_id)`. `False` or an exception maps to `RAGFLOW_UNAVAILABLE`, and Postgres is unchanged.
    3. Transaction B: re-check the role, run `delete_workspace_dataset`, and append `dataset_deleted`.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `$PYTEST extensions/memory/test_scope_datasets_multi.py tests/test_error_catalog.py`. Then run `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`, exit 0. `tests/test_error_catalog.py` passes the EN/ZH completeness check for the new row. `wc -l extensions/memory/workspace_datasets.py extensions/memory/error_catalog.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check** on the local stack, against a team with an active tenant:
  ```bash
  $PY - <<'PY'
  from extensions.memory.repo import MemoryRepo
  from extensions.memory.ragflow_index import RagflowIndex
  from extensions.memory.scopes import Identity
  from extensions.memory import workspace_datasets as wd
  repo = MemoryRepo.from_env(); idx = RagflowIndex.from_env(bindings=repo); owner = Identity(tenant="<team_id>", user="<owner user_id>")
  ds = wd.create_dataset(repo._engine, idx, owner, name="P11 live")["dataset_id"]
  print(len(wd.list_datasets(repo._engine, owner)))                        # default + 1 (+ any earlier)
  print(wd.delete_dataset(repo._engine, idx, owner, ds, confirm_name="P11 live")["deleted"])   # True
  PY
  psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.scope_datasets where workspace_id='<team_id>' and not is_default and purpose='documents'"   # unchanged from before
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/workspace_datasets.py extensions/memory/error_catalog.py extensions/memory/test_workspace_datasets.py && git commit -m "feat(memory): owner-only dataset create, rename and delete with a limit of 20"`

### Task P11-4: Dataset routes and verb rows
**Findings:** none   **Depends on:** P11-3, P0-8, P4-1, P4-5, P4-6, P5-2

**Files:**
- Create: `extensions/custom_services/langchain_agent/app_routes_datasets.py` (about 120 lines)
- Modify: `extensions/custom_services/langchain_agent/app.py`. The `/am/v1` router includes `app_routes_datasets.create_router(engine=..., index=..., principal=...)`, with the same factories `app_routes_teams` receives. There is no root alias.
- Modify: `extensions/memory/verbs.py`. Add four control-plane rows.
- Modify: `extensions/custom_services/langchain_agent/gateway/proxy.py`. `IDENTITY_PATH_RE` admits the dataset routes, so the Workbench can call them with `X-AM-Workbench: 1`.
- Modify tests: `extensions/custom_services/langchain_agent/test_route_table.py` (four routes), `extensions/custom_services/langchain_agent/test_live_principal.py` (the removed-member table gains the four routes), `tests/test_api_v1.py` (`V1_ROUTES`) and `tests/test_web_gateway_identity.py` (identity rows)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md`. Fill the evidence of the §9 row "Dataset routes ... and verb rows" with the test names below, and align the §5 `datasets.*` rows with the shipped status codes.
- Test: `extensions/custom_services/langchain_agent/test_datasets_api.py` (real Postgres, `TestClient(create_app())`, the recording fake index injected through `app_module.RagflowIndex`)

**Interfaces:**
- Consumes: `require_live_principal`, `require_personal_identity` and `resolve_workspace_for(identity, workspace_id)` (P0-8, P4-5); `require_owner(conn, team_id, user_id)` (P4-6); `render_error` and `add_error_handlers` (P4-2); `workspace_datasets.*` (P11-3); `Verb` (P4-1); `IDENTITY_PATH_RE` and `may_inject_identity` (P5-2).
- Produces:

| Method and path | Request | Success | Errors | x-am-credentials |
|---|---|---|---|---|
| GET /am/v1/workspaces/{workspace_id}/datasets | | 200 `{workspace_id, datasets: [{dataset_id, name, is_default}]}`, default first | 404 `WORKSPACE_NOT_AVAILABLE` | personal, pinned (its own workspace only) |
| POST /am/v1/workspaces/{workspace_id}/datasets | `{name}` | 201, `Location: /am/v1/workspaces/{workspace_id}/datasets/{dataset_id}`, `{workspace_id, dataset_id, name, is_default: false}` | 400 `VALIDATION_ERROR`; 403 `OWNER_REQUIRED`/`PINNED_KEY_NOT_ALLOWED`; 409 `CONFLICT` (`details.dataset_id` or `details.reason="reserved_name"`); 409 `DATASET_LIMIT_REACHED`; 503 `RAGFLOW_UNAVAILABLE`/`WORKSPACE_PREPARING` | personal |
| PATCH /am/v1/workspaces/{workspace_id}/datasets/{dataset_id} | `{name}` | 200 `{workspace_id, dataset_id, name, is_default}` | 404 `NOT_FOUND` (`details.object="dataset"`); 409 `CONFLICT` | personal |
| DELETE /am/v1/workspaces/{workspace_id}/datasets/{dataset_id} | `{confirm_name}` | 204 | 400 `VALIDATION_ERROR` (`fields: [{field: "confirm_name"}]`); 409 `CONFLICT` (`details.reason="default_dataset"`); 503 `RAGFLOW_UNAVAILABLE` (nothing changed) | personal |

  - `app_routes_datasets.create_router(*, engine, index, principal) -> APIRouter`. `workspace_id` accepts `"personal"`. Writes call `require_owner` for team workspaces before the domain call, and the domain re-checks under its lock.
  - Verb rows (`mcp=None`):

| id | cli_path | positionals | destructive |
|---|---|---|---|
| datasets.list | datasets list | | |
| datasets.create | datasets create | name | |
| datasets.update | datasets rename | dataset_id, name | |
| datasets.delete | datasets delete | dataset_id | yes |

  - `IDENTITY_PATH_RE` gains the alternative `workspaces(/[^/]+/datasets(/[^/]+)?)?` in place of `workspaces`.

- [x] **Step 1: Write the failing test**
```python
# test_datasets_api.py
@requires_db
def test_owner_lifecycle(team_api):
    r = team_api.owner.post(
        team_api.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "Contracts"}
    )
    assert r.status_code == 201 and r.headers["location"].endswith(
        "/datasets/" + r.json()["dataset_id"]
    )
    ds = r.json()["dataset_id"]
    names = [
        d["name"]
        for d in team_api.member.get(team_api.fmt("/am/v1/workspaces/{t}/datasets")).json()[
            "datasets"
        ]
    ]
    assert names == [None, "Contracts"]
    assert (
        team_api.owner.patch(
            team_api.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}"), json={"name": "Deals"}
        ).json()["name"]
        == "Deals"
    )
    assert (
        team_api.owner.request(
            "DELETE",
            team_api.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}"),
            json={"confirm_name": "Deals"},
        ).status_code
        == 204
    )


WRITES = [
    ("POST", "/am/v1/workspaces/{t}/datasets", {"name": "x"}),
    ("PATCH", "/am/v1/workspaces/{t}/datasets/{ds}", {"name": "y"}),
    ("DELETE", "/am/v1/workspaces/{t}/datasets/{ds}", {"confirm_name": "Named"}),
]


@requires_db
@pytest.mark.parametrize("method,path,body", WRITES)
def test_member_owner_required(team_api, method, path, body):
    r = team_api.member.request(method, team_api.fmt(path), json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "OWNER_REQUIRED"


@requires_db
@pytest.mark.parametrize(
    "method,path,body", WRITES + [("GET", "/am/v1/workspaces/{t}/datasets", None)]
)
def test_outsider_closed(team_api, method, path, body): ...  # 404 WORKSPACE_NOT_AVAILABLE
@requires_db
def test_pinned_key_reads_but_cannot_write(
    team_api,
): ...  # GET 200; POST 403 PINNED_KEY_NOT_ALLOWED
@requires_db
def test_reserved_name_and_limit(
    team_api,
): ...  # "General" -> 409 CONFLICT reserved_name; 21st -> 409 DATASET_LIMIT_REACHED
@requires_db
def test_delete_default_and_wrong_confirm(
    team_api,
): ...  # default -> 409 default_dataset; wrong name -> 400 fields confirm_name
@requires_db
def test_personal_alias(personal_api): ...  # POST /am/v1/workspaces/personal/datasets -> 201


# test_web_gateway_identity.py (rows added to the existing parametrize table)
(
    ("GET", "/am/v1/workspaces/team_a/datasets", True),
    ("DELETE", "/am/v1/workspaces/team_a/datasets/ds-n", True),
)
(
    ("GET", "/am/v1/workspaces/team_a/datasets/ds-n/documents", False),
    ("GET", "/am/v1/workspaces/team_a", False),
)
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/custom_services/langchain_agent/test_datasets_api.py extensions/custom_services/langchain_agent/test_route_table.py extensions/custom_services/langchain_agent/test_live_principal.py tests/test_web_gateway_identity.py`. Expected: 404 `NOT_FOUND {object: "route"}` for every dataset route, a route-table diff with the four new pairs, and `assert False is True` on the identity rows.
- [x] **Step 3: Implement** as tabled. Each route declares `openapi_extra={"x-am-credentials": [...]}`. Domain `MemoryError`s go through the P4-2 handlers. The 201 sets `Location`.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `$PYTEST tests/test_api_v1.py tests/test_surface_parity.py extensions/memory/test_verbs.py`. Expected: `0 failed`. The parity suite accepts the four `mcp=None` rows, and `tools/list` still has 26 names. `wc -l` on `app.py` and `app_routes_datasets.py` shows each at 500 lines or fewer.
- [x] **Step 5: Live check** (platform :8009):
  ```bash
  B=http://127.0.0.1:8009/am/v1/workspaces/<team_id>/datasets
  curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $AM_MEMBER_KEY" -H 'content-type: application/json' -d '{"name":"m"}' $B   # 403
  curl -s -H "Authorization: Bearer $AM_OWNER_KEY" -H 'content-type: application/json' -d '{"name":"P11 route"}' $B | jq -r .dataset_id   # <named_ds>
  curl -s -H "Authorization: Bearer $AM_MEMBER_KEY" $B | jq '.datasets|length'                                                         # 2 or more
  curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $AM_OUTSIDER_KEY" $B                                             # 404
  curl -s -o /dev/null -w '%{http_code}\n' -X DELETE -H "Authorization: Bearer $AM_OWNER_KEY" -H 'content-type: application/json' -d '{"confirm_name":"P11 route"}' $B/<named_ds>   # 204
  ```
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/app_routes_datasets.py extensions/custom_services/langchain_agent/app.py extensions/memory/verbs.py extensions/custom_services/langchain_agent/gateway/proxy.py extensions/custom_services/langchain_agent/test_datasets_api.py extensions/custom_services/langchain_agent/test_route_table.py extensions/custom_services/langchain_agent/test_live_principal.py tests/test_api_v1.py tests/test_web_gateway_identity.py docs/plans/2026-11-19-release-rescue/interface-contract.md && git commit -m "feat(api): /am/v1 workspace dataset routes and verb rows"`

### Task P11-5: MCP dataset_id selector, search across visible datasets, agent path, datasets[]
**Findings:** ARCH-09   **Depends on:** P11-2, P11-3, P10-7, P4-3, P4-4

**Files:**
- Modify: `extensions/memory/server_tools_documents.py` (`upload_document`, `parse_document`, `list_documents`, `search_documents`; helpers `_target_dataset`, `_locate_document`, `_search_dataset_ids`)
- Modify: `extensions/memory/server_tools_annotations.py` (`create_annotation`, `list_annotations`)
- Modify: `extensions/memory/server_tools_workspaces.py` (`list_workspaces` entries gain `datasets[]`)
- Modify: `extensions/memory/server.py`. Add `DATASET_TOOLS`; `IGNORED_ARGS` strips `dataset_id` only for tools outside it.
- Modify: `extensions/memory/repo_documents.py`. `search_corpus` takes `dataset_ids`; add `visible_dataset_ids`.
- Modify: `extensions/custom_services/langchain_agent/agent_graph.py`. The recall node passes the visible set.
- Modify: `extensions/memory/annotations.py` (`list_annotations` gains an optional `dataset_id` filter; see Deviations)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md`. Fill the evidence of the §9 `dataset_id` selector row, and in §3 change the Dataset row's wire field to "`dataset_id` (output; input selector on six tools from 0.3.0-rc2)".
- Test: `extensions/memory/test_server_schema.py` (modify), `extensions/memory/test_server_datasets.py` (create), `extensions/custom_services/langchain_agent/test_agent_graph_datasets.py` (create)

**Interfaces:**
- Consumes: `MemoryRepo.workspace_datasets` and `workspace_dataset` (P11-1); `DocumentOps.search_corpus(..., dataset_ids=...)`, `list_corpus_documents(..., dataset_id=...)` and `document_exists` (P11-2, P3-4); `for_scope` (P10-6); `AmFastMCP.call_tool` and `IGNORED_ARGS` (P4-3, P4-4); P10-7's recall node calling `repo.search_corpus(tenant, message, top_k=5)`.
- Produces:
  - `server.DATASET_TOOLS = frozenset({"upload_document", "parse_document", "list_documents", "search_documents", "create_annotation", "list_annotations"})`. `IGNORED_ARGS["*"]` becomes `{"api_key", "key_alias"}`, and `call_tool` still strips `dataset_id`, with `IGNORED_ARGUMENT`, for every tool outside `DATASET_TOOLS`.
  - Tool signatures (only the new argument shown; everything else is P4-4's):
    - `upload_document(..., dataset_id: str | None = None)`: the target dataset, or the default when omitted.
    - `parse_document(document_id, dataset_id: str | None = None, ...)` and `create_annotation(document_id, ..., dataset_id: str | None = None)`: when omitted, the document is located among the visible datasets.
    - `list_documents(offset=0, limit=30, dataset_id: str | None = None, ...)`: when omitted, the rows of every visible dataset, default first, each carrying `dataset_id`. The top-level `dataset_id` stays the default, as P5-2 reads it.
    - `search_documents(query, top_k=5, document_ids=None, dataset_id: str | None = None, ...)`: when omitted, one search over every visible dataset. Results may carry `MIXED_EMBEDDINGS`.
    - `list_annotations(document_id=None, dataset_id: str | None = None, limit=50, ...)`: when given, filters on `dataset_id`.
  - A `dataset_id` that is not a visible dataset of the selected workspace raises `MemoryError(code="NOT_FOUND", details={"object": "dataset"})` before any RAGFlow call.
  - `list_workspaces() -> {"workspaces": [{workspace_id, kind, name, role, dataset_id, is_default, ragflow_status, datasets: [{dataset_id, name, is_default}]}]}`. All rows come from one `workspace_datasets` query, `dataset_id` stays the default, and `datasets` is `[]` before the default exists.
  - `MemoryRepo.visible_dataset_ids(workspace_id: str) -> list[str]` (default first; never creates)
  - `MemoryRepo.search_corpus(tenant: str, question: str, *, top_k: int = 5, dataset_ids: list[str] | None = None, document_ids: list[str] | None = None) -> dict`
  - `annotations.list_annotations(conn, identity, *, document_id: str | None = None, dataset_id: str | None = None, limit: int = 100) -> dict`
  - Helpers in `server_tools_documents.py`:
    - `_target_dataset(deps, ident, dataset_id: str | None, *, create: bool) -> str`: an explicit id must be visible; `None` gives the default (`ensure_dataset` when `create`, else `find_dataset`).
    - `_search_dataset_ids(deps, ident, dataset_id: str | None) -> list[str]`: `[validated id]`, or `visible_dataset_ids`, or `[find_dataset]` when no row exists yet, or `[]`. Reads never create.
    - `_locate_document(deps, ident, document_id: str, dataset_id: str | None) -> str | None`: an explicit id is validated and then checked with `document_exists`. Without one, it tries the visible datasets in order: the first `True` wins, a `None` without any `True` returns `None` (degraded, no write), and all `False` raises `NOT_FOUND` with `details.object='document'`.

- [x] **Step 1: Write the failing test**
```python
# test_server_schema.py (replaces the dataset_id half of test_no_credential_args_in_schema)
def test_dataset_id_only_on_dataset_tools():
    s = _schemas()
    assert {n for n, t in s.items() if "dataset_id" in t.inputSchema["properties"]} == DATASET_TOOLS
    assert [
        n
        for n, t in s.items()
        if {"api_key", "key_alias", "tenant"} & t.inputSchema["properties"].keys()
    ] == []
    assert len(s) == 26


# test_server_datasets.py  (real Postgres; team with default ds-def and named ds-n; recording stub index)
def test_search_without_selector_covers_visible_set(tools, team):
    tools.call("search_documents", query="q", workspace_id=team.id)
    assert tools.index.searches[-1]["dataset_ids"] == ["ds-def", "ds-n"]


def test_search_with_selector_is_narrowed(tools, team): ...  # dataset_id="ds-n" -> ["ds-n"]
@pytest.mark.parametrize(
    "tool,args",
    [
        ("search_documents", {"query": "q"}),
        ("list_documents", {}),
        ("upload_document", {"filename": "a.txt", "content": "x"}),
        ("parse_document", {"document_id": "d1"}),
        ("create_annotation", {"document_id": "d1", "body": "b"}),
        ("list_annotations", {}),
    ],
)
def test_foreign_dataset_is_not_found_without_ragflow(tools, team, other_team, tool, args):
    out = tools.call(tool, dataset_id=other_team.default_ds, workspace_id=team.id, **args)
    assert (
        out["error"]["code"] == "NOT_FOUND"
        and out["error"]["details"]["object"] == "dataset"
        and tools.index.calls == []
    )


def test_memory_dataset_id_is_not_visible(tools, team): ...  # (team, 'memory') id -> NOT_FOUND
def test_search_never_creates(
    tools, fresh_team
): ...  # no binding -> results [] and no POST /datasets
def test_list_documents_spans_datasets_with_paging(
    tools, team
): ...  # 3 docs in ds-def, 2 in ds-n; offset 2, limit 2 -> [def#3, n#1]
def test_create_annotation_locates_document_in_named_dataset(tools, team):
    tools.index.exists = {("ds-def", "d9"): False, ("ds-n", "d9"): True}
    assert (
        tools.call("create_annotation", document_id="d9", body="b", workspace_id=team.id)[
            "dataset_id"
        ]
        == "ds-n"
    )


def test_list_annotations_filters_by_dataset(tools, team): ...
def test_list_workspaces_has_datasets(tools, team):
    ws = next(
        w for w in tools.call("list_workspaces")["workspaces"] if w["workspace_id"] == team.id
    )
    assert ws["dataset_id"] == "ds-def" and [d["dataset_id"] for d in ws["datasets"]] == [
        "ds-def",
        "ds-n",
    ]


def test_other_tools_still_ignore_dataset_id(tools, team):
    out = tools.call("recall_memory", dataset_id="x", workspace_id=team.id)
    assert (
        out["warnings"][0]["code"] == "IGNORED_ARGUMENT"
        and out["warnings"][0]["details"]["argument"] == "dataset_id"
    )


# test_agent_graph_datasets.py
def test_agent_recall_searches_visible_set(recording_repo, principal):
    run_graph(recording_repo, principal, "question")
    assert recording_repo.search_calls[0]["dataset_ids"] == ["ds-def", "ds-n"]
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_server_schema.py extensions/memory/test_server_datasets.py extensions/custom_services/langchain_agent/test_agent_graph_datasets.py`. Expected: the schema set is empty instead of `DATASET_TOOLS`, searches record `dataset_ids=None`, the foreign-id cases return results with an `IGNORED_ARGUMENT` warning instead of NOT_FOUND, and `KeyError: 'datasets'`.
- [x] **Step 3: Implement** as listed. `list_documents` without a selector walks the visible datasets in order, skips whole datasets by their RAGFlow `total`, and reads only the pages that overlap `[offset, offset + limit)`, so each call stays within 20 small requests plus the overlapping pages. The MCP `search_documents` keeps calling `repo.search_corpus`, so the memory-chunk filter and the fallback live only in `DocumentOps`. Descriptions of the six tools gain one sentence: "dataset_id (optional) selects one dataset from list_workspaces; omitted, all datasets of the workspace are used." Each still has 80 words or fewer.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `$PYTEST extensions/memory/test_server_membership_gate.py extensions/memory/test_server_annotations.py extensions/memory/test_server_corpus_tenants.py extensions/memory/test_verbs.py tests/test_surface_parity.py extensions/custom_services/langchain_agent tests/test_memory_web_api.py -m "not e2e"`. Expected: `0 failed`, and `tools/list` has 26 names. `wc -l extensions/memory/server*.py extensions/memory/repo_documents.py extensions/memory/annotations.py extensions/custom_services/langchain_agent/agent_graph.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check** (platform :8009, a team with a named dataset `<named_ds>` holding `o2.txt`, and `<foreign_ds>` from another team):
  ```bash
  T=http://127.0.0.1:8009/am/v1/tools; H=(-H "Authorization: Bearer $AM_MEMBER_KEY" -H 'content-type: application/json')
  curl -s "${H[@]}" -d '{"workspace_id":"<team_id>","query":"<phrase from o2.txt>"}' $T/search_documents | jq '[.results[].dataset_id]|unique'   # includes <named_ds>
  curl -s "${H[@]}" -d '{"workspace_id":"<team_id>","query":"<phrase>","dataset_id":"<foreign_ds>"}' $T/search_documents | jq -r .error.code     # NOT_FOUND
  curl -s "${H[@]}" -d '{}' $T/list_workspaces | jq '[.workspaces[]|select(.workspace_id=="<team_id>").datasets[]]|length'                   # 2 or more
  curl -s "${H[@]}" -d '{"workspace_id":"<team_id>","thread_id":"p11","message":"<question answered by o2.txt>"}' http://127.0.0.1:8009/am/v1/agent/messages | jq '[.citations[].dataset_id]|index("<named_ds>") != null'   # true
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/server_tools_documents.py extensions/memory/server_tools_annotations.py extensions/memory/server_tools_workspaces.py extensions/memory/server.py extensions/memory/repo_documents.py extensions/memory/annotations.py extensions/custom_services/langchain_agent/agent_graph.py extensions/memory/test_server_schema.py extensions/memory/test_server_datasets.py extensions/custom_services/langchain_agent/test_agent_graph_datasets.py docs/plans/2026-11-19-release-rescue/interface-contract.md && git commit -m "feat(mcp): optional dataset_id selector on six tools; search every visible dataset (ARCH-09)"`

### Task P11-6: CLI and Skill
**Findings:** none   **Depends on:** P11-4, P11-5, P4-8, P4-10, P4-11

**Files:**
- Modify: `extensions/memory/cli/tree.py`. The four `datasets` commands come from the P11-4 verb rows. The data-plane `--dataset-id` flags appear on their own from `arg_specs` once P11-5 adds the argument.
- Modify: `extensions/memory/cli/remote.py` (the dataset commands call `/am/v1/workspaces/{ws}/datasets...`) and `extensions/memory/cli/local.py` (in-process calls to `workspace_datasets` under `--as`, with `RagflowIndex.from_env(bindings=MemoryRepo(engine))`)
- Modify: `extensions/memory/cli/messages.py`. Add the keys below and `confirm_typed`.
- Modify: `extensions/claude-code-skills/agents-memory/memory_client.py`. `--dataset-id` is visible on the six `DATASET_TOOLS` verbs and stays hidden and dropped with a warning on the others (see Deviations).
- Modify: `extensions/claude-code-skills/agents-memory/SKILL.md`. The verb table is regenerated, and one sentence is added under Workflow step 0: "`list-workspaces` shows each workspace's datasets; pass `--dataset-id` to narrow documents and annotations, or omit it to cover all."
- Test: `extensions/memory/test_cli_admin.py`, `extensions/memory/test_cli_data.py`, `extensions/claude-code-skills/agents-memory/test_memory_skill.py`

**Interfaces:**
- Consumes: the P11-4 routes and verb rows; `workspace_datasets.*` and `display_name` (P11-3); `confirm`, `t`, `display_width`, `Refused` and `pick_cli_lang` (P4-10); `call_api`, `call_tool` and `http_client` (P4-8); `render_verb_table` (P4-11).
- Produces:
  - Commands:
    - `am datasets list` prints the columns Dataset, Name (default shown as `DEFAULT_DATASET_NAME[lang]`) and Default.
    - `am datasets create <name>`
    - `am datasets rename <dataset-id> <name>`
    - `am datasets delete <dataset-id>`. On a TTY it prints the impact line and asks for the dataset name. With `--yes` it reads the name from `datasets list` and sends it as `confirm_name`. On a non-TTY without `--yes` it exits 3 with `CONFIRMATION_REQUIRED`.
    - All of them use the global `--workspace`.
    - `--dataset-id` on `documents upload|parse|list|search` and `annotations add|list`.
  - `messages.confirm_typed(impact_key: str, expected: str, lang: Lang, *, yes: bool, tty: bool, **kw: str) -> None`. It prints `t(impact_key)`; `yes` returns; on a TTY it prompts `prompt.typeName` and compares with `normalize_confirm_name`; otherwise it raises `Refused`.
  - Message keys (EN / ZH):

| key | en | zh |
|---|---|---|
| impact.datasets.delete | This deletes dataset {name} and its annotations. Irreversible. | 这将删除知识库 {name} 及其批注。此操作不可撤销。 |
| prompt.typeName | Type the dataset name to confirm: | 请输入知识库名称以确认： |
| header.name / header.default | Name / Default | 名称 / 默认 |
| what.dataset | dataset | 知识库 |

- [x] **Step 1: Write the failing test**
```python
# test_cli_admin.py  (TestClient(create_app()) injected through cli.remote.http_client)
def test_datasets_create_list_rename_delete(cli, owner_profile, team):
    ds = json.loads(
        cli("--json", "--workspace", team.id, "datasets", "create", "Contracts").stdout
    )["dataset_id"]
    out = cli("--lang", "zh", "--workspace", team.id, "datasets", "list").stdout
    assert "通用" in out and "Contracts" in out
    assert cli("--workspace", team.id, "datasets", "rename", ds, "Deals").returncode == 0
    r = cli("--workspace", team.id, "datasets", "delete", ds, stdin=None, tty=False)
    assert r.returncode == 3 and "CONFIRMATION_REQUIRED" in r.stderr
    assert cli("--workspace", team.id, "--yes", "datasets", "delete", ds).returncode == 0


def test_datasets_delete_typed_name_on_tty(
    cli, owner_profile, team
): ...  # typed "Deals" -> 0; typed "x" -> 3
def test_member_create_exits_5(cli, member_profile, team): ...  # OWNER_REQUIRED -> exit 5
def test_limit_exits_7(cli, owner_profile, team_with_20): ...  # DATASET_LIMIT_REACHED -> exit 7
# test_cli_data.py
def test_documents_search_dataset_id_flag(cli_local, team):
    cli_local("--workspace", team.id, "documents", "search", "q", "--dataset-id", "ds-n")
    assert cli_local.index.searches[-1]["dataset_ids"] == ["ds-n"]


def test_dataset_id_flag_only_on_six_commands(): ...  # build_parser(): "--dataset-id" in exactly the six leaves
# test_memory_skill.py
def test_dataset_id_visible_on_six_verbs(): ...  # --help of search-documents lists --dataset-id; recall-memory does not
def test_skill_word_budget():
    assert len(SKILL.read_text().split()) <= 900
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_cli_admin.py extensions/memory/test_cli_data.py extensions/claude-code-skills/agents-memory/test_memory_skill.py -k "dataset or word_budget"`. Expected: `argument noun: invalid choice: 'datasets'` (exit 2), and the Skill help without `--dataset-id`.
- [x] **Step 3: Implement** as listed. Human output uses the P4-10 printer. `--json` output prints the v1 bodies unchanged and is not localized.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_cli.py extensions/memory/test_cli_admin.py extensions/memory/test_cli_data.py extensions/memory/test_cli_confirm.py extensions/claude-code-skills/agents-memory tests/test_surface_parity.py tests/test_docs_cli_examples.py`. Expected: `0 failed`. `wc -w extensions/claude-code-skills/agents-memory/SKILL.md` is 900 or fewer, and `wc -l extensions/memory/cli/*.py extensions/claude-code-skills/agents-memory/memory_client.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check** (api profile against :8009):
  ```bash
  AGENTS_MEMORY_API_KEY=$AM_OWNER_KEY .venv/bin/am --workspace <team_id> datasets create "P11 cli" --json | jq -r .dataset_id   # <named_ds>
  AGENTS_MEMORY_API_KEY=$AM_OWNER_KEY .venv/bin/am --lang zh --workspace <team_id> datasets list                               # 通用 row first
  AGENTS_MEMORY_API_KEY=$AM_MEMBER_KEY .venv/bin/am --workspace <team_id> documents search "<phrase>" --dataset-id <named_ds> --json | jq '.results|length'
  AGENTS_MEMORY_API_KEY=$AM_OWNER_KEY .venv/bin/am --workspace <team_id> datasets delete <named_ds> </dev/null; echo "exit=$?"  # exit=3
  AGENTS_MEMORY_API_KEY=$AM_OWNER_KEY .venv/bin/am --workspace <team_id> --yes datasets delete <named_ds>; echo "exit=$?"      # exit=0
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/cli/tree.py extensions/memory/cli/remote.py extensions/memory/cli/local.py extensions/memory/cli/messages.py extensions/claude-code-skills/agents-memory/memory_client.py extensions/claude-code-skills/agents-memory/SKILL.md extensions/claude-code-skills/agents-memory/test_memory_skill.py extensions/memory/test_cli_admin.py extensions/memory/test_cli_data.py && git commit -m "feat(cli): am datasets commands and --dataset-id; Skill passes the selector"`

### Task P11-7: Retention over every dataset
**Findings:** none   **Depends on:** P11-1, P11-2, P3-7, P3-8

**Files:**
- Modify: `extensions/memory/retention.py`. `enforce_team_retention` runs the documents half once per documents dataset of the team, and the summary gains `datasets`.
- Modify: `extensions/memory/retention_documents.py`:
  - `enforce_documents` takes `dataset_id`.
  - `sweep_annotations` is replaced by `sweep_aged_annotations` (once per run) and `sweep_orphan_annotations` (once per listed dataset).
  - `purge_archived_team` deletes and unbinds every row with the team's `workspace_id`.
- Test: `extensions/memory/test_retention_datasets.py` (real Postgres plus the `CorpusStubIndex` from `test_retention_corpus.py`, extended to answer per dataset)

**Interfaces:**
- Consumes: `list_workspace_datasets` (P11-1); `list_corpus_documents(tenant, *, dataset_id)` (P11-2); `for_scope` (P10-6); `delete_dataset`, `bound_datasets` and `unbind_dataset` (P3-2, P3-8); `RagflowTenants.on_purge` (P10-5); `team_policies.document_retention_days` (P3-6).
- Produces:
  - `retention_documents.enforce_documents(bind, index, *, team: str, dataset_id: str, actor: str | None, document_cutoff: datetime | None, run_investigation_id: str, dry_run: bool) -> dict`. The keys are P3-7's: `documents`, `corpus_purged`, `corpus_failures`, `annotations_purged` and `live_document_ids: list[str] | None`.
  - `retention_documents.sweep_aged_annotations(bind, *, team: str, cutoff: datetime, dry_run: bool) -> int`
  - `retention_documents.sweep_orphan_annotations(bind, *, team: str, dataset_id: str, live_document_ids: list[str] | None, dry_run: bool) -> int`. With `None` it returns 0 and touches nothing. Otherwise it targets `WHERE tenant=:team AND dataset_id=:dataset_id AND document_id <> ALL(:live)`.
  - `retention_documents.purge_archived_team(...)` keeps P3-8's signature. In addition, every documents row of `list_workspace_datasets(conn, [team])` (default and named) is deleted through `index.for_scope(team, write=True).delete_dataset(ds)` and unbound with `unbind_dataset(conn, row["scope_id"], "documents")`. The memory row keeps the service-key path. `on_purge(team)` runs only after every row is unbound.
  - The `enforce_team_retention` summary adds `datasets: int`. `documents`, `corpus_purged`, `corpus_failures` and `annotations_purged` are sums across datasets. The team's `document_retention_days` applies to every dataset, and there is no per-dataset override.

- [x] **Step 1: Write the failing test**
```python
# test_retention_datasets.py
def test_documents_purged_in_every_dataset(conn, team):
    _policy(conn, team, document_days=DAYS)
    idx = CorpusStubIndex(
        per_dataset={"ds-def": [_doc("d1", old=True)], "ds-n": [_doc("d2", old=True), _doc("d3")]}
    )
    s = retention.enforce_team_retention(conn, idx, team=team, actor=OWNER, dry_run=False)
    assert (s["datasets"], s["documents"], s["corpus_purged"]) == (2, 2, 2) and idx.deleted == {
        ("ds-def", "d1"),
        ("ds-n", "d2"),
    }


def test_orphan_sweep_is_per_dataset(conn, team):
    _annotation(conn, team, "ds-def", "d1")
    _annotation(conn, team, "ds-n", "d9")  # d9 listed only in ds-n
    idx = CorpusStubIndex(per_dataset={"ds-def": [_doc("d1")], "ds-n": [_doc("d9")]})
    retention.enforce_team_retention(conn, idx, team=team, actor=OWNER, dry_run=False)
    assert _annotation_docs(conn, team) == {"d1", "d9"}


def test_incomplete_listing_skips_that_datasets_sweep(
    conn, team
): ...  # ds-n complete=False: its orphan kept; ds-def orphan purged
def test_dry_run_counts_aged_annotations_once(
    conn, team
): ...  # 1 aged annotation, 2 datasets -> annotations_purged == 1
def test_deleted_named_dataset_is_skipped(
    conn, team
): ...  # listing None for ds-n -> failures 0, ds-def still processed
def test_archived_purge_deletes_and_unbinds_named_rows(conn, archived_team):
    s = retention.enforce_team_retention(conn, idx, team=archived_team, actor="ops", dry_run=False)
    assert (
        s["datasets_deleted"] == 3 and _rows_for_workspace(conn, archived_team) == 0
    )  # default, named, memory
    assert idx.on_purge_calls == [archived_team]


def test_archived_purge_keeps_rows_when_a_delete_fails(
    conn, archived_team
): ...  # ds-n delete False -> its row kept, on_purge not called
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_retention_datasets.py`. Expected: `KeyError: 'datasets'`, `ds-n` never listed (`idx.deleted == {("ds-def", "d1")}`), and a `::ds::` row left after the purge.
- [x] **Step 3: Implement.**
  - `enforce_team_retention` reads `list_workspace_datasets(conn, [team])` once, then calls `enforce_documents` and `sweep_orphan_annotations` per row, and `sweep_aged_annotations` once.
  - The memory half, the per-document annotation purge and the RAGFlow-first-then-audit order are unchanged.
  - A dry run calls no write method and appends no ledger row.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `$PYTEST extensions/memory/test_retention.py extensions/memory/test_retention_corpus.py extensions/memory/test_retention_job.py extensions/memory/test_team_lifecycle.py extensions/memory/test_ragflow_tenants.py`. Then run `AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh`. Expected: `0 failed`, exit 0. `wc -l extensions/memory/retention*.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check** (team with a policy, `document_retention_days` set, and one named dataset):
  ```bash
  $PY -m extensions.memory.cli --profile local --as ops teams retention run <team_id> --dry-run --json \
    | jq '{dry_run, datasets, documents, annotations_purged, failures}'     # dry_run true, datasets 2, failures 0
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/retention.py extensions/memory/retention_documents.py extensions/memory/test_retention_datasets.py && git commit -m "fix(retention): enforce and purge every dataset of a workspace; per-dataset orphan sweep"`

### Task P11-8: Gateway: dataset names and opening named datasets
**Findings:** none   **Depends on:** P11-4, P10-12

**Files:**
- Modify: `extensions/custom_services/langchain_agent/gateway/datasets.py`. Add `dataset_names` and `rewrite_dataset_names`.
- Modify: `extensions/custom_services/langchain_agent/gateway/proxy.py`. Rewrite the names on `GET /api/v1/datasets` and `GET /api/v1/datasets/{id}` responses.
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py`. `PUT /workbench/session` accepts an optional `dataset_id`.
- Modify: `docs/architecture/ragflow-workspace-route-audit.md`. Add rows for the name rewrite and the session `dataset_id`, and restate that native `POST /datasets` and `DELETE /datasets*` stay 403 `ROUTE_NOT_ALLOWED`.
- Test: `tests/test_gateway_datasets.py` (the `entered` fixture in native mode: the recording `MockTransport` answers the tenant-token RAGFlow calls and the platform `/am/v1` calls)

**Interfaces:**
- Consumes: `GET /am/v1/workspaces/{workspace_id}/datasets` (P11-4), called with `credential_for(...)` (P5-2); `error_catalog.DEFAULT_DATASET_NAME` (P11-3); the `am_ui_language` cookie (P0-3); P10-8 native forwarding and the P10-12 `datasets.py`, which keeps only the P0-4 PUT strip.
- Produces:
  - `async def dataset_names(state, request, session: WorkspaceSession) -> dict[str, str | None]`, which maps `dataset_id` to its Postgres name for the session's workspace. It is fetched once per rewritten response, never cached, and a platform error fails closed with 503 in RAGFlow's shape.
  - `def rewrite_dataset_names(payload: dict, names: dict[str, str | None], lang: Lang) -> dict`. For each dataset object in `data` (list or single) whose `id` is in `names`, it sets `name` to the Postgres name, or to `DEFAULT_DATASET_NAME[lang]` for the default. Unknown ids are unchanged.
  - `PUT /workbench/session` body `{workspace_id?, dataset_id?, refresh_token?}`. With `dataset_id`, the dataset preparation call becomes `list_documents {workspace_id, dataset_id, limit: 1}`, so an id outside the visible set returns 404 `NOT_FOUND` (`details.object="dataset"`). The 200 response and the stored session carry the opened `dataset_id`, which is where the Workbench redirects.

- [x] **Step 1: Write the failing test**
```python
# tests/test_gateway_datasets.py
def test_list_shows_postgres_names(entered):
    entered.platform.datasets = [
        {"dataset_id": "ds-a", "name": None, "is_default": True},
        {"dataset_id": "ds-a2", "name": "Contracts", "is_default": False},
    ]
    entered.upstream.reply(
        "GET",
        "/api/v1/datasets",
        {
            "code": 0,
            "data": [
                {"id": "ds-a", "name": "agent-memory::team_a"},
                {"id": "ds-a2", "name": "agent-memory::team_a::ds::0123456789ab"},
            ],
        },
    )
    assert [d["name"] for d in entered.client.get("/api/v1/datasets").json()["data"]] == [
        "General",
        "Contracts",
    ]
    entered.client.cookies.set("am_ui_language", "zh")
    assert entered.client.get("/api/v1/datasets").json()["data"][0]["name"] == "通用"


def test_detail_shows_postgres_name(
    entered,
): ...  # GET /api/v1/datasets/ds-a2 -> data.name == "Contracts"
def test_unknown_id_name_untouched(entered): ...
def test_open_named_dataset(entered):
    r = entered.client.put(
        "/workbench/session",
        json={"workspace_id": "team_a", "dataset_id": "ds-a2"},
        headers=SAME_ORIGIN_WB,
    )
    assert r.status_code == 200 and r.json()["dataset_id"] == "ds-a2"
    assert entered.client.get("/api/v1/datasets/ds-a2/documents").status_code == 200


def test_open_foreign_dataset_is_404(
    entered,
): ...  # dataset_id "ds-b" -> 404, error.code NOT_FOUND, details.object "dataset"
@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets"),
        ("DELETE", "/api/v1/datasets/ds-a2"),
        ("DELETE", "/api/v1/datasets/ds-a2/"),
    ],
)
def test_create_and_delete_stay_denied(entered, method, path):
    r = entered.client.request(method, path, json={"ids": ["ds-a2"]}, headers=SAME_ORIGIN)
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
        and entered.upstream.calls == []
    )


def test_put_named_dataset_strips_name(entered): ...  # forwarded body lacks "name" and "permission"
def test_removed_member_denied_on_first_request(
    entered,
): ...  # 403 OUTSIDE_WORKSPACE, then 401 NO_SESSION
def test_platform_error_fails_closed(
    entered,
): ...  # /am/v1/.../datasets 500 -> 503 in {code, message, data} shape
```
- [x] **Step 2: Run it to verify it fails.** Run `AGENTS_MEMORY_REQUIRE_DB=1 AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> $PY -m pytest -q tests/test_gateway_datasets.py`. Expected: the opaque `agent-memory::...` names come back, and the PUT with `dataset_id` returns 400 `VALIDATION_ERROR` for an unknown field. The denial cases already pass, because P10-8 added them; they pin the rule for this phase.
- [x] **Step 3: Implement** as listed. The rewrite runs only on 200 responses with code 0. The deny rows stay in `policy.RULES` unchanged.
- [x] **Step 4: Run to verify it passes.** Run the Step 2 command plus `tests/test_gateway_native.py tests/test_gateway_native_inventory.py tests/test_gateway_scopes.py tests/test_web_gateway_sessions.py tests/test_web_gateway_identity.py tests/test_gateway_no_service_key.py`. Expected: `0 failed`. `wc -l extensions/custom_services/langchain_agent/gateway/*.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check** (gateway :18081, owner signed in by key, team with `<named_ds>` named "P11 gw"):
  ```bash
  G=http://127.0.0.1:18081; H=(-H 'content-type: application/json' -H 'Origin: http://127.0.0.1:18081' -H 'X-AM-Workbench: 1')
  curl -s -c /tmp/am.jar "${H[@]}" -H "Authorization: Bearer $AM_MEMBER_KEY" -X PUT -d '{"workspace_id":"<team_id>","dataset_id":"<named_ds>"}' $G/workbench/session | jq -r .dataset_id   # <named_ds>
  curl -s -b /tmp/am.jar $G/api/v1/datasets | jq -r '[.data[].name]|sort|join(",")'                                    # General,P11 gw
  curl -s -b /tmp/am.jar -o /dev/null -w '%{http_code}\n' "${H[@]}" -X DELETE $G/api/v1/datasets/<named_ds>              # 403
  curl -s -b /tmp/am.jar -o /dev/null -w '%{http_code}\n' "${H[@]}" -X POST -d '{"name":"x"}' $G/api/v1/datasets         # 403
  ```
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/gateway/datasets.py extensions/custom_services/langchain_agent/gateway/proxy.py extensions/custom_services/langchain_agent/gateway/app.py docs/architecture/ragflow-workspace-route-audit.md tests/test_gateway_datasets.py && git commit -m "feat(gateway): Postgres dataset names in RAGFlow; open any visible dataset"`

### Task P11-9: Workbench datasets dialog and dataset selection
**Findings:** none   **Depends on:** P11-4, P11-5, P5-3, P5-4, P5-5

**Files:**
- Create: `extensions/memory/web/screens/datasets.js`, a dialog module with no hash route, imported by `screens/workspaces.js`
- Modify: `extensions/memory/web/screens/workspaces.js`. Each card shows the dataset count and a "Datasets…" button that opens the dialog. Open still opens the default dataset.
- Modify: `extensions/memory/web/screens/annotations.js`. Add a dataset `<select>` ("All datasets" first, then each dataset by display name). `list_documents`, `list_annotations` and `create_annotation` pass the selected `dataset_id`; "All datasets" omits it.
- Modify: `extensions/memory/web/locales/en.json` and `locales/zh.json` (keys below)
- Modify: `extensions/memory/web_api.py`. `WORKBENCH_ASSETS` gains `screens/datasets.js`.
- Test: `tests/test_memory_web_api.py` (asset served; `node --check`), `tests/test_memory_web_i18n.py` (key parity; the default label equals `error_catalog.DEFAULT_DATASET_NAME`), `tests/ui/test_workbench_datasets.py` (Python Playwright, marker `e2e`, the `AM_UI_*` fixtures)

**Interfaces:**
- Consumes: `GET`, `POST`, `PATCH` and `DELETE /am/v1/workspaces/{id}/datasets...` (P11-4), sent with `X-AM-Workbench: 1`; `PUT /workbench/session {workspace_id, dataset_id}` (P11-8 behavior, already accepted by P5-2's handler once P11-8 lands; in this task's tests the default `dataset_id` path is used); `list_workspaces[].datasets[]` (P11-5); P5-3 `api`, `t`, `ui.confirmDialog`, `ui.table`, `ui.toast`; P5-4 `seeded_team` and `ui_page`; P5-5 `seeded_document`.
- Produces:
  - `screens/datasets.js` exports `async function openDatasetsDialog(workspace, role)` and `function displayName(dataset)`, which returns `dataset.name ?? t('datasets.default')`.
  - Behavior:
    - The dialog lists datasets in server order. Each row has Open, which sends PUT `{workspace_id, dataset_id}` and then `location.assign('/dataset/files/' + dataset_id)`.
    - Owners also get Create dataset (a name field), Rename on every row, and Delete dataset… on named rows. Delete opens a `<dialog>` with focus on Cancel and a name field, and the confirm button stays disabled until the typed value matches.
    - Members see the list and Open only.
    - Errors render the catalog `message` or `message_zh` inline (`role=alert`).
    - In gateway-absent mode, Open is hidden, as on the cards.
  - Locale keys (EN / ZH):

| Key | EN | ZH |
|---|---|---|
| `datasets.title` / `datasets.button` / `datasets.count` | Datasets / Datasets… / {n} datasets | 知识库 / 知识库… / {n} 个知识库 |
| `datasets.default` | General | 通用 |
| `datasets.create` / `datasets.name` | Create dataset / Name | 新建知识库 / 名称 |
| `datasets.rename` | Rename | 重命名 |
| `datasets.delete` / `datasets.deleteTitle` / `datasets.deleteBody` / `datasets.deleteType` | Delete dataset… / Delete {name}? / Irreversible. Its documents and annotations are deleted. / Type the dataset name to confirm | 删除知识库… / 删除 {name}？ / 不可撤销。其文档和批注将被删除。 / 输入知识库名称以确认 |
| `annotations.dataset` / `annotations.allDatasets` | Dataset / All datasets | 知识库 / 全部知识库 |

- [x] **Step 1: Write the failing test**
```python
# tests/test_memory_web_i18n.py
def test_dataset_keys_in_both_locales():
    for k in [
        "datasets.title",
        "datasets.default",
        "datasets.create",
        "datasets.rename",
        "datasets.delete",
        "datasets.deleteType",
        "annotations.dataset",
        "annotations.allDatasets",
    ]:
        assert k in _d("en") and k in _d("zh"), k  # P5-3 loader
    assert (_d("en")["datasets.default"], _d("zh")["datasets.default"]) == (
        DEFAULT_DATASET_NAME["en"],
        DEFAULT_DATASET_NAME["zh"],
    )


# tests/test_memory_web_api.py
def test_datasets_screen_is_served(client):
    assert client.get("/workbench/screens/datasets.js").status_code == 200


# tests/ui/test_workbench_datasets.py
@pytest.mark.e2e
@pytest.mark.parametrize("lang", ["en", "zh"])
def test_owner_creates_renames_opens_and_deletes(ui_page, seeded_team, owner_key, lang):
    page = ui_page(lang, "light", owner_key)
    page.goto("#/workspaces")
    page.get_by_role("button", name=LOCALE[lang]["datasets.button"]).first.click()
    page.get_by_role("button", name=LOCALE[lang]["datasets.create"]).click()
    page.get_by_label(LOCALE[lang]["datasets.name"]).fill("Contracts")
    ...  # row "Contracts" appears; Rename -> "Deals"
    page.get_by_role("button", name=LOCALE[lang]["datasets.delete"]).click()
    confirm = page.get_by_role("dialog").get_by_role("button", name=LOCALE[lang]["datasets.delete"])
    assert confirm.is_disabled()
    page.get_by_label(LOCALE[lang]["datasets.deleteType"]).fill("Deals")
    confirm.click()


@pytest.mark.e2e
def test_member_sees_list_without_write_buttons(ui_page, seeded_team, member_key): ...
@pytest.mark.e2e
def test_reserved_name_shows_catalog_conflict(
    ui_page, seeded_team, owner_key
): ...  # "General" -> alert with CONFLICT message
@pytest.mark.e2e
def test_open_named_dataset_lands_on_its_files(
    ui_page, seeded_team, owner_key
): ...  # URL ends /dataset/files/<named id>
@pytest.mark.e2e
def test_annotations_dataset_select_filters(ui_page, seeded_team, seeded_document, owner_key): ...
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_memory_web_api.py tests/test_memory_web_i18n.py -k "dataset"`. Expected: a 404 for `screens/datasets.js` and `AssertionError: datasets.title`.
- [x] **Step 3: Implement** as listed. Every string comes from the locale files, and no raw id or JSON is shown. The background refresh keeps P5-4's focus guard, so it never re-renders while the dialog is open.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_memory_web_api.py tests/test_memory_web_i18n.py`, then `for f in $(git ls-files 'extensions/memory/web/*.js' 'extensions/memory/web/screens/*.js'); do node --check $f || exit 1; done`. Expected: `0 failed`, exit 0. `wc -l extensions/memory/web/screens/*.js extensions/memory/web_api.py` shows each file at 500 lines or fewer.
- [x] **Step 5: Live check.** Run `AM_UI_E2E=1 $PYTEST -m e2e tests/ui/test_workbench_datasets.py` against :18081 (P11-8 must already be committed for the named-dataset Open case). Expected: all passed in EN and ZH. The PNGs land under `AM_UI_SHOT_DIR`.
- [x] **Step 6: Commit.** `git add extensions/memory/web/screens/datasets.js extensions/memory/web/screens/workspaces.js extensions/memory/web/screens/annotations.js extensions/memory/web/locales/en.json extensions/memory/web/locales/zh.json extensions/memory/web_api.py tests/test_memory_web_api.py tests/test_memory_web_i18n.py tests/ui/test_workbench_datasets.py && git commit -m "feat(ui): datasets dialog and annotations dataset select"`

### Task P11-10: Datasets scenario, docs and 0.3.0-rc2
**Findings:** none   **Depends on:** P11-5, P11-6, P11-7, P11-8, P11-9, P10-11

**Files:**
- Create: `scripts/acceptance/scenarios/datasets.py`
- Modify: `scripts/acceptance/cleanup.py`. Registry entries of kind `dataset` and `dataset_row` are removed through the owner DSN after the persona tenants retire (P10-11). The residue count adds `scope_datasets` rows whose `workspace_id` is a registry workspace.
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md`. Fill the evidence of the §9 rows "`DATASET_LIMIT_REACHED` code and `MIXED_EMBEDDINGS` warning" and "Migrations 0016-0019" (the 0017 part).
- Modify: `docs/usage/workspaces-and-annotations.md`. Add a "Datasets" section: the default and named datasets, owner-only create, rename and delete, the limit of 20, names stored only in agents-memory, `--dataset-id` and the `dataset_id` selector, search across all datasets, and the Annotations dataset select.
- Modify: `docs/usage/upgrading-to-0.3.md`. Add the rc2 section: the 0017 pre-flight query, the deploy order (migrate, platform, gateway, Workbench assets), the rollback order from P11-1, and the dataset rules of owner decision 15.
- Modify: `docs/architecture/component-status.md`. The dataset binding row becomes "one default plus up to 20 named document datasets per workspace (0.3.0-rc2)", citing the changelog.
- Create: `docs/changelogs/<tag-date>-workspace-datasets-0.3.0-rc2.md`, the phase changelog
- Modify: `docs/changelogs/README.md` (index row), `docs/plans/2026-11-17-github-refresh.md` (a `### 0.3.0-rc2` gate block), `pyproject.toml` (`version = "0.3.0rc2"`) and `uv.lock` (`uv lock`)

**Interfaces:**
- Consumes: the P8-1 and P8-3 kit (the scenario entry point that `scenarios/documents.py` implements, the write-ahead registry, the `personas` owner, member and outsider, and the `surfaces` clients for `/am/v1`, remote MCP, the CLI and the gateway); the P10-11 tenant cleanup; the P11-4 routes and P11-5 tools.
- Produces: the acceptance scenario `datasets`, listed by `run.sh --dry-run` and required under `--require all`. Evidence holds HTTP codes, counts and run ids only. Each step writes its registry entry before the create:
  1. The owner creates "Acceptance B" over `/am/v1` → 201, and the member uploads and parses one document into it over remote MCP with `dataset_id`.
  2. The member's `search_documents` without a selector returns hits whose `dataset_id` set covers both datasets; with `dataset_id` = "Acceptance B" every hit has that id.
  3. The member passes the outsider workspace's default `dataset_id` → `NOT_FOUND` with `details.object='dataset'`.
  4. The owner DSN seeds `::ds::` rows up to 20 (registry kind `dataset_row`, never RAGFlow), then `POST` → 409 `DATASET_LIMIT_REACHED`.
  5. The member's `DELETE` through the gateway → 403 `ROUTE_NOT_ALLOWED`. The owner's `/am/v1` `DELETE` with `confirm_name` → 204. The dataset's annotations are 0, and a gateway `GET /api/v1/datasets/<id>` returns a non-zero code.

- [x] **Step 1: Write the failing test**
```bash
bash scripts/acceptance/run.sh --dry-run | grep -c '^datasets'                                   # 1
grep -c '^### 0\.3\.0-rc2' docs/plans/2026-11-17-github-refresh.md                            # 1
.venv/bin/am --version | grep -cE '^am 0\.3\.0rc2 '                                             # 1
grep -c '0017_workspace_datasets' docs/usage/upgrading-to-0.3.md                                # >= 1
```
- [x] **Step 2: Run it to verify it fails.** Each command prints `0`. The dry run lists 9 scenarios with no `datasets`, and the version is `0.3.0rc1`.
- [x] **Step 3: Implement** the scenario, the cleanup and the docs as listed. The changelog lists P11-1 to P11-10, the 0017 deploy and rollback order, owner decision 15, and both acceptance run ids. The gate block has these checkboxes:
  - [ ] the full `bash scripts/gate_local.sh` summary block (mode full, dirty=no, result PASS) for the exact commit
  - [ ] the phase exit checks 1 to 8 are recorded with redacted output
  - [ ] two consecutive `run.sh --fleet up --require all` passes with residue 0, with both run ids
  - [ ] `git diff --name-only v0.3.0-rc1 -- ragflow/` is empty
  - [ ] the upgrade notes are reviewed
  - [ ] owner approval (name, date)
- [x] **Step 4: Run to verify it passes.** Rerun the Step 1 commands; each prints its expected value. Then run `ruff check . && $PYTEST -m "not e2e" && AGENTS_MEMORY_REQUIRE_DB=1 bash scripts/ci/run_memory_gates.sh`. Expected: clean, `0 failed`, exit 0.
- [ ] **Step 5: Live check.**
  ```bash
  bash scripts/acceptance/run.sh --fleet up --require all   # 10/10 PASS, residue 0; note run id 1
  bash scripts/acceptance/run.sh --fleet up --require all   # 10/10 PASS, residue 0; note run id 2
  docker ps --format '{{.Names}}' | grep -c '^test_'          # 0
  ```
  After the gate block is ticked, the owner creates the annotated tag `v0.3.0-rc2` on that commit.
- [x] **Step 6: Commit.** `git add scripts/acceptance/scenarios/datasets.py scripts/acceptance/cleanup.py docs/plans/2026-11-19-release-rescue/interface-contract.md docs/usage/workspaces-and-annotations.md docs/usage/upgrading-to-0.3.md docs/architecture/component-status.md docs/changelogs docs/plans/2026-11-17-github-refresh.md pyproject.toml uv.lock && git commit -m "release: 0.3.0-rc2 several datasets per workspace"`

## Phase exit

Exit run 2026-11-21 on the main QA database (owner decision 23: no 0.3.0-rc2 version, tag,
two-pass acceptance or gate block; those belong to the 0.3.0 release, so P11-10 Step 5 and the
first box below stay open). Exit items 1, 2, 4, 5, 7 and 8 pass; item 3 (full suite and memory
gates) is not met because of row-level-security test debt outside the Phase 11 files. Evidence,
fixes and open items: [`../../changelogs/2026-11-20-rescue-p11.md`](../../changelogs/2026-11-20-rescue-p11.md).

- [ ] Exit check items 1-9 above pass on the execution branch, and their output (secrets redacted) is pasted into `docs/changelogs/<tag-date>-workspace-datasets-0.3.0-rc2.md`.
- [x] `.venv/bin/ruff check .` prints `All checks passed!`.
- [x] `tests/test_migrate_packaging.py` passes: 0011-0017 are contiguous and each ships its rollback file.
- [x] Contract §9 rows for P11-2, P11-3, P11-4, P11-5 and the 0017 migration carry their evidence.
- [x] `docs/architecture/component-status.md`, `docs/usage/README.md` (if a section heading changed) and `docs/changelogs/README.md` are updated, and `docs/plans/README.md` marks Phase 11 done.
- [x] The tracker step for P11 is `done`, with one line appended to `2026-11-19-release-rescue.track.history.jsonl`.

## Deviations from skeleton
1. **`DEFAULT_DATASET_NAME` and name validation live in P11-3, not P11-1.** The alignment says `scope_datasets` and `workspace_datasets` import the label from `error_catalog.py`. `scope_datasets` stays SQL-only and never renders or validates a name, so only `workspace_datasets` (validation), the gateway (P11-8) and the CLI (P11-6) import it. P11-1 does not touch `error_catalog.py`, and O2-1's reserved-name test moves to `test_workspace_datasets.py`.
2. **P11-1 also edits `tests/test_migrate_packaging.py`.** At `0e8de3a` it holds an explicit `EXPECTED_MIGRATIONS` list, and the P3-2 edit added a rollback-file assertion. Without the edit, the 0017 file breaks the suite.
3. **The named-dataset key is 12 hex characters** (`secrets.token_hex(6)`), the same key that appears in the opaque RAGFlow name. Generating it before the RAGFlow call lets a lost create response be found by exact name (O2 R-6) and keeps `scope_id` well under P3-2's 300-character limit. The CHECK pins `^[0-9a-f]{12}$` instead of O2's broader `[A-Za-z0-9_-]{1,64}`.
4. **`delete_named_dataset` is a new method next to P3-2's `delete_dataset`.** The purge path (P3-8, P11-7) deletes ids read from rows and keeps `delete_dataset`. The owner path gets the guarded method, which refuses an empty, list-valued, default or unbound id before any HTTP call; this is O2 I-6 restated for the workspace token. "lacks permission" counts as already gone only because the token is the workspace's own and the id came from its row (O2 F-6 and the O1 caveat).
5. **`list_documents` and `list_annotations` without `dataset_id` cover every visible dataset.** O2 used the default for listings, but contract §9 (the P11-5 row) says "omitted, list and search cover every visible dataset". `parse_document` and `create_annotation` without `dataset_id` locate the document among the visible datasets. This keeps the P9 viewer panel, which sends no `dataset_id`, working for documents in named datasets with no vendored change, so exit check 8 holds.
6. **P11-5 also edits `extensions/memory/annotations.py`.** `list_annotations(..., dataset_id=None)` is the domain filter behind the tool argument. Without it the selector would need a second query in the tool layer.
7. **The CLI flag is `--dataset-id`, not `--dataset`.** Contract §6 says "Flag names are MCP argument names in kebab-case", and P4-8 derives data-plane flags from `arg_specs`, so the flag appears with no CLI code once P11-5 adds the argument.
8. **P11-6 also edits `memory_client.py`.** P4-11 hides `--dataset-id` on every Skill verb and drops it with a warning. Without the edit the Skill cannot pass the selector on the six verbs, and its parser would carry both a hidden flag and a generated one.
9. **No `Idempotency-Key` on `POST .../datasets`.** The per-workspace unique name already makes a retry safe: it returns 409 `CONFLICT` with `details.dataset_id` of the dataset the first attempt created, and no second RAGFlow dataset survives (the transaction-2 re-check deletes it). This is recorded in the §9 dataset-routes row.
10. **`sweep_annotations` is split into `sweep_aged_annotations` and `sweep_orphan_annotations` (P11-7).** The P3-7 edit gave one function a `dataset_id`. Calling it once per dataset would repeat the team-wide age sweep, which over-counts `annotations_purged` in a dry run. The age sweep now runs once per run, and the orphan sweep once per listed dataset.
11. **The gateway reads dataset names from `GET /am/v1/workspaces/{id}/datasets` (P11-4), not from `list_workspaces[].datasets[]`.** P11-8's skeleton dependencies are P11-4 and P10-12, not P11-5, and the route also validates the session's `dataset_id` against Postgres on every PUT.
12. **No per-dataset retention, no `type=filter` handling, no chat allowlist union and no old-platform fallback.** These O2 pieces belonged to the shared-tenant gateway or to the dropped retention override (owner decision 15; alignments "O2 shared-tenant gateway work" and "Per-dataset retention override"). In native mode `GET /datasets?type=filter` counts only the workspace tenant's datasets.
13. **The acceptance limit step seeds Postgres rows instead of creating 19 RAGFlow datasets.** The limit is a Postgres count, so 18 seeded `dataset_row` registry rows through the owner DSN prove the 409 on the live route without 18 real dataset creations. P11-3's unit test covers the re-check under the lock.
