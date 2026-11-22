# Phase 1: Local gate green and honest gates (CI retired)

| | |
|---|---|
| **Release** | 0.1.2, the first release that goes through the gate |
| **Goal** | One local gate command (`scripts/gate_local.sh`) is green and can be trusted, and the GitHub workflows are gone (owner decision 4). The dead Workbench console is gone. DB-backed tests can no longer skip silently in the gate. The shipped collaboration features (workspace selection, annotations, migration 0010) have tests. The gate builds the shipped platform image. Dead hardening code is deleted. Status docs and the release gate tell the truth. |
| **Why this order** | Every later phase relies on the local gate to prove behavior. The tests added here pin today's behavior. When Phase 3 changes that behavior on purpose (for example, owner moderation in P3-5), the change shows up as a deliberate test edit. |
| **Depends on phases** | Phase 0. P1-1 needs P0-10. P1-2 needs P0-1. P1-2b needs P1-2. P1-4 needs P0-6, so the image builds the member-mode UI. P1-5 needs P0-7. |
| **Findings closed** | INTE-01, UI-U-01, FULL-04 (Workbench part; the gateway part closed in P0-2..P0-5), CRIT-07, PROJ-04, TEST-03, FEAT-04 (a, b; part c closed in P0-3), TEST-10, CODE-06, PROJ-02, TEST-01, CODE-11, PROJ-09, PROJ-10 |

Conventions used in every task:

- `WT` is the execution worktree, a fresh worktree on `<execution-branch>` cut from `0e8de3a`. Never edit `/Users/frankji/Projects/Yalotein/am-release`.
- `PY=$WT/.venv/bin/python` and `C=~/.codex/apple-container/Payload/bin/container`.
- Line references are at `0e8de3a`. Phase 0 shifts some of them, so re-locate each one by the quoted text before editing.
- KeyResolver stays in `extensions/memory/server.py` for this whole phase. It moves to `server_auth.py` in P2-1.
- **LOCAL-GATE** is the manual gate. Until P1-2b lands, run the block below by hand; from P1-2b on, `bash scripts/gate_local.sh --fast` runs the same steps (the full gate adds the image build), and P1-2b copies this block into CONTRIBUTING.md under "What the gate runs". Every live check below refers to it:

```bash
cd "$WT"
$C system start
$C run -d --name am-qa-pg -e POSTGRES_USER=ci_superuser -e POSTGRES_PASSWORD=ci_superuser_pw \
  -e POSTGRES_DB=agents_memory_qa -p 127.0.0.1:55432:5432 postgres:16
until $C exec am-qa-pg pg_isready -U ci_superuser -d agents_memory_qa; do sleep 1; done
# throwaway values; never real secrets
export PGHOST=127.0.0.1 PGPORT=55432 AM_MIGRATE_PW=ci_am_migrate_pw AM_APP_PW=ci_am_app_pw
export SUPERUSER_DSN=postgresql://ci_superuser:ci_superuser_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_MIGRATE_DSN=postgresql://am_migrate:ci_am_migrate_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_DSN=postgresql://am_app:ci_am_app_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_TEST_QA_DSN=$AGENTS_MEMORY_DSN AGENTS_MEMORY_REQUIRE_DB=1
PATH="$WT/.venv/bin:$PATH" bash scripts/ci/run_memory_gates.sh                 # memory-gates step 1
$PY -m pytest -q -m 'not e2e and not ragflow' tests extensions/custom_services/langchain_agent extensions/testing
$PY -m pytest -q -m e2e
env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_DSN -u AGENTS_MEMORY_MIGRATE_DSN -u AGENTS_MEMORY_REQUIRE_DB sh -c '
  .venv/bin/ruff check . && .venv/bin/python scripts/security/scan_secrets.py --tracked --fail-on-defaults &&
  .venv/bin/python -m pytest -p no:cacheprovider --collect-only -q &&
  .venv/bin/python -m pytest -p no:cacheprovider -q -m "not e2e and not ragflow" --cov=extensions --cov-report=term --cov-fail-under=<floor>'
$C stop am-qa-pg && $C rm am-qa-pg
```

**Owner decisions referenced here.** They are recorded in the plan README.

- Owner decision 1: the gateway is deny-by-default. This reverses the pass-through premise of `2026-11-17-preserve-ragflow-capabilities.md`.
- Owner decision 4: no hosted CI. The GitHub workflows are removed (P1-6), there is no branch protection, and `scripts/gate_local.sh` (P1-2b) is the gate; its full-mode summary is recorded in each release changelog.

**Exit check** (run from `$WT`):

```bash
.venv/bin/ruff check .                                   # -> All checks passed!
env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_REQUIRE_DB \
  .venv/bin/python -m pytest -q -m 'not e2e and not ragflow' --cov=extensions --cov-fail-under=<floor set in P1-5>
#   -> 0 failed; the terminal summary contains
#      "agents_memory: N DB-backed test(s) skipped (set AGENTS_MEMORY_TEST_QA_DSN)"
# LOCAL-GATE env (memory-gates values + AGENTS_MEMORY_REQUIRE_DB=1):
bash scripts/ci/run_memory_gates.sh                      # -> exit 0, no "DB-backed test(s) skipped" line
.venv/bin/python -m pytest -q -m 'not e2e and not ragflow' tests extensions/custom_services/langchain_agent extensions/testing
#   -> exit 0, no DB-skip line
env -u AGENTS_MEMORY_TEST_QA_DSN AGENTS_MEMORY_REQUIRE_DB=1 .venv/bin/python -m pytest -q extensions/memory; echo $?   # -> 4
git clone --depth 1 "file://$WT" /tmp/am-clean && cd /tmp/am-clean
docker build -f Dockerfile.platform -t am-platform:ci .  # -> success
docker run --rm --entrypoint ls am-platform:ci /app/ragflow/web/dist/index.html   # -> /app/ragflow/web/dist/index.html
cd "$WT"
bash scripts/gate_local.sh; echo $?   # -> summary "result: PASS", mode full, dirty=no; then 0
git grep -n -E '572 passed|860 passed|313 passed|verbatim from' -- CLAUDE.md AGENTS.md docs/HANDOFF.md docs/architecture   # -> no output
grep -c workspace-tools extensions/memory/web/app.js extensions/memory/web/index.html   # -> :0 for both
test -e .github/workflows/ci.yml; echo $?   # -> 1
```

## Tasks

### Task P1-1: Delete the dead Workbench console and make docs and tests agree

**Findings:** INTE-01, UI-U-01, FULL-04 (Workbench part)   **Depends on:** P0-10

**Files:**
- Modify: `extensions/memory/web/app.js`. Delete these, which are only reachable from the hidden console:
  - `catalog`, `investigation`, `conversation`, `current` (:4-7)
  - `management` (:14-32), `groups` (:33-43)
  - `titles`/`englishTitles` (:44-54), `descriptions` (:55-66), `operationDescriptions` (:67-93), `labels`/`englishLabels` (:94-98)
  - the `nav-*` keys in `uiText` (:112-113, :128-129)
  - `shape`, `renderOperation`, `renderGroup`, `renderResult` (:182-249)
  - the `[data-group]` binding (:436) and the `operation-form` submit handler (:437-454)
  - the `renderOperation` call in the language handler (:152)
  - the `catalog = []` reset in the disconnect handler (:435)
  - both `byId('workspace-tools').hidden = true` lines (:171, :465)
  - the A2A carve-out in `api()` (:178). The condition becomes `if (!response.ok || data.error)`.
