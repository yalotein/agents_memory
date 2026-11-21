# 23 · Code quality and modularity

**Lens:** code-quality, modularity, file-and-folder-structure, dead-code, duplication, test-layout-and-ci-honesty, error-handling, logging
**Score:** **4.8 / 10**
**Bottom line:** The core is good: one guarded MCP tool path, closed error envelopes, logging instead of print, no bare excepts. The release candidate is not shippable as it stands. CI fails on the first two steps (ruff, then pytest collection), and the memory suite has stale test doubles. Two handlers are registered for the same team route and the one users actually hit is the wrong one. About 1,000 lines of hardening code are dead or point at modules that don't exist. The 2026-10-03 modularity issue was acted on for recall.py only; every other file it listed has grown since (server.py +323, app.py +277), and two new files are over 950 lines (web_gateway.py, ragflow_index.py).

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).


---

## Code quality and modularity

### Scope
I read the whole `extensions/` tree and `scripts/` in the worktree `/Users/frankji/Projects/Yalotein/am-release` (branch `codex/agents-memory-release-2026-11-17` @ 0e8de3a). Specific checks:
- line counts against the 500-line rule
- whether `docs/issues/2026-10-03-modularity-target-structures.md` was acted on
- route and helper duplication
- dead modules
- test layout and CI honesty
- error handling and logging

Read-only probes I ran: `ruff check .`; a FastAPI route dump plus a TestClient request against `create_app()` (in-process, no server started); `pytest extensions/claude-code-skills/memory`; and a script comparing the Skill verb map to `TOOL_ORDER`.

**Score: 4.8 / 10.** The core design is good. The release candidate fails its own CI and has route duplication and dead code.

### What is good
- **One business path for MCP and HTTP.** `extensions/memory/web_api.py:20,112` runs browser requests through the same `build_server()` and `TOOL_ORDER` as MCP.
- **Closed error envelopes.** `extensions/memory/server.py:276-310` (`_guard`) never lets a raw traceback reach a client.
- **Race fixed with a lock.** `extensions/memory/ragflow_index.py:155-159` puts a single-flight lock on `ensure_dataset` and documents the RAGFlow `<name>(1)` race it prevents.
- **Tests stay out of the wheel.** `setup.py:16-27` excludes the co-located test modules and explains why.
- **Clean error handling and logging.** There are no bare `except:` in product code, and product code uses `logging`.
- **One planned split was done.** `recall.py` went from 880 to 217 lines across `recall_select.py` and `recall_llm.py` (commit 133d749).

### Findings, worst first

**CODE-01 (High): CI fails on its first two gates.** `.github/workflows/ci.yml:50` runs `ruff check .`, which reports 6 errors. `ci.yml:58` runs `pytest --collect-only -q`, which aborts because `tests/test_audit_d06_candidate.py:7` does `AUDIT_PATH = ROOT / "in-depth test/scripts/audit_d06_candidate.py"` and then `exec_module` on a directory that is not tracked. Six more d06 test files do the same thing.

**CODE-02 (High): stale test doubles.** `server.py:302` now calls `resolver.resolve_workspace(identity, workspace_id)`, but `test_server_index_stats.py:32` `class _AcceptAllResolver:` has no such method. Separately, `test_server.py:90` asserts the tool order from before annotations were added. Because `extensions/memory` is now in testpaths, CI goes red even after CODE-01 is fixed.

**CODE-03 (Medium): two handlers for one route; the user-facing one is wrong.** `web_admin.py:17` `@router.get("/teams/{tenant}/members")` is included at `app.py:690`, ahead of `app.py:1043`, so the hardened `app.py` handler is dead code. I confirmed this with a probe: with no DSN set, the request returned the generic `INTERNAL_ERROR` envelope with the message `"内部服务器错误"`, not `app.py`'s "memory store not configured". Retention is also duplicated: `PUT` in `web_admin` maps `ValueError`/`MemoryError` to 404 "team not found", while `POST` in `app.py` maps domain errors to 400.

**CODE-04 (Medium): the modularity issue was mostly not acted on.** It still says `## Status: OPEN` and lists recall at 880 lines. Since it was filed, the other files grew:

| File | At filing | Now |
|---|---|---|
| repo.py | 1946 | 2014 |
| cli.py | 1747 | 1863 |
| server.py | 1434 | 1757 |
| app.py | 1031 | 1308 |
| memory_client.py | 1039 | 1126 |

`web_gateway.py` (1049) and `ragflow_index.py` (976) have no record. The issue's "lane Q `make_engine`" never landed: `grep 'def make_engine'` finds nothing, and engines are still built in 8 places. `build_server` is one closure of about 1,185 lines (server.py:545-1730).

**CODE-05 (Medium): the gateway is one closure with the security policy written inline.** `web_gateway.py:124-1049` is a single `create_app`. `route()` (765-1047) mixes several jobs: proxying, credential injection, authorization, response rewriting, cookies, SPA static serving and HTML injection. Lines 862-864 say "pass native RAGFlow operations through by default", and the only denial is a three-clause condition at 870-878 before `headers["authorization"] = f"Bearer {ragflow_api_key}"`. That policy cannot be unit-tested without a built `ragflow/web/dist`.

