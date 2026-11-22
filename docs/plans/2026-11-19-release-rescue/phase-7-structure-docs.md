# Phase 7: Remaining structure, docs truth, alias-removal ticket

- **Release:** 0.2.1. This phase also opens the 0.3.0 alias removal.
- **Goal:** close out the rescue.
  - Folder hygiene, plus a 500-line size guard enforced by a test.
  - Close the modularity record (CQ-03, CODE-04, PROJ-12).
  - Generate the parity matrix from the verb registry, and doc-test the CLI examples and tool names.
  - Point the remaining work at phases 8-13 (the 0.3.0 overhaul); no deferral issues are filed.
  - Open the 0.3.0 alias-removal ticket.
- **Why this order:** no earlier phase needs these files. The generated docs need the final
  registry, which is `VERBS` after P4-1, P4-4 and P4-8, and the final CLI tree after P4-8 to
  P4-10. The size guard can only pass once every earlier split has landed: P0-2, P0-7, P0-9,
  P1-5, P2-1 to P2-4, P3-1, P3-7, P4-11 and P5-5.
- **Depends on phases:** P2 (P2-4), P4 (P4-11) and P6 (P6-11). P6-11 depends on every task in
  P4, P5 and P6, so in practice Phase 7 starts after the 0.2.0 release gate.
- **Conventions for this phase:** commands run from the execution-worktree root with the
  project venv active. **SUITE** means the following, with `<qa dsn>` pointing at a loopback
  database named `qa` or `test`:

  ```bash
  export AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1
  ruff check . && pytest -q -m "not e2e" && bash scripts/ci/run_memory_gates.sh
  ```
- **Exit check:**

  ```bash
  pytest -q tests/test_repository_layout.py tests/test_docs_cli_examples.py tests/test_surface_parity.py
  # -> all passed, 0 failed, 0 skipped
  AM_WRITE_PARITY_DOC=1 pytest -q tests/test_surface_parity.py && git diff --exit-code docs/architecture/tool-surface-parity.md
  # -> passed; git diff prints nothing, exit 0
  grep -n -i 'status:.*open' docs/issues/2026-10-03-modularity-target-structures.md
  # -> no output (exit 1)
  ls docs/issues/*remove-0.2-aliases*.md && grep -c remove-0.2-aliases docs/issues/README.md
  # -> one path, then a count >= 1
  test ! -e extensions/a2a && test ! -e ragflow_qa_support.py && echo ok
  # -> ok
  ```

## Tasks

### Task P7-1: Folder hygiene, size guard and modularity record closed
**Findings:** CODE-04, CODE-10 (hygiene; rename in P13-3), PROJ-12   **Depends on:** P2-4, P4-11, P6-11

**Files:**
- Delete:
  - `extensions/a2a/__init__.py` and `extensions/a2a/README.md`. They are placeholders; the
    real A2A code is `extensions/custom_services/langchain_agent/a2a_web.py`.
  - `extensions/claude-code-skills/auto_commit.py` (288 lines). Its docstring gives an import
    path that cannot work (`extensions.claude_code_skills`).
  - `tests/test_auto_commit_porcelain.py`.
- Move: `git mv ragflow_qa_support.py tests/_support/ragflow_qa_support.py` (87 lines, content
  unchanged). Its six importers keep `from ragflow_qa_support import
  disposable_ragflow_qa_target` and are not edited:
  - `tests/test_ragflow_qa_support.py`
  - `tests/test_partial_document_fail.py`
  - `tests/test_docmind_provisioning.py`
  - `tests/test_fresh_tenant.py`
  - `tests/test_mineru_env_retired.py`
  - `tests/extensions/test_ragflow_index_live.py`
- Create: `tests/test_repository_layout.py`.
- Create: `scripts/security/scan_secrets_rules.py`, from a pure move out of
  `scripts/security/scan_secrets.py` (see deviation 1).
