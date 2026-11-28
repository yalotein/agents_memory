# Phase 13: Alias removal, platform rename and 0.3.0

**Release:** 0.3.0

**Goal:** Remove every 0.2 alias from the HTTP, gateway, MCP, catalog, CLI and Skill surfaces, as contract D-10 requires. Move the platform package from `extensions/custom_services/langchain_agent/` to `extensions/platform/` without a facade. Ship 0.3.0 with upgrade notes.

**Why this order:** D-10 sets 0.3.0 as the release that removes aliases, and the P7-3 ticket `docs/issues/<exec-date>-remove-0.2-aliases.md` is its checklist. Running it after P12 means the RLS call-site scan (P12-4) and the parity suites (P4-1, P7-2) see the final routes. The rename is a pure move, so it goes last. Identical node ids, route table, `tools/list` and `am --help` then prove that nothing else changed.

**Depends on phases:**
- Phase 4: P4-1 `verbs.py` (`Verb.aliases`, `ALIASES`, `by_mcp`); P4-2 `error_catalog.py` (`LEGACY_CODE`, the `DEPRECATED_NAME` and `IGNORED_ARGUMENT` warnings); P4-3 `AmFastMCP.call_tool` with `IGNORED_ARGS`, `server_auth.NOTICES`, and the `degraded`/`reason` flags `_guard` keeps for 0.2.x; P4-4 `register_alias` and `ARG_RENAMES`; P4-5..P4-7 `app_aliases.py` (root routes with `Deprecation` and `Link` headers); P4-8 `cli/tree.py` `LEGACY_ARGV` and `rewrite_legacy`; P4-9 the hidden flags and the `AGENTS_MEMORY_TEAM_KEYRING` fallback; P4-11 `memory_client.py` `SKILL_ALIASES`.
- Phase 5: P5-2 `POST /workbench/session` and P5-7 `POST /workbench/language`, both deprecated aliases in `gateway/app.py`.
- Phase 7: P7-2 `render_parity_matrix()` with its "Deprecated names" column and the `OLD` allowance in `tests/test_docs_cli_examples.py`; P7-3 the alias-removal ticket, which keeps `dataset_id` on the six P11-5 tools.
- Phase 8: the acceptance kit `scripts/acceptance/run.sh` (P8-1) and the tag gate of two passes with residue 0 (decision 18).
- Phase 11: P11-5 makes `dataset_id` a validated selector on `upload_document`, `parse_document`, `list_documents`, `search_documents`, `create_annotation` and `list_annotations`, and removes it from `IGNORED_ARGS` for those tools.
- Phase 12: P12-8 tags 0.3.0-rc3. The RLS call-site test (`tests/test_rls_call_sites.py`) scans every module that uses the engine, so after the move it must find the same modules under `extensions/platform/`.

**Exit check:**
```bash
# 1) every alias is gone
grep -rnE 'Deprecation|DEPRECATED_NAME|IGNORED_ARGUMENT' extensions/ --exclude-dir=__pycache__   # no output
$PYTEST tests/test_aliases_removed.py          # all passed: old routes 404, old CLI spellings exit 2
# 2) the package moved, with no facade
git grep -l 'custom_services' -- . ':!docs/changelogs' ':!docs/review' ':!docs/plans' ':!docs/issues' ':!docs/learning' ':!docs/usage/20*'
#   no output
diff /tmp/p13/ids.mapped /tmp/p13/ids.after && diff /tmp/p13/routes.before /tmp/p13/routes.after \
  && diff /tmp/p13/tools.before /tmp/p13/tools.after && diff /tmp/p13/am-help.before /tmp/p13/am-help.after
#   no output; wc -l /tmp/p13/tools.after -> 26
# 3) version
.venv/bin/am --version                          # am 0.3.0 (<short sha>)
# 4) suites
.venv/bin/ruff check . && $PYTEST -m "not e2e" && bash scripts/ci/run_memory_gates.sh   # All checks passed!; 0 failed; gates green
gh run list --branch <execution-branch> -L 1 --json conclusion,headSha   # "success", headSha == git rev-parse HEAD
# 5) acceptance, twice in a row (decision 18)
bash scripts/acceptance/run.sh --fleet up --require all   # 10/10 PASS (8 P8 scenarios + tenancy + datasets), residue 0
bash scripts/acceptance/run.sh --fleet up --require all   # same; both run ids go into the 0.3.0 gate block
# 6) tag (owner)
git tag -l v0.3.0                               # v0.3.0
```

**Conventions used below**
- `$PY` is `.venv/bin/python`. Every command runs from the root of the execution worktree, which is cut from `0e8de3a` with Phases 0-12 applied. Never run them in `/Users/frankji/Projects/Yalotein/am-release`.
- `$PYTEST` is `env AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1 $PY -m pytest -p no:cacheprovider -q`. The QA database is loopback and its name contains `qa` or `test`.
- `$PLAT` is `extensions/custom_services/langchain_agent` up to P13-3 and `extensions/platform` afterwards.
- `$SKILL` is `$PY extensions/claude-code-skills/agents-memory/memory_client.py`.
- Local stack: the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing), RAGFlow runs natively on :9380 with its admin server on :9381, the platform on :8009 and the gateway on :18081. Live checks run `source scripts/secrets.sh` first and use only `$AM_KEY`, `$AM_OWNER_KEY` and placeholders. They never print a secret.
- "Old" names are exactly the rows of contract §8 and the P7-3 checklist. The six P11-5 tools keep `dataset_id` as a real argument (contract §9).

## Tasks

### Task P13-1: Remove HTTP, gateway, field, MCP and error-code aliases
**Findings:** none (D-10; the HTTP, Gateway, Fields, MCP and Error codes rows of the P7-3 ticket)   **Depends on:** P12-8, P7-3