**CODE-06 (Medium): the hardening modules are dead or broken.**
- `error_handlers.py:243` imports `RagflowMcpError`, but `ragflow_mcp.py:14` defines `RagflowMCPError`.
- `:204` imports a `supabase_memory` module that does not exist. Both failures are logged on every unhandled exception, as seen in the probe.
- `unified_cache.py` (763 lines) has no product importer, yet `component-status.md:55` calls it "Present & runnable".
- User-facing messages are Chinese (`:316`), and a demo `main()` that prints emoji ships in the module.

**CODE-07 (Medium): two transports, and one breaks corpus.** If `ragflow_sdk` can be imported (it is vendored in `ragflow/sdk/python`), `ragflow_index.py:160-163` picks the SDK client. `upload_document`, `parse_document`, `list_documents` and `list_corpus_documents` then return `None` ("httpx client unavailable — degrading", `:693-695`). There are also 15 broad excepts that turn failures into empty results, and production code uses `assert`.

**CODE-08 (Medium): the CLI duplicates plumbing.** `cli.py:1231 _local_store` and `:1257 _local_engine` repeat the same resolve/create/dispose pattern. `cli.py:873 _presented_key` duplicates `server.py:248`. `_parser` alone is about 500 lines (103-599). There are still no corpus, annotation or workspace commands.

**CODE-09 (Low): the Skill driver carries a DB-level selftest.** `memory_client.py:590 _cleanup_statements` ("TEST-ONLY ... DELETEs") and `:546 sa.create_engine(_resolve_app_dsn())` live in the Skill driver. Its tests (30 passed locally) are outside testpaths, so CI never runs them, and nothing guards `_VERBS` against `TOOL_ORDER`. They match 29/29 today, but nothing would catch drift.

**CODE-10 (Low): folder names no longer match the code.**
- `auto_commit.py:9` tells you to run `python -m extensions.claude_code_skills.auto_commit`, but the folder name has a hyphen, so that path cannot import.
- `extensions/a2a` is a "placeholder only" while the real A2A code lives in `langchain_agent/a2a_web.py`.
- `langchain_agent/README.md` says "LangChain agent service" but the folder now holds the platform API and the gateway.
- `ragflow_qa_support.py` is a test helper sitting at the repo root.

**CODE-11 (Low): CLAUDE.md is out of date on tests.** `CLAUDE.md:115` says "the memory wedge is **not** in `testpaths`", but `pyproject.toml:195-196` includes it. Tests are spread over 7 roots.

**CODE-12 (Low): gateway state is never swept.** `web_gateway.py:261-262` prunes sessions only when they are looked up, so abandoned sessions keep a member `api_key` in memory until restart. `dataset_document_cache` has no cap. `web_api.py:79-81` turns any exception into a 400 "Invalid memory operation" without logging it.

### Lead verification

| Lead | Result |
|---|---|
| L1 ruff 6 errors | Confirmed (re-ran: "Found 6 errors") |
| L2 collection abort | Confirmed and extended: 7 test files exec the untracked `in-depth test/` scripts |
| L3 memory suite 5 failures | Confirmed by reading the fake (`_AcceptAllResolver` has no `resolve_workspace`); suite not re-run |
| L4 gateway pass-through | Confirmed at 862-878; reframed as untestable inline policy (CODE-05) |
| L5 in-process sessions | Confirmed and extended: no expiry sweep, no cap (CODE-12) |
| L6 Skill 29 tools / CLI gaps | Confirmed: 29/29 by script; CLI lacks corpus, annotation and workspace commands |
| L7 files over 500 lines | Confirmed by `wc`; growth against the issue table measured (CODE-04) |
| L8, L9 | Not re-checked (outside this dimension) |
| L10 dist not built | Consistent: `web_gateway.py:126-127` raises without `index.html` |
| L11 branch | Confirmed: 3 commits over 1fc9fa9 |
| L12 | Not applicable |

### Recommendations
1. **Commit 1, CI green:** run `ruff --fix` plus the 2 manual fixes, fix the test fakes and the tool-order assertion, and resolve the d06 dependency (commit the scripts or delete the 7 tests).
2. **Commit 2, delete dead code:** remove `unified_cache.py` and its tests, the dead `error_handlers` branches and demo `main()`, the shadowed members route, `extensions/a2a`, and `auto_commit.py`.
3. Split `server.py` into `tools_*.py` modules, each with a `register()` function, before adding more tools.
4. Turn the gateway's RAGFlow authorization into a table-driven policy module that denies by default.
5. Route the CLI and Skill through `build_server().call_tool`, with a parity test keyed on `TOOL_ORDER`.
6. Remove the `ragflow_sdk` transport so `ragflow_index.py` uses one httpx client.

### What this role would do first
Make the branch pass its own CI before acting on anything else. Apply the ruff fixes, repair the two stale memory test doubles, and remove the untracked `in-depth test/` dependency. Then run `ruff check . && pytest -q -m "not e2e and not ragflow"` and confirm it is green. Until those gates pass, nobody can tell whether a refactor or security fix in this release breaks something. After that, the dead-code deletion commit removes about 1,000 lines with no behavior change and makes the modularity work smaller.
