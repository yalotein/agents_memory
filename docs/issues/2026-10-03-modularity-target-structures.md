# Modularity target structures — six product files over 870 lines (CQ-03)

## Status: RESOLVED 2026-11-20 (rescue plan; P7-1 closed the record)

Every file in the [Final sizes](#final-sizes) table is now 500 lines or fewer, split or deleted
by its rescue task. [`tests/test_repository_layout.py`](../../tests/test_repository_layout.py)
enforces the 500-line limit on every tracked product file under `extensions/` and `scripts/`
(plus root `*.py`); the only over-limit files are the `scripts/ci` harnesses listed under
[Accepted exceptions](#accepted-exceptions-ci-harnesses), each capped at its measured size.

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md);
register ID **CQ-03**, severity **Medium** (code-quality dimension; evidence:
[01-findings-register.md](../review/2026-10-03-multirole-review/01-findings-register.md) row CQ-03,
[21-code-quality.md](../review/2026-10-03-multirole-review/21-code-quality.md) §CQ-03).

## What is wrong

Six product files each exceed 870 lines with no modularity record, contrary to the repo
convention ([docs/issues/README.md](README.md): a chunky / mixed-responsibility file out of
scope for current work gets a recorded target structure + fix prompt). Per the convention
this file IS the record; nothing below is fixed now.

## Verified sizes (date-stamped)

The [release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
executes these splits. `wc -l` re-measured 2026-11-20 on `rescue/2026-11-19` (Phase 1 head);
"2026-10-03" is the original register measurement, "0e8de3a" the release candidate.

| File | 2026-10-03 | Now (2026-11-20) | Status | Owner task |
|---|---|---|---|---|
| `extensions/custom_services/langchain_agent/web_gateway.py` | — | **5** (1049 at 0e8de3a) | done: split into the `gateway/` package | P0-2 |
| `extensions/custom_services/langchain_agent/app.py` | 1007 | **256** (1308 at 0e8de3a) | done: split into `app_routes_*.py` | P0-7 |
| `extensions/custom_services/langchain_agent/unified_cache.py` | — | **deleted** (763 at 0e8de3a) | done: unwired dead code removed | P1-5 |
| `extensions/memory/server.py` | 1398 | **237** (1757 at 0e8de3a) | done: split into `server_auth.py` (334) and the `server_tools_*.py` registrars: investigations (403), memory (252), documents (330), annotations (149), workspaces (201) | P2-1 |
| `extensions/memory/repo.py` | 1869 | **66** (2014 at 0e8de3a) | done: `MemoryRepo` facade over mixins in `repo_models.py` (233), `repo_index.py` (165), `repo_base.py` (243), `repo_investigations.py` (353), `repo_reads.py` (406), `repo_redact.py` (170), `repo_documents.py` (67), `repo_memories.py` (465); the engine-factory clause is closed: `from_url` builds its engine with `db.create_engine` | P2-2 |
| `extensions/memory/cli.py` | 1747 | **deleted** (1863 at 0e8de3a) | done: moved into the `cli/` package: `__init__.py` (125, `main` + re-exports), `__main__.py` (5), `tree.py` (435), `repo_verbs.py` (251), `auth.py` (410), `local.py` (359), `remote.py` (216), `printers.py` (178); `_local_store` now opens its connection through `_local_engine`, the only engine builder | P2-3 |
| `extensions/custom_services/langchain_agent/rate_limit.py` | — | **382** (889 at 0e8de3a) | done: the dead `rate_limit`/`circuit_breaker` decorators and the demo `main` deleted; buckets moved to `rate_limit_buckets.py` (245), the breaker to `circuit_breaker.py` (187), both re-exported | P2-4 |
| `extensions/custom_services/langchain_agent/tracing.py` | — | **411** (674 at 0e8de3a) | done: the dead `traced`/`span`/`async_span` helpers and the demo `main` deleted; `SpanKind`, `Span` and `TraceContext` moved to `tracing_models.py` (90), re-exported | P2-4 |
| `extensions/memory/ragflow_index.py` | — | **427** (975 at 0e8de3a) | done: SDK path deleted; documents ops in `ragflow_documents.py` (382), the no-op index in `ragflow_noop.py` (90) | P3-1 |
| `extensions/claude-code-skills/agents-memory/memory_client.py` (was `…/memory/`) | 1039 | **302** (1126 at 0e8de3a) | done: driver generated from the verb registry; the live selftest moved to `scripts/ci/memory_skill_selftest.py` (455) and `scripts/ci/memory_skill_selftest_support.py` (230) | P4-11 |

`extensions/memory/recall.py` (880 on 2026-10-03) is 217 lines now and no longer needs a split.
The target structures below are the 2026-10-03 design; where a rescue task names a different
layout, the task wins.

## Final sizes

`wc -l` measured 2026-11-20 on `rescue/2026-11-19` (P7-1), against the release candidate `0e8de3a`.

| Path | Lines at 0e8de3a | Lines now | Resolving task |
|---|---|---|---|
| `extensions/memory/repo.py` | 2014 | 66 | P2-2 |
| `extensions/memory/cli.py` | 1863 | deleted (the `cli/` package; largest module `tree.py`, 343) | P2-3 |
| `extensions/memory/server.py` | 1757 | 284 | P2-1 |
| `extensions/custom_services/langchain_agent/app.py` | 1308 | 315 | P0-7 |
| `extensions/memory/recall.py` | 217 | 217 | done 2026-10-03 |
| `extensions/claude-code-skills/agents-memory/memory_client.py` (was `…/memory/`) | 1126 | 302 | P4-11 |
| `extensions/custom_services/langchain_agent/web_gateway.py` | 1049 | 5 (shim over the `gateway/` package; largest module `gateway/app.py`, 496) | P0-2 |
| `extensions/memory/ragflow_index.py` | 976 | 427 | P3-1 |
| `extensions/custom_services/langchain_agent/rate_limit.py` | 889 | 406 | P2-4 |
| `extensions/custom_services/langchain_agent/tracing.py` | 674 | 411 | P2-4 |
| `extensions/custom_services/langchain_agent/unified_cache.py` | 763 | deleted | P1-5 |
| `extensions/memory/teams.py` | 581 | 447 | P0-9 |
| `extensions/memory/retention.py` | 546 | 498 | P3-7 |
| `scripts/security/scan_secrets.py` | 749 | 416 (catalogue and scope rules in `scan_secrets_rules.py`, 366) | P7-1 |

## Accepted exceptions (CI harnesses)

These `scripts/ci` harnesses are still over 500 lines. They are `KNOWN_EXCEPTIONS` in
[`tests/test_repository_layout.py`](../../tests/test_repository_layout.py), each with its
measured size as a ceiling: the test fails if one grows (split it) or drops to 500 or fewer
(delete its entry). Product code gets no exceptions.

| Path | Ceiling (lines) |
|---|---|
| `scripts/ci/run_ragflow_deterministic_operator_e2e.py` | 585 |
| `scripts/ci/run_ragflow_mock_model_operator_e2e.py` | 509 |

`scripts/ci/smoke_live_stdio.py` (1227) and `scripts/ci/gate_team_corpus_retention.py` were deleted in P8-13
(the acceptance suite replaced them); `scripts/ci/run_workbench_browser_e2e.py` was deleted in P5-5.

## Carve-out: auth envelope and engine factory (CQ-01, CQ-02)

The 2026-10-03 record kept these two duplications out of the target structures. The facts
measured 2026-11-20 (P7-1):

- **CQ-01 is closed.** `auth_envelope` has one definition, in `extensions/memory/envelope.py`;
  `server.py` and `server_auth.py` import it.
- **`make_engine` never landed** in `extensions/memory/_dsn.py`. The shared store-engine
  builder is `extensions/memory/db.py::create_engine` (pins `search_path` to `agents_memory`).
- `grep -rn "create_engine(" extensions` finds 62 lines. The product call sites are:
  - through `db.create_engine`: `repo_base.py:84`, `retention_job.py:71`,
    `move_projections.py:154`, `cli/local.py:67`, `langchain_agent/app.py:95` and
    `langchain_agent/gateway/sessions.py:103`;
  - the definition itself, `db.py:21` and its `sa.create_engine` call at `db.py:48`;
  - `migrate.py:96` and `migrate.py:125`, which build their own engine from the migration DSN.
  - The rest are test fixtures: `extensions/memory/conftest.py:48`,
    `langchain_agent/_teams_api_support.py:109`, `langchain_agent/_provision_key_support.py:126`
    and 49 lines in `test_*` files.
- **Decision: not pursued.** Each site builds its own process-local pool in under 10 lines,
  which affects neither file size nor correctness, so a further engine factory adds nothing.

## Target structures

Each split keeps the original file as a **thin facade** re-exporting its public names, so
every existing import (tests, CI gates under `scripts/ci/`, `orchestrator.py`, harnesses)
keeps working untouched. New modules are siblings in the same package.

### 1. `extensions/memory/repo.py` (1946) — the event-sourced SQLAlchemy repository

**(a) Responsibility:** the durable memory core — event append + projections
(investigations, findings, ruled-out, sources, provenance, redactable quote content,
personal memories) plus the async RAGFlow-index projection worker pool.

**Status:** done in P2-2. The landed layout is the one in the table above (the P2-2 task
layout wins over the target below).

**(b) Target structure:**
- `repo_models.py` — `Scope`, `Recall` dataclasses; pure helpers `_parse_time_window`,
  `_read_filter`, `_valid_confidence`, `_json`.
- `repo_index.py` — the worker-pool module funcs (`_read_index_queue_cap`,
  `_index_projection_stats`, `_index_submit_or_drop`, `_index_release`,
  `_shutdown_index_workers`) + an `IndexProjector` owning `_project_to_index` /
  `index_projection_stats`, composed by the repo.
- `repo_events.py` — `_Base` mixin: `_begin`/`_connect`/`_append_event`/`_caller_role`/
  `_assert_exists` + write verbs `start_investigation`, `record_finding`,
  `record_ruled_out`, `record_claim_provenance`, `redact_claim_content`.
- `repo_reads.py` — read verbs `list_investigations`, `recall`,
  `what_have_we_ruled_out`, `provenance_for`.
- `repo_memories.py` — personal-memory verbs `search_index`, `record_memory`,
  `recall_memories`, `forget_memory`, `list_memories`.
- `repo.py` — facade: `class MemoryRepo(_Base, _Events, _Reads, _Memories, _Index)`
  re-exporting everything + `Scope`/`Recall`; module-level `_index_projection_stats`
  stays importable (`test_repo.py` polls it).

**(c) Bounded fix prompt:**
1. Create the five sibling modules above; move code verbatim (no behavior change) from `repo.py`.
2. Reduce `repo.py` to the mixin-composed `MemoryRepo` + re-exports (`Scope`, `Recall`, `_index_projection_stats`, `_parse_time_window`).
3. Composition over copy: shared plumbing (`_begin`/`_connect`/`_append_event`) lives once in `_Base`.
4. Do NOT touch the engine construction (lane Q's `make_engine` in `_dsn.py`) — call it if it exists by then.
5. Verify: `.venv/bin/python -m pytest extensions/memory tests -q -m "not e2e"` then `.venv/bin/ruff check extensions/memory`.

### 2. `extensions/memory/cli.py` (1747) — the `am` CLI front end

**(a) Responsibility:** three planes behind one argparse front end — thin repo-backed
memory verbs, HTTP auth plane (login/logout/keys against the orchestrator), and the
local-DSN bootstrap plane (keymint keys + team admin); the file's own banner comments
already sketch these split lines.

**(b) Target structure:**
- `cli_parser.py` — `_parser()` (~490 lines) + window-flag helpers (`_check_window`,
  `_add_window_flags` equivalents, `_json_object`).
- `cli_verbs_memory.py` — `_repo_from_env` + the seven thin repo verbs
  (`_cmd_investigations/_recall/_redact_quote/_start/_ruled_out/_remember/_forget`)
  + row predicates (`_is_investigation_row`).
- `cli_verbs_auth.py` — login/logout plane: `_orchestrator_url`, `_credentials_path`,
  `_save/_load_credentials`, `_http_post/get/delete`, `_raise_or_json`, `_extract_error`,
  `_agent_label`, `_cmd_login`, `_cmd_logout`.
- `cli_verbs_local.py` — local-DSN plane: `_presented_key`, `_team_keyring_path`,
  `_team_key`, `_validate_local_identity`, `_validate_team_id`, `_require_local_flag`,
  `_raise_team_error`, `_cmd_keys_mint/list/revoke`, `_cmd_teams_*`, `_local_store`
  callers.
- `cli_present.py` — `_print_json`, `_print_*` renderers, `_emit_error`.
- `cli.py` — facade: `main()` argv dispatch + re-exports; keeps `cli._parse_time_window`
  and the verbs importable (`test_cli.py` monkeypatches them).

**(c) Bounded fix prompt:**
1. Split along the banner-comment planes into the five siblings above; move code verbatim.
2. `cli.py` keeps only `main()` + re-exports so `from extensions.memory import cli` and `cli.main(argv)` are unchanged.
3. Import `_auth_envelope` and the engine from lane Q's shared modules (CQ-01/CQ-02) — do not re-home them here.
4. Keep `_parse_time_window` re-exported on the facade (`test_cli.py:379` pokes `cli._parse_time_window`).
5. Verify: `.venv/bin/python -m pytest extensions/memory tests -q -m "not e2e"` then `.venv/bin/ruff check extensions/memory`.

### 3. `extensions/memory/server.py` (1434) — the MCP front door (FastMCP)

**Done (P2-1, 2026-11-20).** The landed layout differs from (b): `server_auth.py` holds the auth core, `_index_purge_result`, `KeyResolverProtocol` and `ToolDeps`; five `server_tools_<family>.py` modules each expose `register(mcp, deps)`; the corpus helpers live in `server_tools_documents.py`; `build_server()` stays in `server.py`. `KeyResolver._assert_membership`, the `/provision-key` team mint and the `/teams/{tenant}/members` listing all call `teams.assert_membership`.

**(a) Responsibility:** key→identity resolution (`KeyResolver`), request guards and
scope builders, and `build_server()` registering ~20 MCP tools as one ~880-line closure
delegating to repo / RAGFlow index.

**(b) Target structure:**
- `server_auth.py` — `KeyResolver`, `_presented_key`, `_guard`, `_scope`, `_ns_scope`
  (already thin wrappers over `scopes.py:scope_for`), `_sanitize_tags`,
  `_internal_envelope`.
- `server_corpus.py` — `_corpus_gate`, `_corpus_bound_dataset`,
  `_corpus_dataset_unavailable`, `_decode_file_content`, `_index_purge_result`.
- `server_tools_memory.py` — the 14 memory-side tool bodies
  (`start_investigation` … `list_my_memory`).
- `server_tools_corpus.py` — `search_memory`, `corpus_*`, `search_corpus`,
  `list_my_teams` tool bodies.
- `server_tools.py` — thin `build_server()` wiring repo + index + the four helpers above
  into tool registrations (order = `TOOL_ORDER` preserved verbatim).
- `server.py` — facade re-exporting `build_server`, `KeyResolver`, `TOOL_ORDER`,
  `API_KEY_ENV`, `_guard`, `_ns_scope`, `main`, `_dispose_server_resources`, plus the
  module attrs tests poke (`atexit`, `MemoryRepo`, `RagflowIndex`).

**(c) Bounded fix prompt:**
1. Move auth plumbing to `server_auth.py`, corpus helpers to `server_corpus.py`; tool bodies to the two `server_tools_*` modules.
2. `build_server()` in `server_tools.py` keeps the exact registration order (`tools/list` contract).
3. `server.py` = facade + `main()` + `_dispose_server_resources`; every name listed above stays importable from `extensions.memory.server`.
4. `_auth_envelope` comes from lane Q's shared envelope module (CQ-01) — import, don't copy.
5. Verify: `.venv/bin/python -m pytest extensions/memory tests -q -m "not e2e"` then `.venv/bin/ruff check extensions/memory`.

### 4. `extensions/claude-code-skills/agents-memory/memory_client.py` (1039, was `…/memory/`) — skill CLI driver + live selftest

**Done in P4-11** with a different layout (the task wins): see the table above.

**(a) Responsibility:** executable half of the `memory` skill — a stdio MCP subprocess
client (`MemorySession`), the argparse verb surface, and the live selftest (mint key →
write/read roundtrip → direct-SQL cleanup).

**(b) Target structure:**
- `memory_session.py` — `ToolError`, `_content_to_obj`, `_check_result`, `MemorySession`,
  `call_tool`.
- `memory_cli.py` — `resolve_api_key`, `_json_object`, `_add_window_flags`,
  `build_parser`, `main` dispatch.
- `memory_selftest.py` — `_resolve_app_dsn`, `_mint_selftest_key`, `_content_id_select`,
  `_cleanup_statements`, `_run_cleanup`, `_record`, `_call_step`, `_recall_text`,
  `_honest_retrieval`, `_selftest_roundtrip`, `cmd_selftest`.
- `memory_client.py` — thin facade re-exporting `MemorySession`, `call_tool`,
  `build_parser`, `main`, `cmd_selftest`, `resolve_api_key`.

**(c) Bounded fix prompt:**
1. HARD CONSTRAINT: the file is loaded BY FILE PATH (hyphenated parent dir — `test_memory_skill.py:30`, `scripts/ci/realuser/harness.py:196`), so keep that contract working.
2. Split into the three siblings; `memory_client.py` prepends its own dir to `sys.path` (lazy, idempotent) then re-exports the public names.
3. No behavior change to the subprocess/stdio protocol or the selftest SQL.
4. Verify: `.venv/bin/python -m pytest extensions/claude-code-skills/agents-memory -q -m "not e2e"` plus the memory suite, then `.venv/bin/ruff check extensions/claude-code-skills/agents-memory`.

### 5. `extensions/custom_services/langchain_agent/app.py` (1031) — orchestrator front door (FastAPI)

**(a) Responsibility:** `create_app()` assembling hardening middleware, auth dependencies
(two principal planes + shared-scope split), 8 request models, and 15 routes (auth,
keys, teams/invites, `/agent`) — infra, auth, models, and four route groups in one file.

**(b) Target structure:**
- `app_infra.py` — `_lifespan`, `_wire_hardening`, engine/repo holders (via lane Q's
  `make_engine`, CQ-02).
- `app_auth.py` — `_api_key_identity`, `_resolve_principal`, `require_principal`,
  `require_agent_principal`, `_auth_error_response`, `_session_response`.
- `app_models.py` — the 8 Pydantic request models (`LoginRequest`…`ChangeRoleRequest`).
- `app_teams.py` — `_TeamScopeUnavailable`, `_is_shared_scope_trigger_error`,
  `_assert_team_membership`, `_team_owner_or_404`, `_respond_invite`.
- `app_routes_auth.py` / `app_routes_keys.py` / `app_routes_teams.py` /
  `app_routes_agent.py` — route registrars (`_run_agent` moves with the agent route).
- `app.py` — `create_app()` composing lifespan + hardening + the four registrars;
  facade re-exporting `create_app` (the only name `__main__.py` and the tests import).

**(c) Bounded fix prompt:**
1. Split into the siblings above; move code verbatim; `create_app()` becomes a ~40-line composition.
2. `app.py` re-exports `create_app` so `from ...langchain_agent.app import create_app` (tests + `__main__`) is unchanged.
3. Auth dependencies keep their exact signatures — route `Depends(...)` bindings must not move.
4. Engine/repo holders call lane Q's `make_engine` (CQ-02) — import, don't re-home.
5. Verify: `.venv/bin/python -m pytest extensions/custom_services/langchain_agent extensions/memory tests -q -m "not e2e"` then `.venv/bin/ruff check extensions/custom_services/langchain_agent`.

### 6. `extensions/memory/recall.py` (880) — hybrid recall: selection + LLM narrative

**(a) Responsibility:** turns scoped projection rows into the four-axis recall envelope —
deterministic salience selection, optional LLM narration with deterministic fallback, and
char-budget envelope packing.

**(b) Target structure:**
- `recall_models.py` — `FindingRow`, `RuledOutRow`, `ProvenanceRow`, `Citation`,
  `SalientSlice` (+ their `to_dict`/`to_debug_dict`).
- `recall_selection.py` — text/similarity helpers (`_norm/_stem/_tokens/_jaccard/
  _relatedness/_relates/_assign_citations/_is_decided/_risk_rank`), `select_salient`,
  `_decorate_priority`.
- `recall_narrative.py` — `LLMConfig`, `load_llm_config`, `narrate`,
  `heuristic_narrative`, `_citation_index`, `_narrative_citations_valid`,
  `_build_httpx_client` (the LLM client the review flagged at old `:815`).
- `recall_budget.py` — `DEFAULT_ENVELOPE_CHAR_BUDGET`, `DEFAULT_TOP_N`,
  `RECALL_FETCH_HEADROOM`, `recall_fetch_limits`, `validate_budget_chars`,
  `_content_cost`, `_pack_items`, `pack_envelope`.
- `recall.py` — facade keeping the **exact current `__all__`** (16 names) as re-exports.

**(c) Bounded fix prompt:**
1. Split into the four siblings; move code verbatim — the injectable-client design of `narrate` must survive untouched.
2. `recall.py` keeps its literal current `__all__` (16 names) as facade re-exports; cross-module private helpers become package-internal imports.
3. No contract change to the four-axis envelope shape or char budgets.
4. Verify: `.venv/bin/python -m pytest extensions/memory tests -q -m "not e2e"` then `.venv/bin/ruff check extensions/memory`.

## Acceptance checks (for whichever agent executes a structure above)

- The original file remains a thin facade: `git diff` shows it shrunk to re-exports + (where listed) composition; all current import sites work unchanged.
- `.venv/bin/python -m pytest extensions/memory tests -q -m "not e2e"` green; for lanes 4–5 also their own suites (see prompts).
- `.venv/bin/ruff check <changed package>` clean.
- Behavior-neutral: no test changes needed beyond import-path adjustments the facade makes unnecessary.
- Close this issue in the same change set that lands the last split (or mark `resolved` per [README](README.md) convention).

## Why recorded now

The repo convention requires the record *instead of* an unplanned split, and Wave 3's
lanes are scoped to other remediation work — six multi-file mechanical splits cannot ride
along without blowing every lane's diff. The structures above are verified against the
2026-10-03 tree (class/def inventories + import sites, including the test/CI names each
facade must keep), so a future agent can execute one file per pass with zero re-discovery.