**Files:**
- Delete: `$PLAT/app_aliases.py`.
- Modify: `$PLAT/app.py`. Drop the `app_aliases` include. Only `/health`, `/ready`, `/workbench*` and `/am/v1/*` stay registered.
- Modify: `$PLAT/app_routes_auth.py`, `app_routes_keys.py`, `app_routes_teams.py`, `app_routes_invites.py` and `app_routes_agent.py`. Delete the legacy response builders and field mappers that only `app_aliases.py` imported, for example `display_name`, `team`, `sub`, `invitee_sub`, `response`, `recorded_memory_id` and the legacy `retention_days`. Find them with `git grep -n "from .app_routes_" $PLAT/app_aliases.py` before the delete.
- Modify: `$PLAT/a2a_web.py`. Remove the root `/a2a/peers`, `/a2a/peers/{peer_id}/skills` and `/a2a/call` registrations. `/am/v1/a2a/peers/{id}/calls` stays.
- Modify: `extensions/memory/web_api.py`. Remove the `/memory/tools` and `/memory/tools/{name}` alias routes. `/workbench` and `/workbench/{asset}` stay.
- Modify: `$PLAT/gateway/app.py`. Delete the `POST /workbench/session` and `POST /workbench/language` handlers.
- Modify: `$PLAT/gateway/sessions.py`. Delete any directory helper whose only caller was the 0.2 directory form of `GET /workbench/session`. P5-2 already moved the directory to `GET /am/v1/workspaces`.
- Modify: `extensions/memory/verbs.py`. Delete `ALIASES`. `by_mcp` accepts canonical names only. The `Verb.aliases` field stays as documentation data until P13-2 (deviation 2).
- Modify: `extensions/memory/server.py`. Delete `register_alias`, `ARG_RENAMES`, `IGNORED_ARGS` and the `list_tools` override that hid aliases. `AmFastMCP.call_tool` rejects unknown arguments (Interfaces).
- Modify: `extensions/memory/server_auth.py`. `_guard` still maps `degraded` plus `reason` to a warning, then drops both keys from the result. `NOTICES` and its append are deleted, because the alias paths were its only producers.
- Modify: `extensions/memory/server_tools_investigations.py`, `server_tools_memory.py`, `server_tools_documents.py`, `server_tools_annotations.py` and `server_tools_workspaces.py`. Delete the alias wrappers, which are `recall`, `recall_latest`, `corpus_documents`, `search_corpus`, `list_my_teams` and the `index_projection_stats` MCP registration. The `index_projection_stats` function stays for `am admin index-stats` in `cli/local.py`.
- Modify: `extensions/memory/error_catalog.py`. Delete `LEGACY_CODE` and the `details.legacy_code` branch of `error_body`. Delete the `DEPRECATED_NAME` and `IGNORED_ARGUMENT` rows from `WARNINGS`.
- Modify: `extensions/memory/retention.py`. The legacy summary keys that P3-7 deviation 7 kept for the root alias leave: `purged`, `index_failures`, `corpus_purged`, `corpus_failures`, `batches` and `index_noop`. `memories` and `documents` stay.
- Modify: every reader of the `degraded` result flag. Find them with `git grep -nE "\.degraded|\[.degraded.\]|degraded ===?" extensions/memory/web scripts/acceptance extensions/claude-code-skills ragflow/web/src/components/am-annotations`. Each reader checks for a `warnings[]` code instead: `RAGFLOW_UNAVAILABLE`, `RAGFLOW_UNCONFIGURED` or `DATASET_UNAVAILABLE`. A hit under `ragflow/` gets its `ragflow/UPSTREAM.md` row in the same commit.
- Test (create): `tests/test_aliases_removed.py`.
- Test (modify): `extensions/memory/test_server_schema.py`, `$PLAT/test_route_table.py` (drop the alias rows from `EXPECTED_ROUTES`) and `tests/test_api_v1.py` (delete the deprecation-header tests). Also delete the alias tests in `extensions/memory/test_verbs.py` and `extensions/memory/test_server_membership_gate.py` (P4-4), in `tests/test_web_gateway_sessions.py` (`test_delete_is_204_and_post_alias_is_deprecated`, which keeps only its DELETE half) and in `tests/test_web_gateway.py` (the POST half of `test_put_language_sets_cookie_and_post_is_a_deprecated_alias`).

**Interfaces:**
- Consumes: `verbs.TOOL_ORDER` (26 names), `verbs.tool_result`, `verbs.arg_specs` (P4-1); `error_catalog.error_body`, `warning` and `WARNINGS` (P4-2); the P11-5 schemas of the six dataset tools; `gateway.app.create_app() -> FastAPI` (P0-2); `app.create_app() -> FastAPI` (P0-7).
- Produces:
  - `AmFastMCP.call_tool(name: str, arguments: dict) -> Any`. Before the tool runs, any key of `arguments` that is not in the tool's `inputSchema["properties"]` returns `error_body("VALIDATION_ERROR", details={"field": <key>, "reason": "unknown_argument"})` as the tool result. This one rule replaces `IGNORED_ARGS` and `ARG_RENAMES`: `api_key`, `key_alias`, `forget(namespace, thread_id)`, `list_investigations(namespace)`, `record_claim_provenance(source)`, `search_memory(threshold)`, and `dataset_id` on the other 20 tools.
  - `POST /am/v1/tools/{name}` returns 400 with the same envelope, because it goes through `call_tool`.
  - Unknown tool names (the 12 retired MCP names) raise FastMCP's `ToolError("Unknown tool: <name>")`.
  - `verbs.by_mcp(name: str) -> Verb` raises `KeyError` for a retired name.
  - `error_catalog.error_body(...)` never emits `details.legacy_code`.
  - Scope-bound results carry `warnings[]` and never the `degraded` or `reason` keys.
  - Platform route set: `{(m, p)}` where every `p` starts with `/am/v1/` or is `/health`, `/ready`, `/workbench` or `/workbench/{asset}`.
  - Gateway `/workbench/session`: GET, PUT and DELETE only. `/workbench/language`: PUT only.

