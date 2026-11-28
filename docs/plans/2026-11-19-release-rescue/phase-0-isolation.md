# Phase 0: Isolation hotfix on current names

| | |
|---|---|
| **Release** | 0.1.1 security hotfix |
| **Goal** | Close the reproduced isolation leaks on today's paths, field names and error shapes: the RAGFlow service-token read and mint, the global file manager and the other pass-through families, non-language `PATCH /users/me`, a removed member's team key that still works on `/agent`, `/prompt-templates` and `/a2a/*`, and the unrevoked keys of removed members. Rotate the exposed service key and make the gateway docs true. This phase ships alone as 0.1.1. |
| **Why this order** | The leaks are live on every deployment of `0e8de3a`, so they cannot wait for the redesign. P0-1 comes first so the local gates (ruff, collection, unit run, `run_memory_gates.sh`) can verify the hotfix. Only the files the fix must touch are split (`web_gateway.py`, `app.py`, `teams.py`), and each split is a pure move that lands before any behavior change. |
| **Depends on phases** | None. This is the first phase, cut from `0e8de3a`. |
| **Findings closed** | PROJ-03, CODE-01, CODE-02, TEST-02, TEST-05, TEST-06, REPRO-06, CODE-05, FULL-12, ARCH-11, SECU-08, PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-04, TEST-04, FULL-03, USER-05, UI-U-09, PROJ-07, SECU-05, SECU-09, USER-01, CRIT-01, REPRO-01, INTE-06, CODE-03, FULL-11, FEAT-11, IX-DOMA-02, SECU-02 |

Conventions used in every task:

