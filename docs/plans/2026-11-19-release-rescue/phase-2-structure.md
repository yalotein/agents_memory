# Phase 2: Structure before rewrites

**Release:** none (internal; ships inside 0.1.3)

**Goal:** Split `server.py`, `repo.py`, `cli.py`, `rate_limit.py` and `tracing.py` as pure moves, and collapse the membership check to one implementation. Both land before Phases 3 and 4 change the behavior of these files.

**Why this order:** The 500-line rule forces a split on the first substantive edit to these files. Splitting them first, with no behavior change, keeps the Phase 3 and Phase 4 domain and interface diffs small, easy to review, and free of merge conflicts.

**Depends on phases:** Phase 0 (P0-7 moved the mint route into `app_routes_keys.py`; P0-8 imports `KeyResolver` from `extensions.memory.server`). Phase 1 (P1-2 `AGENTS_MEMORY_REQUIRE_DB`; P1-3 split `test_server.py` and added the DB suites these moves must keep green; P1-5 deleted `unified_cache.py` and moved the rate-limit tests out of `test_cache_config.py`).

**Conventions used below**
- `$PY` is `.venv/bin/python`, run from the root of the execution worktree. That worktree is cut from `0e8de3a` plus Phases 0 and 1. Never run these in `/Users/frankji/Projects/Yalotein/am-release`.
- `DBENV` is `AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1`. `<qa dsn>` is the loopback QA Postgres (checked with a DSN `SELECT 1`), and its database name contains `qa` or `test`.
- Line numbers are from `0e8de3a`. P0-1 ruff edits can shift `server.py` by a few lines, so move code **by symbol name** and use the ranges as a guide only.
- **Pure-move rules (every task):**
  - Moved code is byte-identical except for import lines and the explicit edits each task names.
  - Every moved module keeps the original logger name, for example `logging.getLogger("extensions.memory.repo")`. This keeps caplog filters and log routing unchanged.
  - The old module re-exports every name another module or test imports from it.
  - A test patch is retargeted to the module whose global the caller reads.

**Baseline (capture once, on the commit that opens Phase 2, before any P2 edit):**
```bash
mkdir -p /tmp/p2
$PY -m pytest --collect-only -q -p no:cacheprovider | grep '::' | sort > /tmp/p2/ids-before.txt
$PY - <<'PY' > /tmp/p2/tools-before.json
import asyncio, json
from extensions.memory.server import build_server
tools = asyncio.run(build_server(repo=object()).list_tools())
print(json.dumps([t.model_dump(mode="json") for t in tools], sort_keys=True, indent=1))
PY
$PY - <<'PY' > /tmp/p2/cli-help-before.txt
import argparse
from extensions.memory.cli import _parser
def walk(p, name):
    print(f"== {name}"); print(p.format_help())
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            for n, c in a.choices.items(): walk(c, f"{name} {n}")
walk(_parser(), "am")
PY
.venv/bin/am --help > /tmp/p2/am-help-before.txt
```

**Exit check:**
```bash
# 1. size
wc -l extensions/memory/server*.py extensions/memory/repo*.py extensions/memory/cli/*.py \
  extensions/custom_services/langchain_agent/{rate_limit,rate_limit_buckets,circuit_breaker,tracing,tracing_models}.py \
  | awk '$2!="total" && $1>500' 
# expected: no output

# 2. collected node ids
$PY -m pytest --collect-only -q -p no:cacheprovider | grep '::' | sort > /tmp/p2/ids-after.txt
diff /tmp/p2/ids-before.txt /tmp/p2/ids-after.txt
# expected: only '>' lines for the new size/invariant tests named in P2-1..P2-4,
# and '<' lines for the 3 deleted @traced tests in tests/test_tracing_leak.py

# 3. gates
env $DBENV $PY -m pytest -q -p no:cacheprovider -m "not e2e"
bash scripts/ci/run_memory_gates.sh      # with SUPERUSER_DSN, AGENTS_MEMORY_MIGRATE_DSN, AGENTS_MEMORY_DSN, AM_MIGRATE_PW, AM_APP_PW exported
# expected: "0 failed" in both, no "skipped" line for extensions/memory DB files

# 4. MCP surface
$PY -c 'import asyncio;from extensions.memory.server import build_server,TOOL_ORDER;print([t.name for t in asyncio.run(build_server(repo=object()).list_tools())]==list(TOOL_ORDER))'
# expected: True
# (and re-running the tools-before.json dump into /tmp/p2/tools-after.json: diff is empty)

# 5. CLI surface
diff <(.venv/bin/am --help) /tmp/p2/am-help-before.txt          # expected: empty
$PY -m extensions.memory.cli --help > /dev/null; echo $?        # expected: 0
# (re-running the cli-help dump into /tmp/p2/cli-help-after.txt: diff is empty)

# 6. live: QA DB, one personal key
export AGENTS_MEMORY_DSN=<qa app dsn>
export AGENTS_MEMORY_API_KEY="$(.venv/bin/am keys mint --local --identity qa-p2-smoke --json | jq -r .api_key)"
$PY scripts/ci/smoke_live_stdio.py
# expected: exit 0; SESSION 1 tools/list equals EXPECTED_TOOL_ORDER (29 names);
# SESSION 2 recall returns the memory written in SESSION 1
```