- Modify:
  - `pyproject.toml`, in `[tool.pytest.ini_options]` next to `norecursedirs`: add
    `pythonpath = ["tests/_support"]`.
  - `scripts/security/scan_secrets.py`: the `Sentinel` dataclass and the `SENTINELS` tuple
    (0e8de3a, lines 62-245) move out. Add `"scripts/security/scan_secrets_rules.py"` to
    `_SKIP_SUBSTRINGS` (0e8de3a, line 289). Without that entry, the tracked scan flags the
    rule file's own sentinel literals.
  - `AGENTS.md` and `CLAUDE.md`, the "Repository reality" bullet (0e8de3a, lines 55-56).
    Replace the `extensions/a2a/` placeholder sentence with: "A2A is served by
    `extensions/custom_services/langchain_agent/a2a_web.py`; the demo-skill contract is
    `extensions/testing/a2a_skills_contract.py`." Keep the two files in sync.
  - `extensions/README.md`:
    - Drop the `a2a/` row.
    - Replace each "Folder" or "File" cell with a real description: `auth/` is the `sk_am_`
      key seam; `claude-code-skills/` holds the agents-memory Skill; `custom_services/` holds
      the platform API on :8009 and the workspace gateway; `memory/` holds the MCP server,
      repo, migrations, `am` CLI and Workbench assets; `testing/` holds the A2A demo fleet.
  - `extensions/claude-code-skills/README.md`: drop the `auto_commit.py` row (deviation 2).
  - `tests/README.md`:
    - Drop the `test_auto_commit_porcelain.py` row.
    - Add `_support/` ("import-path helpers shared by tests; on the pytest `pythonpath`").
    - Add `test_repository_layout.py` ("folder hygiene and the 500-line product-file guard").
  - `docs/architecture/repository-layout.md`: in the tree (0e8de3a, lines 28-30 and 35), delete
    the `a2a/` line and the `+ auto_commit.py` text, and add `tests/_support/`.
  - `docs/architecture/component-status.md`: rename the "Memory Skill and git helper" row to
    "Memory Skill" and drop the `auto_commit.py` sentence. Delete the "A2A
    `extensions/a2a/` package" row (deviation 2).
  - `docs/architecture/multi-agent-a2a.md:6`: replace the placeholder note with "the package
    was deleted in the release rescue (P7-1)" (deviation 2).
  - `docs/issues/2026-10-03-modularity-target-structures.md`:
    - Set the status line to `## Status: RESOLVED <exec-date>`.
    - Add a "Final sizes" table: path, lines at 0e8de3a, lines now, and the resolving task.
    - Add an "Accepted exceptions (CI harnesses)" section.
    - Rewrite the "Carve-out" section with the truth (see Step 3).
  - `docs/issues/README.md`: the modularity row now reads RESOLVED, with a link to the final
    table.

**Interfaces:**
- Consumes: nothing new. The splits that this guard checks are the products of P0-2, P0-7,
  P0-9, P1-5, P2-1, P2-2, P2-3, P2-4, P3-1, P3-7, P4-11 and P5-5.
- Produces:
  - In `tests/test_repository_layout.py`:
    - `MAX_LINES = 500`.
    - `KNOWN_EXCEPTIONS: dict[str, int]`, mapping a repo-relative path to its line ceiling.
    - `product_files() -> list[Path]`.
    - `_is_test_file(path: Path) -> bool`.
  - In `scripts/security/scan_secrets_rules.py`: `Sentinel` and
    `SENTINELS: tuple[Sentinel, ...]`, re-exported unchanged by `scan_secrets`.