- Modify: `extensions/memory/web/index.html:40-48`. Delete `#workspace-tools`, its nav, `#group-help`, the columns and `#result-panel`.
- Modify: `extensions/memory/web/style.css:16,24,26,30,32,33,36`. Delete the console-only selectors `.columns`, `nav`, `#group-help`, `#operations` and `#result` (deviation 1).
- Modify: `extensions/memory/web/guide.html`. Delete the ZH lines that describe the console: the second paragraph of "从哪里开始" (:16), the "助手" section (:42-45) and the "记忆工作台里的功能" section (:61-73).
- Modify: `tests/test_memory_web_api.py:136`. Delete the `operationDescriptions[name] || current.description` assertion and keep the sink checks.
- Modify: `scripts/ci/run_workbench_browser_e2e.py` (prune only; P5-5 deletes the script).
- Docs:
  - `docs/architecture/component-status.md:34-36,44`
  - `docs/architecture/tool-surface-parity.md:19-32,42-43`
  - `docs/architecture/four-surface-parity.md:6`
  - `docs/usage/workspaces-and-annotations.md:3-6,106`
  - `docs/usage/platform-deployment.md:117-135`
  - `README.md:44,124,218`
  - `README_zh.md:41,116,193`

**Interfaces:**
- Consumes: `/memory/tools/list_accessible_workspaces`, `/teams`, `/teams/{tenant}/members`, `/workbench/session` (current root names, as Phase 0 leaves them).
- Produces: a Workbench whose only behaviors are connect, sign-in-and-create-key, the workspace chooser, Enter workspace, the team member list (add by account ID, remove) and create team. P5-3 builds on this.

- [x] **Step 1: Write the failing test.** Add to `tests/test_memory_web_api.py`:
```python
WEB = WORKBENCH_APP.parent


def test_workbench_has_no_tool_console():
    app, index = WORKBENCH_APP.read_text(), (WEB / "index.html").read_text()
    for gone in (
        "workspace-tools",
        "data-group",
        "operation-form",
        "renderOperation",
        "renderGroup",
        "renderResult",
        "const management",
        "catalog",
        "a2a",
        "'/agent'",
    ):
        assert gone not in app and gone not in index, gone
    assert "Account & keys" not in app and "账户与密钥" not in app + index
    assert "api('/memory/tools/list_accessible_workspaces', {})" in app


def test_guide_does_not_describe_the_console():
    guide = (WEB / "guide.html").read_text()
    assert (
        "更多 MCP 工具" not in guide
        and "记忆工作台里的功能" not in guide
        and "Agent links" not in guide
    )
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q tests/test_memory_web_api.py -k "tool_console or guide_does_not"` should give 2 failed, first on `workspace-tools`, then on `更多 MCP 工具`.
- [x] **Step 3: Implement.** Make the deletions above. Replace the copy that pointed into the deleted "Account & keys" group, using contract glossary terms (Access key/访问密钥, Account/账户, Annotation/批注, Memory/记忆):

| Where | EN | ZH |
|---|---|---|
| `uiText['connect-help']` and `index.html:16` | Sign in with your account to create a personal access key, or paste an existing key. Keys stay only in this tab. | 用账户登录即可创建个人访问密钥，或粘贴已有密钥。密钥只保存在当前标签页。 |
| add-member help (`app.js:372`) | Ask the person for their account ID (GET /tenant returns it). | 请向对方索取其账户 ID（GET /tenant 会返回）。 |
| guide "Start with a Workspace" / "从哪里开始", one added sentence | Use an MCP client, the `am` CLI or the Skill for investigations, memory and annotations. | 调查、记忆和批注请通过 MCP 客户端、`am` 命令行或 Skill 使用。 |

  Prune `run_workbench_browser_e2e.py`:
  - Delete `_text_control`, `_operate`, `_assert_all_text_controls_hold_inert_value`, every block that clicks `[data-group]`, and the evidence keys W02-W05, W09-W26 and W31-W34. Also delete every W30 key except `malicious_login_key_rejected_without_echo`.
  - The W01 waits and the final malicious-key wait change from `GET .../memory/tools` to `response.url.endswith("/memory/tools/list_accessible_workspaces") and response.request.method == "POST"`. The blank-key guard matches `"/memory/tools" in request.url`.
  - Recompute `expected_http_statuses` from the remaining steps.
  - Keep `ROOT`, `_free_port` and `_run`, which `run_workbench_model_session_e2e.py:28` imports.

  Docs:
  - component-status and four-surface-parity say: "The Workbench has a workspace chooser, a team member list and team creation. It has no tool console; task screens arrive in 0.2.0."
  - In tool-surface-parity, every Workbench cell for investigations, memory, corpus, prompts, annotations and access keys reads `absent until the 0.2.0 task screens`. The A2A row reads `HTTP API only`. The :42-43 bullet is deleted.
  - platform-deployment keeps the `AM_A2A_WEB_PEERS_JSON` example but says A2A is configured for the HTTP API only.
  - The READMEs drop "Workbench Assistant" and "investigation workbench" ("调查工作台"). Investigations are described as MCP/CLI/Skill features.
- [x] **Step 4: Run to verify it passes.** `$PY -m pytest -p no:cacheprovider -q tests/test_memory_web_api.py` should report all passed. `node --check extensions/memory/web/app.js` should exit 0. `wc -l extensions/memory/web/app.js` should be under 260.
- [x] **Step 5: Live check.** Gateway at http://127.0.0.1:18081/workbench, signed in with `<personal-key>`:
  - `document.getElementById('workspace-tools')` in DevTools returns `null`.
  - The chooser lists Personal plus your teams.
  - Create team adds a card. On a team card, "View team members" lists the members.
  - Enter workspace redirects to `/datasets`.
  - The console has no errors.
  - Run `python scripts/ci/run_workbench_browser_e2e.py` against the live stack. It prints `"status": "PASS"`, and the evidence contains `W01` and `W30.malicious_login_key_rejected_without_echo`.
- [x] **Step 6: Commit.** `git add extensions/memory/web tests/test_memory_web_api.py scripts/ci/run_workbench_browser_e2e.py docs/architecture/component-status.md docs/architecture/tool-surface-parity.md docs/architecture/four-surface-parity.md docs/usage/workspaces-and-annotations.md docs/usage/platform-deployment.md README.md README_zh.md` and commit with `refactor(workbench): delete the unreachable tool console; docs and tests describe the chooser only`.

### Task P1-2: DB-gated tests can no longer skip silently

**Findings:** CRIT-07   **Depends on:** P0-1

**Files:**
- Modify: `conftest.py`. After :109, add `_DB_SKIP_RE`, `_db_skips: list[str]` and four hooks (about 35 lines).
- Modify: `extensions/memory/test_ragflow_write_through.py:27`. The reason `f"{APP_DSN_ENV} not configured"` becomes `"requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"`.
- Modify: `scripts/ci/run_memory_gates.sh:25-29`. Add `: "${AGENTS_MEMORY_TEST_QA_DSN:?set AGENTS_MEMORY_TEST_QA_DSN (loopback QA am_app DSN)}"` and `export AGENTS_MEMORY_REQUIRE_DB=1`, and list both in the header comment.
- Modify: `docs/architecture/testing-and-development.md:17`. The stale `testpaths = [...]` comment becomes a link to CONTRIBUTING "Before you push". Also add a paragraph: "Without a QA DSN, DB-backed tests skip and the run prints their count; `scripts/gate_local.sh` sets `AGENTS_MEMORY_REQUIRE_DB=1` for its DB steps, so any DB skip fails the gate."
- Test: Create `tests/test_require_db_hook.py`.

**Interfaces:**
- Consumes: `_TEST_QA_DSN` in the root `conftest.py:25`.
- Produces:
  - env `AGENTS_MEMORY_REQUIRE_DB` (`"1"` enables it)
  - `_DB_SKIP_RE = re.compile(r"QA (database|target)|AGENTS_MEMORY_TEST_QA_DSN")`
  - summary line `agents_memory: {n} DB-backed test(s) skipped (set AGENTS_MEMORY_TEST_QA_DSN)`, printed when n > 0
  - exit status 1 on any DB skip under REQUIRE_DB, and `pytest.UsageError` (exit 4) when REQUIRE_DB is set without the QA DSN
  - the platform DB command `pytest -q -m "not e2e and not ragflow" tests extensions/custom_services/langchain_agent extensions/testing` (P1-2b runs it as the `platform-db` step)