## Tasks

### Task P2-1: Split server.py into auth core and tool-family registrars; one membership check

**Findings:** ARCH-10, ARCH-06   **Depends on:** P1-3, P0-8

**Files:**
- Create: `extensions/memory/server_auth.py`. It holds the following, moved from `server.py`:
  - `API_KEY_ENV`, from :107
  - `KeyResolver`, from :120-237
  - `_internal_envelope`, from :240
  - `_presented_key`, from :248
  - `_guard`, from :276
  - `_scope`, from :316
  - `_ns_scope`, from :334
  - `_RESERVED_TAG_KEYS` and `_sanitize_tags`, from :344-361
  - `_index_purge_result`, from :364-411. It moves here because `redact_quote` and `forget` both use it.

  New in the file: `KeyResolverProtocol` and `ToolDeps`.
- Create: `extensions/memory/server_tools_investigations.py`. It holds the 9 tools from `start_investigation` to `list_investigations` (:589-967).
- Create: `extensions/memory/server_tools_memory.py`. It holds the 6 tools from `remember` to `search_memory` (:968-1197).
- Create: `extensions/memory/server_tools_documents.py`. It holds:
  - the helpers `_corpus_gate`, `_corpus_bound_dataset`, `_corpus_dataset_unavailable` and `_decode_file_content` (:412-485)
  - the 4 tools from `corpus_upload` to `search_corpus` (:1198-1425)
- Create: `extensions/memory/server_tools_annotations.py`. It holds the 3 tools from `create_annotation` to `delete_annotation` (:1426-1549).
- Create: `extensions/memory/server_tools_workspaces.py`. It holds 7 tools (:1550-1731): `list_my_teams`, `list_accessible_workspaces`, `index_projection_stats` and the 4 prompt-template tools.
- Modify: `extensions/memory/server.py`. It keeps:
  - the module docstring
  - `SCHEMA` and `logger`
  - `_dispose_server_resources` (:486-511)
  - `TOOL_ORDER` (:514-544)
  - `build_server` (:545-588, plus the `return mcp`)
  - `main` (:1732-1747)
  - `__all__`

  It re-exports `KeyResolver`, `KeyResolverProtocol`, `_guard`, `_ns_scope` and `API_KEY_ENV`. It also keeps `from .envelope import auth_envelope as _auth_envelope  # noqa: F401`, which `test_envelope.py:61` pins.
- Modify: `extensions/memory/teams.py:530-552`. Docstring only: name the two callers, `KeyResolver._assert_membership` and the `/provision-key` team mint.
- Modify: `extensions/custom_services/langchain_agent/app_routes_keys.py`. Delete `_TeamScopeUnavailable` and `_assert_team_membership`, which P0-7 moved there from `app.py:443-471`. The mint calls `teams.assert_membership(conn, team=team, user_id=sub)` instead.
- Modify: `docs/issues/2026-10-03-modularity-target-structures.md`. Mark the server row done, listing the new files and their line counts.
- Test: `extensions/memory/test_server.py`, `extensions/memory/test_server_index_stats.py`

**Interfaces:**
- Consumes:
  - `teams.assert_membership(conn: sa.Connection, *, team: str, user_id: str) -> None`. It raises `MemoryError(code=NOT_FOUND, "no memory scope for this identity")`.
  - From P0-7/P0-8: `app_routes_keys._TEAM_NOT_FOUND_DETAIL`, and `live_principal`, which imports `KeyResolver` from `extensions.memory.server`.
- Produces (`server_auth.py`):
```python
@runtime_checkable
class KeyResolverProtocol(Protocol):
    def resolve(self, presented_key: str | None) -> Identity: ...
    def resolve_workspace(self, identity: Identity, workspace_id: str | None) -> Identity: ...

@dataclass(frozen=True)
class ToolDeps:
    repo: MemoryRepo
    index: Any                      # RagflowIndex | stub | None
    resolver: KeyResolverProtocol
    keyring: Keyring | None

def _guard(resolver: KeyResolverProtocol, work: Callable[[Identity], dict[str, Any]], *,
           keyring: Keyring | None = None, api_key: str | None = None,
           key_alias: str | None = None, workspace_id: str | None = None) -> dict[str, Any]
```
  - Each `server_tools_<family>.py` exposes `register(mcp: FastMCP, deps: ToolDeps) -> None`.
  - `build_server(*, repo=None, index=None, name="agents_memory", keyring=None) -> FastMCP` keeps its signature. It builds `ToolDeps(repo, index, KeyResolver(repo), keyring)`, looking up `KeyResolver` as a `server` module global so the `test_server_index_stats.py:56` monkeypatch still applies. It then calls `register` for investigations, memory, documents, annotations and workspaces, in that order.
  - Later tasks rely on the importable names `extensions.memory.server.{KeyResolver, KeyResolverProtocol, TOOL_ORDER, build_server, _guard, _ns_scope, API_KEY_ENV, main}`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_server_index_stats.py