- [x] **Step 1: Write the failing test.** Create `tests/test_repository_layout.py`. The rules:
  - `product_files()` returns the tracked files from `git ls-files extensions scripts`, plus
    root `*.py`, with suffixes `.py .js .html .css .sh`.
  - `ragflow/` is excluded by construction.
  - `_is_test_file` is true for `test_*`, `*_test.py`, `conftest.py` and names containing
    `_test_` (such as `_server_test_support.py` and `_ragflow_test_fake.py`). Test files are
    excluded.

  ```python
  def test_placeholders_and_root_helpers_are_gone():
      assert not (ROOT / "extensions/a2a").exists()
      assert not (ROOT / "extensions/claude-code-skills/auto_commit.py").exists()
      assert not (ROOT / "ragflow_qa_support.py").exists()
      assert (ROOT / "tests/_support/ragflow_qa_support.py").is_file()


  def test_no_product_file_exceeds_500_lines():
      over = {
          str(p.relative_to(ROOT)): _lines(p)
          for p in product_files()
          if not _is_test_file(p) and _lines(p) > MAX_LINES
      }
      assert {k: v for k, v in over.items() if k not in KNOWN_EXCEPTIONS} == {}


  def test_known_exceptions_are_ci_harnesses_under_their_ceiling():
      issue = (ROOT / "docs/issues/2026-10-03-modularity-target-structures.md").read_text()
      for path, ceiling in KNOWN_EXCEPTIONS.items():
          assert path.startswith("scripts/ci/")
          n = _lines(ROOT / path)
          assert MAX_LINES < n <= ceiling  # shrank under 500 -> delete the entry; grew -> split it
          assert f"`{path}`" in issue.split("## Accepted exceptions")[1]


  def test_modularity_record_is_resolved():
      text = (ROOT / "docs/issues/2026-10-03-modularity-target-structures.md").read_text()
      assert "## Status: RESOLVED" in text
  ```
  - `KNOWN_EXCEPTIONS` holds the `scripts/ci/*.py` files that are still over 500 lines,
    measured after P6-11, each with its measured count as the ceiling.
  - At 0e8de3a these were:
    - `smoke_live_stdio.py`: 1231
    - `run_ragflow_deterministic_operator_e2e.py`: 585
    - `run_ragflow_mock_model_operator_e2e.py`: 509
    - `gate_team_corpus_retention.py`: 508
  - `run_workbench_browser_e2e.py` is deleted in P5-5 and must not appear.
- [x] **Step 2: Run it to verify it fails.**
  `pytest -q tests/test_repository_layout.py`. The expected failures:
  - `test_placeholders_and_root_helpers_are_gone` fails on `extensions/a2a`.
  - `test_no_product_file_exceeds_500_lines` lists at least
    `scripts/security/scan_secrets.py: 749`.
  - `test_modularity_record_is_resolved` fails.

  Any other offender outside `scripts/ci/` means an earlier split is incomplete. Fix it here
  with a pure-move split (see Step 3). Never add it to `KNOWN_EXCEPTIONS`.
- [x] **Step 3: Implement.** First record the node ids:
  `pytest --collect-only -q -m "not e2e" | grep '::' | sort > /tmp/p71-before.txt`.
  1. Run `git rm` on the four deleted files, then
     `git mv ragflow_qa_support.py tests/_support/`, then add the `pythonpath` line.
  2. Split `scan_secrets.py` as a pure move. `Sentinel` and `SENTINELS` go to
     `scan_secrets_rules.py`. `scan_secrets.py` imports them back through the same two-way
     import that `preflight_secrets.py:44-48` uses: first
     `from scripts.security.scan_secrets_rules import ...`, and on `ImportError`,
     `from scan_secrets_rules import ...`. Add the skip entry. Do not change any rule.
  3. Write the docs listed under Files.
  4. Write the modularity issue's "Final sizes" table from the measured `wc -l`. It has one
     row per file the record or the review named:
     - `repo.py`: P2-2
     - `cli.py`: P2-3, which made it the `cli/` package
     - `server.py`: P2-1
     - `app.py`: P0-7
     - `recall.py`: done 2026-10-03
     - `memory_client.py`: P4-11
     - `web_gateway.py`: P0-2, now the `gateway/` package plus a shim of 10 lines or fewer
     - `ragflow_index.py`: P3-1
     - `rate_limit.py` and `tracing.py`: P2-4
     - `unified_cache.py`: deleted in P1-5
     - `teams.py`: P0-9
     - `retention.py`: P3-7
     - `scan_secrets.py`: P7-1
  5. Rewrite the "Carve-out" paragraph with the facts: `make_engine` never landed. List the
     `grep -rn "create_engine(" extensions` call sites as measured. Record the decision: each
     site builds its own process-local pool in under 10 lines, which affects neither size nor
     correctness, so it is not pursued.
- [x] **Step 4: Run to verify it passes.**
  1. `pytest -q tests/test_repository_layout.py tests/test_ragflow_qa_support.py tests/security/test_scan_secrets.py`
     shows all passed.
  2. `pytest --collect-only -q -m "not e2e" | grep '::' | sort > /tmp/p71-after.txt && diff /tmp/p71-before.txt /tmp/p71-after.txt`
     shows only removed `tests/test_auto_commit_porcelain.py::` lines.
  3. Run **SUITE** and expect 0 failed. Live RAGFlow tests skip exactly as before.