- [x] **Step 1: Write the failing test.** Create `tests/test_require_db_hook.py`:
```python
pytest_plugins = ["pytester"]
ROOT = Path(__file__).resolve().parents[1]
DEAD_QA = "postgresql://am_app:x@127.0.0.1:1/agents_memory_qa"  # valid shape, never connected
GATED = (
    "import pytest\n"
    '@pytest.mark.skip(reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)")\n'
    "def test_db(): pass\n"
    "def test_plain(): pass\n"
)


@pytest.fixture
def run(pytester, monkeypatch):
    pytester.makeconftest((ROOT / "conftest.py").read_text())
    pytester.makepyfile(test_gated=GATED)
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    for name in [n for n in os.environ if n.startswith("AGENTS_MEMORY_")]:
        monkeypatch.delenv(name)

    def _run(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return pytester.runpytest_subprocess("-p", "no:cacheprovider", "-q")

    return _run


def test_db_skip_is_reported(run):
    result = run(AGENTS_MEMORY_TEST_QA_DSN=DEAD_QA)
    assert result.ret == 0
    result.stdout.fnmatch_lines(
        ["agents_memory: 1 DB-backed test(s) skipped (set AGENTS_MEMORY_TEST_QA_DSN)"]
    )


def test_require_db_fails_session_on_db_skip(run):
    result = run(AGENTS_MEMORY_TEST_QA_DSN=DEAD_QA, AGENTS_MEMORY_REQUIRE_DB="1")
    assert result.ret == 1
    result.stdout.fnmatch_lines(["*AGENTS_MEMORY_REQUIRE_DB=1*"])


def test_require_db_without_qa_dsn_is_usage_error(run):
    assert run(AGENTS_MEMORY_REQUIRE_DB="1").ret == 4
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q tests/test_require_db_hook.py` should give 3 failed: the summary line is missing, and the exit codes are 0 and 0.
- [x] **Step 3: Implement.** In the root `conftest.py`:
  - `pytest_configure(config)` raises `pytest.UsageError("AGENTS_MEMORY_REQUIRE_DB=1 needs AGENTS_MEMORY_TEST_QA_DSN")` when the env value is `"1"` and `_TEST_QA_DSN` is empty.
  - `pytest_runtest_logreport(report)` appends `report.nodeid` when `report.skipped and _DB_SKIP_RE.search(str(report.longrepr))`.
  - `pytest_sessionfinish(session)` sets `session.exitstatus = pytest.ExitCode.TESTS_FAILED` under REQUIRE_DB when `_db_skips` is non-empty.
  - `pytest_terminal_summary(terminalreporter)` writes the summary line when n > 0, and under REQUIRE_DB also `AGENTS_MEMORY_REQUIRE_DB=1: failing the session`.

  Normalize the write-through reason. Make the script and doc edits listed above.
- [x] **Step 4: Run to verify it passes.**
  - `$PY -m pytest -p no:cacheprovider -q tests/test_require_db_hook.py` should report 3 passed.
  - `env -u AGENTS_MEMORY_TEST_QA_DSN $PY -m pytest -q extensions/memory` should exit 0 and print `agents_memory: <n> DB-backed test(s) skipped ...`.
  - Run the widened credential command under LOCAL-GATE. Fix each failure whose assertion presumes an unset DSN with `monkeypatch.delenv(...)` or `monkeypatch.setattr(<module>.resolve_dsn, ...)` inside that test, never with a skip. Run again until exit 0.
- [x] **Step 5: Live check.**
  - Run LOCAL-GATE. Every pytest command exits 0, and none prints the DB-skip line.
  - `env -u AGENTS_MEMORY_MIGRATE_DSN $PY -m pytest -q extensions/memory/test_migration_0009.py` exits 1 and prints the REQUIRE_DB line.
- [x] **Step 6: Commit.** `git add conftest.py extensions/memory/test_ragflow_write_through.py scripts/ci/run_memory_gates.sh docs/architecture/testing-and-development.md tests/test_require_db_hook.py`, plus any test file monkeypatched in Step 4. Commit with `test: fail any DB-gated skip under AGENTS_MEMORY_REQUIRE_DB; report DB skips in every run`.

### Task P1-2b: One local gate command replaces CI

**Findings:** none (owner decision 4)   **Depends on:** P1-2

**Files:**
- Create: `scripts/gate_local.sh` (about 130 lines, `set -uo pipefail`, no new dependency). It derives `repo_root` from its own path, the same way `scripts/ci/run_memory_gates.sh` does, and runs these steps in order. Every step runs even after an earlier one fails, and each step's output goes to `$TMPDIR/gate_local.<short-sha>/<step>.log`:
  - `ruff`: `$PY -m ruff check .`
  - `secrets`: `$PY scripts/security/scan_secrets.py --tracked --fail-on-defaults`
  - `collect`: `$PY -m pytest -p no:cacheprovider --collect-only -q`
  - `unit`: `env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_DSN -u AGENTS_MEMORY_MIGRATE_DSN -u AGENTS_MEMORY_REQUIRE_DB $PY -m pytest -p no:cacheprovider -q -m "not e2e and not ragflow" --cov=extensions --cov-report=term --cov-fail-under=$COV_FLOOR`, with `COV_FLOOR=${COV_FLOOR:-46}` (the value from `ci.yml` at 0e8de3a; P1-5 re-ratchets it here)
  - `memory-gates`: `bash scripts/ci/run_memory_gates.sh`
  - `platform-db`: `$PY -m pytest -p no:cacheprovider -q -m "not e2e and not ragflow" tests extensions/custom_services/langchain_agent extensions/testing` (the P1-2 command)
  - `e2e`: `$PY -m pytest -p no:cacheprovider -q -m e2e`
  - `js`: `node --input-type=module --check < "$f"` for every `find extensions/memory/web -name '*.js'`. Plain `node --check file.js` is not used: under Node 22+ module detection it exits 0 on a broken ES module (measured on Node 25.6).
  - `image`: `git clone --depth 1 "file://$repo_root"` into a `mktemp -d` dir; there, with dummy env (`A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_FLEET_PG_PASSWORD`, `AM_POSTGRES_PASSWORD`, `AM_APP_PASSWORD`, `AM_MIGRATE_PASSWORD`, all `gate-dummy-*`), run `docker compose -f docker-compose.platform.yml config --quiet`, `docker compose -f docker-compose.test.yml config --quiet`, `docker build -f Dockerfile.platform -t agents-memory-platform:gate .`, `docker run --rm --entrypoint ls agents-memory-platform:gate /app/ragflow/web/dist/index.html` and `docker compose -f docker-compose.test.yml build`.
- DB handling for the three DB steps (`memory-gates`, `platform-db`, `e2e`), which run with `AGENTS_MEMORY_REQUIRE_DB=1`:
  - If `AGENTS_MEMORY_TEST_QA_DSN` is set, use the caller's exported env (`SUPERUSER_DSN`, `AGENTS_MEMORY_MIGRATE_DSN`, `AGENTS_MEMORY_DSN`, `AM_MIGRATE_PW`, `AM_APP_PW`, `PGHOST`, `PGPORT`; `run_memory_gates.sh` already fails fast on any missing one).
  - Otherwise start a throwaway Apple Container Postgres: `C=${C:-$HOME/.codex/apple-container/Payload/bin/container}`, then `$C system start` and `$C run -d --name am-gate-pg-$$ -e POSTGRES_USER=gate_su -e POSTGRES_PASSWORD=gate_su_pw -e POSTGRES_DB=agents_memory_qa -p 127.0.0.1:${GATE_PG_PORT:-55433}:5432 postgres:16`. Wait at most 60 s for `pg_isready`, export the throwaway LOCAL-GATE values (`am_migrate`/`am_app` with `gate_am_migrate_pw`/`gate_am_app_pw`), and register `trap '$C stop am-gate-pg-$$; $C rm am-gate-pg-$$' EXIT`, so no container outlives the run.
  - If neither the DSN nor the container binary nor `psql` is available, the three DB steps are `FAIL` with detail `no QA Postgres (set AGENTS_MEMORY_TEST_QA_DSN or install Apple Container + psql; or pass --no-db)`.