import inspect
from extensions.custom_services.langchain_agent import app_routes_keys
from extensions.memory.server import KeyResolver, KeyResolverProtocol


@pytest.mark.parametrize("cls", [_AcceptAllResolver, _RejectAllResolver, KeyResolver])
def test_resolver_doubles_conform_to_protocol(cls):
    assert isinstance(cls(None), KeyResolverProtocol)


def test_one_membership_check():
    src = inspect.getsource(KeyResolver._assert_membership)
    assert "teams.assert_membership(" in src and "SELECT" not in src
    keys_src = Path(app_routes_keys.__file__).read_text()
    assert "_assert_team_membership" not in keys_src and "teams.assert_membership(" in keys_src


# extensions/memory/test_server.py (no DB)
def test_server_modules_stay_under_500_lines_and_order_is_unchanged():
    for path in Path(server_mod.__file__).parent.glob("server*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name
    names = [t.name for t in asyncio.run(build_server(repo=object()).list_tools())]
    assert names == list(TOOL_ORDER) and len(names) == 29
```
- [x] **Step 2: Run it to verify it fails.** Run `$PY -m pytest -p no:cacheprovider -q extensions/memory/test_server_index_stats.py extensions/memory/test_server.py -k "protocol or membership_check or under_500"`. Expected:
  - collection error `ImportError: cannot import name 'KeyResolverProtocol'`
  - after that import is added, `AssertionError: server.py` (1757 lines)
- [x] **Step 3: Implement.** Make the pure moves listed under Files.
  - Each tool closure reads `deps.repo`, `deps.index`, `deps.resolver` and `deps.keyring` instead of the enclosing locals. The decorator arguments, docstrings and bodies are otherwise byte-identical.
  - `_guard` is typed on `KeyResolverProtocol`.
  - `KeyResolver._assert_membership(self, identity)` becomes `with self._repo._connect() as conn: teams.assert_membership(conn, team=identity.tenant, user_id=identity.user)`.
  - In `app_routes_keys` the mint catches `MemoryError` with `exc.code is MemoryErrorCode.NOT_FOUND` and raises the same `HTTPException(404, _TEAM_NOT_FOUND_DETAIL)` it raised before, so the body is byte-identical. Any other `MemoryError` re-raises. The 0005 trigger backstop branch is unchanged.
- [x] **Step 4: Run to verify it passes.**
  - `env $DBENV $PY -m pytest -q -p no:cacheprovider extensions/memory extensions/auth extensions/custom_services/langchain_agent tests/test_a2a_boundary.py extensions/memory/test_envelope.py -m "not e2e"`. Expected: `0 failed`. All 29 rows of the removed-member gate in `test_server_membership_gate.py` pass, as do `test_provision_key_team_non_member_gets_same_404_as_unknown_team` and `test_provision_key.py`'s unknown-team 404.
  - The tools-list dump diffed against `/tmp/p2/tools-before.json` is empty.
  - The collected-id diff shows only the 5 new node ids (3 protocol parameters, the membership check and the size test).
  - `.venv/bin/ruff check extensions/memory extensions/custom_services` prints `All checks passed!`.
- [x] **Step 5: Live check.** Run phase exit check item 6 (`smoke_live_stdio.py` against the QA DB). Expected: exit 0, 29 tools in `EXPECTED_TOOL_ORDER`, and the SESSION 2 recall returns the SESSION 1 memory. Then call `curl -s -X POST http://127.0.0.1:8009/provision-key -H "Authorization: Bearer <personal-key>" -H 'content-type: application/json' -d '{"team":"team_00000000000000000000000000000000"}'`. Expected: 404 with the same body as before the split.
- [x] **Step 6: Commit.** `git add extensions/memory/server.py extensions/memory/server_auth.py extensions/memory/server_tools_*.py extensions/memory/teams.py extensions/custom_services/langchain_agent/app_routes_keys.py extensions/memory/test_server.py extensions/memory/test_server_index_stats.py docs/issues/2026-10-03-modularity-target-structures.md && git commit -m "refactor(memory): split MCP server into auth core and per-family registrars; one membership check"`

### Task P2-2: Split repo.py into mixins behind MemoryRepo

**Findings:** none in the register's P2 row. This closes the repo row of CODE-04 and its engine-factory clause.   **Depends on:** P1-3

**Files:**
- Create: `extensions/memory/repo_models.py`. It holds:
  - `SCHEMA` (:65)
  - the `VERB_*` constants and `_EVENT_VERSION` (:142-149)
  - `_valid_confidence`, `_parse_time_window`, `_read_filter`, `Scope` and `Recall` (:152-353)
  - `_json` (:2011-2014)
- Create: `extensions/memory/repo_index.py`. It holds the worker-pool globals and functions (:67-139): `_INDEX_WORKERS`, `_read_index_queue_cap`, `_INDEX_QUEUE_CAP`, the `_index_*` counters, `_index_projection_stats`, `_index_submit_or_drop`, `_index_release`, `_index_record_result` and `_shutdown_index_workers`. It also holds the `class _IndexProjection` mixin with `_project_to_index` and `index_projection_stats` (:432-509).
- Create: `extensions/memory/repo_base.py`. It holds `class _Base` with:
  - `__init__`, `from_env`, `from_url`, `bound` and `dispose` (:364-431)
  - `_begin`, `_connect`, `_append_event` and `_caller_role` (:510-627)
  - `_assert_exists` (:959-984)
- Create: `extensions/memory/repo_investigations.py`. It holds `class _Investigations` with `start_investigation`, `record_finding`, `record_ruled_out` and `record_claim_provenance` (:628-958).
- Create: `extensions/memory/repo_reads.py`. It holds `class _Reads` with `list_investigations`, `recall`, `what_have_we_ruled_out` and `provenance_for` (:985-1367).
- Create: `extensions/memory/repo_redact.py`. It holds `class _Redact` with `redact_claim_content` (:1368-1514).
- Create: `extensions/memory/repo_documents.py`. It holds `class _Documents` with `search_index`, `search_corpus` and `corpus_dataset_id` (:1515-1568), the corpus/index seam.
- Create: `extensions/memory/repo_memories.py`. It holds `class _Memories` with `VERB_MEMORY`, `VERB_FORGET`, `VERB_FORGET_OWNER_OVERRIDE`, `_MEMORY_KINDS`, `record_memory`, `recall_memories`, `forget_memory` and `list_memories` (:1569-2010).
- Modify: `extensions/memory/repo.py`. It keeps the module docstring (:1-31) and the `MemoryRepo` docstring, and becomes `class MemoryRepo(_Base, _IndexProjection, _Investigations, _Reads, _Redact, _Documents, _Memories)`. It re-exports `SCHEMA`, `Scope`, `Recall`, `_parse_time_window`, the `VERB_*` constants, `_index_projection_stats` and `_shutdown_index_workers`.
- Modify: `extensions/memory/test_repo_index.py:56-60,146-150`. Retarget the `monkeypatch.setattr(repo_module, ...)` calls to `from extensions.memory import repo_index`.
- Modify: `docs/issues/2026-10-03-modularity-target-structures.md`. Mark the repo row done; the engine-factory clause is closed by `db.create_engine`.
- Test: `extensions/memory/test_repo_scope.py`

**Interfaces:**
- Consumes: `extensions.memory.db.create_engine(url: str, *, connect_timeout: int = 5, pool_pre_ping: bool = False, pool_recycle: int | None = None) -> sa.Engine`.
- Produces:
  - `from extensions.memory.repo import MemoryRepo, Scope, Recall, SCHEMA, _parse_time_window` works unchanged.
  - The mixin modules that Phase 3 edits:
    - `repo_documents._Documents`. P3-2 adds the dataset binding reads here.
    - `repo_memories._Memories`, `repo_redact._Redact` and `repo_reads._Reads`, which P3-5 and P4-4 edit.
  - The `_index_*` module state now lives in `repo_index`, and tests patch it there. `_IndexProjection` is defined in that same module, so it reads those globals directly.
  - `_Base.from_url(url, *, connect_timeout=5, index=None) -> MemoryRepo` builds its engine with `db.create_engine(url, connect_timeout=connect_timeout, pool_pre_ping=True)`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_repo_scope.py (no DB)
import inspect
from pathlib import Path
from extensions.memory import repo as repo_module
from extensions.memory.repo import MemoryRepo


def test_repo_modules_stay_under_500_lines_and_keep_the_facade():
    for path in Path(repo_module.__file__).parent.glob("repo*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name
    assert {
        "start_investigation",
        "recall",
        "redact_claim_content",
        "search_corpus",
        "corpus_dataset_id",
        "record_memory",
        "forget_memory",
        "index_projection_stats",
    } <= set(dir(MemoryRepo))
    assert MemoryRepo.VERB_MEMORY == "memory_recorded"


def test_repo_engine_comes_from_db_create_engine():
    src = inspect.getsource(MemoryRepo.from_url)
    assert "db.create_engine(" in src and "sa.create_engine(" not in src
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q extensions/memory/test_repo_scope.py -k "facade or db_create_engine"` → `AssertionError: repo.py` (2014 lines) and `assert 'db.create_engine(' in src`.
- [x] **Step 3: Implement.**
  - Do the pure moves listed under Files. Mixins import `SCHEMA`, `Scope` and the `VERB_*` constants from `repo_models`. Type-only imports (`RagflowIndex`) stay under `TYPE_CHECKING`.
  - The one code edit is in `from_url`: it calls `db.create_engine(url, connect_timeout=connect_timeout, pool_pre_ping=True)`. `db.create_engine` already sets `future=True` and the `search_path`/`connect_timeout` connect arguments, so the engine is equivalent.
  - Before committing, run `grep -rn "setattr(repo_module\|repo_module\._[A-Z_a-z]" extensions tests scripts`. Every `setattr` hit must target `repo_index`.
- [x] **Step 4: Run to verify it passes.**
  - `env $DBENV $PY -m pytest -q -p no:cacheprovider extensions/memory extensions/custom_services/langchain_agent tests/test_principal.py tests/test_ragflow_mcp.py -m "not e2e"` → `0 failed`, and no `extensions/memory` DB file is skipped.
  - `bash scripts/ci/run_memory_gates.sh` → `0 failed`.
  - The collected-id diff shows only the 2 new tests.
- [x] **Step 5: Live check.** Run phase exit check item 6 (`smoke_live_stdio.py`). Expected: exit 0. SESSION 2 recall returns the SESSION 1 memory, which proves the `from_env` → `db.create_engine` path against the real store.
- [x] **Step 6: Commit.** `git add extensions/memory/repo.py extensions/memory/repo_*.py extensions/memory/test_repo_index.py extensions/memory/test_repo_scope.py docs/issues/2026-10-03-modularity-target-structures.md && git commit -m "refactor(memory): split MemoryRepo into mixins; repo engine via db.create_engine"`

### Task P2-3: Move cli.py into the extensions/memory/cli/ package (pure move)

**Findings:** none in the register's P2 row. This closes the cli row of CODE-04 and the structure and engine clause of CODE-08.   **Depends on:** P1-2

**Files.** Create the package `extensions/memory/cli/`. Ranges are from `cli.py` at `0e8de3a`. Import direction runs printers ← remote ← local ← auth ← repo_verbs ← tree ← `__init__`, with no cycles.
- Create: `printers.py`. It holds:
  - `_EXIT_UNEXPECTED`, `_EXIT_AUTH`, `_EXIT_BAD_REQUEST` and `_EXIT_STORE_UNAVAILABLE` (:85-88)
  - `_print_keys_table`, `_print_teams_table`, `_print_my_teams_table` and `_print_members_table` (:1332-1409)
  - `_emit_error`, `_print_json`, `_print_investigations`, `_print_recall`, `_print_memories`, `_print_ruled_out` and `_print_list` (:1783-1860)
- Create: `remote.py`. It holds:
  - `ORCHESTRATOR_URL_ENV` and `ORCHESTRATOR_URL_DEFAULT` (:80-81)
  - `_orchestrator_url`, `_credentials_path` and `_http_post/_http_get/_http_delete/_http_put` (:932-974)
  - `_prompt_template_id`, `_print_prompt_result` and `_cmd_prompts_list/create/update/delete` (:975-1032)
  - `_raise_or_json`, `_extract_error` and `_save_credentials/_load_credentials` (:1033-1101)
  - `_remote_team_admin_context` (:1511-1535)
- Create: `local.py`. It holds:
  - `_IDENTITY_MAX_LEN` and `_IDENTITY_RE` (:93-94)
  - `_validate_local_identity`, `_local_store` and `_local_engine` (:1199-1274)
  - `_require_local_flag` (:1498-1510)
  - `_validate_team_id`, `_raise_team_error`, `_TEAM_DOMAIN_ERRORS` and `_cmd_teams_create/list/members/add_member/remove_member/retention_set/retention_enforce` (:1536-1775)
- Create: `auth.py`. It holds:
  - `DEMO_KEY_ENV`, `CREDENTIALS_PATH_ENV` and `TEAM_KEYRING_PATH_ENV` (:79, :82-83)
  - `_presented_key`, `_team_keyring_path` and `_team_key` (:873-926)
  - `_cmd_login`, `_agent_label` and `_cmd_logout` (:1102-1198)
  - `_cmd_keys_mint` (:1275-1331) and `_cmd_keys_list/_cmd_keys_revoke` (:1410-1492)
  - `_add_keys_parser(sub, common) -> None`, the `keys` subtree moved out of `_parser` (:307-395)
- Create: `repo_verbs.py`. This file is a deviation, explained at the end. It holds:
  - `_repo_from_env` (:97-100)
  - `_json_object`, `_check_window`, `_is_investigation_row` and `_cmd_investigations/_cmd_recall/_cmd_redact_quote/_cmd_start/_cmd_ruled_out/_cmd_remember/_cmd_forget` (:656-872)
- Create: `tree.py`. It holds `_parser() -> argparse.ArgumentParser` (:103-597). The `keys` subtree is replaced by the call `_add_keys_parser(sub, common)`, placed where it was so the subcommand order and `--help` text stay identical.
- Create: `__init__.py`. It holds the module docstring (:1-46) and `main` (:599-649), and re-exports every name listed under Interfaces.
- Create: `__main__.py`. It contains `from . import main` and `raise SystemExit(main())`.
- Delete: `extensions/memory/cli.py`
- Modify: `extensions/memory/test_cli.py`, `test_cli_login.py` and `test_prompt_templates_cli.py`. Retarget the patches using the table in Step 3.
- Modify: `scripts/ci/feature_inventory.py:164`. The path becomes `"extensions/memory/cli/tree.py"`, and the `from extensions.memory.cli import _parser` import still resolves through the re-export.
- Modify: `scripts/chat_with_agent.py:34` and `tests/test_chat_session_store.py:6`, comments only. The `cli.py` path becomes `extensions/memory/cli/remote.py`.
- Modify: `pyproject.toml`. No edit is expected, because `am = "extensions.memory.cli:main"` and `packages.find include = ["extensions*"]` already resolve to the package. The step only verifies this with `pip install -e .`.
- Modify: `docs/issues/2026-10-03-modularity-target-structures.md`. Mark the cli row done.

**Interfaces:**
- Consumes: `server.API_KEY_ENV` and `server.KeyResolver` (re-exports from P2-1, or their pre-P2-1 home), and `repo._parse_time_window`.
- Produces:
  - `extensions.memory.cli.main(argv: list[str] | None = None) -> int`. The `am` script and `python -m extensions.memory.cli` behave identically.
  - Re-exports on `extensions.memory.cli`: `main`, `_parser`, `KeyResolver`, `API_KEY_ENV`, `DEMO_KEY_ENV`, `ORCHESTRATOR_URL_ENV`, `CREDENTIALS_PATH_ENV`, `TEAM_KEYRING_PATH_ENV`, `_auth_envelope`, `_repo_from_env` and `_parse_time_window`.
  - `cli.local._local_engine() -> ContextManager[sa.Engine]` is the only engine builder. `cli.local._local_store() -> ContextManager[sa.Connection]` becomes `with _local_engine() as engine:` and keeps its connect-commit block and the `OperationalError/SATimeoutError` → `MemoryStoreUnavailable("memory store is unreachable")` mapping.
  - `cli.local._cmd_teams_retention_set/_cmd_teams_retention_enforce(args) -> int` and `_cmd_teams_create(args) -> int`, which P3-2 and P3-7 edit.
  - `cli.remote._http_*(url, [body,] *, bearer: str | None = None) -> dict`, `cli.remote._load_credentials() -> dict` and `cli.remote._remote_team_admin_context(args, verb, *, actor_fields=("by",)) -> tuple[str, str]`.
  - `cli.auth._presented_key(args) -> str | None`, which P4-9 replaces. `cli.printers._emit_error(envelope: dict) -> int`, which P4-2 and P4-8 replace.
  - Rule: code outside `remote.py` calls remote helpers through the module attribute, for example `remote._http_post(...)` and `remote._load_credentials()`, so a patch on `remote` reaches every caller.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_cli.py (no DB)
def test_cli_is_a_package_of_bounded_modules():
    pkg = Path(cli.__file__).parent
    assert Path(cli.__file__).name == "__init__.py"
    for path in pkg.glob("*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name
    from extensions.memory.cli import local

    src = inspect.getsource(local._local_store.__wrapped__)
    assert "_local_engine()" in src and "create_engine" not in src


def test_module_main_prints_help():
    r = subprocess.run(
        [sys.executable, "-m", "extensions.memory.cli", "--help"], capture_output=True, text=True
    )
    assert r.returncode == 0 and r.stdout.startswith("usage: am")
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q extensions/memory/test_cli.py -k "package_of_bounded or module_main"`. Expected: `AssertionError: assert 'cli.py' == '__init__.py'`, and `-m extensions.memory.cli` exits 0 today, so only the first test fails. Keep the second as the regression guard.
- [x] **Step 3: Implement.** Make the moves listed under Files, then fold `_local_store` onto `_local_engine`. Retarget the test patches:

| Old patch | New target |
|---|---|
| `setattr(cli, "_repo_from_env", ...)` | unchanged: `main` reads the `cli` package global |
| `cli._parse_time_window` (test_cli :379, :385) | `cli.repo_verbs._parse_time_window` |
| `setattr(cli, "scope_for", ...)` (:983-989) | `cli.repo_verbs` |
| `setattr(cli, "resolve_dsn", ...)` (:1235) | `cli.local` |
| `setattr(cli, "RagflowIndex", ...)` (:2059) | `cli.local` |
| `setattr(cli, "_http_get/_http_post/_http_put/_http_delete", ...)` | `cli.remote` |
| `setattr(cli, "_load_credentials", ...)` (:2558, :2592) | `cli.remote` |
| `setattr(cli, "getpass", ...)` (test_cli_login :48, :347) | `cli.auth` |
| `patch.object(cli.httpx, ...)` | `patch.object(httpx, ...)` (same module object) |

- [x] **Step 4: Run to verify it passes.**
  - `env $DBENV $PY -m pytest -q -p no:cacheprovider extensions/memory/test_cli.py extensions/memory/test_cli_login.py extensions/memory/test_prompt_templates_cli.py extensions/memory/test_envelope.py tests/test_cli_auth_e2e.py tests/test_feature_inventory.py extensions/custom_services/langchain_agent/test_prompt_templates_api.py` → `0 failed`.
  - `pip install -e . -q && diff <(.venv/bin/am --help) /tmp/p2/am-help-before.txt` → empty.
  - The cli-help dump diffed against `/tmp/p2/cli-help-before.txt` → empty.
  - The collected-id diff shows only the 2 new tests.
- [x] **Step 5: Live check.** Against the QA DB, with `AGENTS_MEMORY_DSN=<qa app dsn>`:
```bash
export AGENTS_MEMORY_API_KEY="$(.venv/bin/am keys mint --local --identity qa-p2-cli --json | jq -r .api_key)"
.venv/bin/am remember "p2 cli live check" --json        # → JSON with a memory_id
.venv/bin/am recall --cross-scope --json                # → contains "p2 cli live check"
.venv/bin/am teams list --local --json                  # → JSON array, exit 0
AGENTS_MEMORY_DSN= .venv/bin/am keys list --local --identity qa-p2-cli; echo $?
# → stderr {"error":{"code":"MEMORY_STORE_UNAVAILABLE",...}}, exit 4
```
- [x] **Step 6: Commit.** `git add -A extensions/memory/cli extensions/memory/cli.py extensions/memory/test_cli.py extensions/memory/test_cli_login.py extensions/memory/test_prompt_templates_cli.py scripts/ci/feature_inventory.py scripts/chat_with_agent.py tests/test_chat_session_store.py docs/issues/2026-10-03-modularity-target-structures.md && git commit -m "refactor(cli): move am into the extensions/memory/cli package; one local engine builder"`

### Task P2-4: Delete dead decorator/demo code; split rate_limit.py and tracing.py

**Findings:** none in the register's P2 row. This closes the rate_limit and tracing rows of CODE-04.   **Depends on:** P1-5

**Files:**
- Modify: `extensions/custom_services/langchain_agent/rate_limit.py`.
  - Delete the `rate_limit` and `circuit_breaker` decorators and the demo `main` / `__main__` block (:778-889).
  - Move into `rate_limit_buckets.py`: `DEFAULT_RATE_LIMIT_*` (:43-46), `_env_float`, `_env_int` and `_env_str_list` (:62-90), and `RateLimitConfig`, `TokenBucket`, `SlidingWindowLimiter` and `RateLimiter` (:103-299).
  - Move into `circuit_breaker.py`: `_STATE_HISTORY_MAX` (:50) and `CircuitState`, `CircuitBreakerConfig`, `CircuitBreaker` and `CircuitBreakerOpenError` (:302-471).
  - `rate_limit.py` keeps `RateLimitExceeded`, `MiddlewareConfig`, `RateLimitMiddleware` and `add_rate_limiting`, and re-exports every moved name.
- Create: `extensions/custom_services/langchain_agent/rate_limit_buckets.py` and `circuit_breaker.py`. Both keep the logger name `extensions.custom_services.langchain_agent.rate_limit`.
- Modify: `extensions/custom_services/langchain_agent/tracing.py`.
  - Delete `traced` (:348-412), `span` and `async_span` (:566-613), and the demo `main` / `__main__` block (:614-674).
  - Move `SpanKind`, `Span` and `TraceContext` (:43-136) into `tracing_models.py`, re-exported.
  - Drop imports that become unused, such as `wraps` and `contextlib` (ruff names them).
- Create: `extensions/custom_services/langchain_agent/tracing_models.py`
- Modify: `tests/test_tracing_leak.py`. Delete `traced = _tracing.traced` (:30) and the 3 `@traced` tests (:56-123). Keep `test_context_is_bounded_lru_even_without_finish` and the helpers it uses, and trim the module docstring (:6-15) to describe only the LRU bound.
- Modify: `tests/test_rate_limit.py`. Append the size and invariant test.
- Modify: `docs/architecture/agent-services.md`.
  - :11 drop "drop-in decorators".
  - :37 and :58 give the new line counts and name the split modules.
  - :51 and :66 drop the `@circuit_breaker`, `@traced`, `span` and `async_span` mentions.
  - :102-103 delete the two demo commands.
- Modify: `docs/architecture/orchestrator.md:128-129`. Add one clause saying that `rate_limit` re-exports `rate_limit_buckets` and `circuit_breaker`, and that `tracing` re-exports `tracing_models`.

**Interfaces:**
- Consumes: none from earlier tasks. P1-5 has already removed `unified_cache` and its tests.
- Produces: unchanged importable names `rate_limit.{add_rate_limiting, RateLimitMiddleware, MiddlewareConfig, RateLimitExceeded, CircuitBreaker, CircuitBreakerConfig, TokenBucket, RateLimiter, _STATE_HISTORY_MAX}` and `tracing.{add_tracing, Tracer, get_tracer, TracingMiddleware, Span, SpanKind, TraceContext}`. P4-2 then edits a `rate_limit.py` that is under 500 lines.

- [x] **Step 1: Write the failing test**
```python
# tests/test_rate_limit.py
tracing = importlib.import_module("extensions.custom_services.langchain_agent.tracing")


def test_hardening_modules_bounded_and_dead_code_gone():
    pkg = Path(rl.__file__).parent
    for name in (
        "rate_limit.py",
        "rate_limit_buckets.py",
        "circuit_breaker.py",
        "tracing.py",
        "tracing_models.py",
    ):
        assert len((pkg / name).read_text().splitlines()) <= 500, name
    assert not any(hasattr(rl, n) for n in ("rate_limit", "circuit_breaker", "main"))
    assert not any(hasattr(tracing, n) for n in ("traced", "span", "async_span", "main"))
    assert rl.CircuitBreaker.__module__.endswith(".circuit_breaker")
    assert tracing.Span.__module__.endswith(".tracing_models")
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q tests/test_rate_limit.py -k dead_code_gone` → `FileNotFoundError: .../rate_limit_buckets.py`.
- [x] **Step 3: Implement.** Before deleting each symbol, run `grep -rn "<symbol>" extensions scripts tests` (for `traced`, `async_span`, `span(`, `circuit_breaker(`, `rate_limit(`). The only hits allowed are `tests/test_tracing_leak.py` and the docstring examples inside the two files. Then do the deletions and pure moves listed under Files.
- [x] **Step 4: Run to verify it passes.**
  - `$PY -m pytest -q -p no:cacheprovider tests/test_rate_limit.py tests/test_tracing_leak.py tests/test_error_envelope.py extensions/custom_services/langchain_agent -m "not e2e"` → `0 failed`.
  - `.venv/bin/ruff check extensions/custom_services tests` → `All checks passed!`.
  - The collected-id diff shows `<` for the 3 removed `@traced` tests and `>` for the new test only.
- [x] **Step 5: Live check.** Restart the platform on :8009 from the worktree.
  - `curl -s -D- -o /dev/null http://127.0.0.1:8009/health | grep -i '^x-trace-id'` → the header is present.
  - `for i in $(seq 1 150); do curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8009/health; done | sort | uniq -c` → 200s, then 429s once the per-minute limit is passed.
  - `curl -s -D- -o /dev/null http://127.0.0.1:8009/health | grep -i '^retry-after'` (still inside the minute) → `Retry-After: 60`.
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/{rate_limit,rate_limit_buckets,circuit_breaker,tracing,tracing_models}.py tests/test_rate_limit.py tests/test_tracing_leak.py docs/architecture/agent-services.md docs/architecture/orchestrator.md && git commit -m "refactor(hardening): delete unused decorators and demos; split rate_limit and tracing under 500 lines"`

## Phase exit

- [x] All six exit-check items above produce their expected output, run on the commit after the last P2 task.
- [x] `docs/issues/2026-10-03-modularity-target-structures.md` marks the server, repo, cli, rate_limit and tracing rows done, with their new file lists and line counts. The ragflow_index and retention rows stay open for P3-1 and P3-7, and the folder rows stay open for P7-1.
- [x] Changelog: create `docs/changelogs/YYYY-MM-DD-phase-2-structure-splits.md`, dated the day the exit check passes. It records the five splits, the single membership check, the `db.create_engine` repo engine, the deleted decorator and demo code, and states "no behavior change; identical tools/list and am --help". Add its row to `docs/changelogs/README.md`. Commit with `docs(changelog): phase 2 structure splits`.
- [x] `docs/plans/2026-11-19-release-rescue/` tracker: P2-1..P2-4 checked, with commit SHAs.

## Deviations from skeleton

1. **P2-3 adds `extensions/memory/cli/repo_verbs.py`.** `cli.py` is 1863 lines, and `_parser()` alone is 495 of them. The seven listed modules cannot hold everything under 500 lines each without misfiling the in-process memory verbs into `remote.py` (they are not remote) or overfilling `local.py`, which must hold the teams and retention handlers that P3-2 and P3-7 edit. `repo_verbs.py` holds those verbs until P4-8 replaces them with registry dispatch and deletes the file. For the same reason, the `keys` subparser moves next to its handlers in `auth.py` as `_add_keys_parser`.
2. **P2-3 touches three more files.** `scripts/ci/feature_inventory.py:164` hard-codes the `extensions/memory/cli.py` path. `scripts/chat_with_agent.py:34` and `tests/test_chat_session_store.py:6` name it in comments.
3. **P2-3 makes no `pyproject.toml` edit.** The console script and `packages.find include = ["extensions*"]` already resolve to the package, so the step only verifies with `pip install -e .`.
4. **P2-2 "drop make_engine": `make_engine` does not exist at `0e8de3a`.** The 2026-10-03 consolidation never landed (CODE-04). The real change is that `MemoryRepo.from_url` stops hand-building with `sa.create_engine` and calls `db.create_engine(url, connect_timeout=..., pool_pre_ping=True)`.
5. **P2-1 moves `_index_purge_result` into `server_auth.py`, not the documents registrar.** The investigations family (`redact_quote`) and the memory family (`forget`) both call it. `API_KEY_ENV` also moves to `server_auth.py`, because `_presented_key` reads it, and is re-exported from `server.py`.
6. **P2-1 creates `KeyResolverProtocol` here.** C-1 proposed it in Phase 0, but resolution "KeyResolver home" puts it in P2-1. If P0-1 already gave the test doubles a `resolve_workspace` passthrough, the conformance test passes for them as soon as the Protocol exists.
7. **Line ranges in the skeleton notes were corrected against the code.**
   - rate_limit.py: the bucket move also takes the `DEFAULT_RATE_LIMIT_*` constants and the `_env_*` helpers (:43-90), because `RateLimitConfig` uses them; leaving them behind would create an import cycle. The circuit-breaker move takes `_STATE_HISTORY_MAX`.
   - tracing.py: the deletions start at the section headers, at :348, :566 and :614, rather than :351, :569 and :617.
8. **A phase changelog commit is added.** The skeleton task files contain no changelog, but the global constraint requires one per phase, so it runs as a separate docs commit in "Phase exit".