- [x] **Step 5: Live check.**
  - `python scripts/security/scan_secrets.py --tracked --fail-on-defaults; echo rc=$?` prints
    `rc=0`.
  - `git ls-files | grep -c -e '^extensions/a2a/' -e 'auto_commit' -e '^ragflow_qa_support.py$'`
    prints `0`.
- [x] **Step 6: Commit.**
  `git add -A extensions/a2a extensions/claude-code-skills tests ragflow_qa_support.py scripts/security pyproject.toml AGENTS.md CLAUDE.md extensions/README.md docs/architecture docs/issues && git commit -m "chore(layout): drop a2a placeholder and auto_commit, move QA support under tests, add 500-line guard, close modularity record"`

### Task P7-2: Docs truth pass generated from the registry
**Findings:** none new. This task closes the remaining doc-side parts of INTE-02, INTE-10,
INTE-11, IX-DOMA-01, IX-SKIL-12 and IX-CLI-12.   **Depends on:** P7-1

**Files:**
- Modify `docs/architecture/tool-surface-parity.md`:
  - Status line: "Generated from `extensions/memory/verbs.py`; pinned by
    `tests/test_surface_parity.py`."
  - Replace the hand-written "Current surface inventory" table and the "Current MCP catalogs"
    section with the generated block between `<!-- parity:begin -->` and
    `<!-- parity:end -->`.
  - Keep one short hand-written "Control plane (not MCP)" table, marked INTENTIONAL. Its rows
    are identity and keys, teams, members, invites, retention, agent messages and A2A. It links
    contract section 5 routes as they are documented in `docs/usage/platform-deployment.md`.
  - Keep the "RAGFlow MCP is operator-only" paragraph from P4-12.