- Create: `tests/test_gate_local.py`.
- Modify: `CONTRIBUTING.md:41-54`. "Before you push" becomes: `bash scripts/gate_local.sh --fast` while iterating, and the full `bash scripts/gate_local.sh` before a phase PR merges or a tag is cut. List the prerequisites: `.venv` with `.[dev]`, `psql`, Apple Container (or exported `AGENTS_MEMORY_TEST_QA_DSN` plus the provisioning env), Node 20+, Docker for the image step. Keep the manual LOCAL-GATE block from this file's header under a "What the gate runs" heading.

**Interfaces:**
- Consumes: `scripts/ci/run_memory_gates.sh` and its env (P1-2 added `AGENTS_MEMORY_REQUIRE_DB=1`), the P1-2 platform DB command, the `AGENTS_MEMORY_REQUIRE_DB` hook, `scripts/security/scan_secrets.py`.
- Produces:
  - CLI `bash scripts/gate_local.sh [--fast] [--no-db] [--only STEP]`. `--fast` skips `image`; `--no-db` skips the three DB steps; `--only STEP` runs one step (STEP is one of `ruff secrets collect unit memory-gates platform-db e2e js image`). Env: `PY` (default `$repo_root/.venv/bin/python`), `COV_FLOOR`, `C`, `GATE_PG_PORT`.
  - Exit status: `0` when every step is `PASS` or `SKIP`; `1` when any step is `FAIL`; `2` on a usage error, printing `usage: scripts/gate_local.sh [--fast] [--no-db] [--only STEP]` to stderr.
  - The summary block, the last lines of stdout, which every release changelog pastes verbatim:
```
== gate_local summary ==
commit: <git rev-parse HEAD, or none> dirty=<yes|no>
mode: <full | fast | no-db | fast,no-db | only:STEP>
ruff: PASS
secrets: PASS
collect: PASS
unit: PASS <last line of the pytest log>
memory-gates: PASS <last line of the pytest log>
platform-db: PASS <last line of the pytest log>
e2e: PASS <last line of the pytest log>
js: PASS <n> files
image: SKIP --fast
result: PASS
logs: <log dir>
== end gate_local summary ==
```
  Each step line is `<step>: PASS|FAIL|SKIP [detail]`; a step not run (`--fast`, `--no-db`, `--only`) prints `SKIP` with the flag as detail. Release evidence requires `mode: full`, `dirty=no`, `result: PASS` and `commit` equal to the tagged sha.
  - Later tasks that add a DB-backed suite put it under a testpaths root (`tests/`, `extensions/memory`, `extensions/auth`, the platform package, `extensions/testing`), so the `memory-gates` or `platform-db` step picks it up with no gate edit.

- [x] **Step 1: Write the failing test.** Create `tests/test_gate_local.py`:
```python
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "gate_local.sh"
END = "== end gate_local summary =="


def _gate(root, *args):
    return subprocess.run(
        ["bash", str(root / "scripts" / "gate_local.sh"), *args],
        capture_output=True,
        text=True,
        cwd=root,
        timeout=120,
    )


def test_unknown_flag_is_usage_error():
    r = _gate(ROOT, "--bogus")
    assert r.returncode == 2
    assert "usage: scripts/gate_local.sh [--fast] [--no-db] [--only STEP]" in r.stderr


def test_js_step_fails_on_broken_es_module(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "gate_local.sh")
    web = tmp_path / "extensions" / "memory" / "web"
    web.mkdir(parents=True)
    (web / "ok.js").write_text('import { a } from "./b.js";\nexport const c = a;\n')
    (web / "bad.js").write_text("export const a = ;\n")
    r = _gate(tmp_path, "--only", "js")
    assert r.returncode == 1
    assert "js: FAIL" in r.stdout and "result: FAIL" in r.stdout
    assert "mode: only:js" in r.stdout and "commit: none" in r.stdout
    assert r.stdout.rstrip().endswith(END)


def test_js_step_passes_on_the_workbench_and_skips_the_rest():
    r = _gate(ROOT, "--only", "js")
    assert r.returncode == 0, r.stdout
    assert "js: PASS" in r.stdout and "result: PASS" in r.stdout
    assert "image: SKIP" in r.stdout and "memory-gates: SKIP" in r.stdout
    assert r.stdout.rstrip().endswith(END)
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q tests/test_gate_local.py` gives 3 failed: the script does not exist, so bash exits 127.
- [x] **Step 3: Implement.** Write `scripts/gate_local.sh` as above: a `run <step> <cmd...>` helper that tees to the step log and records `PASS`/`FAIL` plus the log's last line, flag parsing that exits 2 on anything else, the DB start/trap block, and the summary printer. Then edit `CONTRIBUTING.md`.
- [x] **Step 4: Run to verify it passes.** The Step 2 command reports 3 passed. `bash -n scripts/gate_local.sh` exits 0. `.venv/bin/ruff check .` is clean.
- [x] **Step 5: Live check.**
  - `bash scripts/gate_local.sh --fast; echo $?` prints `0`. The summary shows `ruff`, `secrets`, `collect`, `unit`, `memory-gates`, `platform-db`, `e2e` and `js` as `PASS`, `image: SKIP --fast`, and no `DB-backed test(s) skipped` line in the `memory-gates` or `platform-db` log.
  - `$C ls -a | grep -c am-gate-pg` prints `0` after the run.
  - `bash scripts/gate_local.sh --fast --no-db; echo $?` prints `0`, with the three DB steps `SKIP --no-db`.
  - Red demo: append `import os` to the end of `extensions/memory/web_api.py`, run `bash scripts/gate_local.sh --only ruff; echo $?`, and see `ruff: FAIL` and `1`. Revert the line.
  - Run the full gate once and record the result: `image` is expected to `FAIL` with `"/ragflow/web/dist": not found` until P1-4 lands (TEST-10); every other step passes.
- [x] **Step 6: Commit.** `git add scripts/gate_local.sh tests/test_gate_local.py CONTRIBUTING.md && git commit -m "build: scripts/gate_local.sh is the local release gate (owner decision 4)"`.

### Task P1-3: Tests for the shipped collaboration features

**Findings:** PROJ-04, TEST-03, FEAT-04 (a, b)   **Depends on:** P1-2

**Files:**
- Create: `extensions/memory/_server_test_support.py`. Move from `test_server.py`: `TENANT`/`USER` (:60-61), `_FakeRepo` (:73), `_tool_names` (:81), `_new_investigation_id`/`_is_error` (:221-231), `_seed_team`, `_seed_membership`, `_seed_team_key`, `_remove_membership`, `_new_team_tenant` (:1052-1107), `_seed_two_member_team` (:1169), and `_REMOVED_MEMBER_INV`/`_removed_member_call` (:1293-1347, with the 4 entries P0-1 added). Add `requires_db` (re-exported from `_repo_test_support`), `_tool_fns(mcp)` and `_StubIndex`.
- Modify: `extensions/memory/conftest.py`. Add the `api_key`, `revoked_key` and `tools` fixtures (moved from `test_server.py:179-219`). Delete the duplicate `engine`/`conn`/`repo` fixtures at `test_server.py:151-177`; their bodies are identical to `conftest.py:42-71`.
- Create, by pure move (sections named by their first and last test; 0e8de3a lines):
  - `extensions/memory/test_server_investigation_tools.py`: `test_start_investigation_happy_path` .. `test_list_investigations_happy_path` (:270-541)
  - `extensions/memory/test_server_memory_tools.py`: `test_remember_recall_forget_happy_path` .. `test_list_investigations_blank_namespace_is_validation_error` (:543-843), plus `test_remember_strips_reserved_tag_keys` (:1438-1463)
  - `extensions/memory/test_server_teams.py`: `test_resolver_team_key_with_membership_resolves` .. `test_team_key_never_leaks_personal_memory` (:1109-1291), `test_forget_owner_override_via_mcp_surfaces_and_audits`, `test_forget_non_owner_teammate_is_not_found` (:1370-1436), and the `list_my_teams` tests (:1475-1538)
  - `extensions/memory/test_server_membership_gate.py`: `test_removed_member_not_found_envelope_on_every_tool` (:1349-1364) plus the new gate
  - `extensions/memory/test_server_dsn_down.py`: `dead_tools` .. `test_dsn_down_missing_key_still_unauthorized_no_db_call` (:1559-1646)