- [x] **Step 1: Write the failing test**
```python
# tests/test_aliases_removed.py
OLD_ROUTES = [  # contract §8 HTTP rows plus the root A2A and memory-tool routes
    ("POST", "/login"),
    ("POST", "/refresh"),
    ("POST", "/magic-link"),
    ("GET", "/tenant"),
    ("POST", "/provision-key"),
    ("GET", "/keys"),
    ("DELETE", "/keys/k1"),
    ("GET", "/teams"),
    ("POST", "/teams"),
    ("GET", "/teams/team_x/members"),
    ("POST", "/teams/team_x/members"),
    ("POST", "/teams/team_x/invites"),
    ("POST", "/invites/inv_1/accept"),
    ("POST", "/teams/team_x/members/u1/role"),
    ("DELETE", "/teams/team_x/members/u1"),
    ("GET", "/teams/team_x/retention"),
    ("POST", "/teams/team_x/retention"),
    ("POST", "/teams/team_x/retention/enforce"),
    ("GET", "/prompt-templates"),
    ("POST", "/agent"),
    ("GET", "/a2a/peers"),
    ("POST", "/a2a/call"),
    ("GET", "/memory/tools"),
    ("POST", "/memory/tools/list_workspaces"),
]


@pytest.mark.parametrize("method,path", OLD_ROUTES, ids=lambda x: str(x))
def test_old_root_route_is_gone(platform_client, personal_headers, method, path):
    r = platform_client.request(method, path, json={}, headers=personal_headers)
    assert r.status_code == 404 and "deprecation" not in r.headers and "link" not in r.headers


def test_only_v1_health_and_workbench_routes_remain(platform_app):
    paths = {r.path for r in platform_app.routes if isinstance(r, APIRoute)}
    assert {p for p in paths if not p.startswith("/am/v1/")} <= {
        "/health",
        "/ready",
        "/workbench",
        "/workbench/{asset}",
    }


LEGACY_FIELDS = {
    "tenant",
    "tenant_id",
    "team",
    "sub",
    "invitee_sub",
    "display_name",
    "response",
    "recorded_memory_id",
}


def test_openapi_has_no_legacy_field(platform_client):
    spec = platform_client.get("/am/v1/openapi.json").json()
    assert not (
        LEGACY_FIELDS & set(_all_property_names(spec))
    )  # walks components.schemas recursively


def test_workbench_post_aliases_are_gone(gateway_client, seeded_session_count):
    for path in ("/workbench/session", "/workbench/language"):
        r = gateway_client.post(
            path, json={"language": "en"}, headers={"origin": "http://testserver"}
        )
        assert r.status_code == 404 and "set-cookie" not in r.headers
    assert seeded_session_count() == 0


def test_session_get_has_no_directory(gateway_client, entered):
    assert set(gateway_client.get("/workbench/session").json()) == {
        "workspace_id",
        "workspace_name",
        "dataset_id",
        "expires_at",
        "language",
    }


def test_legacy_codes_and_alias_warnings_gone():
    assert not hasattr(error_catalog, "LEGACY_CODE")
    assert "legacy_code" not in error_catalog.error_body("STORE_UNAVAILABLE")["error"]["details"]
    assert {"DEPRECATED_NAME", "IGNORED_ARGUMENT"}.isdisjoint(error_catalog.WARNINGS)


def test_retention_summary_has_no_legacy_keys(repo, team_with_policy):
    out = retention.enforce_team_retention(repo.engine, team_with_policy, dry_run=True)
    assert {
        "purged",
        "corpus_purged",
        "corpus_failures",
        "index_noop",
        "batches",
        "index_failures",
    }.isdisjoint(out)


# extensions/memory/test_server_schema.py (append)
DATASET_TOOLS = {
    "upload_document",
    "parse_document",
    "list_documents",
    "search_documents",
    "create_annotation",
    "list_annotations",
}


def _call(srv, name, args):
    return tool_result(asyncio.run(srv.call_tool(name, args)))


@pytest.mark.parametrize("arg", ["api_key", "key_alias"])
def test_credential_argument_rejected(srv, arg):
    err = _call(srv, "list_workspaces", {arg: "sk_am_x"})["error"]
    assert err["code"] == "VALIDATION_ERROR" and err["details"] == {
        "field": arg,
        "reason": "unknown_argument",
    }


@pytest.mark.parametrize("name", sorted(set(TOOL_ORDER) - DATASET_TOOLS))
def test_dataset_id_rejected_outside_the_six_tools(srv, name):
    assert _call(srv, name, {"dataset_id": "ds_x"})["error"]["details"]["field"] == "dataset_id"


def test_dataset_id_still_selects(srv, own_dataset_id):
    out = _call(srv, "list_documents", {"dataset_id": own_dataset_id})
    assert "error" not in out and out["dataset_id"] == own_dataset_id


@pytest.mark.parametrize(
    "name,args,field",
    [
        ("forget", {"memory_id": "m1", "namespace": "default"}, "namespace"),
        ("list_investigations", {"namespace": "investigation"}, "namespace"),
        (
            "record_claim_provenance",
            {"investigation_id": "i1", "claim": "c", "source": "s"},
            "source",
        ),
        ("search_memory", {"query": "q", "threshold": 0.1}, "threshold"),
    ],
)
def test_old_argument_names_rejected(srv, name, args, field):
    assert _call(srv, name, args)["error"]["details"]["field"] == field


@pytest.mark.parametrize(
    "old",
    [
        "what_have_we_ruled_out",
        "provenance_for",
        "recall",
        "recall_latest",
        "list_my_memory",
        "corpus_upload",
        "corpus_parse",
        "corpus_documents",
        "search_corpus",
        "list_accessible_workspaces",
        "list_my_teams",
        "index_projection_stats",
    ],
)
def test_retired_tool_names_unknown(srv, old):
    with pytest.raises(ToolError, match="Unknown tool"):
        asyncio.run(srv.call_tool(old, {}))
    assert [t.name for t in asyncio.run(srv.list_tools())] == list(TOOL_ORDER)


def test_degraded_flag_gone(srv_ragflow_503):  # P3-1 FakeHttpClient scripted 503 on POST /retrieval
    out = _call(srv_ragflow_503, "search_documents", {"query": "q"})
    assert (
        "degraded" not in out
        and "reason" not in out
        and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    )
```
  `srv` is the env-keyed server fixture P4-3 added to this file. `tool_result` comes from `extensions.memory.verbs`. `platform_client`, `personal_headers`, `gateway_client` and `entered` are the existing fixtures of `tests/test_api_v1.py` and `tests/test_web_gateway_sessions.py`, imported from `tests/conftest.py`.
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_aliases_removed.py extensions/memory/test_server_schema.py -k "old or legacy or only_v1 or workbench_post or directory or credential or dataset_id or retired or degraded or retention_summary"`. Expected:
  - `assert 200 == 404` (or 401) with `deprecation: true` on every `OLD_ROUTES` row
  - `AssertionError` listing `/login`, `/teams` and the other root paths
  - `assert 204 == 404` for `POST /workbench/session` and `/workbench/language`
  - `KeyError: 'error'`, because `api_key` and `dataset_id` are ignored with an `IGNORED_ARGUMENT` warning
  - `DID NOT RAISE`, because `list_my_teams` answers with `DEPRECATED_NAME`
  - `AssertionError`: `degraded` is present, and `LEGACY_CODE` exists
- [x] **Step 3: Implement.**
  - Delete the files, routes, wrappers and table entries listed under Files.
  - `call_tool`: read `self._tool_manager.get_tool(name)`. If it is `None`, let FastMCP raise as today. Otherwise compare `set(arguments)` with `tool.parameters["properties"]` and return the first unknown key in sorted order as the envelope.
  - `_guard`: the warning mapping is unchanged, followed by `result.pop("degraded", None); result.pop("reason", None)`.
  - Root `POST`s to `/workbench/*` fall into the catch-all. If Step 4 shows a 200 because the static branch served `index.html`, the static branch answers 404 to every method other than GET and HEAD.
  - Run `.venv/bin/ruff check --select F401,F811 $PLAT extensions/memory` and delete every import and helper left unused by the deletions.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_aliases_removed.py tests/test_api_v1.py tests/test_web_gateway.py tests/test_web_gateway_sessions.py tests/test_web_gateway_identity.py extensions/memory/test_server_schema.py extensions/memory/test_server_datasets.py extensions/memory/test_verbs.py extensions/memory/test_server_membership_gate.py extensions/memory/test_retention.py $PLAT/test_route_table.py tests/test_rls_call_sites.py`. Expected: `0 failed`. Then `grep -rnE 'Deprecation|DEPRECATED_NAME|IGNORED_ARGUMENT|successor-version|legacy_code' extensions/ --exclude-dir=__pycache__` prints nothing, and `.venv/bin/ruff check .` prints `All checks passed!`.
- [x] **Step 5: Live check.** Restart the platform (:8009) and the gateway (:18081).
  - `curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $AM_KEY" http://127.0.0.1:8009/keys` → `404`.
  - `curl -s -X POST http://127.0.0.1:8009/am/v1/tools/list_workspaces -H "Authorization: Bearer $AM_KEY" -H 'content-type: application/json' -d '{"api_key":"x"}' -w '\n%{http_code}\n' | jq -r '.error.code, .error.details.field'` → `VALIDATION_ERROR`, `api_key`, then `400`.
  - The same call to `/am/v1/tools/list_documents` with `{"dataset_id":"<own dataset id>"}` → 200 with that `dataset_id`.
  - `curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:18081/workbench/session -H 'content-type: application/json' -d '{}'` → `404`.
  - `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18081/healthz` → `200`.
- [x] **Step 6: Commit.** `git add -A $PLAT extensions/memory tests ragflow/UPSTREAM.md && git commit -m "feat!: remove 0.2 HTTP, gateway, field, MCP and error-code aliases (D-10)"`. Add `ragflow/web/src/components/am-annotations` only when the `degraded` reader search hit a file there.

### Task P13-2: Remove CLI, Skill and docs aliases; close the ticket
**Findings:** none (D-10; the CLI, Skill and Docs rows of the P7-3 ticket)   **Depends on:** P13-1

**Files:**
- Modify: `extensions/memory/cli/tree.py`. Delete `LEGACY_ARGV` and `rewrite_legacy`, and their call in `main`. The bare `investigations` group prints its help, like every other group (P4-8 deviation 10).
- Modify: `extensions/memory/cli/auth.py`. Delete the hidden `--local`, `--team`, `--identity`, `--created-by`, `--removed-by`, `--by` and argv `--api-key` flags and their precedence branch. `--api-key-stdin`, `AGENTS_MEMORY_API_KEY` and `AGENTS_MEMORY_KEYRING` plus `AGENTS_MEMORY_KEY_ALIAS` stay.
- Modify: `extensions/memory/cli/remote.py` and `cli/local.py`. Delete every read of the removed flags, and the stderr deprecation printer.
- Modify: `extensions/memory/cli/__init__.py`. Drop `TEAM_KEYRING_PATH_ENV` from the re-exports (P2-3).
- Modify: `extensions/memory/keyring.py`. Stop reading `AGENTS_MEMORY_TEAM_KEYRING`.
- Modify: `extensions/memory/__main__.py`. It only calls `cli.main()`. Delete any `server` import that is still there.
- Modify: `extensions/claude-code-skills/agents-memory/memory_client.py`. Delete `SKILL_ALIASES`, the hidden `--api-key`, and the hidden `--dataset-id` drop. The six P11-5 verbs keep the schema-derived `--dataset-id`.
- Modify: `extensions/claude-code-skills/agents-memory/SKILL.md`. Delete the legacy-names paragraph and the alias row of the verb table. The file stays at 900 words or fewer.
- Modify: `extensions/memory/verbs.py`. Delete the `Verb.aliases` field and every `aliases=` row value.
- Modify: `tests/test_surface_parity.py`. `render_parity_matrix()` drops the "Deprecated names (removed in 0.3.0)" column.
- Modify: `tests/test_docs_cli_examples.py`. Delete `OLD` and `DEPRECATION_WORDS`; an old token in a scanned doc now fails. `docs/usage/upgrading-to-*.md` joins the dated `20*.md` exclusion (deviation 6).
- Modify: `docs/architecture/tool-surface-parity.md`. Regenerate it with `AM_WRITE_PARITY_DOC=1`.
- Modify: every doc the doc test flags. These are the `docs/usage/*.md` pages, `README.md`, `README_zh.md` and `docs/architecture/component-status.md`, where any remaining "deprecated alias" sentences go.
- Modify: `docs/issues/<exec-date>-remove-0.2-aliases.md`. Add `## Status: RESOLVED` with the P13-1 and P13-2 commit subjects, and tick every checklist row.
- Modify: `docs/issues/README.md`. Mark the row **RESOLVED** with the date.
- Test (modify): `tests/test_aliases_removed.py` (append), `extensions/memory/test_cli.py` (delete the `LEGACY_ARGV` tests), `extensions/memory/test_cli_profiles.py` (delete the hidden-flag and `AGENTS_MEMORY_TEAM_KEYRING` tests) and `extensions/claude-code-skills/agents-memory/test_memory_skill.py` (delete the `SKILL_ALIASES` tests).

**Interfaces:**
- Consumes: `cli.main(argv: list[str] | None = None) -> int`, `cli/tree.build_parser(verbs=VERBS) -> ArgumentParser` (P4-8); `cli/auth.resolve_credential(args, env, profile) -> Credential | None` and `load_profile(name) -> Profile` (P4-9); `memory_client.main(argv) -> int` and `build_parser()` (P4-11); `render_parity_matrix() -> str` (P7-2).
- Produces:
  - `am` exits 2 (argparse usage error) for every old spelling, and prints no "deprecated" line.
  - `memory_client` exits 2 for every old Skill verb and for `--api-key`.
  - `verbs.Verb` without `aliases`.
  - A parity matrix with the columns `| Canonical id | MCP tool | Skill verb | CLI | HTTP | Destructive |`.

- [x] **Step 1: Write the failing test**
```python
# tests/test_aliases_removed.py (append)
def _rc(fn, argv):
    try:
        return fn(argv)
    except SystemExit as e:
        return e.code


OLD_ARGV = [
    ["start", "--title", "t"],
    ["recall", "inv_1"],
    ["ruled-out", "inv_1"],
    ["redact-quote"],
    ["remember", "note"],
    ["forget", "m1"],
    ["login"],
    ["logout"],
    ["keys", "mint"],
    ["teams", "add-member", "team_x", "u1"],
    ["teams", "remove-member", "team_x", "u1"],
    ["teams", "members", "team_x"],
    ["teams", "retention", "enforce", "team_x"],
    ["memory", "recall", "--thread", "t1"],
    ["investigations", "list", "--team", "team_x"],
    ["keys", "list", "--local"],
    ["keys", "create", "--identity", "alice"],
    ["findings", "add", "inv_1", "--created-by", "alice"],
    ["keys", "list", "--api-key", "sk_am_x"],
]


@pytest.mark.parametrize("argv", OLD_ARGV, ids=" ".join)
def test_old_cli_spelling_exits_2(argv, capsys):
    assert _rc(cli.main, argv) == 2 and "deprecated" not in capsys.readouterr().err


def test_bare_investigations_prints_help(capsys, no_http):
    assert _rc(cli.main, ["investigations"]) == 0 and capsys.readouterr().out.startswith(
        "usage: am investigations"
    )


def test_bare_module_prints_help():
    p = subprocess.run(
        [sys.executable, "-m", "extensions.memory"], capture_output=True, text=True, timeout=30
    )
    assert p.returncode == 0 and p.stdout.startswith("usage: am")


def test_team_keyring_env_is_not_read(tmp_path):
    ring = _ring(tmp_path, {"team_x": "sk_am_t"})  # helper from test_cli_profiles.py
    cred = cli_auth.resolve_credential(
        cli_auth_args([]),
        {"AGENTS_MEMORY_TEAM_KEYRING": str(ring), "AGENTS_MEMORY_KEY_ALIAS": "team_x"},
        cli_auth.load_profile("default"),
    )
    assert cred is None or cred.source != "keyring"


@pytest.mark.parametrize(
    "argv",
    [
        ["recall-memories"],
        ["corpus-upload", "f.txt"],
        ["search-corpus", "--query", "q"],
        ["annotation-list"],
        ["prompts-list"],
        ["ruled-out", "inv_1"],
        ["list-workspaces", "--api-key", "sk_am_x"],
        ["list-ruled-out", "--investigation-id", "i1", "--dataset-id", "ds_x"],
    ],
    ids=" ".join,
)
def test_old_skill_spelling_exits_2(argv):
    assert _rc(memory_client.main, argv) == 2


def test_skill_dataset_selector_parses():
    ns = memory_client.build_parser().parse_args(
        ["search-documents", "--query", "q", "--dataset-id", "ds_1"]
    )
    assert ns.dataset_id == "ds_1"


def test_registry_and_docs_have_no_aliases():
    assert "aliases" not in {f.name for f in dataclasses.fields(Verb)}
    assert "Deprecated names" not in render_parity_matrix()
    assert not re.search(
        r"\b(recall-memories|corpus-upload|search-corpus|annotation-create|prompts-list|list_my_teams)\b",
        SKILL_MD.read_text(),
    )
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_aliases_removed.py -k "cli or bare or keyring or skill or registry"`. Expected:
  - `assert 0 == 2` on every `OLD_ARGV` row, because the rewrite succeeds and prints a deprecation line
  - `investigations` runs the list
  - `cred.source == 'keyring'`
  - `assert 0 == 2` for the Skill rows
  - `AssertionError: 'aliases'` and `'Deprecated names'`
- [x] **Step 3: Implement.**
  - Delete the CLI, keyring, Skill and registry items listed under Files.
  - Regenerate the parity block: `AM_WRITE_PARITY_DOC=1 $PYTEST tests/test_surface_parity.py -k doc`.
  - Run `$PYTEST tests/test_docs_cli_examples.py` and fix every doc it names. The fix uses the canonical spelling. A historical mention moves to `docs/usage/upgrading-to-0.3.md`, which is excluded.
  - Close the ticket in `docs/issues/` and its README row. Build the closure from `git log --format=%s -2`, not from memory.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_aliases_removed.py tests/test_surface_parity.py tests/test_docs_cli_examples.py extensions/memory/test_cli.py extensions/memory/test_cli_data.py extensions/memory/test_cli_admin.py extensions/memory/test_cli_login.py extensions/memory/test_cli_profiles.py extensions/claude-code-skills/agents-memory/test_memory_skill.py tests/test_memory_skill_selftest.py`. Expected: `0 failed`. Also:
  - `wc -w < extensions/claude-code-skills/agents-memory/SKILL.md` is 900 or less.
  - `git diff --exit-code docs/architecture/tool-surface-parity.md` is clean after a second `AM_WRITE_PARITY_DOC=1` run.
  - `grep -rniE "is deprecated; use|deprecated alias" extensions/ --exclude-dir=__pycache__` prints nothing.
- [x] **Step 5: Live check.** Against the platform on :8009:
  - `.venv/bin/am keys mint; echo $?` → a usage line, then `2`.
  - `AGENTS_MEMORY_API_KEY=$AM_KEY .venv/bin/am keys list --json | jq 'has("keys")'` → `true`, exit 0.
  - `AGENTS_MEMORY_API_KEY=$AM_KEY $SKILL recall-memories; echo $?` → `2`.
  - `AGENTS_MEMORY_API_KEY=$AM_KEY $SKILL list-workspaces | jq '.workspaces | length'` → 1 or more.
- [x] **Step 6: Commit.** `git add extensions/memory extensions/claude-code-skills/agents-memory tests docs/architecture docs/usage docs/issues README.md README_zh.md && git commit -m "feat!: remove 0.2 CLI, Skill and docs aliases; resolve the alias-removal ticket (D-10)"`

### Task P13-3: Rename extensions/custom_services/langchain_agent to extensions/platform
**Findings:** CODE-10   **Depends on:** P13-2

**Files:**
- Move: `git mv extensions/custom_services/langchain_agent extensions/platform`. This includes `gateway/`, `auth/`, `app_routes_*.py`, `a2a_web.py`, `mcp_http.py` and the colocated tests. Its `README.md` becomes `extensions/platform/README.md`.
- Delete: `extensions/custom_services/__init__.py` and `extensions/custom_services/README.md`, so the folder is gone. Also delete `extensions/platform/web_gateway.py` and `extensions/platform/web_gateway_app.py` (the P0-2 shims) and any other `web_gateway*` re-export. There is no facade (decision 20).
- Modify (importers and launch paths; `git grep -l "custom_services"` is the complete list):
  - `pyproject.toml`: the testpaths entry becomes `"extensions/platform"`; rewrite the dependency comment.
  - `scripts/gate_local.sh`: the `platform-db` step path `extensions/custom_services/langchain_agent` becomes `extensions/platform`.
  - `Dockerfile.platform`: `CMD ["python", "-m", "extensions.platform"]`.
  - `docker-compose.platform.yml`: the gateway command becomes `["python", "-m", "uvicorn", "--factory", "extensions.platform.gateway.app:create_app", "--host", "0.0.0.0", "--port", "8010"]`; the platform service now runs `extensions.platform`.
  - `docker-compose.test.yml`: any `agent_web` (P8-9) module path.
  - `scripts/start_all.sh` (`AGENT_DIR`, the launch line), `scripts/stop_all.sh` (`AGENT_CMDLINE="python -m extensions.platform"`), `scripts/platform_deploy.py`.
  - Every Python importer under `extensions/`, `tests/` and `scripts/`, for example `tests/test_auth_*.py`, `tests/test_gateway_*.py`, `tests/test_web_gateway*.py`, `tests/test_rls_*.py`, `extensions/memory/errors.py` and `extensions/auth/principal.py` (docstrings).
  - Docs that are not historical: `README.md`, `README_zh.md`, `SECRETS.md`, `secrets.env.example` (comment), `extensions/README.md` (the `custom_services/` row becomes `platform/`: "Platform API on :8009, workspace gateway, A2A"), `tests/README.md`, `docs/architecture/*.md` (including `repository-layout.md` and `component-status.md`), `docs/usage/*.md` except dated `20*.md`, and `docs/HANDOFF.md`.
  - `CLAUDE.md` and `AGENTS.md`: the verbatim testpaths block and the "Repository reality" bullet name `extensions/platform/`. Keep both files in sync.
  - `ragflow/how_to_start.md` (a project-kept file, two links) and its `ragflow/UPSTREAM.md` line.
- Test (modify): `tests/test_repository_layout.py`.

**Interfaces:**
- Consumes: `app.create_app() -> FastAPI` and `gateway.app.create_app() -> FastAPI` (P0-2, P0-7); `build_server(repo=object())` (P2-1); `cli.tree.build_parser()` (P4-8).
- Produces:
  - Package `extensions.platform`, with `python -m extensions.platform` serving :8009.
  - ASGI factories `extensions.platform.app:create_app` and `extensions.platform.gateway.app:create_app`.
  - Logger names are unchanged (`langchain_agent`) because this is a pure move.

- [x] **Step 1: Write the failing test**
```python
# tests/test_repository_layout.py (append)
OLD = "custom" + "_services"  # split so this file is not a git-grep hit
HISTORICAL = [
    ":!docs/changelogs",
    ":!docs/review",
    ":!docs/plans",
    ":!docs/issues",
    ":!docs/learning",
    ":!docs/usage/20*",
]


def test_platform_package_moved_without_facade():
    assert (ROOT / "extensions/platform/app.py").is_file() and (
        ROOT / "extensions/platform/gateway/app.py"
    ).is_file()
    assert not (ROOT / "extensions" / OLD).exists()
    assert not list((ROOT / "extensions/platform").glob("web_gateway*.py"))
    assert importlib.util.find_spec(f"extensions.{OLD}") is None


def test_no_live_reference_to_the_old_package():
    out = subprocess.run(
        ["git", "grep", "-l", OLD, "--", ".", *HISTORICAL], cwd=ROOT, capture_output=True, text=True
    ).stdout
    assert out == ""


def test_stdlib_platform_is_not_shadowed():
    import extensions.platform  # noqa: F401
    import platform

    assert Path(platform.__file__).parent == Path(sysconfig.get_paths()["stdlib"])
```
- [x] **Step 2: Run it to verify it fails.** First record the baseline on the P13-2 commit:
  ```bash
  mkdir -p /tmp/p13
  $PY -m pytest --collect-only -q -p no:cacheprovider | grep '::' | sort > /tmp/p13/ids.before
  $PY -c "from fastapi.routing import APIRoute; from extensions.custom_services.langchain_agent.app import create_app as a; from extensions.custom_services.langchain_agent.gateway.app import create_app as g; print('\n'.join(sorted(f'{n} {m} {r.path}' for n, f in (('platform', a), ('gateway', g)) for r in f().routes if isinstance(r, APIRoute) for m in r.methods)))" > /tmp/p13/routes.before
  $PY -c "import asyncio; from extensions.memory.server import build_server; print('\n'.join(t.name for t in asyncio.run(build_server(repo=object()).list_tools())))" > /tmp/p13/tools.before
  .venv/bin/am --help > /tmp/p13/am-help.before
  ```
  Then run `$PYTEST tests/test_repository_layout.py -k "platform or old_package or shadowed"`. Expected: `AssertionError` (no `extensions/platform/app.py`), a git-grep listing of about 60 files, and `ModuleNotFoundError: extensions.platform`.
- [x] **Step 3: Implement.**
  - Run the `git mv`.
  - Rewrite the importers mechanically: `git grep -l "custom_services.langchain_agent\|custom_services/langchain_agent" | xargs sed -i '' -e 's#extensions\.custom_services\.langchain_agent#extensions.platform#g' -e 's#extensions/custom_services/langchain_agent#extensions/platform#g'`.
  - Hand-edit the remaining hits: the folder rows, the uvicorn `--factory` command and the shim deletions.
  - Run `uv pip install -e '.[dev]'` so the editable install sees the new path.
  - Change no code other than import paths, launch paths and docs.
- [x] **Step 4: Run to verify it passes.**
  ```bash
  $PY -m pytest --collect-only -q -p no:cacheprovider | grep '::' | sort > /tmp/p13/ids.after
  sed 's#extensions/custom_services/langchain_agent/#extensions/platform/#' /tmp/p13/ids.before | sort > /tmp/p13/ids.mapped
  # rerun the routes, tools and am --help captures with extensions.platform -> /tmp/p13/*.after
  diff /tmp/p13/ids.mapped /tmp/p13/ids.after; diff /tmp/p13/routes.before /tmp/p13/routes.after
  diff /tmp/p13/tools.before /tmp/p13/tools.after; diff /tmp/p13/am-help.before /tmp/p13/am-help.after
  ```
  Expected: no output from the four diffs, and `/tmp/p13/tools.after` has 26 lines. Then:
  - `.venv/bin/ruff check .` → `All checks passed!`
  - `$PYTEST tests/test_repository_layout.py tests/test_rls_call_sites.py tests/test_compose_env.py tests/test_migrate_packaging.py` → `0 failed`
  - `$PYTEST -m "not e2e"` → `0 failed`
  - `docker compose --env-file secrets.env.example -f docker-compose.platform.yml config | grep -c custom_services` → `0`
  - `diff <(sed -n '/^```toml/,/^```/p' CLAUDE.md) <(sed -n '/^```toml/,/^```/p' AGENTS.md)` → no output
- [x] **Step 5: Live check.**
  - `bash scripts/start_all.sh` → the agent starts. `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8009/health` → `200`.
  - `$PY -m uvicorn --factory extensions.platform.gateway.app:create_app --host 127.0.0.1 --port 18081 &` → `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18081/healthz` → `200`.
  - `bash scripts/stop_all.sh` → `pgrep -f "python -m extensions.platform"` prints nothing.
  - `docker build -f Dockerfile.platform -t am-platform:p13 .` succeeds. Running `docker run --rm am-platform:p13 python -c "import extensions.platform.app"` exits 0.
  - `python scripts/platform_deploy.py check; echo $?` → `0`.
- [x] **Step 6: Commit.** `git add -A extensions pyproject.toml scripts/gate_local.sh Dockerfile.platform docker-compose.platform.yml docker-compose.test.yml scripts tests docs README.md README_zh.md SECRETS.md secrets.env.example CLAUDE.md AGENTS.md ragflow/how_to_start.md ragflow/UPSTREAM.md && git commit -m "refactor!: move the platform package to extensions/platform with no facade (CODE-10)"`

### Task P13-4: 0.3.0 release
**Findings:** none (D-10 release; closes the rescue plan)   **Depends on:** P13-3

**Files:**
- Modify: `docs/usage/upgrading-to-0.3.md`. P10-13 started it, and P11-10 and P12-8 extended it. This task completes it.
- Create: `docs/changelogs/<tag-date>-release-0.3.0.md`, where `<tag-date>` is the day the tag is cut, in `YYYY-MM-DD` form. This is the Phase 13 changelog.
- Modify: `docs/plans/2026-11-17-github-refresh.md`. Add a `### 0.3.0` block under "Release gate record".
- Modify: `docs/changelogs/README.md` and `docs/usage/README.md` (index rows).
- Modify: `docs/HANDOFF.md`, which gets four sections:
  - **Finishing:** none; 0.3.0 is shipped.
  - **Where things stand:** 0.3.0, the gate summary and both acceptance run ids.
  - **Next:** the open issues, including the P12-8 `rls-maint-role` issue.
  - **Done looks like:** the exit check of this phase.
- Modify: `docs/plans/README.md`. Set the rescue row to `done` with an outcome line. The Active list equals the `in_progress` rows.
- Modify: `docs/plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md`. `## Status` becomes "Done" with the tag, date and changelog link.
- Modify: `docs/plans/2026-11-19-release-rescue/2026-11-19-release-rescue.track.yaml`. Set every step P0-P13 to `done`.
- Modify: `docs/plans/2026-11-19-release-rescue/2026-11-19-release-rescue.track.history.jsonl`. Append the closing line.
- Modify: `docs/architecture/component-status.md`. Set the version row to 0.3.0, delete the alias rows, and name the platform path `extensions/platform/`.
- Modify: `pyproject.toml` (`version = "0.3.0"`) and `uv.lock` (`uv lock`).

**Interfaces:** none.

- [x] **Step 1: Write the failing test.** This is a release record and docs, so the check is a presence check:
  ```bash
  .venv/bin/am --version | grep -E '^am 0\.3\.0 '
  grep -c '^### 0\.3\.0$' docs/plans/2026-11-17-github-refresh.md
  for s in '## Tenants and migration' '## Datasets' '## Row-level security kill switch' '## Removed aliases' '## Module path'; do
    grep -qF "$s" docs/usage/upgrading-to-0.3.md || echo "missing $s"; done
  grep -A1 '^## Status' docs/plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md | grep -c '^Done'
  ```
- [x] **Step 2: Run it to verify it fails.** The first command prints nothing (0.3.0-rc3), the second prints `0`, the loop prints at least `missing ## Removed aliases` and `missing ## Module path`, and the last prints `0`.
- [x] **Step 3: Implement.**
  - **Upgrade notes** (`upgrading-to-0.3.md`), covering every release from 0.2.x to 0.3.0:
    - **Tenants and migration.** Every workspace gets its own RAGFlow tenant (decision 11). The admin server binds 127.0.0.1:9381 and is used through a provisioner superuser (decision 12). `AM_RAGFLOW_TOKEN_KEYS` and `AM_RAGFLOW_TENANT_SALT` come from `gen_secrets.sh`; the salt can never be rotated and is backed up with the database. The note gives the `ragflow_tenants_cli` dry-run, migrate and status sequence. `status --json` must show `legacy 0` before 0.3.0 is deployed. The note also lists what migration loses: re-embedding, chunk edits, and chats of past members.
    - **Datasets.** A workspace has at most 20 document datasets. Create, rename and delete are owner-only. Names live in Postgres only. The team's `document_retention_days` covers every dataset. `dataset_id` is a selector on the six document and annotation tools.
    - **Row-level security kill switch.** 0018 and 0019 apply forward. To roll back RLS, run `rollback/0019_rls_enable.down.sql` by hand with `AGENTS_MEMORY_MIGRATE_DSN`. Cross-tenant jobs run on that DSN (decision 16). A missing context shows up as empty results.
    - **Removed aliases.** A table built from contract §8: old name, new name, and what a 0.3.0 caller gets. Old routes return 404. Retired MCP tools are unknown tools. Old arguments give `VALIDATION_ERROR` with `details.field`. Old CLI and Skill spellings exit 2. `details.legacy_code` and the `degraded`/`reason` flags are gone, so read `warnings[]` instead.
    - **Module path.** `extensions.custom_services.langchain_agent` is now `extensions.platform`, with no re-export. Run `python -m extensions.platform`. The gateway runs with `uvicorn --factory extensions.platform.gateway.app:create_app`. Custom unit files, cron lines and imports must change.
    - **Deploy order:**
      1. `pg_dump -n agents_memory` backup.
      2. `python scripts/platform_deploy.py up`, which applies migrations through 0019.
      3. `python -m extensions.memory.ragflow_tenants_cli status --json`, which must report `legacy 0` and `failed 0`.
      4. Two acceptance passes.
  - **Changelog:** phases 8-13 with one line and a changelog link each, the alias removal, the rename, both acceptance run ids and the gate summary block.
  - **Gate block** `### 0.3.0`, with these checkboxes:
    - [ ] the full `bash scripts/gate_local.sh` summary block (mode full, dirty=no, result PASS) for the exact commit to be tagged
    - [ ] two consecutive runs of `run.sh --fleet up --require all` pass 10/10 with residue 0, and both run ids are recorded
    - [ ] the spend of each run is within 20 LLM calls and 80k tokens
    - [ ] `python scripts/security/scan_secrets.py --tracked --fail-on-defaults` is clean
    - [ ] `ragflow_tenants_cli status --json` reports `legacy 0` on every deployment
    - [ ] the upgrade notes are reviewed
    - [ ] owner approval (name, date)
  - **Plan closure:** the master plan status, the tracker, the history line, the plans board, HANDOFF and component-status, as listed under Files.
  - **Tag:** after the ticks, the owner creates the annotated tag `v0.3.0`.
- [x] **Step 4: Run to verify it passes.**
  ```bash
  uv lock && uv pip install -e '.[dev]'
  .venv/bin/ruff check . && $PYTEST -m "not e2e" && bash scripts/ci/run_memory_gates.sh   # 0 failed
  .venv/bin/am --version                                  # am 0.3.0 (<short sha>)
  # the Step 1 checks print a match, 1, nothing and 1
  $PY - <<'EOF'   # every relative ](...md) link in the touched indexes resolves
  import re, pathlib
  for f in ["docs/changelogs/README.md", "docs/usage/README.md", "docs/plans/README.md", "docs/HANDOFF.md", "docs/usage/upgrading-to-0.3.md"]:
      p = pathlib.Path(f)
      for t in re.findall(r"\]\(([^)#:]+\.md)", p.read_text()):
          assert (p.parent / t).resolve().is_file(), (f, t)
  print("links ok")
  EOF
  grep -rn "sk_am_[A-Za-z0-9]\{8,\}" docs/changelogs docs/usage docs/HANDOFF.md docs/plans/2026-11-17-github-refresh.md   # no output
  ```
- [x] **Step 5: Live check.** Run exit check 5 twice on the local stack: `bash scripts/acceptance/run.sh --fleet up --require all`. Each run prints 10/10 PASS and `residue: 0`, and its spend is within the budget. Paste both run ids, the gate summary block and `ragflow_tenants_cli status --json` (counts only) into the gate block. `container ls` and `docker ps --filter name=test_` show no leftover `test_*` containers. Skipped under decision 23 at the P13 exit: the two-pass acceptance runs once in the 0.3.0 release exit ([P13 exit record](../../changelogs/2026-11-20-rescue-p13.md)). Done in the release exit on `89b3d9b`: `20261121T031321Z-4010c8f06f2a` and `20261121T032054Z-bcaf6911f274`, 10/10 each, residue 0, 8/20 calls, about 22.4k/80k tokens, tenant status `legacy 0`, 0 `test_*` containers, all pasted into the gate block ([release exit](../../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21)).
- [x] **Step 6: Commit.** `git add docs/usage docs/changelogs docs/plans docs/HANDOFF.md docs/architecture/component-status.md pyproject.toml uv.lock && git commit -m "chore(release): 0.3.0 upgrade notes, changelog, gate record; close the release rescue"`. The owner ticks the gate and pushes `v0.3.0`; the worker does not tag.

## Phase exit
- [x] Exit checks 1-6 in the header pass, and their output (secrets redacted) is in the 0.3.0 gate block. Items 1-4 pass on `35d84a6` (gh run list replaced by `gate_local.sh`, decision 4); items 5-6 and the gate block were skipped under decision 23 at the P13 exit ([P13 exit record](../../changelogs/2026-11-20-rescue-p13.md)) and done in the 0.3.0 release exit: full gate PASS and two consecutive acceptance passes on `89b3d9b`, local tag `v0.3.0` ([release exit](../../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21)).
- [x] `$PYTEST -m "not e2e"` and `$PYTEST extensions/memory -m "not e2e"` both report `0 failed` with no DB skips. `bash scripts/ci/run_memory_gates.sh` is green with 0019 applied.
- [x] `tests/test_repository_layout.py` passes: every product file is 500 lines or fewer, there is no `custom_services` package, and the stdlib `platform` module is not shadowed.
- [x] `git diff v0.3.0-rc3 --stat -- ragflow/` lists only `ragflow/how_to_start.md`, `ragflow/UPSTREAM.md`, and any `am-annotations` file the P13-1 `degraded` search changed. Each has its ledger line. No rc3 tag exists (decision 23): the P13 commits touch only `ragflow/how_to_start.md` and `ragflow/UPSTREAM.md` (`4110da0`), both with ledger lines.
- [x] `docs/changelogs/<tag-date>-release-0.3.0.md` exists and is indexed. The alias ticket is RESOLVED, the plans board shows the rescue as done, and the master plan status is Done.
- [ ] The owner has ticked the 0.3.0 gate and tagged `v0.3.0`. The dev worker created the local annotated tag in the release exit (task instruction); open: the owner's ticks and the push.

## Deviations from skeleton
1. **P13-1 touches files the skeleton omits.**
   - `server_auth.py`: the `degraded`/`reason` flags and `NOTICES`.
   - `web_api.py`: the `/memory/tools` aliases.
   - `a2a_web.py`: the root `/a2a/*` routes.
   - `retention.py`: the legacy summary keys that P3-7 deviation 7 scheduled for 0.3.0.
   - The test files that hold the alias tests: `test_verbs.py`, `test_server_membership_gate.py`, `tests/test_web_gateway.py` and `tests/test_web_gateway_sessions.py`.
   - Any reader of the `degraded` flag.

   The P7-3 checklist names each of these items, but its file list does not.
2. **`Verb.aliases` survives P13-1 as documentation data and leaves in P13-2.** P7-2's parity matrix and doc test read it. Deleting it in P13-1 would force the docs rewrite into P13-1 or leave P13-1 red. After P13-1, no runtime code reads it.
3. **One unknown-argument rule replaces the three named rejections.** FastMCP's argument model ignores extra keys, so removing `IGNORED_ARGS` alone would silently accept `api_key`. P13-1 rejects every key outside the tool's schema with `VALIDATION_ERROR` `details.field`. This also covers `ARG_RENAMES` (`source`, `threshold`) and the old `forget`/`list_investigations` arguments, and `dataset_id` stays valid exactly where P11-5's schemas declare it.
4. **The old gateway POSTs return 404, not 405.** The gateway catch-all accepts every method, so Starlette never produces a 405 for `/workbench/*`. The test pins 404 and the absence of `Set-Cookie`.
5. **P13-2 touches `cli/auth.py`, `cli/__init__.py`, `memory_client.py` and `test_cli_profiles.py`.** P4-9 put the hidden flags in `cli/auth.py`, and P4-11 put `SKILL_ALIASES` and the hidden `--api-key`/`--dataset-id` in `memory_client.py`. The skeleton lists only `SKILL.md`.
6. **`docs/usage/upgrading-to-*.md` is excluded from the doc test.** Once `OLD` is gone, the upgrade notes are the one place that must name old spellings. They are migration records, like the dated `20*.md` usage files P7-2 already excludes.
7. **Bare `am investigations` exits 0 with help, not 2.** It is a command group, and P4-8 deviation 10 fixed this behavior for 0.3.0. The test pins it separately from the exit-2 list.
8. **P13-3 edits files beyond the skeleton list.** These are every non-historical `git grep custom_services` hit: `README.md`, `README_zh.md`, `SECRETS.md`, `secrets.env.example`, `extensions/README.md`, `extensions/auth/principal.py`, `extensions/memory/errors.py`, `tests/*`, `tests/README.md`, `docs/architecture/*.md`, `docs/usage/ragflow-live-tests.md` and `docs/HANDOFF.md`. It also edits `ragflow/how_to_start.md` (a project-kept file under `ragflow/`) with its `UPSTREAM.md` line. Historical records (`docs/changelogs`, `docs/review`, `docs/plans`, `docs/issues`, `docs/learning`, dated `docs/usage/20*.md`) keep the old path.
9. **The gateway is started with `uvicorn --factory ...gateway.app:create_app`.** Deleting the `web_gateway_app.py` shim removes the module-level `app`. The factory flag avoids adding a new module-level object.
10. **The package is named `platform`, the same as a stdlib module.** As `extensions.platform` it never shadows the stdlib under absolute imports. A layout test pins this, so a future script that puts `extensions/` on `sys.path` fails the local gate instead of breaking `import platform` at runtime.
11. **P13-4 also appends to `2026-11-19-release-rescue.track.history.jsonl`**, as execution-protocol step 5 requires. Its gate block records two acceptance run ids (decision 18) on top of the P6-11 pattern. Acceptance is 10 scenarios at 0.3.0: the 8 from P8, plus tenancy (P10-11) and datasets (P11-10).