- Modify `docs/architecture/four-surface-parity.md`: replace the banner's second note with one
  line: "Current per-tool parity is the generated block in
  [tool-surface-parity.md](tool-surface-parity.md#parity)."
- Modify `docs/architecture/team-shared-memory.md`: section 4.3 and threat rows T4 and T7 (see
  Step 3).
- Modify `docs/architecture/component-status.md`:
  - Skill row: "verbs generated from the registry; pinned by `tests/test_surface_parity.py`".
  - CLI row: "noun-verb tree from the registry; every documented `am` line doc-tested by
    `tests/test_docs_cli_examples.py`".
- Modify the following to use only canonical command and tool names (old names only on a line
  that says deprecated or alias):
  - `docs/usage/README.md`, including the `corpus_upload` index row
  - `docs/usage/operations.md`
  - `docs/usage/workspaces-and-annotations.md`
  - `docs/usage/platform-deployment.md`
  - `docs/usage/corpus-file-ingest.md` and `docs/usage/ragflow-live-tests.md` (deviation 3)
  - `README.md` and `README_zh.md`
  - `docs/HANDOFF.md`
- Modify `tests/test_surface_parity.py` (created by P4-1): add the doc test.
- Create `tests/test_docs_cli_examples.py`.
- Modify `tests/README.md`: add the `test_docs_cli_examples.py` row (deviation 3).

**Interfaces:**
- Consumes:
  - From `extensions/memory/verbs.py` (P4-1): `VERBS: tuple[Verb, ...]` with the fields
    `id`, `mcp: str | None`, `aliases: tuple[str, ...]`, `cli_path: str | None` (for example
    `"teams members add"`), `skill: str | None`, `http_rpc: bool` and `destructive: bool`.
  - From `extensions/memory/cli/tree.py` (P4-8): `build_parser(verbs=VERBS) -> ArgumentParser`.
  - The entry point `am = "extensions.memory.cli:main"` from P2-3 and P4-8.
- Produces:
  - In `tests/test_surface_parity.py`:
    - `render_parity_matrix() -> str`
    - `_write_block(text: str) -> None`, which rewrites only the text between the markers.
  - In `tests/test_docs_cli_examples.py`:
    - `am_paths(text: str) -> list[tuple[str, ...]]`
    - `doc_tool_names(text: str) -> list[tuple[str, str]]`, returning (token, line) pairs.

- [x] **Step 1: Write the failing test.**
  `render_parity_matrix()` renders one row per `Verb` in registry order where `v.mcp` is set.
  The columns are:
  `| Canonical id | MCP tool | Skill verb | CLI | HTTP | Destructive | Deprecated names (removed in 0.3.0) |`
  - HTTP is `POST /am/v1/tools/<mcp>` when `http_rpc` is true, otherwise `—`.
  - Destructive is `yes` or empty.
  - Aliases are backticked and comma-joined, or `—`.
  ```python
  # tests/test_surface_parity.py
  def test_tool_surface_parity_doc_matches_generated_matrix():
      doc = PARITY_DOC.read_text()
      block = doc.split("<!-- parity:begin -->")[1].split("<!-- parity:end -->")[0].strip()
      expected = render_parity_matrix()
      if os.environ.get("AM_WRITE_PARITY_DOC"):
          _write_block(expected)
          block = expected
      assert block == expected
      assert "| memory.recall | `recall_memory` | `recall-memory` | `am memory recall` |" in expected
      assert len(expected.splitlines()) == 2 + sum(1 for v in VERBS if v.mcp)
  ```
  `tests/test_docs_cli_examples.py` scans these docs:
  - `docs/usage/*.md`, except dated historical records named `20*.md`
  - `README.md` and `README_zh.md`
  - `docs/architecture/component-status.md`
  - `docs/architecture/tool-surface-parity.md`, with the generated block stripped

  `am_paths` matches backticked spans and code lines that start with `am `, an optional
  `VAR=value ` prefix, or `python -m extensions.memory[.cli] `. It drops the global flags
  `--json`, `--yes` and `-y`, plus `--profile`, `--workspace`, `--lang` and `--as` with their
  values. It keeps the leading `[a-z][a-z-]*` tokens.

  `doc_tool_names` matches these tokens:
  - Backticked snake_case tokens that start with one of the verb stems: start, record, list,
    recall, get, redact, remember, search, forget, upload, parse, create, update, delete,
    what, provenance, corpus or index.
  - Backticked kebab tokens on lines that mention "Skill".
  ```python
  CANONICAL = {tuple(v.cli_path.split()) for v in VERBS if v.cli_path}
  GROUPS = {p[:i] for p in CANONICAL for i in range(1, len(p))}
  NAMES = {v.mcp for v in VERBS if v.mcp} | {v.skill for v in VERBS if v.skill}
  OLD = {a for v in VERBS for a in v.aliases} | {
      a.replace("_", "-") for v in VERBS for a in v.aliases
  }
  DEPRECATION_WORDS = ("deprecated", "alias", "0.3.0", "已弃用", "别名")


  @pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
  def test_am_examples_are_canonical_and_parse(doc):
      for path in am_paths(_text(doc)):
          assert path in CANONICAL | GROUPS, f"{doc.name}: am {' '.join(path)}"
          with pytest.raises(SystemExit) as exc:
              build_parser().parse_args([*path, "--help"])
          assert exc.value.code == 0


  @pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
  def test_tool_names_in_docs_exist_in_registry(doc):
      for token, line in doc_tool_names(_text(doc)):
          if token in NAMES:
              continue
          assert token in OLD and any(w in line.lower() for w in DEPRECATION_WORDS), (
              f"{doc.name}: {token}"
          )


  def test_am_entry_point_help():
      r = subprocess.run(
          [sys.executable, "-m", "extensions.memory.cli", "--help"],
          capture_output=True,
          text=True,
          timeout=60,
      )
      assert r.returncode == 0 and "teams" in r.stdout
  ```
  If a non-tool token (a table or column name) trips the stem match, reword the doc, or add
  the token to a `NOT_TOOLS` frozenset in the test with a one-line reason.
- [x] **Step 2: Run it to verify it fails.**
  `pytest -q tests/test_surface_parity.py -k doc tests/test_docs_cli_examples.py`. The
  expected failures:
  - `IndexError`, because the parity markers are absent.
  - Doc failures like `README.md: am keys mint` (if P6-9 left it) and
    `corpus-file-ingest.md: corpus_upload`.
- [x] **Step 3: Implement.**
  1. Add the markers, then run
     `AM_WRITE_PARITY_DOC=1 pytest -q tests/test_surface_parity.py -k doc` once.
  2. Rewrite each failing doc line to the canonical name from contract section 8, for example:
     - `am keys mint --local --identity you` becomes `am --profile local --as you keys create`.
     - `am login` becomes `am auth login`.
     - `corpus_upload` becomes `upload_document`.
     - `list_accessible_workspaces` becomes `list_workspaces`.
  3. In `team-shared-memory.md`, rewrite section 4.3 to the final model:
     - Pinned keys (`pinned_workspace_id`) are minted by `POST /am/v1/keys {workspace_id}`.
     - They work on `/am/v1/agent/messages`, `/am/v1/a2a/*` and `/am/v1/tools/*` with a live
       membership check per request (`require_live_principal`).
     - Management routes answer 403 `PINNED_KEY_NOT_ALLOWED`.
     - Removing or leaving a member revokes that member's pinned keys in the same transaction,
       with a `revoked_reason` (0011 backfill, 0013 column).
     - Delete the "HTTP front door rejects shared-scope identities in M1" bullet.
  4. Rewrite threat row T4: "live membership on every HTTP route and MCP call, and pinned keys
     revoked at remove or leave".
  5. Rewrite threat row T7: "writing to a team requires an explicit `workspace_id` or a pinned
     key; the default workspace is personal".
- [x] **Step 4: Run to verify it passes.**
  - `pytest -q tests/test_surface_parity.py tests/test_docs_cli_examples.py` shows all passed.
  - `AM_WRITE_PARITY_DOC=1 pytest -q tests/test_surface_parity.py && git diff --exit-code docs/architecture/tool-surface-parity.md`
    exits 0.
  - `grep -n "rejects shared-scope identities\|PUT /teams\|legacy \`/agent\`" docs/architecture/*.md docs/usage/*.md README*.md`
    prints nothing.
  - Run **SUITE** and expect 0 failed.
- [x] **Step 5: Live check.** Use a fresh clone against the local stack (Postgres in Apple
  Container, RAGFlow :9380, platform :8009, gateway :18081):
  1. `git clone <execution-worktree> /tmp/am-fresh && cd /tmp/am-fresh`.
  2. Run the README "Quick start" commands verbatim, with secrets supplied through
     `source scripts/secrets.sh` and never printed. Each command must exit 0.
  3. Run `am --json workspaces list`. It must print `{current_workspace_id, workspaces: [...]}` whose `workspaces` list contains
     `"kind": "personal"`.
  4. Run `am teams` (a bare group). It must print help and exit 0.
  5. Remove `/tmp/am-fresh` afterwards.
- [x] **Step 6: Commit.**
  `git add docs/architecture docs/usage README.md README_zh.md docs/HANDOFF.md tests/test_surface_parity.py tests/test_docs_cli_examples.py tests/README.md && git commit -m "docs: generate the parity matrix from the verb registry and doc-test every am example"`

### Task P7-3: 0.3.0 alias-removal ticket and the 0.2.1 closure
**Findings:** none new (PROJ-09 closes in P1-6; this task keeps HANDOFF and the plans board true for 0.2.1). SECU-10, ARCH-02, ARCH-09, the FEAT-07 viewer
remainder and the CODE-10 rename are no longer deferred: they close in P12-7, P10-12, P11-5,
P9-6 and P13-3, so no deferral issues are filed (owner decision 8, replaced).   **Depends on:** P7-2

**Files:**
- Create one issue, `docs/issues/<exec-date>-remove-0.2-aliases.md` (contract section 8), where
  `<exec-date>` is the commit date (`YYYY-MM-DD`). It has the convention sections from
  `docs/issues/README.md`:
  - what is wrong, with `path:line` evidence
  - risk
  - target design: target 0.3.0 (P13-1, P13-2), one checklist row per section-8 alias, grouped
    by surface; see the checklist below
  - acceptance checks
  - why it waits for 0.3.0 (D-10)
  - a fix prompt

  The `remove-0.2-aliases` checklist:
  - **HTTP:** delete `app_aliases.py` and its include in `app.py`. This covers the root
    routes, `/login`, `/magic-link`, `/auth/password`, `/tenant`, `/provision-key`, the role POST,
    the retention POST and PUT and `.../enforce`, the `/prompt-templates` REST routes,
    `POST /agent`, `/a2a/call` and `/memory/tools…`.
  - **Gateway:** remove the `POST /workbench/session` and `POST /workbench/language` aliases
    and the directory form of `GET /workbench/session`.
  - **Fields:** remove `tenant`, `tenant_id`, `team`, `sub`, `invitee_sub`, `display_name`,
    `response` and `recorded_memory_id` from every response model.
  - **MCP:**
    - Remove every `Verb.aliases` entry and the hidden-alias registration.
    - Remove the `degraded` and `reason` flags.
    - Remove the ignored `api_key` and `key_alias` arguments, and the ignored `dataset_id` on
      every tool except the six P11-5 tools (`upload_document`, `parse_document`,
      `list_documents`, `search_documents`, `create_annotation`, `list_annotations`), which
      keep `dataset_id` as a validated selector. The removed forms then reject with
      `VALIDATION_ERROR`.
    - Remove the old `forget(namespace, thread_id)` form and the `source` field.
  - **Error codes:** delete `LEGACY_CODE` from `error_catalog.py` (P4-2), so
    `details.legacy_code` (`MEMORY_STORE_UNAVAILABLE`, `TEAM_NOT_FOUND`, `TEAM_KEY_NOT_ALLOWED`,
    `RATE_LIMIT_EXCEEDED`) is no longer emitted.
  - **CLI:**
    - Remove the old spellings `keys mint`, `login` and `logout`, plus `teams add-member`,
      `teams remove-member` and `teams members <t>`.
    - Remove the old top-level `investigations`, `start`, `recall`, `ruled-out`,
      `redact-quote`, `remember` and `forget`.
    - Remove the old flags `--team`, `--local`, `--identity`, `--created-by`, `--removed-by`,
      `--by`, `--thread` and argv `--api-key`.
    - Remove `AGENTS_MEMORY_TEAM_KEYRING` and the bare `python -m extensions.memory` server
      mode.
  - **Skill:** remove the legacy verb names.
  - **Docs:** drop the "Deprecated names" column from `render_parity_matrix()`, and drop the
    `OLD` allowance from `tests/test_docs_cli_examples.py`.
  - **Acceptance checks:**
    - `grep -rn "Deprecation\|DEPRECATED_NAME\|IGNORED_ARGUMENT" extensions/` returns nothing.
    - The alias tests in `tests/test_api_v1.py` and `extensions/memory/test_cli.py` are
      deleted.
    - A new test asserts that each old route returns 404 and each old CLI spelling exits 2.
- Create: `docs/changelogs/<exec-date>-release-rescue-closure.md`. It covers:
  - Phase 7: the deleted folders, the size guard, the generated parity, and the docs
    doc-test.
  - A one-line link to each earlier phase changelog.
  - The 0.3.0 ticket, and phases 8-13 (live acceptance 0.2.2, viewer annotations 0.2.3,
    workspace tenants 0.3.0-rc1, workspace datasets 0.3.0-rc2, RLS 0.3.0-rc3, alias removal
    and 0.3.0), which carry the formerly deferred ids.
  - Evidence: the SUITE counts, the exit-check output, and the full gate summary block.
- Modify:
  - `docs/issues/README.md`: add one row (`remove-0.2-aliases`).
  - `docs/changelogs/README.md`: add one entry.
  - `docs/plans/README.md`: keep the rescue row `in_progress` with an outcome line for
    0.2.1 and Next = P8, and make the Active list equal the `in_progress` board rows.
  - The rescue plan's index file in `docs/plans/2026-11-19-release-rescue/`: the status stays
    in progress, with phases 0-7 done and Next = P8 (deviation 4). P13-4 marks it Done.
  - `docs/HANDOFF.md`: rewrite the four sections. **Finishing** is the 0.3.0 overhaul (phases 8-13). **Where
    things stand** lists 0.2.1, the gate summary, the gates run, and any owner actions that remain
    (the P0-10 RAGFlow service-key rotation, completed or waived). **Next** is P8 (live acceptance, 0.2.2).
    **Done looks like** is the P8 exit check (two acceptance passes, v0.2.2 tagged).

**Interfaces:** Consumes the `VERBS` aliases and the contract section 8 table. Produces no
code.

- [x] **Step 1: Write the failing test.** This task is docs only, so the check is a link and
  presence check:
  ```bash
  for s in remove-0.2-aliases; do
    grep -q "$s" docs/issues/README.md || echo "missing $s"; done
  ```
- [x] **Step 2: Run it to verify it fails.** It prints one `missing` line.
- [x] **Step 3: Implement.** Write the files above in English, with relative clickable links
  and placeholders such as `<project-ref>` instead of real identifiers. Build the
  `remove-0.2-aliases` checklist from the code, not from memory:
  - `grep -rn "Deprecation" extensions/custom_services/langchain_agent/app_aliases.py`
  - `python -c "from extensions.memory.verbs import VERBS; print([a for v in VERBS for a in v.aliases])"`
  - the hidden aliases in `extensions/memory/cli/tree.py`
- [x] **Step 4: Run to verify it passes.**
  - The Step 1 loop prints nothing.
  - `python - <<'EOF'` resolves every relative `](...md` link in `docs/issues/README.md`,
    `docs/changelogs/README.md`, `docs/plans/README.md` and `docs/HANDOFF.md` to an existing
    file, and prints `links ok`.
  - Exit check 4 passes.
  - `grep -rn "sk_am_[A-Za-z0-9]\{8,\}" docs/issues docs/changelogs docs/HANDOFF.md` prints
    nothing.
- [x] **Step 5: Live check.** Not applicable, because this task is docs only.
- [x] **Step 6: Commit.**
  `git add docs/issues docs/changelogs docs/plans docs/HANDOFF.md && git commit -m "docs: 0.3.0 alias-removal ticket; close phases 0-7, next P8"`

## Phase exit

- [x] All five exit-check commands above give their expected output.
- [x] **SUITE** passes with `AGENTS_MEMORY_REQUIRE_DB=1`: 0 failed, and no DB-gated skips.
- [x] `bash scripts/gate_local.sh` prints `result: PASS` (mode full) on the phase head, and its summary is recorded in the closure changelog
  and in HANDOFF.
- [x] `component-status.md`, `repository-layout.md`, `docs/usage/README.md`,
  `docs/issues/README.md`, `docs/changelogs/README.md` and `docs/plans/README.md` match the
  tree.
- [x] The dated closure changelog exists and is indexed.
- [x] Every finding ID that phases 0-7 assign is fixed; the ids moved to phases 8-13 are
  scheduled there.

## Deviations from skeleton

1. **P7-1 also splits `scripts/security/scan_secrets.py`** (749 lines) into
   `scan_secrets.py` plus `scan_secrets_rules.py`.
   - Why: it is not a `scripts/ci` harness, so the skeleton rule forbids a size exception for
     it, and no earlier task touches it.
   - The skip list must name the new rule file. Otherwise the tracked scan (the gate's `secrets` step) flags its own sentinels.
2. **P7-1 edits three files the skeleton omits:** `extensions/claude-code-skills/README.md`
   (the `auto_commit.py` row), `docs/architecture/component-status.md` (the "git helper" text
   and the `extensions/a2a/` row) and `docs/architecture/multi-agent-a2a.md:6`. Each still
   names a deleted path.
3. **P7-2 edits three more files:** `docs/usage/corpus-file-ingest.md` and
   `docs/usage/ragflow-live-tests.md`, which held 14 and 5 old tool names at 0e8de3a, and
   `tests/README.md` (the new test row). The doc test fails without these edits.
4. **P7-3 creates the alias-removal issue file and the closure changelog** that the skeleton's
   notes require but its file list omits. It keeps the rescue plan's own index file in progress
   with Next = P8; P13-4 sets it to Done.
5. **No separate issue for CI-harness size exceptions.** They are recorded as an "Accepted
   exceptions" section, with line ceilings, inside the resolved modularity issue. The test
   enforces both the ceilings and the section.
6. **Line numbers** are quoted at 0e8de3a. Earlier phases edit `AGENTS.md`, `CLAUDE.md`,
   `pyproject.toml`, `component-status.md` and `tool-surface-parity.md`, so this file locates
   edits by heading or row name, not by line range.