- Keep in `extensions/memory/test_server.py`: the ordering and description tests, the prompt-template round trip, auth-fail, bad-args, cross-user, `test_ns_scope_derives_shared_flag_from_identity` and exit disposal (about 450 lines).
- Create: `extensions/memory/test_annotations.py`, `extensions/memory/test_server_annotations.py`, `extensions/memory/test_migration_0010.py`, `extensions/memory/test_server_workspaces.py`.
- Modify: `docs/changelogs/2026-11-13-workspaces-and-annotations.md:26`. Append "Tests added (rescue P1-3): `test_annotations.py`, `test_server_annotations.py`, `test_migration_0010.py`, `test_server_workspaces.py`, `test_server_membership_gate.py`."

**Interfaces:**
- Consumes:
  - `KeyResolver(repo).resolve_workspace(identity, workspace_id) -> Identity` (`server.py:204`)
  - `annotations.create_annotation(conn, identity, *, dataset_id, document_id, quote=None, body=None, locator=None, visibility=None)`
  - `annotations.list_annotations(conn, identity, *, dataset_id, document_id, limit=100)`
  - `annotations.delete_annotation(conn, identity, *, annotation_id)`
  - the MCP tool `list_accessible_workspaces(api_key) -> {"current_workspace_id", "workspaces": [{"workspace_id", "name", "kind", "role", "dataset_id"}]}`
  - `_corpus_bound_dataset`, which calls `index.ensure_dataset(identity.tenant)` (`server.py:439`)
- Produces:
  - `_server_test_support` helpers: `_seed_team(conn, tenant, display_name="Team Test")`, `_seed_membership(conn, tenant, user, role="member")`, `_seed_team_key(conn, tenant, user) -> str`, `_remove_membership(conn, tenant, user)`, `_new_team_tenant() -> str`, `_seed_two_member_team(conn)`, `_is_error(result, code=None) -> bool`, `_removed_member_call(tools, name, key) -> dict`, `_tool_fns(mcp) -> dict[str, Callable]`
  - `_StubIndex(datasets: dict[str, str])`, a RAGFlow stand-in only (`is_noop = False`, `ensure_dataset`/`find_dataset = datasets.get`); repo and membership stay on real Postgres
  - conftest fixtures `api_key`, `revoked_key`, `tools`
  - P2-1 and P3-4/P3-5 edit these test modules

- [x] **Step 1: Write the failing test.** Snapshot first: `$PY -m pytest --collect-only -q extensions/memory | sed 's/^[^:]*:://' | sort > /tmp/p13-before.txt`. Then write the new tests:
```python
# test_server_membership_gate.py
_WORKSPACE_AWARE = [
    n
    for n, fn in _tool_fns(build_server(repo=_FakeRepo())).items()
    if "workspace_id" in inspect.signature(fn).parameters
]


def test_workspace_aware_set_is_tool_order_minus_discovery():  # no DB
    assert set(TOOL_ORDER) - set(_WORKSPACE_AWARE) == {
        "list_my_teams",
        "list_accessible_workspaces",
    }
    assert len(_WORKSPACE_AWARE) == 27


@pytest.mark.parametrize("tool_name", _WORKSPACE_AWARE)
@requires_db
def test_removed_member_personal_key_cannot_select_team(tools, conn, tool_name):
    team, member = _new_team_tenant(), f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    personal_key = _seed_team_key(conn, member, member)
    _remove_membership(conn, team, member)
    selected = {n: functools.partial(fn, workspace_id=team) for n, fn in tools.items()}
    res = _removed_member_call(selected, tool_name, personal_key)
    assert res["error"] == {
        **res["error"],
        "code": "NOT_FOUND",
        "message": "no memory scope for this identity",
    }


# test_annotations.py: owner u_ann_o, author u_ann_a, peer u_ann_p in one fresh team
@requires_db
def test_team_annotation_defaults_to_team_and_peer_sees_it(conn):
    ...
    # saved["visibility"] == "team"; peer list ids == [saved["annotation_id"]]


# test_private_team_annotation_visible_only_to_author   peer list == [], author list has 1 row
# test_non_author_delete_is_not_found_and_row_survives  exc.value.code is MemoryErrorCode.NOT_FOUND
# test_owner_cannot_delete_member_annotation            Identity(team, "u_ann_o") -> NOT_FOUND (P3-5 flips this)
# test_author_delete_then_repeat_is_not_found           == {"annotation_id": id, "deleted": True}, then NOT_FOUND
# test_other_team_never_sees_annotation                 same dataset and document under a second team -> []
# test_list_is_scoped_to_dataset_id                     dataset_id="ds-other" -> []
def test_personal_scope_rejects_team_visibility():  # no DB, conn=None
    with pytest.raises(MemoryError) as exc:
        annotations.create_annotation(
            None,
            Identity("u_solo", "u_solo"),
            dataset_id="ds",
            document_id="doc-1",
            body="b",
            visibility="team",
        )
    assert exc.value.code is MemoryErrorCode.VALIDATION_ERROR


# test_delete_rejects_non_uuid ("not-a-uuid" -> VALIDATION_ERROR); test_empty_quote_and_body_rejected


# test_server_annotations.py: build_server(repo=repo, index=_StubIndex({TEAM: "ds-team"}))
@requires_db
def test_foreign_dataset_id_is_not_found_and_writes_nothing(conn, repo):
    ...
    # error code NOT_FOUND; error.details.dataset_id == "ds-foreign"; 0 rows for tenant TEAM


# test_personal_key_selects_member_team_for_annotation  workspace_id=TEAM -> visibility "team", dataset "ds-team"
# test_personal_key_cannot_select_foreign_team          create/list/delete with workspace_id=OTHER -> NOT_FOUND each
# test_mcp_list_hides_peer_private


# test_migration_0010.py: local migrate_engine/migrate_conn fixtures (pattern of test_migration_0009.py:51-67)
@requires_db
def test_0010_rejects_team_visibility_outside_team_tenant(conn):
    with pytest.raises(sa.exc.IntegrityError) as exc:
        _insert(conn, tenant="u_solo", visibility="team")  # wraps conn.begin_nested()
    assert exc.value.orig.sqlstate == "23514"


# also 23514 for: visibility="public"; quote=None with body="   "; document_id="x" * 257
# test_migration_0010_is_idempotent(migrate_conn): execute the file text twice, no error


# test_server_workspaces.py
def test_blank_or_current_workspace_returns_same_identity():  # no DB
    me, resolver = Identity("u_ws", "u_ws"), KeyResolver(None)
    assert resolver.resolve_workspace(me, None) is me
    assert (
        resolver.resolve_workspace(me, "  ") is me and resolver.resolve_workspace(me, "u_ws") is me
    )


@pytest.mark.parametrize("target", ["team_other", "u_ws"])
def test_team_key_cannot_leave_its_team(target):  # no DB
    with pytest.raises(MemoryError) as exc:
        KeyResolver(None).resolve_workspace(Identity("team_a", "u_ws"), target)
    assert exc.value.code is MemoryErrorCode.NOT_FOUND


# DB: test_personal_key_selects_member_team (f" {team} " -> Identity(team, user)),
#     test_personal_key_non_member_team_is_not_found, test_personal_key_removed_member_team_is_not_found,
#     test_selected_team_write_is_visible_to_teammate (remember with workspace_id=team; teammate team key recall finds it),
#     test_list_accessible_workspaces_personal_key == {"current_workspace_id": user, "workspaces": [
#       {"workspace_id": user, "name": "Personal", "kind": "personal", "role": "owner", "dataset_id": None},
#       {"workspace_id": team_a, "name": "Team Test", "kind": "team", "role": "owner", "dataset_id": "ds-a"}]},
#     test_list_accessible_workspaces_team_key_sees_only_its_team, test_outsider_sees_only_personal
```
- [x] **Step 2: Run it to verify it fails.** These tests pin today's behavior, so prove each new gate can fail with a mutation, then revert it:
  - Comment out `self._assert_membership(selected)` in `server.py` `resolve_workspace`. Under LOCAL-GATE, `-k removed_member_personal_key` gives 27 failed.
  - Change `annotations.py:268` to `AND (visibility IN ('team','private') OR ...)`. Then `-k "private_team_annotation or hides_peer_private"` gives 2 failed.
  - Swap the checks at `server.py:214-217` so `requested == identity.user` runs first. Then `test_team_key_cannot_leave_its_team[u_ws]` fails with no DB.