- `WT` is the execution worktree, `../am-rescue` on branch `rescue/2026-11-19` cut from `0e8de3a` (see the [execution protocol](2026-11-19-release-rescue.md#execution-protocol)). Never edit `/Users/frankji/Projects/Yalotein/am-release`.
- Set up the venv once: `cd "$WT" && uv venv .venv && uv pip install -e '.[dev]'`. Then `PY="$WT/.venv/bin/python"`, `T="$PY -m pytest -p no:cacheprovider"` and `C=~/.codex/apple-container/Payload/bin/container`.
- Line numbers are at `0e8de3a`. Earlier tasks in this phase shift some of them, so find each edit by the quoted text.
- `GW=extensions/custom_services/langchain_agent`. "The gateway package" means `$GW/gateway/`.
- **QA-PG** is the loopback QA Postgres with the throwaway CI values from `.github/workflows/ci.yml`:

```bash
$C system start
$C run -d --name am-qa-pg -e POSTGRES_USER=ci_superuser -e POSTGRES_PASSWORD=ci_superuser_pw \
  -e POSTGRES_DB=agents_memory_qa -p 127.0.0.1:55432:5432 postgres:16
until $C exec am-qa-pg pg_isready -U ci_superuser -d agents_memory_qa; do sleep 1; done
export PGHOST=127.0.0.1 PGPORT=55432 AM_MIGRATE_PW=ci_am_migrate_pw AM_APP_PW=ci_am_app_pw
export SUPERUSER_DSN=postgresql://ci_superuser:ci_superuser_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_MIGRATE_DSN=postgresql://am_migrate:ci_am_migrate_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_DSN=postgresql://am_app:ci_am_app_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_TEST_QA_DSN=$AGENTS_MEMORY_DSN
PATH="$WT/.venv/bin:$PATH" bash scripts/ci/run_memory_gates.sh   # provisions, migrates, runs the gates
```

- **STACK** is the live stack: QA-PG, plus RAGFlow v0.27.2 running natively on `:9380`, plus:

```bash
source scripts/secrets.sh                       # loads RAGFLOW_API_KEY; never echo it
AGENT_PORT=8009 $PY -m extensions.custom_services.langchain_agent &              # platform :8009
AM_PLATFORM_URL=http://127.0.0.1:8009 RAGFLOW_BASE_URL=http://127.0.0.1:9380 AM_RAGFLOW_WEB_DIST=ragflow/web/dist \
  $PY -m uvicorn extensions.custom_services.langchain_agent.web_gateway_app:app --host 127.0.0.1 --port 18081 &
```

- **Personas** are seeded with `am ... --local` over `AGENTS_MEMORY_DSN`:
  - `am teams create --local --name "Rescue QA" --created-by owner-qa` returns `$TEAM`.
  - `am keys mint --local --identity <id>` mints a personal key for each of `owner-qa`, `alice-qa` and `bob-qa`.
  - `am teams add $TEAM --local --user alice-qa --created-by owner-qa`, and the same for `bob-qa`.
  - `am keys mint --local --identity alice-qa --team $TEAM` mints `$ALICE_TEAM_KEY`.

  Keep keys in shell variables only. Live-check transcripts record HTTP codes and counts, never key or token values.
- **ENTER** opens a gateway session and writes cookie jar `$JAR`. Header values use placeholders, for example `Bearer <personal-key>`, and `$WS` is the workspace to enter:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -c "$JAR" -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -H 'Origin: http://127.0.0.1:18081' -d "{\"workspace_id\":\"$WS\"}" http://127.0.0.1:18081/workbench/session
```

**Exit check**, run from `$WT`:

```bash
.venv/bin/ruff check .                                              # -> All checks passed!
$PY -m pytest --collect-only -q | tail -1                           # -> "N tests collected", no "errors"
env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_DSN -u AGENTS_MEMORY_MIGRATE_DSN \
  $PY -m pytest -q -m 'not e2e and not ragflow' --cov=extensions --cov-fail-under=46   # -> 0 failed
# QA-PG env exported:
bash scripts/ci/run_memory_gates.sh                                  # -> 0 failed
$PY -m pytest -q -k removed_member_not_found_envelope_on_every_tool extensions/memory   # -> 29 passed
$PY -m pytest -q -rs tests/test_gateway_policy.py tests/test_gateway_scopes.py tests/test_gateway_hardening.py \
  tests/test_docs_truth.py $GW/test_route_table.py $GW/test_live_principal.py extensions/memory/test_team_lifecycle.py
#   -> all passed, 0 skipped
$PY -m extensions.memory.migrate --status | tail -1                  # -> [applied] 0011_revoke_removed_member_keys.sql
(cd ragflow/web && npx jest src/layouts/components/__tests__/global-navbar.test.tsx && npm run build)   # -> pass
# STACK; alice removed from $TEAM by the owner; $ALICE_JAR = ENTER with alice's personal key into her personal workspace
for r in 'GET /api/v1/system/tokens' 'POST /api/v1/system/tokens' 'GET /api/v1/files' "GET /api/v1/document/get/$TEAM_DOC_ID"; do
  set -- $r; curl -s -o /dev/null -w "$r %{http_code}\n" -X $1 -b "$ALICE_JAR" -H 'Origin: http://127.0.0.1:18081' "http://127.0.0.1:18081$2"
done                                                                # -> 403 each
curl -s -o /dev/null -w '%{http_code}\n' -X PATCH -b "$ALICE_JAR" -H 'Content-Type: application/json' \
  -H 'Origin: http://127.0.0.1:18081' -d '{"nickname":"x"}' http://127.0.0.1:18081/api/v1/users/me      # -> 403
curl -s -i -X PATCH -b "$BOB_JAR" -H 'Content-Type: application/json' -H 'Origin: http://127.0.0.1:18081' \
  -d '{"language":"zh-Hans"}' http://127.0.0.1:18081/api/v1/users/me  # -> 200, {"code":0,"data":true}, set-cookie: am_ui_language=zh
for p in /prompt-templates /agent; do curl -s -o /dev/null -w "$p %{http_code}\n" -X POST \
  -H "Authorization: Bearer $ALICE_TEAM_KEY" -H 'Content-Type: application/json' \
  -d '{"name":"x","prompt":"y","message":"hi","session_id":"2f6c0d6e-0000-4000-8000-000000000001"}' http://127.0.0.1:8009$p; done
#   -> 401 or 404 each, never 200
curl -s -H "Authorization: Bearer <old-ragflow-key>" http://127.0.0.1:9380/api/v1/datasets | head -c 120   # -> RAGFlow auth error
curl -s -H "Authorization: Bearer $RAGFLOW_API_KEY" http://127.0.0.1:9380/api/v1/datasets | head -c 40   # -> "code":0
```

## Tasks

### Task P0-1: Unblock the local gates so the hotfix is verified

**Findings:** PROJ-03, CODE-01, CODE-02, TEST-02, TEST-05, TEST-06, REPRO-06   **Depends on:** none

The baseline at `0e8de3a`: without a DB, 28 failed, 517 passed, 503 skipped and 7 errors; the gates give 9 failed and 589 passed; ruff reports 6 errors.

**Files:**
- Create: `tests/test_repo_hygiene.py`
- Modify (by `ruff check --fix`):
  - `extensions/memory/ragflow_index.py:57`: the useless `return None`.
  - `extensions/memory/server.py:58`: import order.
  - `$GW/web_gateway.py:3`: import order.
- Modify by hand: `$GW/web_gateway.py`.
  - `:57-63`: merge the nested ifs into `if not name.endswith(owner_suffix) and len(name) + len(owner_suffix) <= 255:` and keep the comment.
  - `:442-445`: becomes `return not (api_path == f"/datasets/{dataset_id}" and method == "DELETE")`.
- Modify: `extensions/memory/test_server_index_stats.py`.
  - `:32-50`: add `def resolve_workspace(self, identity, workspace_id): return identity` to `_AcceptAllResolver` and `_RejectAllResolver`.
  - `:61-66`: add an assertion that `EXPECTED_TOOL_ORDER == TOOL_ORDER`.
- Modify: `extensions/memory/test_server.py`.
  - `:106-131`: replace the positional tail and `names[-5]` with invariants.
  - `:1296-1346`: add 4 `_removed_member_call` entries.
  - Add a new no-DB drift test.
- Modify: `scripts/ci/smoke_live_stdio.py:114-140`. Insert `create_annotation`, `list_annotations` and `delete_annotation` after `search_corpus`, and `list_accessible_workspaces` after `list_my_teams`.
- Modify: `tests/test_memory_web_api.py:135`. Delete only the `groups.other = catalog.map(...)` assertion. Line 136 stays until P1-1.
- Delete these files, with no importorskip:
  - `tests/test_audit_d06_candidate.py`
  - `tests/test_d06_active_snapshot_barrier.py`
  - `tests/test_d06_final_db_snapshot.py`
  - `tests/test_d06_runtime_watch.py`
  - `tests/test_d06_soak_runner.py`
  - `tests/test_d06_watch_coverage_hold.py`
  - `tests/test_wait_then_audit_d06.py`
  - `tests/test_acceptance_case_gate.py`
  - `scripts/ci/acceptance_case_gate.py`
  - `scripts/ci/audit_ragflow_runtime_inventory.py`
- Modify: `tests/test_feature_inventory.py`.
  - Delete `:7`, the `_audit_features` import.
  - Delete `:71-128`, the two tests that read the `in-depth test/` archive.
  - At `:64-68`, replace the `164` literals with derived checks.
- Modify: `tests/test_migrate_packaging.py`.
  - `:18-30`: `EXPECTED_MIGRATIONS = sorted(p.name for p in (Path(migrate.__file__).parent / "migrations").glob("*.sql"))`
  - `:60-70`: rename to `test_discover_finds_every_packaged_migration_in_order` and assert contiguous numbering.
- Modify: `tests/test_d05_runbook_mock.py:64`. Add `@unittest.skipUnless(sys.platform.startswith("linux"), "runbook snippets target GNU coreutils (mv -T, sha256sum) on the Linux deploy host")` and `import sys`.
- Modify: `pyproject.toml:50-64`, the `dev` extra. Add `"agents-memory[agent]",` so langgraph installs. Then run `uv lock` to refresh `uv.lock`.
- Modify stale order statements:
  - `docs/architecture/four-surface-parity.md:101-102`: "registered last, tool #20".
  - `docs/architecture/component-status.md:65`: "`list_my_teams` ... is registered **LAST**".

  Both become "registered after the annotation tools; `TOOL_ORDER` in `server.py` is the order".

**Interfaces:**
- Consumes: `extensions.memory.server.TOOL_ORDER` (29 names), `scripts.ci.smoke_live_stdio.EXPECTED_TOOL_ORDER`, `migrate._discover()`.
- Produces: `tests/test_repo_hygiene.py::test_no_tracked_file_references_deleted_harness`, and the invariant that migration filenames are contiguous from `0001`. P3-2, P3-6 and P5-1 rely on that invariant and add no test edits.

- [x] **Step 1: Write the failing test**

```python
# extensions/memory/test_server.py (no DB)
def test_removed_member_gate_has_a_call_for_every_tool():
    stub = {name: (lambda **kw: kw) for name in TOOL_ORDER}
    for name in TOOL_ORDER:
        assert _removed_member_call(stub, name, "sk_am_x")["api_key"] == "sk_am_x"


# tool-order invariants (replace names[-5] and the tail list)
assert names == list(TOOL_ORDER) and len(set(names)) == len(names) == 29
# extensions/memory/test_server_index_stats.py
assert EXPECTED_TOOL_ORDER == TOOL_ORDER


# tests/test_repo_hygiene.py
def test_no_tracked_file_references_deleted_harness():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-l",
            "-e",
            "acceptance_case_gate",
            "-e",
            "audit_ragflow_runtime_inventory",
            "-e",
            "in-depth test",
            "--",
            "tests",
            "scripts",
            "extensions",
            ":!tests/test_repo_hygiene.py",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert out.stdout.split() == []


# tests/test_migrate_packaging.py
assert [int(n[:4]) for n in names] == list(range(1, len(names) + 1))
# tests/test_feature_inventory.py
assert summary["feature_count"] == len(generated["features"]) > 0
assert len({r["id"] for r in generated["features"]}) == len(generated["features"])
```

- [x] **Step 2: Run it to verify it fails**

`.venv/bin/ruff check . --output-format concise; $T -q extensions/memory/test_server.py extensions/memory/test_server_index_stats.py tests/test_repo_hygiene.py tests/test_migrate_packaging.py`

Expected:
- ruff prints `Found 6 errors.`
- `KeyError: 'create_annotation'`
- 4 `AttributeError: ... resolve_workspace`
- the `EXPECTED_TOOL_ORDER` mismatch
- the hygiene guard lists 11 files
- the migration mismatch on `0010_document_annotations.sql`

- [x] **Step 3: Implement**

Run `ruff check --fix .`, then make the 2 SIM edits, delete the archive tests and scripts, and make the edits listed above. The gate entries to add:

```python
"create_annotation": lambda: tools["create_annotation"](document_id="d", body="b", api_key=key),
"list_annotations": lambda: tools["list_annotations"](document_id="d", api_key=key),
"delete_annotation": lambda: tools["delete_annotation"](annotation_id=str(uuid.uuid4()), api_key=key),
"list_accessible_workspaces": lambda: tools["list_accessible_workspaces"](api_key=key),
```

Do not move KeyResolver (P2-1) and do not split `test_server.py` (P1-3).

- [x] **Step 4: Run to verify it passes**
  - `.venv/bin/ruff check .` gives `All checks passed!`.
  - `$T --collect-only -q` collects with no errors.
  - `$T -q -m 'not e2e and not ragflow'` gives `0 failed`. `test_agent_graph.py` passes now that langgraph is installed, and `test_d05_runbook_mock.py` is skipped on macOS.

- [x] **Step 5: Live check**

With QA-PG, `bash scripts/ci/run_memory_gates.sh` gives `0 failed`, and `$T -q -k removed_member_not_found_envelope_on_every_tool extensions/memory` gives `29 passed`. This is REPRO-06: the isolation was already holding, and the test was stale.

- [x] **Step 6: Commit**

`git add -A tests/ scripts/ci/ extensions/memory/test_server.py extensions/memory/test_server_index_stats.py extensions/memory/ragflow_index.py extensions/memory/server.py $GW/web_gateway.py pyproject.toml uv.lock docs/architecture/four-surface-parity.md docs/architecture/component-status.md && git commit -m "fix(gates): ruff clean, removed-member gate covers all 29 tools, drop QA-archive tests"`

### Task P0-2: Gateway route-policy table and behavior-preserving package split

**Findings:** CODE-05, FULL-12, ARCH-11, SECU-08   **Depends on:** P0-1

**Files:**
- Create: `$GW/gateway/__init__.py` (a docstring only), and `policy.py`, `sessions.py`, `ownership.py`, `datasets.py`, `proxy.py` and `app.py` in `$GW/gateway/`.
- Modify: `$GW/web_gateway.py:1-1049`. It becomes a shim of 10 lines or fewer: `from .gateway.app import create_app`.
- `$GW/web_gateway_app.py` is unchanged. It is already a 5-line shim over `web_gateway.create_app`, and the uvicorn path in `docker-compose.platform.yml:75` keeps working.
- Create: `tests/conftest.py`, `tests/test_gateway_policy.py`, `tests/test_gateway_scopes.py`
- Modify: `tests/test_web_gateway.py`.
  - `:7`: imports become `from extensions.custom_services.langchain_agent.gateway import app as gateway_app, datasets, ownership`.
  - `:17-85`: `web_gateway._add_chat_owner` and `_strip_chat_owner` move to `ownership`; `_is_chat_config_path` moves to `ownership`; the `_workspace_*` helpers move to `datasets`.
  - `:109`: the monkeypatch target becomes `gateway_app.httpx`.

  Its local `gateway` fixture stays and overrides the conftest fixture inside this module only.

Move map. Every closure becomes a module function that takes Starlette `state` (`app.state`) first. Names are kept.

| Lines in `web_gateway.py` | Destination |
|---|---|
| 22-43 (`HOP_HEADERS`, `PLATFORM_PATHS`), 78-83 (`_ragflow_language_code`), 896-1012 (upstream send and response rewrite) | `proxy.py` |
| 189-256, 258-264, 365-378 (`call_memory_tool`, `accessible_workspace`, `workspace_directory`, `invalidate_workspace_directory`, `account_id_for_key`, `session_from_cookie`, `current_workspace_session`) | `sessions.py`, plus `InMemorySessionStore` |
| 46-75, 100-102, 457-760 (owner markers, `_is_chat_config_path`, personal chat and search helpers, `prepare_personal_*_request`) | `ownership.py` |
| 86-97, 104-121, 380-455 (`_workspace_*` helpers, `dataset_document_ids`, `scoped_document_ingest`, `scoped_dataset_request`) | `datasets.py` |
| 124-187, 266-363, 762-895, 1014-1047 (config, lifespan, exception handler, `/workbench/language`, session routes, `route()` dispatch, static files) | `app.py` |

The RULES table, verbatim. Paths are relative to `/api/v1`, `ID = [^/]+`, and the first match wins:

| # | Methods | `path_regex` (fullmatch) | Scope |
|---|---|---|---|
| 1 | GET | `/language` | public |
| 2 | GET, PATCH | `/users/me` | session |
| 3 | GET | `/users/me/models` | session |
| 4 | POST | `/auth/logout` | session |
| 5 | GET | `/system/(?:version\|config)` | session |
| 6 | GET | `/models(?:/default)?` | session |
| 7 | POST | `/documents/upload` | session |
| 8 | POST | `/chat/audio/(?:speech\|transcription)` | session |
| 9 | POST | `/(?:retrieval\|datasets/search)` | retrieval |
| 10 | POST | `/datasets/(?P<dataset_id>ID)/search` | retrieval |
| 11 | POST | `/chat/(?:mindmap\|recommendation)` | retrieval |
| 12 | GET | `/datasets` | dataset |
| 13 | GET | `/datasets/(?:tags/aggregation\|metadata/flattened)` | dataset |
| 14 | DELETE | `/datasets/ID` | deny |
| 15 | GET, HEAD, POST, PUT, PATCH, DELETE | `/datasets/(?P<dataset_id>ID)(?:/.+)?` | dataset |
| 16 | GET | `/documents/images/(?P<image_id>[^/]+)` | owned_doc |
| 17 | GET | `/documents/(?P<doc_id>ID)(?:/preview)?` | owned_doc |
| 18 | GET | `/thumbnails` | owned_doc |
| 19 | POST | `/documents/ingest` | owned_doc |
| 20 | GET, POST | `/chats` | owned_chat |
| 21 | POST | `/chats/ID/completions` | deny |
| 22 | GET, POST, PUT, PATCH, DELETE | `/chats/(?P<chat_id>ID)(?:/.+)?` | owned_chat |
| 23 | POST | `/chat/completions` | owned_chat |
| 24 | POST | `/openai/(?P<chat_id>ID)/chat/completions` | owned_chat |
| 25 | GET, POST | `/searches` | owned_search |
| 26 | GET, PUT, DELETE | `/searches/(?P<search_id>ID)` | owned_search |
| 27 | POST | `/searches/(?P<search_id>ID)/completions?` | owned_search |
| | Anything else, any OPTIONS, any `/v1/*`, any non-canonical path | `DENY_RULE` | deny |

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `policy.py`:
    - `@dataclass(frozen=True) class RouteRule: methods: frozenset[str]; path_regex: re.Pattern[str]; scope: Literal["public","session","dataset","owned_doc","owned_chat","owned_search","retrieval","deny"]`
    - `RULES: tuple[RouteRule, ...]` and `DENY_RULE: RouteRule`
    - `def api_path_for(url_path: str) -> str`: strips only a leading `/api/v1`.
    - `def classify(method: str, api_path: str) -> RouteRule`
    - `class ScopeResult(NamedTuple): allowed: bool; body: bytes | None = None; response: Response | None = None; query: dict[str, str] | None = None`
  - `sessions.py`: `class InMemorySessionStore` with `get(session_id) -> dict | None`, `put(session_id, session: dict) -> None`, `delete(session_id) -> None` and `sweep() -> int`. `put` calls `sweep`, which drops expired entries, so abandoned sessions no longer accumulate. The session dict keeps today's keys: `api_key`, `workspace_id`, `workspace_name`, `dataset_id`, `account_id` and `expires_at`. The class is deleted in P5-1. The moved functions keep their names, with `state` first, for example `current_workspace_session(state, request) -> dict`.
  - `proxy.py`: `async def forward(state, request, url: str, headers: dict, *, body: bytes | None, workspace_session: dict | None, api_path: str | None) -> Response`
  - `app.py`: `create_app() -> FastAPI`. It stores `platform`, `ragflow`, `ragflow_api_key`, `sessions` and the caches on `app.state`.
  - `tests/conftest.py`: fixtures `gateway` and `entered`.
    - One recording `httpx.MockTransport` serves both hosts: `AM_PLATFORM_URL=http://platform.test` and `RAGFLOW_BASE_URL=http://ragflow.test`.
    - `httpx.AsyncClient` is patched on `gateway_app.httpx`.
    - `platform.test` answers:
      - `POST /memory/tools/list_accessible_workspaces` with `{"workspaces": DIRECTORY}`, where `DIRECTORY` is mutable.
      - `POST /memory/tools/corpus_documents` with `{"dataset_id": "ds-a"}`.
      - `GET /tenant` with `{"tenant_id": "u_a"}`.
    - `ragflow.test` answers:
      - `GET /api/v1/datasets/ds-a/documents` with docs `[{"id": "doc-a", "thumbnail": "/api/v1/documents/images/img-a"}]`.
      - Chats with an owner-marked chat for `u_a` over `["ds-a"]`.
      - Anything else with `{"code": 0, "data": {}}`.
    - Fixture attributes: `.client`, `.platform_calls`, `.ragflow_calls`, `.directory`, `.entry_response`, `.cookie_value`.
    - `entered` posts `/workbench/session` with `{"workspace_id": "team_a"}` and headers `Authorization: Bearer am-key-a` and `Origin: http://testserver`.

- [x] **Step 1: Write the failing test**

```python
# tests/test_gateway_policy.py
@pytest.mark.parametrize("method,path,scope", [
    ("GET", "/files", "deny"), ("GET", "/system/tokens", "deny"), ("POST", "/chats_openai/c1/chat/completions", "deny"),
    ("POST", "/chats/c1/completions", "deny"), ("GET", "/agents", "deny"), ("DELETE", "/datasets/ds1", "deny"),
    ("OPTIONS", "/datasets", "deny"), ("GET", "/datasets/ds1/../../system/tokens", "deny"), ("GET", "/datasets//x", "deny"),
    ("GET", "/datasets/ds1%2Fx", "deny"), ("GET", "/language", "public"), ("PATCH", "/users/me", "session"),
    ("POST", "/datasets/ds1/search", "retrieval"), ("PUT", "/datasets/ds1", "dataset"), ("GET", "/thumbnails", "owned_doc"),
    ("PUT", "/chats/c1/sessions/s1", "owned_chat"), ("POST", "/searches/s1/completion", "owned_search")])
def test_classify(method, path, scope):
    assert policy.classify(method, path).scope == scope

def test_api_path_for_strips_only_rest_prefix():
    assert policy.api_path_for("/api/v1/datasets") == "/datasets"
    assert policy.classify("GET", policy.api_path_for("/v1/system/healthz")).scope == "deny"

def test_allowlist_matches_vendored_route_inventory():
    # text-parse @(manager|legacy_v1_manager).route("...", methods=[...]) in ragflow/api/apps/restful_apis/*.py
    # and ragflow/api/apps/backward_compat.py ('/v1' prefix for legacy); '<x>' -> 'x1'; no RAGFlow import
    pairs = inventory()
    assert len(pairs) == 309                                    # unique (method, path) pairs
    assert {(m, p) for m, p in pairs if policy.classify(m, p).scope != "deny"} == EXPECTED_ALLOWED   # 115 pairs
    assert all(r.scope == "deny" or any(m in r.methods and r.path_regex.fullmatch(p) for m, p in pairs) for r in policy.RULES)

# tests/test_gateway_scopes.py (characterization; must pass on web_gateway before the move)
def test_gateway_modules_stay_small():
    assert all(len(f.read_text().splitlines()) <= 500 for f in GATEWAY_DIR.glob("*.py"))
    assert len(WEB_GATEWAY.read_text().splitlines()) <= 10
def test_foreign_dataset_denied_own_forwarded_with_service_key(entered):
    assert entered.client.get("/api/v1/datasets/ds-other/documents").status_code == 403
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 200
    sent = entered.ragflow_calls[-1]
    assert sent.headers["authorization"] == "Bearer ragflow-service-key" and "cookie" not in sent.headers
def test_removed_member_loses_access(entered):
    entered.directory.clear()
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 403
    assert entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 401   # session dropped
def test_owned_doc_preview(entered):          # doc-a -> 200, doc-x -> 403
def test_chat_create_is_owner_marked(entered): # forwarded description startswith "[agents-memory-owner:"
def test_users_me_is_scrubbed(entered):        # data.email == "" and data.id == "team_a"
```

- [x] **Step 2: Run it to verify it fails**

First point the conftest's `create_app` import at `web_gateway`. Running `$T -q tests/test_gateway_scopes.py -k "not modules"` should pass on the old module, which proves the tests capture current behavior.

Then `$T -q tests/test_gateway_policy.py tests/test_gateway_scopes.py` should fail with `ModuleNotFoundError: ...gateway.policy` and with `1049 <= 10`.

- [x] **Step 3: Implement**

Write `policy.py` from the table. `classify` returns `DENY_RULE` for any path that:
- does not start with `/`;
- contains `//`;
- has a segment equal to `.` or `..`;
- contains `\`, `%` (a `%` left after the server's single decode means double encoding) or `\x00`.

Otherwise it returns the first rule where `method in rule.methods and rule.path_regex.fullmatch(api_path)`, and `DENY_RULE` if none matches.

Generate `EXPECTED_ALLOWED` once with `inventory()`, then review it by hand against the table.

Move the rest of `web_gateway.py` as mapped, changing nothing else. `policy.py` is not wired into dispatch yet. Nobody edits `web_gateway.py` after this task.

- [x] **Step 4: Run to verify it passes**

Run `$T -q tests/test_gateway_policy.py tests/test_gateway_scopes.py tests/test_web_gateway.py`: all pass. Run `.venv/bin/ruff check $GW tests`: clean.

- [x] **Step 5: Live check**

STACK, gateway started through the shim:
- `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18081/conf.json` gives `200`.
- Run ENTER with `<personal-key>` and `$WS=$TEAM`. It gives `200`.
- In a browser, the dataset files page at `:18081` lists the team documents.

- [x] **Step 6: Commit**

`git add $GW/gateway $GW/web_gateway.py tests/conftest.py tests/test_gateway_policy.py tests/test_gateway_scopes.py tests/test_web_gateway.py && git commit -m "refactor(gateway): split web_gateway into gateway package; add route policy table"`

### Task P0-3: Deny-by-default RAGFlow routing, local language PATCH, gateway docs truth

**Findings:** PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-04, TEST-04, FULL-03, USER-05, UI-U-09, PROJ-07   **Depends on:** P0-2

**Files:**
- Modify: `$GW/gateway/app.py`.
  - Replace the `route()` RAGFlow branch (formerly `web_gateway.py:799-878`) with policy dispatch.
  - Delete the `is_chat_path`, `is_search_path` and `dataset_resource_path` predicates, the "pass native RAGFlow operations through by default" comment and the `/chunks/` prefix.
  - Extract `set_language_cookie` from `/workbench/language` (formerly `:165-187`).
  - Add the local `PATCH /users/me` answer.
- Modify: `$GW/gateway/sessions.py`.
  - `workspace_directory` becomes a single-flight live lookup with no TTL.
  - Delete `invalidate_workspace_directory`, the `workspace_directory_cache` and the global `workspace_directory_lock`.
  - `current_workspace_session` stores the live directory on the returned session as `directory`.
- Modify: `$GW/gateway/proxy.py`. Delete the `invalidate_workspace_directory` call (formerly `:915-925`).
- Modify: `$GW/gateway/policy.py`. Export `DENIED_FAMILIES`, the 24 `(method, path)` rows below. The test and the route audit's denied-families table take their rows from it, and the live acceptance repro scenario consumes it (P8-12), so the lists cannot drift.
- Test: `tests/test_gateway_scopes.py`. Create: `tests/test_docs_truth.py`.
- Docs:
  - `docs/architecture/ragflow-workspace-route-audit.md:1-65`: rewrite from RULES. Include the allowlist table (P0-2), a denied-families table (`/system/tokens*`, `/tenants*`, `/providers*`, `/connectors*`, `/mcp/*`, `/files*`, `/file/*`, `/document/*`, `/agents*`, `/memories*`, `/messages*`, `/chats_openai/*`, `/chatbots/*`, `/searchbots/*`, `/dify/retrieval`, `/admin/*`, `/skills/*`, `/compilation-template*`, `/pipelines*`, dataset create/delete, `/v1/*`, each with its reason), the check order, and the ARCH-02 decision: one shared tenant behind the allowlist, with per-workspace tenants as the documented end state (scheduled in P10).
  - `docs/architecture/component-status.md:24-25` and `:44`: replace the tail, and add: "Membership is checked live on every gateway request, so the first request after removal is denied even with warm caches. A response stream opened before removal runs until it ends."
  - `docs/usage/platform-deployment.md:28-30` and `:163-165`.
  - `docs/usage/workspaces-and-annotations.md:41-43`.
  - `extensions/memory/web/guide.html:26` (ZH) and `:108` (EN).
  - `README.md:74` and `README_zh.md:67`.

**Interfaces:**
- Consumes: `policy.classify`, `policy.api_path_for`, `policy.ScopeResult`, `sessions.current_workspace_session`, `datasets.scoped_dataset_request`, `datasets.scoped_document_ingest`, `datasets._workspace_retrieval_body`, `datasets._workspace_dataset_ids_query`, `ownership.prepare_personal_chat_request`, `ownership.prepare_personal_search_request`.
- Produces, in `app.py`:
  - `GATEWAY_ERROR_CODES = {401: "NO_SESSION", 403: "OUTSIDE_WORKSPACE"}`
  - `def ragflow_error(request, status: int, code: str, message: str) -> JSONResponse`. It returns `{"code": status, "message": message, "data": False, "error": {"code": code, "message": message, "details": {"method": m, "path": api_path}, "request_id": uuid4().hex}}`. The existing `HTTPException` handler uses it for `/api` and `/v1` paths, with the code taken from `GATEWAY_ERROR_CODES` by status. Every other path keeps today's `{"detail"}` shape.
  - `def set_language_cookie(response, request, language: str | None) -> None`. `None` deletes the cookie.
  - `async def authorize(state, rule, request, session, api_path) -> ScopeResult`. It adapts each scope to the moved helpers:
    - `dataset` maps to `scoped_dataset_request` plus the rule-12 and rule-13 query pins.
    - `owned_doc` maps to the doc, preview and image checks. `/thumbnails` is denied until P0-4.
    - `retrieval` maps to `_workspace_retrieval_body` for rule 9 and to path equality for rule 10. Rule 11 is denied until P0-4.
    - `owned_chat` and `owned_search` map to the `prepare_personal_*` helpers.
    - `session` and `public` allow the request.
- Produces, in `policy.py`: `DENIED_FAMILIES: tuple[tuple[str, str], ...]`, one `(method, path)` probe per denied family.
- Produces, in `sessions.py`: `async def workspace_directory(state, api_key: str) -> dict`. Concurrent calls for the same `sha256(key)` share one in-flight `asyncio.Task`; no result is reused after it completes.
- Error codes, under their final names: `ROUTE_NOT_ALLOWED` (403), `OUTSIDE_WORKSPACE` (403) and `NO_SESSION` (401). The deny message is "This RAGFlow feature is not available inside an agents-memory workspace".

Check order in `route()` for `/api/` and `/v1/` paths. P0-5 inserts the origin check before step 1.

1. Run `classify(method, api_path_for(path))`. A `deny` result is answered with `ragflow_error(403, "ROUTE_NOT_ALLOWED")` and no upstream call.
2. A `public` request is forwarded without `Authorization` and without a session.
3. With no session, return 401 `NO_SESSION`.
4. `current_workspace_session` does the live membership check. On failure it returns 403 `OUTSIDE_WORKSPACE` and drops the session.
5. `PATCH /users/me` is answered locally (below).
6. `authorize`
7. `forward`

`PATCH /users/me` is never forwarded:
- A body whose keys are exactly `{"language"}` is mapped as `en` to `en`, and `zh` or `zh-Hans` to `zh`. The gateway then calls `set_language_cookie`, deleting the cookie for any other code, and returns `{"code": 0, "data": true}`.
- Any other body gets 403 `ROUTE_NOT_ALLOWED`.

The existing `GET /users/me` rewrite already reports the cookie language and stays as it is.

- [x] **Step 1: Write the failing test**

```python
# gateway/policy.py
DENIED_FAMILIES = (
    ("GET", "/api/v1/files"),
    ("GET", "/api/v1/files/f1"),
    ("POST", "/api/v1/file/rm"),
    ("GET", "/api/v1/document/get/doc-a"),
    ("GET", "/api/v1/system/tokens"),
    ("POST", "/api/v1/system/tokens"),
    ("DELETE", "/api/v1/system/tokens/t1"),
    ("GET", "/api/v1/tenants"),
    ("GET", "/api/v1/providers"),
    ("PATCH", "/api/v1/models/default"),
    ("POST", "/api/v1/mcp/servers"),
    ("GET", "/api/v1/connectors"),
    ("GET", "/api/v1/agents"),
    ("POST", "/api/v1/agents_openai/a1/chat/completions"),
    ("POST", "/api/v1/chats_openai/c1/chat/completions"),
    ("GET", "/api/v1/memories"),
    ("POST", "/api/v1/dify/retrieval"),
    ("GET", "/api/v1/admin/users"),
    ("POST", "/api/v1/files/link-to-datasets"),
    ("POST", "/api/v1/datasets"),
    ("DELETE", "/api/v1/datasets/ds-a"),
    ("GET", "/v1/document/download/x"),
    ("GET", "/api/v1/datasets/ds-a/%2e%2e/%2e%2e/system/tokens"),
    ("GET", "//api/v1/datasets"),
)
# tests/test_gateway_scopes.py
from extensions.custom_services.langchain_agent.gateway.policy import DENIED_FAMILIES


@pytest.mark.parametrize("method,path", DENIED_FAMILIES)
def test_denied_family_never_reaches_ragflow(entered, method, path):
    n = len(entered.ragflow_calls)
    r = entered.client.request(method, path, headers={"Origin": "http://testserver"})
    assert (
        r.status_code == 403
        and r.json()["code"] == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
    )
    assert len(entered.ragflow_calls) == n


def test_first_request_after_removal_is_denied_even_when_warm(entered):
    assert (
        entered.client.get("/api/v1/datasets/ds-a/documents").status_code == 200
    )  # warms the directory
    assert (
        entered.client.get("/api/v1/documents/doc-a").status_code == 200
    )  # warms the 60 s document cache
    entered.directory.clear()
    r = entered.client.get("/api/v1/documents/doc-a")
    assert r.status_code == 403 and r.json()["error"]["code"] == "OUTSIDE_WORKSPACE"


def test_no_session_code(gateway):
    assert gateway.client.get("/api/v1/datasets").json()["error"]["code"] == "NO_SESSION"


def test_public_language_has_no_service_key(gateway):
    assert gateway.client.get("/api/v1/language").status_code == 200
    assert "authorization" not in gateway.ragflow_calls[-1].headers


def test_language_patch_is_local(entered):
    n = len(entered.ragflow_calls)
    r = entered.client.patch(
        "/api/v1/users/me", json={"language": "zh-Hans"}, headers={"Origin": "http://testserver"}
    )
    assert r.json() == {"code": 0, "data": True} and "am_ui_language=zh" in r.headers["set-cookie"]
    assert len(entered.ragflow_calls) == n
    r = entered.client.patch(
        "/api/v1/users/me", json={"nickname": "x"}, headers={"Origin": "http://testserver"}
    )
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "ROUTE_NOT_ALLOWED"
        and len(entered.ragflow_calls) == n
    )


# tests/test_docs_truth.py
FORBIDDEN = {
    "docs/usage/platform-deployment.md": [
        "forwarding only the caller's",
        "does not inject operator keys",
        "`RAGFLOW_API_KEY` is optional",
    ],
    "docs/usage/workspaces-and-annotations.md": [
        "setting\noperations use the configured RAGFlow service identity",
        "operations use the configured RAGFlow service identity",
    ],
    "docs/architecture/component-status.md": ["pass native RAGFlow operations through"],
    "docs/architecture/ragflow-workspace-route-audit.md": [
        "passes through by default",
        "pass through by default",
    ],
    "extensions/memory/web/guide.html": ["The gateway blocks those global APIs"],
}
REQUIRED = {
    "docs/usage/platform-deployment.md": ["gateway/policy.py", "returns 403"],
    "docs/architecture/ragflow-workspace-route-audit.md": [
        "gateway/policy.py",
        "ROUTE_NOT_ALLOWED",
    ],
    "extensions/memory/web/guide.html": ["HTTP 403"],
}


def test_gateway_docs_match_the_deny_by_default_policy(): ...  # no FORBIDDEN phrase present, every REQUIRED phrase present
```

- [x] **Step 2: Run it to verify it fails**

`$T -q tests/test_gateway_scopes.py tests/test_docs_truth.py`. Expected:
- the import of `DENIED_FAMILIES` fails, and once it exists most cases fail with `assert 200 == 403`;
- the warm-cache test gets 200 from the 3 s directory cache;
- the PATCH is forwarded upstream;
- the docs test fails on `platform-deployment.md`.

- [x] **Step 3: Implement**

Make the edits listed above. The doc and guide replacements, in the glossary's terms:

- `platform-deployment.md:28-30`: "The gateway proxies platform requests with the caller's own credentials. For RAGFlow requests it keeps the caller's agents-memory key on the server, checks live workspace membership, and calls RAGFlow with the configured service key (`RAGFLOW_API_KEY`); the browser never receives that key. Only the routes the dataset, chat and search pages need are forwarded, each scoped to the selected workspace; every other RAGFlow route returns 403. The route table is `extensions/custom_services/langchain_agent/gateway/policy.py`; the page-by-page audit is [ragflow-workspace-route-audit.md](../architecture/ragflow-workspace-route-audit.md)."
- `platform-deployment.md:163-165`: "`RAGFLOW_API_KEY` is required for document operations and for workspace entry; without it, `POST /workbench/session` returns 503 and memory-only operation keeps working."
- `workspaces-and-annotations.md:41-43`: "Native RAGFlow Agent, Memory, global file, API-token, connector, model-provider, tenant and admin operations are not workspace-scoped, so the gateway refuses them with 403."
- `component-status.md:24-25`: "On Nov 17 the gateway passed native RAGFlow operations through with the service identity; the 2026-11-19 review reproduced a service-token leak and a removed member's team-file download through it, and the gateway now forwards only the allowlist in `gateway/policy.py` and returns 403 for everything else." The row 44 tail says the same in one sentence.
- `guide.html:108` (EN): "RAGFlow Agents, its internal Memories, global Files, API tokens, connectors, model-provider settings and tenant-wide settings are not part of a workspace. They would run under this deployment's shared RAGFlow service identity, so the gateway refuses them (HTTP 403). A permission message on one of these pages does not mean the selected dataset or its documents are broken."
- `guide.html:26` (ZH): 「Agents、RAGFlow Memories、全局 Files、API 令牌、连接器、模型供应商设置和租户级设置不属于空间功能。这些接口会以本部署共享的 RAGFlow 服务身份运行，因此网关会拒绝访问（HTTP 403）。出现权限提示不代表所选知识库或其中的文档损坏。」
- `README.md:74`, last cell: `🟡 per-workspace memory scopes; one shared RAGFlow tenant behind the gateway allowlist`
- `README_zh.md:67`, last cell: `🟡 记忆按空间隔离；RAGFlow 为单一共享租户，由网关白名单限制`

- [x] **Step 4: Run to verify it passes**

`$T -q tests/test_gateway_scopes.py tests/test_gateway_policy.py tests/test_web_gateway.py tests/test_docs_truth.py`: all pass. The `test_web_gateway.py` expectation that an unauthenticated `/api/v1/datasets` request gives 401 still holds.

- [x] **Step 5: Live check**

STACK. Run ENTER for alice with her personal key into her personal workspace, writing `$ALICE_JAR`. Then:

`for p in files system/tokens agents memories tenants providers connectors; do curl -s -o /dev/null -w "$p %{http_code}\n" -b "$ALICE_JAR" http://127.0.0.1:18081/api/v1/$p; done`

Every line ends in `403`. Next, `curl -s -b "$BOB_JAR" 'http://127.0.0.1:18081/api/v1/datasets?page=1' | head -c 120` returns `"code":0` with only the team dataset.

In the browser as bob: the dataset files page, settings save, retrieval test, chunk edit, chat create and converse, and search create and completion all work, with no 403 toast. Thumbnails stay empty until P0-4. Review reproductions 1 to 3 now return 403.

- [x] **Step 6: Commit**

`git add $GW/gateway tests/test_gateway_scopes.py tests/test_docs_truth.py docs/architecture/ragflow-workspace-route-audit.md docs/architecture/component-status.md docs/usage/platform-deployment.md docs/usage/workspaces-and-annotations.md extensions/memory/web/guide.html README.md README_zh.md && git commit -m "fix(gateway)!: deny RAGFlow routes outside the workspace allowlist; answer language PATCH locally"`

### Task P0-4: Close residual leaks inside allowed families

**Findings:** none beyond P0-3 (residual leaks found while designing it, plus the web-crawl SSRF at `ragflow/api/apps/restful_apis/document_api.py:521`, which is outside the register)   **Depends on:** P0-3

**Files:**
- Modify: `$GW/gateway/datasets.py`. Add `authorize_dataset`, `authorize_owned_doc`, `authorize_retrieval` and `referenced_dataset_ids`.
- Modify: `$GW/gateway/ownership.py`. Add `authorize_owned_chat` and `authorize_owned_search`, both of which run the nested-id check.
- Modify: `$GW/gateway/policy.py`. Add `RETRIEVAL_PIN_FIELDS`.
- `gateway/app.py` changes only by swapping its P0-3 adapters for these functions. It is already in P0-3's file set, and this is a one-line-per-scope edit.
- Test: `tests/test_gateway_scopes.py`
- Docs: `docs/architecture/ragflow-workspace-route-audit.md`. Add rows for each restriction below in this same commit.

**Interfaces:**
- Consumes: `ownership.personal_chat_details`, `ownership.personal_search_details`, `ownership.accessible_dataset_ids`, `datasets.dataset_document_ids`, `ScopeResult`.
- Produces:
  - `policy.RETRIEVAL_PIN_FIELDS = {"/retrieval": "dataset_ids", "/datasets/search": "dataset_ids", "/chat/mindmap": "kb_ids"}`
  - `datasets.referenced_dataset_ids(body: object) -> set[str]`. It recursively collects the string values of the keys `kb_ids`, `dataset_ids`, `kb_id` and `dataset_id` at any depth in dicts and lists.
  - `async def authorize_<scope>(state, request, session: dict, match: re.Match) -> ScopeResult`, one for each of the dataset, owned_doc, retrieval, owned_chat and owned_search scopes.

Restrictions:
- `/thumbnails`: every value of `doc_ids` and `doc_ids[]` must be in `dataset_document_ids`, and the set must not be empty.
- Retrieval:
  - Pin the `RETRIEVAL_PIN_FIELDS` field to `[session dataset]`.
  - Rule 10's path `dataset_id` must equal the session's dataset.
  - A non-empty `search_id` must pass `personal_search_details`, and a non-empty `chat_id` must pass `personal_chat_details`.
- Nested ids:
  - Retrieval and search bodies (create, update and completion, including `search_config.kb_ids` and a top-level `kb_ids`): `referenced_dataset_ids(body)` must be a subset of `{session dataset}`.
  - Chat bodies: it must be a subset of `accessible_dataset_ids`.
- `PUT /datasets/{own}`: a body that is not a JSON object returns 400. Otherwise `name` and `permission` are removed before forwarding.
- `POST /datasets/{own}/documents` with any `type=web` query value returns 403 `ROUTE_NOT_ALLOWED`.
- Repeated or bracketed query parameters: `GET /datasets?id=own&id=foreign` and `?id[]=foreign` are forwarded with only the session dataset, and `id[]` is never forwarded. For the doc and dataset checks, every value of a repeated key must pass.

- [x] **Step 1: Write the failing test**

```python
SO = {"Origin": "http://testserver"}


def test_thumbnails_require_owned_docs(entered):
    assert entered.client.get("/api/v1/thumbnails?doc_ids=doc-x").status_code == 403
    assert (
        entered.client.get("/api/v1/thumbnails?doc_ids[]=doc-a&doc_ids[]=doc-x").status_code == 403
    )
    assert entered.client.get("/api/v1/thumbnails?doc_ids=doc-a").status_code == 200


def test_retrieval_rejects_foreign_ids(entered):
    assert (
        entered.client.post(
            "/api/v1/datasets/search", json={"question": "q", "search_id": "foreign"}, headers=SO
        ).status_code
        == 403
    )
    assert (
        entered.client.post(
            "/api/v1/chat/mindmap", json={"question": "q", "kb_ids": ["ds-other"]}, headers=SO
        ).status_code
        == 403
    )
    assert (
        entered.client.post(
            "/api/v1/datasets/ds-other/search", json={"question": "q"}, headers=SO
        ).status_code
        == 403
    )


def test_search_completion_nested_kb_ids_pinned(entered_with_owned_search):
    r = entered_with_owned_search.client.post(
        "/api/v1/searches/s-a/completion",
        json={"question": "q", "kb_ids": ["ds-other"], "search_config": {"kb_ids": ["ds-a"]}},
        headers=SO,
    )
    assert r.status_code == 403


def test_dataset_put_drops_name_and_permission(entered):
    entered.client.put(
        "/api/v1/datasets/ds-a",
        json={"name": "T", "permission": "team", "description": "d"},
        headers=SO,
    )
    assert json.loads(entered.ragflow_calls[-1].content) == {"description": "d"}
    assert entered.client.put("/api/v1/datasets/ds-a", json=["x"], headers=SO).status_code == 400


def test_web_crawl_upload_denied(entered):
    assert (
        entered.client.post(
            "/api/v1/datasets/ds-a/documents?type=web", data={"url": "http://10.0.0.1"}, headers=SO
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/datasets/ds-a/documents/"),
        ("GET", "/api/v1/Datasets/ds-a"),
        ("HEAD", "/api/v1/datasets"),
        ("OPTIONS", "/api/v1/datasets/ds-a"),
    ],
)
def test_variants_denied(entered, method, path):
    assert entered.client.request(method, path, headers=SO).status_code == 403


@pytest.mark.parametrize("query", ["id=ds-a&id=ds-other", "id[]=ds-other", "id=ds-a&id[]=ds-other"])
def test_repeated_dataset_id_is_pinned(entered, query):
    entered.client.get(f"/api/v1/datasets?{query}")
    params = entered.ragflow_calls[-1].url.params
    assert params.get_list("id") in ([], ["ds-a"]) and params.get_list("id[]") == []


@pytest.mark.parametrize(
    "extra",
    [
        {"kb_ids": ["ds-other"]},
        {"meta": {"kb_id": "ds-other"}},
        {"search_config": {"kb_ids": ["ds-other"]}},
    ],
)
def test_nested_dataset_ids_in_chat_body_denied(entered, extra):
    n = len(entered.ragflow_calls)
    assert (
        entered.client.post("/api/v1/chats", json={"name": "c", **extra}, headers=SO).status_code
        == 403
    )
    assert len(entered.ragflow_calls) == n
```

- [x] **Step 2: Run it to verify it fails**

`$T -q tests/test_gateway_scopes.py -k "thumbnails or retrieval or nested or put_drops or web_crawl or variants or repeated"` gives failures. The thumbnails test gets 403 for `doc-a` (denied since P0-3), `name` is still in the forwarded body, and `type=web` returns 200.

- [x] **Step 3: Implement**

Write the functions with the signatures above and swap the scope dispatch in `app.py` to call them. Delete the P0-3 adapters they replace.

- [x] **Step 4: Run to verify it passes**

`$T -q tests/test_gateway_*.py tests/test_web_gateway.py`: all pass.

- [x] **Step 5: Live check**

STACK, browser as bob at `:18081`:
- Document thumbnails render.
- After saving dataset settings, the operator view of RAGFlow at `:9380` still shows the dataset named `agent-memory::<team-id>`.
- The mind map on the search page works.

Then `curl -s -o /dev/null -w '%{http_code}\n' -b "$BOB_JAR" -H 'Origin: http://127.0.0.1:18081' -F url=http://169.254.169.254 "http://127.0.0.1:18081/api/v1/datasets/$TEAM_DS/documents?type=web"` gives `403`.

- [x] **Step 6: Commit**

`git add $GW/gateway tests/test_gateway_scopes.py docs/architecture/ragflow-workspace-route-audit.md && git commit -m "fix(gateway): scope thumbnails, retrieval and nested dataset ids; block dataset rename and web crawl"`

### Task P0-5: Cookie session hardening

**Findings:** SECU-05, SECU-09   **Depends on:** P0-3

**Files:**
- Modify: `$GW/gateway/app.py`.
  - The identity injection (formerly `web_gateway.py:794-797`).
  - `/workbench/session` POST and DELETE (formerly `:280-363`).
  - `/workbench/language` and `set_language_cookie`.
  - Every `set_cookie` and `delete_cookie` call.
- Create: `tests/test_gateway_hardening.py`

**Interfaces:**
- Consumes: `ragflow_error`, `set_language_cookie`.
- Produces: `def same_origin(request: Request) -> bool` in `app.py`. It returns:
  - True for GET and HEAD;
  - `sec-fetch-site == "same-origin"` when that header is present;
  - otherwise `urlsplit(origin).netloc == host` when `Origin` is present;
  - otherwise True, for non-browser clients that send neither header.

Rules:
- A non-GET/HEAD request that carries `am_workspace_session` must pass `same_origin`. So must `/workbench/session` POST and DELETE, and `/workbench/language`, with or without the cookie. A failure returns 403, as `ROUTE_NOT_ALLOWED` on `/api` and `/v1` and as `{"detail": "Cross-origin request refused"}` elsewhere.
- The session's `api_key` is injected only when the request has no `Authorization` header, and only for `/teams`, `/invites/` and `/memory/`. A caller-supplied header always wins.
- POST `/workbench/session` requires `Content-Type: application/json` before parsing, and returns 415 otherwise.
- `am_workspace_session` and `am_ui_language` are set with `samesite="strict"`.
- The `X-AM-Workbench` guard comes in P5-2.

- [x] **Step 1: Write the failing test**

```python
def test_caller_authorization_wins_over_cookie_session(entered):
    entered.client.post(
        "/memory/tools/recall",
        json={},
        headers={"Authorization": "Bearer key-b", "Origin": "http://testserver"},
    )
    assert entered.platform_calls[-1].headers["authorization"] == "Bearer key-b"


def test_cookie_key_injected_only_without_header(entered):
    entered.client.post("/memory/tools/recall", json={}, headers={"Origin": "http://testserver"})
    assert entered.platform_calls[-1].headers["authorization"] == "Bearer am-key-a"


@pytest.mark.parametrize(
    "hdrs",
    [
        {"Origin": "http://evil.test"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_cross_origin_cookie_mutation_rejected(entered, hdrs):
    n = len(entered.ragflow_calls)
    assert (
        entered.client.post("/api/v1/chats", json={}, headers=hdrs).status_code == 403
        and len(entered.ragflow_calls) == n
    )


def test_cookie_mutation_without_browser_headers_allowed(entered):
    assert entered.client.post("/api/v1/chats", json={"name": "c"}).status_code == 200


def test_session_entry_requires_json_and_same_origin(gateway):
    h = {"Authorization": "Bearer am-key-a"}
    assert (
        gateway.client.post(
            "/workbench/session",
            content='{"workspace_id":"team_a"}',
            headers={**h, "Content-Type": "text/plain"},
        ).status_code
        == 415
    )
    assert (
        gateway.client.post(
            "/workbench/session",
            json={"workspace_id": "team_a"},
            headers={**h, "Origin": "http://evil.test"},
        ).status_code
        == 403
    )
    assert not gateway.platform_calls


def test_cookies_are_strict(entered):
    assert "samesite=strict" in entered.entry_response.headers["set-cookie"].lower()
    r = entered.client.post(
        "/workbench/language", json={"language": "en"}, headers={"Origin": "http://testserver"}
    )
    assert "samesite=strict" in r.headers["set-cookie"].lower()
```

- [x] **Step 2: Run it to verify it fails**

`$T -q tests/test_gateway_hardening.py`. The precedence test sees the cookie key replace `key-b`, and the origin, 415 and strict tests fail.

- [x] **Step 3: Implement**

Add `same_origin`. Call it at the top of `route()` and in the three Workbench endpoints. Inject the session key only when `"authorization" not in request.headers`. Add the content-type check. Change the 4 `samesite="lax"` sites to `"strict"`.

- [x] **Step 4: Run to verify it passes**

`$T -q tests/test_gateway_hardening.py tests/test_gateway_scopes.py tests/test_web_gateway.py`: all pass. The scope fixtures send `Origin: http://testserver`.

- [x] **Step 5: Live check**
  - `curl -s -o /dev/null -w '%{http_code}\n' -b "$BOB_JAR" -H 'Origin: http://127.0.0.1:9999' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:18081/api/v1/chats` gives `403`.
  - The same request with `-H 'Origin: http://127.0.0.1:18081'` does not give 403.
  - In the browser, workspace entry and chat creation at `:18081` still work.

- [x] **Step 6: Commit**

`git add $GW/gateway/app.py tests/test_gateway_hardening.py && git commit -m "fix(gateway): caller credentials win; refuse cross-origin cookie mutations; strict cookies"`

### Task P0-6: RAGFlow member mode hides denied families

**Findings:** none of its own; it supports PROJ-01, FULL-01 and SECU-04, because no navigation lands on a 403 page   **Depends on:** P0-3

Member mode means `appConf.workbenchUrl` is set. The gateway's `conf.json` always sets it, and native `:9380` never does, so operators keep full RAGFlow. No new flag is added.

**Files (vendored, minimal):**
- `ragflow/web/src/layouts/components/global-navbar.tsx`:
  - `:39-79`: add `'data-testid': 'nav-memory'` to the Memories item and `'nav-files'` to the Files item.
  - The three renderers at `:112`, `:191` and `:325` iterate `visibleMenuItems = appConf.workbenchUrl ? menuItems.filter(({ path }) => ![Routes.Agents, Routes.Memories, Routes.Files].includes(path)) : menuItems`.
- `ragflow/web/src/pages/user-setting/sidebar/index.tsx:43-80,112`: in member mode, only the `Routes.Profile` item.
- `ragflow/web/src/layouts/components/header.tsx`:
  - `:44`: `useListTenant(!appConf.workbenchUrl)`.
  - `:177`: the avatar `Link to` becomes `` `${Routes.UserSetting}${Routes.Profile}` `` in member mode.
- `ragflow/web/src/hooks/use-user-setting-request.tsx:417-436`: `useListTenant(enabled = true)` with `enabled: enabled && !!tenantId`, so no `GET /tenants` is sent and no 403 toast appears on every page.
- `ragflow/web/src/pages/home/applications.tsx:48-55`: in member mode, drop the Agents and Memories options.
- Create: `ragflow/web/src/layouts/components/__tests__/global-navbar.test.tsx`
- Modify: `ragflow/UPSTREAM.md`. After the 2026-10-13 section, add `### 2026-11-19 workspace member mode`. It ledgers:
  - the files above, as "gated by `appConf.workbenchUrl`; upstream behaviour unchanged without it";
  - the release's earlier unledgered edits: `global-navbar.tsx` (Workbench and Guide links), `locales/en.ts`, `locales/zh.ts`, `pages/agent/form/begin-form/index.tsx`, `docker/docker-compose.yml`, `docs/references/http_api_reference.md`, `docs/release_notes.md` and `internal/harness/README.md`.
- Modify: `extensions/memory/web/guide.html`. Add one sentence after the P0-3 sentence in each language:
  - EN: "Inside a workspace these navigation items (Agents, Memories, Files) are hidden."
  - ZH: 「在空间内，这些导航入口（Agents、Memories、Files）已隐藏。」

**Interfaces:**
- Consumes: `AppConf.workbenchUrl` (`ragflow/web/src/hooks/logic-hooks.ts:247`) and gateway `conf.json`.
- Produces: `useListTenant(enabled?: boolean)`, and test ids `nav-memory` and `nav-files`.

- [x] **Step 1: Write the failing test**

```tsx
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({ ...jest.requireActual('@/hooks/logic-hooks'), useFetchAppConf: () => mockConf }));
it('member mode hides agents, memories and files', () => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' };
  render(<MemoryRouter><DesktopNavbar /></MemoryRouter>);
  ['nav-agent', 'nav-memory', 'nav-files'].forEach((id) => expect(screen.queryByTestId(id)).toBeNull());
  expect(screen.getByTestId('nav-chat')).toBeInTheDocument();
});
it('operator mode keeps upstream items', () => {
  mockConf = { appName: 'RAGFlow' };
  render(<MemoryRouter><DesktopNavbar /></MemoryRouter>);
  ['nav-agent', 'nav-memory', 'nav-files'].forEach((id) => expect(screen.getByTestId(id)).toBeInTheDocument());
});
```

- [x] **Step 2: Run it to verify it fails**

`cd ragflow/web && npx jest src/layouts/components/__tests__/global-navbar.test.tsx` fails because `nav-agent` is found in member mode and `nav-memory` is missing in operator mode.

- [x] **Step 3: Implement**

Make the listed edits. Each filter is one expression; no new component. Rebuild `dist` on the host with `npm run build` until P1-4 lands; after P1-4 it is built through the Docker web stage.

- [x] **Step 4: Run to verify it passes**

The jest command passes, and `cd ragflow/web && npm run build` succeeds.

- [x] **Step 5: Live check**

STACK, gateway restarted on the new `dist`, browser as bob at `:18081` after entry:
- The navbar shows Home, Dataset, Chat, Search, Workbench and Guide only.
- The avatar opens Profile, and the settings sidebar lists Profile only.
- Home has no Agents or Memories tabs.
- DevTools Network shows no `GET /api/v1/tenants`.
- Native `:9380` as operator still shows every item.

- [x] **Step 6: Commit**

`git add ragflow/web/src/layouts/components ragflow/web/src/pages/user-setting/sidebar/index.tsx ragflow/web/src/hooks/use-user-setting-request.tsx ragflow/web/src/pages/home/applications.tsx ragflow/UPSTREAM.md extensions/memory/web/guide.html && git commit -m "feat(ragflow-web): member mode hides workspace-denied families"`

### Task P0-7: Split app.py into route modules (pure move)

**Findings:** none of its own; it is a prerequisite for P0-8   **Depends on:** P0-1

**Files:**
- Create the 5 route modules, moved verbatim from `$GW/app.py`:

| Module | Contents |
|---|---|
| `$GW/app_routes_auth.py` | `LoginRequest` and `RefreshRequest` (299-310), `MagicLinkRequest` (342-345), `/login` and `/refresh` (712-734), `/tenant` (736-754), `/magic-link` (861-872), `_session_response` and `_auth_error_response` (1288-1308) |
| `$GW/app_routes_keys.py` | `ProvisionKeyRequest` (348-370), the mint helpers from `_TEAM_NOT_FOUND_DETAIL` through `_assert_team_membership` (430-471), `/provision-key` (874-946), `/keys*` (948-996) |
| `$GW/app_routes_agent.py` | `AgentRequest` and `PromptTemplateRequest` (312-339), `_run_agent` (536-599), `/agent` (756-783), `/prompt-templates*` (785-859) |
| `$GW/app_routes_teams.py` | team request models (373-381, 398-423), `_team_owner_or_404` (474-488), `_LAST_OWNER_DETAIL` (491-494), `/teams` create and list (1006-1041), members GET and POST (1043-1096), role (1157-1195), remove (1197-1220), retention set and enforce (1222-1278) |
| `$GW/app_routes_invites.py` | `CreateInviteRequest` (383-395), `_respond_invite` (497-528), `POST /teams/{tenant}/invites` (1098-1145), accept and decline (1147-1155) |

- Modify: `$GW/app.py`. It keeps the infrastructure (43-128), the auth resolver block (131-291) unchanged until P0-8, `_wire_hardening` and `create_app` (607-710), `/health` and `/ready`. Its docstring lists the modules. `create_app` includes the routers in today's order, with `web_admin` still first. The file must end at 500 lines or fewer.
- Create: `$GW/test_route_table.py`

**Interfaces:**
- Consumes: `app._db_engine`, `app._memory_repo`, `app.RagflowIndex`, `require_principal` and `require_agent_principal`, all still in `app.py`.
- Produces: `create_router(**factories) -> APIRouter` in each module:
  - `app_routes_auth.create_router(*, principal)`
  - `app_routes_keys.create_router(*, engine, principal)`
  - `app_routes_agent.create_router(*, engine, repo, agent_principal)`
  - `app_routes_teams.create_router(*, engine, index, principal)`
  - `app_routes_invites.create_router(*, engine, principal)`

  `app.py` passes `engine=lambda: _db_engine()`, `repo=lambda: _memory_repo()` and `index=lambda: RagflowIndex.from_env()`, so the existing `monkeypatch.setattr(app_module, "_db_engine" | "_memory_repo" | "RagflowIndex", ...)` calls keep working. The `app_module.prompt_templates` and `app_module.orchestrator` patches work too, because they patch the shared module objects.

- [x] **Step 1: Write the failing test**

```python
EXPECTED_ROUTES = sorted(
    [
        ("POST", "/login"),
        ("POST", "/refresh"),
        ("GET", "/tenant"),
        ("POST", "/magic-link"),
        ("POST", "/agent"),
        ("GET", "/prompt-templates"),
        ("POST", "/prompt-templates"),
        ("PUT", "/prompt-templates/{template_id}"),
        ("DELETE", "/prompt-templates/{template_id}"),
        ("POST", "/provision-key"),
        ("GET", "/keys"),
        ("DELETE", "/keys/{key_id}"),
        ("POST", "/teams"),
        ("GET", "/teams"),
        ("GET", "/teams/{tenant}/members"),
        ("GET", "/teams/{tenant}/members"),  # web_admin duplicate
        ("POST", "/teams/{tenant}/members"),
        ("POST", "/teams/{tenant}/invites"),
        ("POST", "/invites/{invite_id}/accept"),
        ("POST", "/invites/{invite_id}/decline"),
        ("POST", "/teams/{tenant}/members/{sub}/role"),
        ("DELETE", "/teams/{tenant}/members/{sub}"),
        ("GET", "/teams/{tenant}/retention"),
        ("PUT", "/teams/{tenant}/retention"),
        ("POST", "/teams/{tenant}/retention"),
        ("POST", "/teams/{tenant}/retention/enforce"),
        ("GET", "/a2a/peers"),
        ("GET", "/a2a/peers/{peer_id}/skills"),
        ("POST", "/a2a/call"),
        ("GET", "/health"),
        ("GET", "/ready"),
        ("GET", "/memory/tools"),
        ("POST", "/memory/tools/{name}"),
        ("GET", "/workbench"),
        ("GET", "/workbench/{asset}"),
    ]
)


def test_route_table_is_exactly_the_documented_surface():
    assert (
        _routes(create_app()) == EXPECTED_ROUTES
    )  # (method, path) per APIRoute; excludes /_internal/*, openapi, docs


def test_app_module_is_under_500_lines():
    assert len(Path(app_module.__file__).read_text().splitlines()) <= 500
```

- [x] **Step 2: Run it to verify it fails**

First record `$T --collect-only -q extensions/custom_services/langchain_agent tests > /tmp/p07-before.txt`. Then `$T -q $GW/test_route_table.py` gives 1 passed (the table already matches) and 1 failed (`1308 <= 500`).

- [x] **Step 3: Implement**

Move the code verbatim. The only edits are indentation and turning module globals into the injected factories. Request models move with their router. Run `wc -l` and confirm every new file has 500 lines or fewer.

- [x] **Step 4: Run to verify it passes**
  - `$T --collect-only -q extensions/custom_services/langchain_agent tests | grep -v test_route_table | diff - <(grep -v test_route_table /tmp/p07-before.txt)` prints nothing, apart from the trailing count line.
  - `$T -q extensions/custom_services/langchain_agent tests/test_auth_app.py tests/test_error_envelope.py tests/test_a2a_boundary.py tests/test_orchestrator_slice_e2e.py` gives the same pass and skip counts as before, plus 2.
  - `.venv/bin/ruff check $GW` is clean.

- [x] **Step 5: Live check**

STACK: `curl -s localhost:8009/openapi.json | $PY -c 'import json,sys;print(len(json.load(sys.stdin)["paths"]))'` prints the same count as on `0e8de3a`.

- [x] **Step 6: Commit**

`git add $GW/app.py $GW/app_routes_*.py $GW/test_route_table.py && git commit -m "refactor(platform): split app.py into route modules (pure move)"`

### Task P0-8: Live membership on every platform HTTP route; drop duplicate team routes

**Findings:** USER-01, CRIT-01, REPRO-01, INTE-06, CODE-03, FULL-11, FEAT-11   **Depends on:** P0-7

**Files:**
- Create: `$GW/auth/live_principal.py` (about 90 lines) and `$GW/test_live_principal.py`.
- Modify: `$GW/app.py`.
  - Delete `_api_key_identity`, `_resolve_principal`, `require_principal`, `require_agent_principal` and the Header binding (formerly 131-291).
  - Delete the `web_admin` import and include (formerly 688-690).
  - `create_app` calls `live_principal.configure(lambda: _db_engine())`.
  - The docstring at formerly 14-30 states the new rule.
- Modify the route modules:
  - `app_routes_auth.py` (`/tenant`), `app_routes_keys.py`, `app_routes_teams.py` and `app_routes_invites.py` use `require_personal_identity`.
  - `app_routes_agent.py` uses `require_live_principal`.
  - `app_routes_teams.py` gains `GET /teams/{tenant}/retention`, moved from `web_admin.py:27-34`. It calls `retention.get_team_retention` and maps `MemoryError` to 404 `team not found`.
  - The `create_router` parameter names change to match.
- Modify: `$GW/a2a_web.py:123`. Rename the parameter `require_agent_principal` to `principal`; the tuple shape is unchanged.
- Delete: `$GW/web_admin.py`.
- Modify tests:
  - `$GW/test_route_table.py`: drop the duplicate `GET` members row and the `PUT` retention row, and add the coverage test.
  - `$GW/test_a2a_web.py:41,61` and `$GW/test_prompt_templates_api.py:20,51,154,231,236`: the override key becomes `live_principal.require_live_principal`. The values stay the same tuples.
  - `$GW/test_teams_api.py`:
    - The `team_key_client` fixture (`:85-89`) overrides `require_live_principal` with `(principal_from_identity(Identity(tenant=TEAM_KEY, user=SUB_A)), {"sub": SUB_A, "am_api_key": True})`.
    - Its `PUT .../retention` calls (`:140-145`) become `POST`.
    - Roster assertions read `members` only; the web_admin `team` key is gone.
  - `$GW/test_provision_key.py:201`: the same fixture change.
- Docs:
  - `extensions/memory/scopes.py:9-12`: "Authorization already happened at `KeyResolver.resolve` on every surface: the MCP `_guard` and the platform's `require_live_principal`."
  - `docs/architecture/component-status.md:54,72,74` and `docs/architecture/team-shared-memory.md:268-272`, plus the T2 and T11 rows at `:435` and `:444`: "Team keys are accepted on `/agent`, `/prompt-templates*`, `/a2a/*` and `/memory/tools` after a live membership check on every request; a removed member gets 404; management routes (`/tenant`, `/keys*`, `/provision-key`, `/teams*`, `/invites*`) return 403 for team keys."
  - `extensions/memory/web/guide.html:59` (ZH): 「移除成员后，该成员的团队密钥在所有接口上立即失效。不要把团队密钥发给非成员。」
  - `guide.html` (EN), a new `<li>` after `:102`: "Removing a member makes their team keys stop working on every interface immediately."

**Interfaces:**
- Consumes: `extensions.memory.server.KeyResolver` (unmoved), `MemoryRepo(engine=...)`, `jwt_verify.verify_token` (called through the module so tests can patch it), `auth_principal.principal_from_identity` and `principal_from_claims`.
- Produces, in `auth/live_principal.py`:

```python
def configure(engine_factory: Callable[[], sa.Engine]) -> None
def require_live_principal(authorization: str | None = Header(None, alias="Authorization")) -> tuple[Principal, dict]
    # sk_am_ -> KeyResolver(MemoryRepo(engine=f())).resolve(key) on every request, then
    #           (principal_from_identity(identity), {"sub": identity.user, "am_api_key": True})
    # other bearer -> (principal_from_claims(claims), claims) via jwt_verify.verify_token
def require_personal_identity(auth=Depends(require_live_principal)) -> tuple[Principal, dict]
    # principal.tenant_id != principal.user_id -> 403 "shared-scope API keys are not accepted here; use a personal key"
```

Error mapping, which keeps today's text and HTTPException shapes:

| Condition | Response |
|---|---|
| Missing header, or bad scheme | 401 `missing Authorization header` / `invalid Authorization header` |
| `apikey.AuthError` | 401 `invalid API key (<reason>)` |
| `MemoryError` NOT_FOUND (removed member) | 404 `no memory scope for this identity` |
| `RuntimeError` (DSN unset) | 500 `memory store not configured` |
| `MemoryStoreUnavailable` | 500 `memory store unavailable` |

The key is never echoed.

Route bindings:

| Routes | Dependency |
|---|---|
| `/agent`, `/prompt-templates*`, `/a2a/*` | `require_live_principal` |
| `/tenant`, `/keys*`, `/provision-key`, `/teams*`, `/invites*` | `require_personal_identity` |
| `/memory/tools*` | keeps the MCP guard, which uses the same resolver |

- [x] **Step 1: Write the failing test**

```python
# test_live_principal.py: real QA Postgres. Seed team(owner sub-lp-owner, alice sub-lp-alice, bob sub-lp-bob) with
# teams.create_team / add_member; mint real keys with keymint.mint_key (alice team key tenant_origin="team",
# alice personal key, bob team key); then DELETE alice's memberships row directly (out-of-band, so this test
# does not depend on P0-9 revocation) and commit. monkeypatch app_module._db_engine -> QA engine.
REMOVED_MEMBER_ROUTES = [
    ("GET", "/tenant", None),
    ("POST", "/agent", {"message": "hi", "session_id": SESSION}),
    ("GET", "/prompt-templates", None),
    ("POST", "/prompt-templates", {"name": "n", "prompt": "p"}),
    ("PUT", "/prompt-templates/" + TID, {"name": "n", "prompt": "p"}),
    ("DELETE", "/prompt-templates/" + TID, None),
    ("POST", "/provision-key", {}),
    ("GET", "/keys", None),
    ("DELETE", "/keys/" + KID, None),
    ("POST", "/teams", {}),
    ("GET", "/teams", None),
    ("GET", "/teams/{team}/members", None),
    ("POST", "/teams/{team}/members", {"user_id": "sub-lp-x"}),
    ("POST", "/teams/{team}/invites", {"invitee_sub": "sub-lp-x", "role": "member"}),
    ("POST", "/invites/" + IID + "/accept", None),
    ("POST", "/invites/" + IID + "/decline", None),
    ("POST", "/teams/{team}/members/sub-lp-owner/role", {"role": "member"}),
    ("DELETE", "/teams/{team}/members/sub-lp-owner", None),
    ("GET", "/teams/{team}/retention", None),
    ("POST", "/teams/{team}/retention", {"days": 30}),
    ("POST", "/teams/{team}/retention/enforce", None),
    ("GET", "/a2a/peers", None),
    ("GET", "/a2a/peers/p1/skills", None),
    ("POST", "/a2a/call", {"peer_id": "p1", "action": "a"}),
]


@requires_db
@pytest.mark.parametrize("method,path,body", REMOVED_MEMBER_ROUTES)
def test_removed_members_team_key_is_not_found_on_every_http_route(
    removed_alice, method, path, body
):
    r = removed_alice.client.request(
        method,
        path.format(team=removed_alice.team),
        json=body,
        headers=removed_alice.team_key_headers,
    )
    assert r.status_code == 404 and "no memory scope for this identity" in r.text


@requires_db
def test_current_member_team_key_runs_agent_and_templates(member_bob):  # positive control
    assert (
        member_bob.post("/agent", json={"message": "hi", "session_id": SESSION}).json()["tenant_id"]
        == member_bob.team
    )
    assert (
        member_bob.post("/prompt-templates", json={"name": "t1", "prompt": "p"}).json()["scope"]
        == "team"
    )


@requires_db
def test_current_member_team_key_forbidden_on_management(member_bob):
    for m, p in [("GET", "/tenant"), ("GET", "/keys"), ("POST", "/teams")]:
        assert member_bob.request(m, p, json={} if m == "POST" else None).status_code == 403


# test_route_table.py (no DB)
EXEMPT = {
    "/health",
    "/ready",
    "/login",
    "/refresh",
    "/magic-link",
    "/workbench",
    "/workbench/{asset}",
    "/memory/tools",
    "/memory/tools/{name}",
}


def test_every_authenticated_route_depends_on_require_live_principal():
    for route in _api_routes(create_app()):
        if route.path not in EXEMPT:
            assert require_live_principal in _dependency_calls(route.dependant), (
                route.path
            )  # recursive over sub-dependants


def test_removed_member_table_covers_every_live_route():
    assert {(m, normalize(p)) for m, p, _ in REMOVED_MEMBER_ROUTES} == _live_routes(create_app())


def test_each_method_path_registered_once():
    routes = _routes(create_app())
    assert len(routes) == len(set(routes)) and ("PUT", "/teams/{tenant}/retention") not in routes
```

`requires_db` skips with a reason that names `AGENTS_MEMORY_TEST_QA_DSN`. P1-2 makes such skips fail under `AGENTS_MEMORY_REQUIRE_DB=1`.

- [x] **Step 2: Run it to verify it fails**

With QA-PG, `$T -q $GW/test_live_principal.py $GW/test_route_table.py`. Expected:
- `/agent`, `/prompt-templates` and `/a2a/*` return 200 for the removed member's key, which reproduces REPRO-01;
- the route-table tests fail with an ImportError on `require_live_principal`;
- the duplicate check fails, `36 != 34`.

- [x] **Step 3: Implement**

Create `live_principal.py` with the signatures and error mapping above. It is a plain `def` dependency, so FastAPI runs the sync KeyResolver call in its threadpool, the same as today's `require_principal`. Swap every router's dependency, delete the old resolver block and `web_admin.py`, and move `GET` retention.

- [x] **Step 4: Run to verify it passes**
  - With QA-PG, the Step 2 command passes all 24 parametrized rows.
  - `$T -q extensions/custom_services/langchain_agent tests/test_auth_app.py tests/test_a2a_boundary.py tests/test_orchestrator_slice_e2e.py -m "not e2e"` gives 0 failed.
  - `bash scripts/ci/run_memory_gates.sh` gives 0 failed.
  - `.venv/bin/ruff check .` is clean.
  - With QA-PG, `$T -q extensions/custom_services/langchain_agent/test_provision_key.py extensions/custom_services/langchain_agent/test_live_principal.py extensions/custom_services/langchain_agent/test_route_table.py extensions/custom_services/langchain_agent/test_teams_api.py extensions/custom_services/langchain_agent/test_prompt_templates_api.py extensions/custom_services/langchain_agent/test_a2a_web.py` gives 0 failed.

- [x] **Step 5: Live check**

STACK:
1. The owner runs `curl -s -o /dev/null -w '%{http_code}\n' -X DELETE localhost:8009/teams/$TEAM/members/alice-qa -H "Authorization: Bearer $OWNER_KEY"`, which gives `200`.
2. Run the exit-check loop for `/prompt-templates` and `/agent` with `$ALICE_TEAM_KEY`. Each gives `404`, with body `no memory scope for this identity`.
3. `curl -s -o /dev/null -w '%{http_code}\n' -X PUT localhost:8009/teams/$TEAM/retention -H "Authorization: Bearer $OWNER_KEY" -H 'Content-Type: application/json' -d '{"days":30}'` gives `405`.

- [x] **Step 6: Commit**

`git rm $GW/web_admin.py && git add $GW extensions/memory/scopes.py docs/architecture/component-status.md docs/architecture/team-shared-memory.md extensions/memory/web/guide.html && git commit -m "fix(security): resolve every platform HTTP bearer through the live-membership KeyResolver"`

### Task P0-9: Removing a member revokes their team keys; backfill orphans (0011)

**Findings:** IX-DOMA-02   **Depends on:** P0-1

**Files:**
- Create: `extensions/memory/team_invites.py`. Move these verbatim from `extensions/memory/teams.py`: `InviteNotFoundError` and `InviteExistsError` (92-113), `_coerce_invite_id`, `create_invite`, `respond_invite` and `revoke_invite` (360-528). The module imports `_set_actor`, `_assert_team_exists`, `ROLES`, `MembershipExistsError` and `TeamNotFoundError` from `teams`.
- Modify: `extensions/memory/teams.py`.
  - The bottom re-exports the moved names (`from .team_invites import ...  # noqa: E402`), so `teams.create_invite` and the others keep working for the routes, the CLI and `test_teams_invites.py`.
  - In `remove_member` (315-357), after the DELETE: `UPDATE agents_memory.api_keys SET status = 'revoked', revoked_at = now() WHERE tenant = :team AND user_id = :user_id AND status = 'active'`. Only `status` and `revoked_at` change, so the 0005 `BEFORE INSERT OR UPDATE OF tenant, user_id` trigger does not fire.
- Create: `extensions/memory/migrations/0011_revoke_removed_member_keys.sql`
- Modify: `extensions/memory/migrations/README.md`. Add the row "Revoke active team keys whose member was already removed (data-only backfill)".
- Create: `extensions/memory/test_team_lifecycle.py`
- Modify: `extensions/memory/web/guide.html`.
  - `:59` (ZH) as set in P0-8 becomes 「移除成员后，该成员的团队密钥在所有接口上立即失效并被撤销；重新加入的成员需要创建新的团队密钥。不要把团队密钥发给非成员。」
  - The EN `<li>` from P0-8 becomes "Removing a member revokes their team keys immediately; a re-added member must create new team keys."
- Modify: `docs/usage/workspaces-and-annotations.md:22-23`. "Removing a member revokes that member's team keys in the same transaction; a re-added member mints new keys. Existing deployments are backfilled by migration 0011." `revoked_reason` arrives with 0013.

**Interfaces:**
- Consumes: `api_keys.status` and `revoked_at` (0001, 0003), the am_app UPDATE grant on `api_keys`, and `keymint.mint_key(conn, *, sub, tenant, user, tenant_origin)`.
- Produces:
  - `teams.remove_member(conn, *, team, user_id, actor) -> None`. It now also revokes keys; the signature is unchanged.
  - `extensions.memory.team_invites`
  - Migration `0011_revoke_removed_member_keys.sql`

The migration, which is idempotent by construction:

```sql
UPDATE agents_memory.api_keys k
   SET status = 'revoked', revoked_at = now()
 WHERE k.status = 'active' AND k.tenant ~ '^team_' AND k.tenant <> k.user_id
   AND NOT EXISTS (SELECT 1 FROM agents_memory.memberships m WHERE m.tenant = k.tenant AND m.user_id = k.user_id);
```

- [x] **Step 1: Write the failing test**

```python
@requires_db
def test_remove_member_revokes_only_that_members_team_keys(conn):
    team = teams.create_team(conn, display_name="rk", created_by="sub-rk-owner")["tenant"]
    teams.add_member(conn, team=team, user_id="sub-rk-alice", created_by="sub-rk-owner")
    teams.add_member(conn, team=team, user_id="sub-rk-bob", created_by="sub-rk-owner")
    _, alice_team = keymint.mint_key(
        conn, sub="sub-rk-alice", tenant=team, user="sub-rk-alice", tenant_origin="team"
    )
    _, alice_personal = keymint.mint_key(
        conn, sub="sub-rk-alice", tenant="sub-rk-alice", user="sub-rk-alice"
    )
    _, bob_team = keymint.mint_key(
        conn, sub="sub-rk-bob", tenant=team, user="sub-rk-bob", tenant_origin="team"
    )
    teams.remove_member(conn, team=team, user_id="sub-rk-alice", actor="sub-rk-owner")
    assert _status(conn, alice_team) == "revoked" and _revoked_at(conn, alice_team) is not None
    assert _status(conn, alice_personal) == "active" and _status(conn, bob_team) == "active"


@requires_db
def test_backfill_revokes_orphans_and_is_idempotent(conn):
    # mint a team key while a member, then DELETE the memberships row directly (pre-0.1.1 removal)
    sql = (MIGRATIONS / "0011_revoke_removed_member_keys.sql").read_text()
    assert conn.execute(text(sql)).rowcount >= 1 and _status(conn, orphan) == "revoked"
    assert _status(conn, other_member_key) == "active"
    assert conn.execute(text(sql)).rowcount == 0


def test_teams_module_under_500_lines():
    assert len(Path(teams.__file__).read_text().splitlines()) <= 500
```

- [x] **Step 2: Run it to verify it fails**

With QA-PG, `$T -q extensions/memory/test_team_lifecycle.py` gives `'active' == 'revoked'`, a missing-migration `FileNotFoundError` and `581 <= 500`.

- [x] **Step 3: Implement**

Do the pure move first and confirm that `$T -q extensions/memory/test_teams.py extensions/memory/test_teams_invites.py` is unchanged. Then add the UPDATE and the migration.

- [x] **Step 4: Run to verify it passes**
  - With QA-PG, `$T -q extensions/memory/test_team_lifecycle.py extensions/memory/test_teams.py extensions/memory/test_teams_invites.py $GW/test_teams_api.py $GW/test_live_principal.py` passes.
  - `tests/test_migrate_packaging.py` passes, so numbering is still contiguous.
  - `bash scripts/ci/run_memory_gates.sh` gives 0 failed.

- [x] **Step 5: Live check**

STACK:
- `$PY -m extensions.memory.migrate` prints `applied 0011_revoke_removed_member_keys.sql`, and `--status | tail -1` prints `[applied] 0011_revoke_removed_member_keys.sql`.
- Running the migration again prints no new apply.
- Then `curl -s -o /dev/null -w '%{http_code}\n' -X POST localhost:8009/agent -H "Authorization: Bearer $ALICE_TEAM_KEY" -H 'Content-Type: application/json' -d '{"message":"hi","session_id":"2f6c0d6e-0000-4000-8000-000000000001"}'` gives `401` (`invalid API key (revoked)`).

- [x] **Step 6: Commit**

`git add extensions/memory/teams.py extensions/memory/team_invites.py extensions/memory/migrations/0011_revoke_removed_member_keys.sql extensions/memory/migrations/README.md extensions/memory/test_team_lifecycle.py extensions/memory/web/guide.html docs/usage/workspaces-and-annotations.md && git commit -m "fix(teams): removing a member revokes their team keys; backfill orphans (0011)"`

### Task P0-10: Rotate the RAGFlow service key, re-run reproductions, record the hotfix

**Findings:** SECU-02   **Depends on:** P0-3, P0-4, P0-5, P0-6, P0-8, P0-9

**Files:**
- Modify: `docs/usage/platform-deployment.md`. Add the section `## Rotate the RAGFlow service key` before `## Database backup` (`:177`):
  1. Sign in to RAGFlow at `:9380` as the service user and create a new API token.
  2. Set `RAGFLOW_API_KEY` in `secrets.env` to the new value.
  3. Restart the gateway and the platform (`docker compose -f docker-compose.platform.yml up -d gateway platform`, or restart the native processes).
  4. Delete every other token on the service tenant, including the old one.

  Also add a sentence to the gateway paragraph rewritten in P0-3: "Deployments that ran the 2026-11-17 pass-through gateway (`0e8de3a`) must rotate the RAGFlow service key; see [Rotate the RAGFlow service key](#rotate-the-ragflow-service-key)."
- Carry these over from the main checkout, as owner decision 10 directs:
  - `docs/review/2026-11-19-release-candidate-review/`, the whole folder, unchanged except its `README.md` (below).
  - `docs/issues/2026-11-19-gateway-ragflow-passthrough.md`
- Modify: `docs/issues/2026-11-19-gateway-ragflow-passthrough.md`. Its status becomes "**Status:** resolved in 0.1.1. See [the hotfix changelog](../changelogs/2026-11-19-gateway-deny-by-default.md)."
- Modify: `docs/issues/README.md`. Add its row, marked RESOLVED.
- Modify: `docs/review/2026-11-19-release-candidate-review/README.md`. Under the reproduction table, add "Status after 0.1.1", giving the code for each of reproductions 1 to 4.
- Modify: `docs/review/README.md`. Add the review's index row.
- Create: `docs/changelogs/2026-11-19-gateway-deny-by-default.md`. It covers what changed in P0-1 to P0-9 and the test counts. It also records the live HTTP codes for reproductions 1 to 4 and for the P0-3 loop, the rotation date for each host, and the Phase 0 exit-check output (ruff, the no-DB unit summary with the coverage floor, the `run_memory_gates.sh` summary) on the tagged sha. It includes these callouts:
  - members lose RAGFlow Agents, Memories, Files, token, connector and provider pages (owner decision 1);
  - a re-added member mints new keys;
  - PUT `/teams/{t}/retention` is gone, and POST is the only write.
- Modify: `docs/changelogs/README.md`. Add the changelog row.
- Modify: `pyproject.toml:7`, setting `version = "0.1.1"`, and refresh `uv.lock` with `uv lock`.

**Interfaces:**
- Consumes: every earlier P0 task.
- Produces: tag `v0.1.1`, plus a rotated service key on every host that ran `0e8de3a` (owner decision 2).

- [x] **Step 1: Write the failing test**

`grep -c '## Rotate the RAGFlow service key' docs/usage/platform-deployment.md; test -f docs/changelogs/2026-11-19-gateway-deny-by-default.md`

- [x] **Step 2: Run it to verify it fails**

The same command prints `0` and exits with status 1.

- [x] **Step 3: Implement**

Write the docs above in English, with clickable relative links. Copy the two carried-over paths with `cp -R` from `/Users/frankji/Projects/Yalotein/agents_memory/docs/...`.

- [x] **Step 4: Run to verify it passes**
  - The grep prints `1` and the `test -f` succeeds.
  - `$T -q tests/test_docs_truth.py` passes.
  - Every link in the new and changed files resolves. Check with `grep -o '](\([^)]*\))' <files>` and `ls` each target.

- [x] **Step 5: Live check**

The owner rotates the key on every host that ran `0e8de3a`, using the new runbook. Then, on STACK:
- With the old key, `curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer <old-ragflow-key>" http://127.0.0.1:9380/api/v1/datasets` returns a RAGFlow auth error. With the new key, the same request returns `"code":0`.
- Re-run review reproductions 1 to 4 and the P0-3 curl loop. Every reproduction returns 403, or 401/404 for number 4.
- Run the full Phase 0 exit check.

Record codes only, never token values.

- [x] **Step 6: Commit**

`git add docs/usage/platform-deployment.md docs/changelogs docs/issues docs/review pyproject.toml uv.lock && git commit -m "docs: record gateway deny-by-default hotfix and service key rotation (0.1.1)"`, then `git tag -a v0.1.1 -m "agents-memory 0.1.1 security hotfix"` once the exit check passes and its output is in the changelog (owner decisions 3 and 4).

## Phase exit

- [x] `ruff check .` gives `All checks passed!`. Collection has no errors. The no-DB unit run gives 0 failed with `--cov-fail-under=46`.
- [x] With QA-PG, `run_memory_gates.sh` gives 0 failed, `removed_member_not_found_envelope_on_every_tool` gives 29 passed, and the Phase 0 suites give all passed with 0 skipped.
- [x] `migrate --status` ends in `[applied] 0011_revoke_removed_member_keys.sql`, and a second apply is a no-op.
- [x] The navbar jest test passes and `npm run build` succeeds.
- [x] Live, as the removed member at `:18081`: `/system/tokens` (GET and POST), `/files`, `/document/get/<team-doc>` and non-language `PATCH /users/me` give 403. A language PATCH as a member gives 200 and sets `am_ui_language=zh`.
- [x] Live, at `:8009`: alice's old team key on `/prompt-templates` and `/agent` gives 401 or 404.
- [ ] The old RAGFlow service key is refused on every host and the new one works (owner decision 2). Local stack verified 2026-11-20 (deleted token 401, current key code 0); the owner rotates the deployment hosts before the 0.1.1 deploy.
- [x] `web_gateway.py` has 10 lines or fewer; `app.py`, `teams.py` and every `gateway/*.py` have 500 or fewer. No doc claims a native pass-through (`test_docs_truth.py`).
- [x] The changelog, the issue, the review and the indexes are updated. The tracker and its history are updated, the Phase 0 exit-check output for the tagged commit is in the changelog, and `v0.1.1` is tagged.

## Deviations from skeleton

1. **`require_live_principal` signature (P0-8).** It is a plain `def` dependency that returns today's `(Principal, claims)` tuple. The skeleton had an async dependency with `run_in_threadpool` that put the JWT claims on `request.state.jwt_claims`. Every handler at `app.py:746-1200`, plus `a2a_web.py` and all the test overrides, destructures the tuple, and FastAPI already runs sync dependencies in its threadpool. Keeping the tuple keeps the hotfix diff small, and P4-5 can reshape it.
2. **`resolve_workspace_for` (P0-8).** It is not created in P0-8, because nothing in Phase 0 calls it. Its first caller, P4-7 (workspace selection on `/agent` and `/prompt-templates`), adds it to `auth/live_principal.py`.
3. **Gateway directory cache (P0-3).** The 3 s TTL cache is deleted, not kept for the chooser. The chooser (`GET /workbench/session`, `web_gateway.py:271`) and entry (`:300`) already force-refresh, so once authorization stops using the cache it has no reader. A single-flight live lookup, reused within the same request through `session["directory"]`, replaces it.
4. **README status cells (P0-3).** At `README.md:74` and `README_zh.md:67`, the agents-memory cell is `✅`; the yellow marker belongs to a competitor column. The cell becomes `🟡` with the new text, following the source designs A-3 and G-8.
5. **Invite move range (P0-9).** The invite code to move is `teams.py:92-113` (the exception classes) plus `:360-528`, which includes `_coerce_invite_id`. The skeleton's `369-529` misses both.
6. **Route inventory count (P0-2).** The vendored decorators parse to 309 unique `(method, path)` pairs, not 309 decorators. The test asserts the pair count.
7. **Scope handler placement (P0-3/P0-4).** In P0-3 the scope handlers are small adapters in `gateway/app.py` over the moved helpers, because `datasets.py` and `ownership.py` are not in P0-3's file list. P0-4 moves the tightened `authorize_*` functions into those modules. `/thumbnails` and `/chat/(mindmap|recommendation)` are denied between those two commits. Both commits ship inside 0.1.1.
8. **Nested dataset ids, "meta" (P0-4).** No single vendored field named `meta` carries dataset ids. The rule is implemented as `referenced_dataset_ids`, which collects `kb_ids`, `dataset_ids`, `kb_id` and `dataset_id` at any depth. That covers `search_config.kb_ids`, the top-level `kb_ids` read at `ragflow/api/apps/restful_apis/search_api.py:230`, and any metadata nesting.
9. **Gateway docs text (P0-3).** The rotation sentence from G-8 moves to P0-10, together with the runbook section, so no link dangles between commits. G-8's "the gateway answers RAGFlow page requests with 503" is corrected to the real behavior: without `RAGFLOW_API_KEY`, workspace entry (`POST /workbench/session`) returns 503.
10. **Test fixtures (P0-2).** `tests/test_web_gateway.py` keeps its own local `gateway` fixture, which shadows the conftest fixture in that module only. Only its imports and the monkeypatch target change. `web_gateway_app.py` is unchanged, because it is already a 5-line shim.
11. **Cross-origin error code (P0-5).** Cross-origin refusals on `/api` paths use `ROUTE_NOT_ALLOWED`, because the catalog has no cross-origin code.
12. **No `KeyResolverProtocol` (P0-1).** Source design C-1 added `KeyResolverProtocol`. P0-1 does not, because the skeleton keeps KeyResolver untouched until P2-1. The test doubles only gain `resolve_workspace`.
13. **Version bump (P0-10).** P0-10 also sets `pyproject.toml` to `version = "0.1.1"` and refreshes `uv.lock`, so the tag matches the package version.
14. **Native platform port.** Live checks use the native platform on `127.0.0.1:8009`. The skeleton's `:18080` applies only under compose.