- [x] **Step 3: Implement.** Make the pure move with no logic edits; only imports change. If a new test exposes a real defect, such as a missing `GRANT` on `document_annotations`, fix it in a new forward migration, never by editing 0010. Then append to the changelog.
- [x] **Step 4: Run to verify it passes.**
  - `$PY -m pytest --collect-only -q extensions/memory | sed 's/^[^:]*:://' | sort > /tmp/p13-after.txt; comm -23 /tmp/p13-before.txt /tmp/p13-after.txt` should print nothing: no node was lost.
  - `wc -l extensions/memory/test_server*.py extensions/memory/_server_test_support.py` should be at most 500 for each file.
  - `env -u AGENTS_MEMORY_TEST_QA_DSN $PY -m pytest -q extensions/memory` should report 0 failed.
- [x] **Step 5: Live check.** Run LOCAL-GATE. `bash scripts/ci/run_memory_gates.sh` should exit 0 with 0 DB skips. It should include 27 passed `test_removed_member_personal_key_cannot_select_team[...]`, and every `test_annotations*`, `test_server_annotations*`, `test_migration_0010*` and `test_server_workspaces*` test should pass.
- [x] **Step 6: Commit.** `git add extensions/memory/ docs/changelogs/2026-11-13-workspaces-and-annotations.md` and commit with `test(memory): split test_server.py under 500 lines; cover workspace selection, annotations and 0010 on Postgres`.

### Task P1-4: Build the shipped platform image in the local gate

**Findings:** TEST-10   **Depends on:** P0-6

**Files:**
- Modify: `Dockerfile.platform:1-6`. Prepend the `web` stage below. Replace `COPY ragflow/web/dist ./ragflow/web/dist` with `COPY --from=web /src/ragflow/web/dist ./ragflow/web/dist`.
- Modify: `.dockerignore`. Replace :14-22 with the block below and delete the trailing duplicate re-includes at :33-37, which would ship a stale local dist.
- Modify: `tests/test_platform_deploy.py:98-104`. That test pins `!ragflow/web/dist/**` (deviation 2), so it now asserts the new rules instead.
- Modify: `docs/usage/platform-deployment.md:9-24`. Drop the Node prerequisite and the `cd ragflow/web && npm ci && npm run build` lines. Add: "`platform_deploy.py up` builds the RAGFlow UI inside the image; on a mirrored network pass `--build-arg NPM_REGISTRY=<mirror>`." Rewrite :24-25 ("The build places ...") to say the image builds dist itself.

**Interfaces:**
- Consumes: `ragflow/web/{package.json,package-lock.json,.npmrc}`, and `ragflow/docs/references/http_api_reference.md`, which `@parent` imports at `ragflow/web/vite.config.ts:183` and `api-content.tsx:21`.
- Produces: image stage `web` with `ARG NPM_REGISTRY=https://registry.npmjs.org`.

```dockerfile
FROM node:20-bookworm-slim AS web
ARG NPM_REGISTRY=https://registry.npmjs.org
WORKDIR /src/ragflow/web
COPY ragflow/web/package.json ragflow/web/package-lock.json ragflow/web/.npmrc ./
RUN NODE_OPTIONS=--max-old-space-size=5120 npm ci --registry="$NPM_REGISTRY"
COPY ragflow/web/ ./
COPY ragflow/docs/ /src/ragflow/docs/
RUN NODE_OPTIONS=--max-old-space-size=5120 VITE_BUILD_SOURCEMAP=false VITE_MINIFY=esbuild npm run build
```
```
ragflow
!ragflow/
ragflow/*
!ragflow/LICENSE
!ragflow/docs/
!ragflow/web/
ragflow/web/node_modules
ragflow/web/dist
```

- [x] **Step 1: Write the failing test.** Replace the assertion in `tests/test_platform_deploy.py`:
```python
def test_platform_docker_context_ships_web_sources_not_build_output():
    rules = (platform_deploy.ROOT / ".dockerignore").read_text().splitlines()
    assert {
        "!ragflow/LICENSE",
        "!ragflow/web/",
        "!ragflow/docs/",
        "ragflow/web/node_modules",
        "ragflow/web/dist",
    } <= set(rules)
    assert not [r for r in rules if r.startswith("!ragflow/web/dist")]
    assert (
        "COPY --from=web /src/ragflow/web/dist ./ragflow/web/dist"
        in (platform_deploy.ROOT / "Dockerfile.platform").read_text()
    )
```
  The gate `image` step is the second test (`bash scripts/gate_local.sh --only image`), equivalent to: `git clone --depth 1 "file://$WT" /tmp/am-clean && cd /tmp/am-clean && docker build -f Dockerfile.platform .`.
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -q tests/test_platform_deploy.py -k web_sources` should fail on the `!ragflow/web/` assertion. The clean-clone build should fail with `"/ragflow/web/dist": not found`, because dist is ignored by `ragflow/web/.gitignore:8`.
- [x] **Step 3: Implement.** Make the edits above. `ragflow/` is not modified, so there is no UPSTREAM.md entry.
- [x] **Step 4: Run to verify it passes.** The pytest command reports 1 passed. In `/tmp/am-clean`, `docker build -f Dockerfile.platform -t am-platform:ci .` succeeds (or `$C build ...`). `docker run --rm --entrypoint ls am-platform:ci /app/ragflow/web/dist/index.html` prints the path.
- [x] **Step 5: Live check.**
  - Run `python scripts/platform_deploy.py up`. `curl -fsS -o /dev/null -w '%{http_code} %{content_type}\n' http://127.0.0.1:18081/` should print `200 text/html...`. Then run `python scripts/platform_deploy.py down`.
  - `bash scripts/gate_local.sh --only image; echo $?` prints `image: PASS` and `0`.
- [x] **Step 6: Commit.** `git add Dockerfile.platform .dockerignore tests/test_platform_deploy.py docs/usage/platform-deployment.md` and commit with `build(platform): build the RAGFlow web UI inside Dockerfile.platform; the gate builds the image`.

### Task P1-5: Delete dead hardening code and translate platform error text

**Findings:** CODE-06   **Depends on:** P0-7

**Files:**
- Modify: `extensions/custom_services/langchain_agent/error_handlers.py` (426 lines):
  - :1-20 English docstring
  - delete `SUPABASE_*` and every `RAGFLOW_*` member (:46-55) and their status rows (:95-102); no code raises them
  - delete both lazy-import branches (:198-279). `RagflowMCPError` is converted to `AgentUnavailable` before it reaches the app.
  - :307 `"请求参数验证失败"` becomes `"Request validation failed"`; :316 `"内部服务器错误"` becomes `"Internal server error"`
  - remaining Chinese comments become English
  - delete the demo `main()` (:376-426)
- Modify: `extensions/custom_services/langchain_agent/app.py`. Delete the NOTE comment about the absent lazy imports in `_wire_hardening` (`app.py:638-645` at 0e8de3a).
- Delete:
  - `extensions/custom_services/langchain_agent/unified_cache.py` (763 lines, no product importer)
  - `tests/test_cache_correctness.py`, `tests/test_cache_reliability.py`
  - `extensions/testing/test_vector_benchmark.py`, which only exercises unified_cache
  - `tests/test_cache_config.py`, after moving its two rate-limit tests (:84-110) into `tests/test_rate_limit.py`
- Modify: `extensions/custom_services/langchain_agent/__init__.py:1-6` (docstring: error_handlers, tracing, rate_limit) and `extensions/custom_services/langchain_agent/README.md:22` (delete the row).
- Modify: `pyproject.toml:14-20` (drop the redis comment) and `:63` (drop `"redis"`). Then run `uv lock`, and expect the `redis` `extra == 'dev'` entry to leave `uv.lock`.
- Modify: `scripts/gate_local.sh` (the `COV_FLOOR` default). Set it to floor(measured TOTAL) minus 2, with a one-line comment giving the measured value and date.
- Modify docs:
  - `docs/architecture/agent-services.md:5-101`: delete the unified_cache section and describe error_handlers as it now is
  - `docs/architecture/orchestrator.md:129,158`
  - `docs/architecture/testing-and-development.md:14,21-22,108-122`
  - `docs/architecture/component-status.md:55`: the row says error handlers, tracing and rate limit are wired, and unified_cache was deleted 2026-11-xx
  - `docs/issues/2026-09-29-hardening-module-facade-gaps.md:3`: status `RESOLVED (rescue P1-5)`. Note that the 2026-10-03 resolution left the dead mappings (CODE-06).
  - `docs/issues/README.md`: update that row
- Test: Modify `tests/test_error_envelope.py`. Rewrite the module docstring (:1-20) and replace `test_no_module_not_found_error_escapes` (:69-78).

**Interfaces:**
- Consumes: `app.create_app()`, `app.state.wired_hardening`, `error_handlers.add_error_handlers(app, debug=False)`.
- Produces: the same envelope `{"error": {code, message, details, timestamp, request_id}}` and `ErrorCode` minus the dead members. P4-2 replaces the envelope.

- [x] **Step 1: Write the failing test.** In `tests/test_error_envelope.py`:
```python
def test_unexpected_error_is_english_and_logs_no_import_warning(caplog):
    client = TestClient(_build_app(), raise_server_exceptions=False)
    with caplog.at_level(logging.WARNING):
        response = client.get("/_test_boom")
    assert response.status_code == 500
    assert response.json()["error"]["message"] == "Internal server error"
    assert not [r for r in caplog.records if "not importable" in r.getMessage()]


def test_error_handlers_source_has_no_cjk_text_and_no_dead_codes():
    assert not re.search(r"[一-鿿]", Path(error_handlers.__file__).read_text())
    assert not [
        c.name for c in error_handlers.ErrorCode if c.name.startswith(("SUPABASE_", "RAGFLOW_"))
    ]


def test_unified_cache_is_deleted_and_hardening_is_wired():
    assert (
        importlib.util.find_spec("extensions.custom_services.langchain_agent.unified_cache") is None
    )
    assert create_app().state.wired_hardening == ["tracing", "rate_limit", "error_handlers"]
```
- [x] **Step 2: Run it to verify it fails.** `$PY -m pytest -p no:cacheprovider -q tests/test_error_envelope.py` should give 3 failed: `'内部服务器错误' != 'Internal server error'`, a CJK match, and `find_spec` not None.
- [x] **Step 3: Implement.** First run `git grep -n -E "unified_cache|SUPABASE_|RAGFLOW_(ERROR|TIMEOUT|TRANSPORT_ERROR|TOOL_ERROR)|import redis" -- extensions tests scripts`. Expect only the files listed above. Then make the deletions and edits, and move the two rate-limit tests unchanged.
- [x] **Step 4: Run to verify it passes.**
  - `$PY -m pytest -p no:cacheprovider -q tests/test_error_envelope.py tests/test_rate_limit.py tests/test_auth_app.py` should report all passed.
  - Run `COV_FLOOR=0 bash scripts/gate_local.sh --only unit`. Record `TOTAL` from the unit log (about 57% expected), set the `COV_FLOOR` default to floor(TOTAL) minus 2, and rerun `bash scripts/gate_local.sh --only unit` until `unit: PASS`.
- [x] **Step 5: Live check.** Start the platform with `bash scripts/start_all.sh`. `curl -s -D- -o /dev/null http://127.0.0.1:8009/health` should show `200` and an `x-request-id` header. `grep -c "not importable" <agent log path printed by start_all.sh>` should print `0`. Then run `bash scripts/stop_all.sh`.
- [x] **Step 6: Commit.** `git add -A extensions/custom_services/langchain_agent tests/test_error_envelope.py tests/test_rate_limit.py tests/test_cache_config.py tests/test_cache_correctness.py tests/test_cache_reliability.py extensions/testing/test_vector_benchmark.py pyproject.toml uv.lock scripts/gate_local.sh docs/architecture docs/issues` and commit with `refactor(agent): delete dead error mappings and unwired unified_cache; English error text; re-ratchet coverage`.

### Task P1-6: Honest status docs, release gate record, CI retired

**Findings:** PROJ-02, TEST-01, CODE-11, PROJ-09, PROJ-10   **Depends on:** P1-1, P1-2, P1-3, P1-4, P1-5

**Files:**
- Delete: `.github/workflows/ci.yml` and `.github/workflows/README.md` (owner decision 4; no hosted CI, no branch protection).
- Modify: `CLAUDE.md:97-121`. Delete the "verbatim" toml block and the "memory wedge is **not** in testpaths ... 572 passed" paragraph. Replace them with: "Test config: `pyproject.toml` `[tool.pytest.ini_options]`. Test roots and the gate: `bash scripts/gate_local.sh` ([testing-and-development](docs/architecture/testing-and-development.md#local-gate)). Current counts: the gate summary in the newest release changelog." Also add under Common commands: `bash scripts/gate_local.sh                    # the release gate: ruff, unit, real-Postgres gates, JS, image (--fast skips image, --no-db skips DB)`.
- Modify: `AGENTS.md`. Add the same one-line pointer and the same `bash scripts/gate_local.sh` line under its common commands. It has no copied testpaths block at 0e8de3a; keep the twin files in sync.
- Modify: `docs/architecture/testing-and-development.md`. Add a "Test roots" section. In testpaths: `tests/`, `tests/extensions`, `tests/security`, `extensions/memory`, `extensions/auth`, `extensions/custom_services/langchain_agent`, `extensions/testing`. Run explicitly: `extensions/claude-code-skills/memory`. Note that DB-backed tests need `AGENTS_MEMORY_TEST_QA_DSN`, and that the gate fails on any DB skip (P1-2). Add a "Local gate" section (anchor `#local-gate`) documenting `scripts/gate_local.sh`: the steps in order, `--fast`, `--no-db`, `--only STEP`, `COV_FLOOR`, `C`, `GATE_PG_PORT`, the external-DSN path, prerequisites (`.venv`, `psql`, Apple Container, Node 20+, Docker), exit codes 0/1/2, the summary block, and that release evidence needs `mode: full`, `dirty=no`, `result: PASS`.
- Modify: `docs/HANDOFF.md:8-60`. Remove "Suites **860 passed, 4 skipped**" (:29-31) and the "Nothing — every planned arc is COMPLETE" claim. Write four sections:
  - "What we are finishing": the rescue plan, linking `docs/plans/2026-11-19-release-rescue/` and the review README.
  - "Open gate": the 0.1.2 release gate.
  - "Next action": the first unchecked task in Phase 2.
  - "Done means": reproductions 1-4 fail live, the full local gate is green, and the gate record is complete.
- Modify: `docs/architecture/component-status.md:56,65,72`. Replace the dated "860/572/313 passed" counts with the commands plus "see the gate summary in the newest release changelog".
- Modify: `CONTRIBUTING.md`. Add a "Releases" subsection: "A release tag needs the full `bash scripts/gate_local.sh` summary block (mode full, dirty=no, result PASS, commit = the tagged sha) pasted into its changelog; from 0.2.2 also two acceptance passes. A changelog that says no tests were run blocks the release."
- Modify: `docs/plans/README.md:3-11,66-80`:
  - The Active list equals the in_progress board rows.
  - Add the `2026-11-19-release-rescue/` row (in_progress).
  - Add `2026-11-17-complete-workspace-demo.md` (done) and `2026-11-17-preserve-ragflow-capabilities.md` (superseded).
  - `2026-11-13-team-dataset-workbench-annotations.md` stays done but drops "implementation ongoing" from the Active list.
- Modify: `docs/plans/2026-11-17-preserve-ragflow-capabilities.md:6`. Status `Superseded by owner decision 1 (deny-by-default gateway, rescue Phase 0)`.
- Modify: `docs/plans/2026-11-17-github-refresh.md`:
  - :3 status: "Branch pushed to origin; CI was red at 0e8de3a and is retired (owner decision 4); release gated by the record below."
  - Insert "## Release gate record" before "## Execution log" (:181).
  - Append the Phase 0/1 validation evidence lines to the execution log.
- Modify: `docs/issues/2026-10-03-modularity-target-structures.md:3,22-31`. Set the status to `OPEN — executing (rescue plan)`. Re-measure with `wc -l` and replace the table, with each row's owner task:
  - done: web_gateway.py (P0-2), app.py (P0-7), unified_cache.py deleted (P1-5)
  - open: server.py (P2-1), repo.py (P2-2), cli.py (P2-3), rate_limit.py and tracing.py (P2-4), ragflow_index.py (P3-1), memory_client.py (P4-11)
- Modify: `docs/issues/README.md` (row texts for the modularity issue and, from the gate record, the secrets-history issue).
- Create: `docs/changelogs/2026-11-19-ci-green-and-test-honesty.md` (the Phase 1 changelog). Modify: `docs/changelogs/README.md` (add its row).

**Interfaces:**
- Consumes: the gate summary format from P1-2b and the `COV_FLOOR` from P1-5.
- Produces: the "Release gate record" checklist that P6-11 reuses for 0.2.0.

```markdown
## Release gate record
- [ ] RAGFlow service key rotated on every deployment that ran the branch (P0-10): date, operator
- [ ] Historical exposed keys rotated, or an owner waiver recorded in docs/issues/2026-09-04-git-history-secrets.md
- [ ] `gh repo view --json visibility -q .visibility` = PRIVATE: date
- [ ] Full `bash scripts/gate_local.sh` summary block pasted, mode full, dirty=no, result PASS, commit = the tagged sha
- [ ] `.github/workflows/` absent on the tagged commit (owner decision 4)
- [ ] Demo media disposition (PROJ-08; P6-10 or an owner deferral)
- [ ] Owner approval: name, date
```

- [x] **Step 1: Write the failing test.** This task is docs and process only. The checks:
```bash
git grep -n -E '572 passed|860 passed|313 passed|verbatim from' -- CLAUDE.md AGENTS.md docs/HANDOFF.md docs/architecture
grep -n "Nothing — every planned arc is COMPLETE" docs/HANDOFF.md
grep -n "The checkout remains on .main.; no push" docs/plans/2026-11-17-github-refresh.md
grep -c "^## Release gate record" docs/plans/2026-11-17-github-refresh.md
test -e .github/workflows/ci.yml; echo $?
```
- [x] **Step 2: Run it to verify it fails.** The first three commands print matches (CLAUDE.md:99,116; HANDOFF.md:29; component-status.md:56,65,72; HANDOFF.md:10; github-refresh.md:3). The gate-record grep prints `0`, and the `test -e` check prints `0`.
- [x] **Step 3: Implement.** Make the doc edits above. The dev worker pastes the gate summary. Only the owner ticks rotation/waiver, visibility and approval.
- [x] **Step 4: Run to verify it passes.** The first three Step 1 commands print nothing, the gate-record grep prints `1`, and the `test -e` check prints `1`. `grep -c "in_progress" docs/plans/README.md` equals the number of Active bullets plus the header mention.
- [ ] **Step 5: Live check.**
  - `bash scripts/gate_local.sh; echo $?` prints `result: PASS` (mode full, dirty=no) and `0`; paste the summary block into the gate record and the Phase 1 changelog.
  - After pushing, `gh run list -b <execution-branch> -L 1 --json headSha -q .[0].headSha` does not equal `git rev-parse HEAD` (no workflow ran).
- [x] **Step 6: Commit.** `git rm -r .github/workflows && git add -A .github/workflows CLAUDE.md AGENTS.md docs/HANDOFF.md docs/architecture/component-status.md docs/architecture/testing-and-development.md CONTRIBUTING.md docs/plans/README.md docs/plans/2026-11-17-github-refresh.md docs/plans/2026-11-17-preserve-ragflow-capabilities.md docs/issues/2026-10-03-modularity-target-structures.md docs/issues/README.md docs/changelogs/2026-11-19-ci-green-and-test-honesty.md docs/changelogs/README.md` and commit with `docs: honest status, test roots, local gate, release gate record; retire CI; Phase 1 changelog`.

## Phase exit

- [x] Every command in the Exit check gives its expected output.
- [x] `bash scripts/gate_local.sh` on the phase head prints `result: PASS` (mode full, dirty=no), and the memory-gates and platform-db logs have no DB-skip line.
- [x] `wc -l` shows every product file touched in this phase at 500 lines or fewer. `scripts/ci/run_workbench_browser_e2e.py` is the only over-limit file touched; it is pruned here and deleted in P5-5.
- [x] Each of the 7 tasks has its own commit on `<execution-branch>`.
- [x] `docs/changelogs/2026-11-19-ci-green-and-test-honesty.md` lists the findings closed, the coverage floor and the gate summary block.
- [ ] The release gate record in `2026-11-17-github-refresh.md` is complete. The owner has ticked rotation or waiver, visibility, workflows removed, and approval before 0.1.2 is tagged.

## Deviations from skeleton

1. **P1-1 also edits `extensions/memory/web/style.css`.** It deletes the console-only selectors `.columns`, `nav`, `#group-help`, `#operations` and `#result`, so no dead CSS outlives the console.
2. **P1-4 also edits `tests/test_platform_deploy.py`.** Its `test_platform_docker_context_includes_the_required_ragflow_license` asserts `!ragflow/web/dist/**` in `.dockerignore`, which this task removes on purpose.
3. **P1-3 keeps `migrate_engine`/`migrate_conn` local to `test_migration_0010.py`.** The design moved them into `extensions/memory/conftest.py`. That would edit `test_migration_0009.py`, which is outside the task's file list, and each existing migration test is self-contained.
4. **P1-2 prints the DB-skip line only when the count is above 0.** The skeleton note said every run prints it, but Exit check 3 requires no line on the DB run. Exit check 2 says the terminal summary *contains* the line, not that it is the last line, because pytest prints its stats line after the conftest summary hook.
5. **P1-3's new gate also asserts the message `no memory scope for this identity`.** Several tools return `NOT_FOUND` for random ids even without the membership check, so the code alone would not go red under the Step 2 mutation.
6. **P1-6 `AGENTS.md`.** At 0e8de3a it holds no testpaths block or dated count, so it only gains the one-line test-roots pointer.
7. **Owner decisions 1 and 4** are defined in the [master plan](2026-11-19-release-rescue.md#owner-decisions-before-execution). This file restates each in one line.
8. **Owner decision 4 retires CI.** P1-2b is new: `scripts/gate_local.sh` replaces the three GitHub checks, and P1-2, P1-4 and P1-5 no longer edit `ci.yml`, which P1-6 deletes with branch protection dropped. The CI-only RAGFlow SDK wheel smoke and the advisory history secret scan are not carried into the gate; the SDK wheel is installed by hand for RAGFlow live tests only.
