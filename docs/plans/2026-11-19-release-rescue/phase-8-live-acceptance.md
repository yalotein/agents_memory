# Phase 8: Live acceptance suite and hardening

**Release:** 0.2.2

**Goal:** One live acceptance suite, `scripts/acceptance/run.sh`, becomes the release oracle for every later tag:
- one entry point, a read-only plan, a hard model and token budget, redacted private evidence, and a write-ahead registry with guarded cleanup
- four personas (`owner`, `member`, `removed`, `outsider`) exercised on every surface: `/am/v1`, remote MCP, stdio MCP, the CLI, the Skill and the gateway
- eight scenarios: `personas`, `repros`, `documents`, `investigations`, `assistant`, `a2a`, `retention`, `login`
- the 17 O5 defects (O5-F1 to O5-F17) fixed: O5-F17 already landed in P4-5, and the rest land here
- the superseded live gates and the `scripts/ci/realuser/` kit retired

**Why this order:** The suite drives the 0.2.0 surfaces from P4-P6 (the error catalog, `/am/v1`, remote MCP, Postgres gateway sessions, the retention job) and needs P7-1's size guard to retire the oversized gates cleanly, so it comes right after 0.2.1. It must come before P9-P12, so that every overhaul phase ships behind the same live oracle (owner decision 18). It also retires the realuser kit, which uses `api_key` arguments, `--local --identity` and dataset lookup by name, all removed in 0.3.0. Two O5 pieces already landed as earlier-phase edits: the native magic link never creates an account (P3-11) and `gateway/policy.DENIED_FAMILIES` (P0-3). GoTrue itself is gone since P5-2, so the GoTrue defects O5-F10..F12 are closed by removal and re-proved live by the login scenario (P8-11).

**Depends on phases:**
- Phase 0: P0-3 exports `gateway.policy.DENIED_FAMILIES` (the 24 `(method, path)` rows), and the gateway answers `/api` and `/v1` errors in RAGFlow's `{code, message, data}` shape plus `error`. P0-9 revokes a removed member's pinned keys.
- Phase 1: P1-2 makes DB-gated skips fail under `AGENTS_MEMORY_REQUIRE_DB=1`. P1-3 created `extensions/memory/_repo_test_support.py` (`requires_db`) and `_server_test_support.py`.
- Phase 2: P2-2 split `repo.py`; `_append_event` lives in `repo_base._Base`, the record verbs in `repo_investigations._Investigations` and `repo_memories._Memories`, `recall` in `repo_reads._Reads`, and `Recall` in `repo_models`.
- Phase 3: P3-1 (`_ragflow_test_fake.FakeHttpClient`; `RagflowIndex.search_corpus` turns a RAGFlow `code != 0` into `degraded` with type-only logging), P3-2 (`scope_datasets`, `DocumentOps.delete_dataset`), P3-3 (`move_projections --json`), P3-4 (annotations owned by Postgres), P3-6 and P3-7 (`document_retention_days`, dry-run retention with the `reference_time` seam), P3-8 (`retention_documents.purge_archived_team`), P3-9 (known-account add by `user_id`), P3-10 (`accounts.create_account`, `accounts.disable`), P3-11 (mail backend `none`).
- Phase 4: P4-2 (`error_catalog.py`, `MemoryError(code=...)`, `render_error`), P4-3 (`acting_as`, `KeyResolver`, degraded results become warnings), P4-4 (26 canonical tools, `search_documents`), P4-5 (`/am/v1` core, native `POST /am/v1/auth/session`), P4-6 (team routes), P4-7 (`POST /am/v1/agent/messages`, `/am/v1/a2a/peers/{peer_id}/calls`), P4-8 and P4-9 (`am` tree, `--profile`, `--profile local --as`), P4-11 (`scripts/ci/memory_skill_selftest.py`, the Skill at `extensions/claude-code-skills/agents-memory/`).
- Phase 5: P5-1 (`gateway_sessions`), P5-2 (`PUT /workbench/session`, `GET /workbench/session`).
- Phase 6: P6-1 (`tests/test_compose_env.py`), P6-2 (`platform_deploy.check_prerequisites`, `parse_env`), P6-4 (OTP-free registration recipe), P6-6 (`retention_job`), P6-7 (`/am/v1/mcp/`), P6-8 (gateway decision log), P6-11 (the `### <version>` gate block pattern).
- Phase 7: P7-1 (`tests/test_repository_layout.py` with `KNOWN_EXCEPTIONS`), P7-3 (the plan stays in progress with HANDOFF Next = P8).

**Exit check:**
```bash
# 1) lint, targeted suites (no DB skips), full suite and memory gates
.venv/bin/ruff check .                                                   # All checks passed!
$PYTEST tests/acceptance extensions/memory/test_server_documents_bounds.py \
  extensions/memory/test_idempotency_conflict.py extensions/memory/test_recall_llm_bounds.py \
  extensions/custom_services/langchain_agent/test_agent_budget.py \
  extensions/custom_services/langchain_agent/test_agent_route_replay_authz.py \
  extensions/custom_services/langchain_agent/test_a2a_web.py extensions/testing/test_demo_agent_auth.py \
  tests/test_compose_env.py tests/test_repository_layout.py tests/test_ragflow_live_preflight.py
#   -> "N passed", 0 failed, 0 skipped
$PYTEST -m "not e2e" && bash scripts/ci/run_memory_gates.sh             # 0 failed, 0 DB skips
# 2) the read-only plan lists 8 scenarios and opens no socket (tests/acceptance/test_kit.py proves the socket half)
bash scripts/acceptance/run.sh --dry-run | jq -c '[(.scenarios | length), .writes]'   # [8,false], rc 0
# 3) the RAGFlow service tenant is ready; a rerun mints nothing
$PY -m scripts.acceptance.ragflow_bootstrap --check                     # {"ready": true, ...}, rc 0
# 4) two consecutive full passes
for i in 1 2; do bash scripts/acceptance/run.sh --fleet up --require all | tail -1; done
#   ACCEPTANCE PASS run=<id> scenarios=8/8 not_configured=0 checks=<c> model_calls=<u>/20 tokens=<u>/80000 residue=0 evidence=.acceptance/<id>
#   (twice; each <u> within its limit)
docker ps -a --format '{{.Names}}' | grep -c '^test_'                   # 0
# 5) the budget bites, and cleanup still runs
bash scripts/acceptance/run.sh --only assistant --max-model-calls 2; echo "rc=$?"
#   last line: ACCEPTANCE FAIL ... model_calls=<u>/2 ... residue=0 ...; a check names "budget_exhausted"; rc=1
# 6) evidence is private and clean
$PY -m scripts.acceptance.kit --scan .acceptance/latest                 # redaction ok
stat -f '%Lp' .acceptance/latest/evidence.json .acceptance/latest/      # 600 then 700
# 7) the superseded gates are gone
test ! -e scripts/ci/realuser && test ! -e scripts/ci/smoke_live_stdio.py && echo gone   # gone
$PYTEST tests/acceptance/test_no_stale_gates.py                           # 1 passed
# 8) release
gh run list --branch <execution-branch> -L 1 --json conclusion,headSha   # "success", headSha == HEAD
.venv/bin/am --version                                                   # am 0.2.2 (<short sha>)
grep -c '^### 0\.2\.2' docs/plans/2026-11-17-github-refresh.md           # 1
```

**Conventions used below**
- `$PY` is `.venv/bin/python`. Commands run from the root of the execution worktree (Phases 0-7 applied). Never run them in `/Users/frankji/Projects/Yalotein/am-release`.
- `PYTEST` is `env AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1 $PY -m pytest -p no:cacheprovider -q`; commands write it as `$PYTEST`. The QA database is loopback and named with `qa` or `test`.
- `RUN` is `bash scripts/acceptance/run.sh`. The suite reads `secrets.env` itself and never exports it into the shell; each child gets an explicit allowlisted environment.
- **Local stack.** The loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing), RAGFlow native on `:9380` (the admin server on `:9381` is not used in this phase), the standing platform on `:8009` and gateway on `:18081` for per-task curl checks. The suite boots its own platform and gateway processes from `.venv` on free ports against that Postgres and RAGFlow, and passes every URL explicitly.
- **Standard live preamble:** `source scripts/secrets.sh`, then `$PY -c "import os,sqlalchemy as sa; sa.create_engine(os.environ['AGENTS_MEMORY_DSN']).connect().exec_driver_sql('select 1')"` and `curl -sf "$RAGFLOW_BASE_URL/api/v1/system/ping"` (prints `pong`). Live checks record HTTP codes and counts only, never keys, cookies, JWTs or DSNs.
- RAGFlow and peer agents may be faked only by a recording transport or seam (`_ragflow_test_fake.FakeHttpClient`, `httpx.MockTransport`) or reached at a real closed port. Our own database is always the real QA Postgres.
- Error codes are catalog codes (P4-2), raised as `MemoryError(code=...)`. New rows carry EN/ZH text and hints.

## Tasks

### Task P8-1: Acceptance kit: entry point, preflight, dry run, evidence, budget, redaction, per-kind child env
**Findings:** none (the live leg for TEST-01 and the evidence for the PROJ-10 gate)   **Depends on:** P7-3, P6-11, P6-2, P6-1, P4-2, P3-3, P1-2

**Files:**
- Create: `scripts/acceptance/__init__.py` (empty).
- Create: `scripts/acceptance/run.sh`: `cd` to the repo root, then `exec .venv/bin/python -m scripts.acceptance.main "$@"`. It never sources `secrets.env`.
- Create: `scripts/acceptance/main.py`: argument parsing, the read-only plan, the scenario runner, the exit code and the final stdout line.
- Create: `scripts/acceptance/kit.py`: `Ctx`, `Budget`, `Registry`, `ForeignTenant`, `check`, `envelope_problems`, `http`, `secret_values_from`, `redaction_hits`, `write_evidence`, `assert_loopback_qa`, and a `python -m scripts.acceptance.kit --scan <run_dir>` entry.
- Create: `scripts/acceptance/stack.py`: `read_secrets`, `preflight_problems`, `preflight`, `CHILD_KINDS`, `child_env`, `free_port`, `boot_platform`, `boot_gateway`, `fleet`.
- Create: `docs/usage/acceptance.md`: what the suite proves, the flags, exit codes, the cost guards, where evidence goes, how to resume a killed run, and which `secrets.env` names enable each scenario.
- Modify: `docs/usage/README.md` (an "Acceptance suite" row), `.gitignore` (`.acceptance/`).
- Modify: root `conftest.py`: a `free_port` fixture (bind `127.0.0.1:0`, read the port, close the socket) for the closed-port tests in this phase (see Deviations).
- Test: `tests/acceptance/test_kit.py`

**Interfaces:**
- Consumes: `scripts.platform_deploy.parse_env` and `check_prerequisites(root, env, compose, *, native=True)` (P6-2); `move_projections.main(["--json"])` output keys `moved`, `deleted_stale`, `failures` (P3-3); `migrate` and its `schema_migrations` filenames; `error_catalog.CATALOG` (P4-2).
- Produces:

```python
# scripts/acceptance/main.py
SCENARIOS = ("personas", "repros", "documents", "investigations", "assistant", "a2a", "retention", "login")
REQUIRES: dict[str, tuple[str, ...]]      # scenario -> env names it needs; a missing name marks it not_configured
WORST_CASE: dict[str, dict[str, int]]     # scenario -> {model_calls, tokens, documents, emails}
def plan(argv: list[str], env: Mapping[str, str]) -> dict   # {scenarios, requirements, worst_case, writes: False}; no IO
def exit_code(results: dict[str, dict], *, require_all: bool, residue: dict[str, int], redaction: list[dict],
              budget_exhausted: bool) -> int   # 0 pass, 1 failed/residue/redaction/budget, 2 missing requirement under --require all
def main(argv: list[str] | None = None) -> int
# flags: --only <csv> --dry-run --preflight --require all --fleet up|existing|off
#        --max-model-calls 20 --max-tokens 80000 --max-documents 3 --max-emails 1 --evidence-dir .acceptance
# last stdout line: ACCEPTANCE PASS|FAIL run=<id> scenarios=<p>/<n> not_configured=<k> checks=<c>
#                   model_calls=<u>/<max> tokens=<u>/<max> residue=<r> evidence=<path>

# scripts/acceptance/kit.py
PERSONA_RE = re.compile(r"^acc\.[0-9a-f]{12}\.(owner|member|removed|outsider)$")
class ForeignTenant(Exception): ...
class Budget:
    def __init__(self, max_model_calls: int, max_tokens: int) -> None
    def reserve(self, calls: int) -> bool                     # hard cap on used + held calls
    def charge(self, usage: Mapping[str, int], *, held: int, missing_tokens: int) -> None
    exhausted: bool                                           # property
    used: dict[str, int]                                      # property: {"model_calls", "tokens"}
class Registry:                                               # .acceptance/<run_id>/registry.json, 0600, fsynced per add
    @classmethod
    def open(cls, run_dir: Path, nonce: str) -> "Registry"
    def add_user(self, user_id: str) -> None                  # ForeignTenant unless PERSONA_RE and this nonce
    def add_team(self, team_id: str) -> None
    def add_document(self, dataset_id: str, document_id: str) -> None
    def add_content_ids(self, ids: Iterable[str]) -> None
    def tenants(self) -> list[str]; def teams(self) -> list[str]; def documents(self) -> list[tuple[str, str]]
@dataclass
class Ctx:
    nonce: str; run_id: str; run_dir: Path; budget: Budget; registry: Registry
    secrets: set[str]; checks: list[dict]
    @classmethod
    def new(cls, *, evidence_dir: Path, budget: Budget) -> "Ctx"
def check(ctx: Ctx, check_id: str, ok: bool, **facts: int | str | bool) -> bool   # facts: codes, counts, ids only
def envelope_problems(status: int, body: Mapping, *, code: str, status_expected: int) -> list[str]
def http(ctx: Ctx, method: str, url: str, *, bearer: str | None = None, cookies: Mapping | None = None,
         json: Any = None, headers: Mapping | None = None) -> httpx.Response
         # one retry on a platform-limiter 429 with Retry-After <= 5; never retries /am/v1/auth/*
def secret_values_from(env: Mapping[str, str]) -> set[str]   # values of names matching KEY|TOKEN|SECRET|PASSWORD|DSN
def redaction_hits(path: Path, secret_values: Iterable[str]) -> list[dict]   # kinds am_key, ragflow_token, bearer, jwt, am_session (ams_[A-Za-z0-9_-]{20,}), am_link_token (amt_[A-Za-z0-9_-]{20,}), secret_value
def write_evidence(ctx: Ctx, *, residue: dict[str, int], scenarios: dict[str, dict]) -> Path
def assert_loopback_qa(dsn: str, variable: str) -> None      # same rule as root conftest._parse_loopback_qa_dsn

# scripts/acceptance/stack.py
CHILD_KINDS: dict[str, frozenset[str]]    # platform, gateway, stdio, cli, skill, fleet
LLM_NAMES: frozenset[str]                 # OPENAI_*, RAGFLOW_LLM_*, DASHSCOPE_*, AGENTS_MEMORY_RECALL_MODEL
def read_secrets(path: Path) -> dict[str, str]
def preflight_problems(*, applied: set[str], files: set[str], projections: Mapping[str, int],
                       ragflow: Mapping[str, Any], env: Mapping[str, str]) -> list[str]
def preflight(env: Mapping[str, str]) -> dict             # {"ok": bool, "problems": [...]}; read-only network and DB
def child_env(kind: str, overrides: Mapping[str, str], *, base: Mapping[str, str], llm: bool = False) -> dict[str, str]
def free_port() -> int
def boot_platform(ctx: Ctx, env: Mapping[str, str]) -> tuple[subprocess.Popen, str]   # waits <= 30 s for /ready; log <run_dir>/platform-<port>.log
def boot_gateway(ctx: Ctx, platform_url: str, env: Mapping[str, str]) -> tuple[subprocess.Popen, str]   # waits for /healthz
def fleet(action: Literal["up", "down"], env: Mapping[str, str]) -> bool   # up refuses when any test_* container exists
```

Child environment allowlist (`CHILD_KINDS`; `PATH`, `HOME`, `LANG` always pass; LLM names pass only with `llm=True`):

| Kind | Names |
|---|---|
| platform | `AGENTS_MEMORY_DSN`, `RAGFLOW_BASE_URL`, `RAGFLOW_API_KEY`, `AGENTS_MEMORY_AGENT_MODE`, `AGENTS_MEMORY_AGENT_DEADLINE_S`, `A2A_WEB_PEERS_JSON`, `A2A_WEB_CALLER_ID`, `AGENT_PORT`, `AGENT_HOST` |
| gateway | `AGENTS_MEMORY_DSN`, `AM_PLATFORM_URL`, `RAGFLOW_BASE_URL`, `RAGFLOW_API_KEY`, `AM_RAGFLOW_WEB_DIST`, `AM_COOKIE_SECURE` |
| stdio | `AGENTS_MEMORY_DSN`, `AGENTS_MEMORY_API_KEY`, `RAGFLOW_BASE_URL`, `RAGFLOW_API_KEY` |
| cli | `AGENTS_MEMORY_DSN`, `AGENTS_MEMORY_API_KEY`, `AGENTS_MEMORY_ORCHESTRATOR_URL`, `AM_PROFILE`, `AM_WORKSPACE`, `AM_LANG`, `XDG_CONFIG_HOME` |
| skill | `AGENTS_MEMORY_DSN`, `AGENTS_MEMORY_API_KEY`, `RAGFLOW_BASE_URL`, `RAGFLOW_API_KEY` |
| fleet | `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY`, `A2A_FLEET_PG_PASSWORD` |

Preflight problems (each one line, no values): applied migration filenames differ from the shipped set; `move_projections --json` reports `moved`, `deleted_stale` or `failures` above 0; `AGENTS_MEMORY_MIGRATE_DSN` is unset or fails `assert_loopback_qa`; `AGENTS_MEMORY_DSN` fails `assert_loopback_qa`; RAGFlow `/system/ping` is not `pong`; `GET /datasets?page_size=1` has `code != 0`; `/models/default` has no embedding model; `A2A_AGENT_LLM` is set and not `0`; `check_prerequisites(..., native=True)` returns errors.

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_kit.py
import json, os, socket, stat
import pytest
from scripts.acceptance import kit, main, stack


def test_budget_hard_calls_soft_tokens_and_missing_usage():
    b = kit.Budget(max_model_calls=4, max_tokens=10_000)
    assert b.reserve(calls=4) is True
    b.charge(
        {"model_calls": 3, "prompt_tokens": 5_000, "completion_tokens": 900},
        held=4,
        missing_tokens=0,
    )
    assert b.used == {"model_calls": 3, "tokens": 5_900}
    assert b.reserve(calls=4) is False and b.reserve(calls=1) is True
    b.charge({"model_calls": 1}, held=1, missing_tokens=4_200)  # timeout: no token fields
    assert b.used["tokens"] == 10_100 and b.exhausted


def test_envelope_problems_require_contract_shape():
    good = {
        "error": {
            "code": "WORKSPACE_NOT_AVAILABLE",
            "message": "x",
            "message_zh": "此凭据无法访问该空间。",
            "request_id": "r1",
            "details": {},
        }
    }
    assert (
        kit.envelope_problems(404, good, code="WORKSPACE_NOT_AVAILABLE", status_expected=404) == []
    )
    assert (
        kit.envelope_problems(
            200, {"status": "failed"}, code="PEER_CALL_FAILED", status_expected=502
        )
        != []
    )


def test_redaction_flags_shapes_and_runtime_secrets_not_urls(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(
        json.dumps(
            {
                "a": "sk_am_0123456789abcdef",
                "b": "Bearer eyJhbGciOiJI.e30.sig",
                "c": "cookie-v4lue-123",
                "s": "ams_0123456789abcdefghijKL",
                "t": "amt_0123456789abcdefghijKL",
                "u": "http://127.0.0.1:9380",
                "m": "qwen-plus-latest",
            }
        )
    )
    hits = kit.redaction_hits(p, secret_values=["cookie-v4lue-123"])
    assert {h["kind"] for h in hits} == {
        "am_key",
        "bearer",
        "jwt",
        "am_session",
        "am_link_token",
        "secret_value",
    }
    assert "cookie-v4lue-123" not in json.dumps(hits)


def test_secret_values_only_from_secret_named_vars():
    env = {
        "RAGFLOW_BASE_URL": "http://127.0.0.1:9380",
        "DASHSCOPE_API_KEY": "abcdefgh123",
        "AM_ACCEPT_LLM_MODEL": "qwen-plus",
        "AGENTS_MEMORY_MIGRATE_DSN": "postgresql://o:p@127.0.0.1/qa",
    }
    assert kit.secret_values_from(env) == {"abcdefgh123", "postgresql://o:p@127.0.0.1/qa"}


def test_child_env_is_allowlisted():
    base = {
        "AGENTS_MEMORY_DSN": "d",
        "OPENAI_API_KEY": "k",
        "RAGFLOW_API_KEY": "r",
        "A2A_WEB_KEY": "w",
        "AGENTS_MEMORY_MIGRATE_DSN": "o",
        "PATH": "/bin",
    }
    stdio = stack.child_env("stdio", {}, base=base)
    assert "OPENAI_API_KEY" not in stdio and "AGENTS_MEMORY_MIGRATE_DSN" not in stdio
    assert "OPENAI_API_KEY" in stack.child_env("platform", {}, base=base, llm=True)
    assert set(stack.child_env("fleet", {}, base=base)) <= {
        "A2A_ALPHA_KEY",
        "A2A_BETA_KEY",
        "A2A_GAMMA_KEY",
        "A2A_WEB_KEY",
        "A2A_FLEET_PG_PASSWORD",
        "PATH",
        "HOME",
        "LANG",
    }


def test_dry_run_lists_eight_scenarios_without_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", boom)
    out = main.plan(["--dry-run"], env={})
    assert [s["name"] for s in out["scenarios"]] == list(main.SCENARIOS) and out["writes"] is False
    assert out["worst_case"]["model_calls"] <= 20 and out["worst_case"]["tokens"] <= 80_000
    assert out["worst_case"]["documents"] <= 3 and out["worst_case"]["emails"] <= 1


def test_exit_codes():
    ok = {"personas": {"status": "pass"}}
    assert (
        main.exit_code(
            ok, require_all=False, residue={"memories": 0}, redaction=[], budget_exhausted=False
        )
        == 0
    )
    assert (
        main.exit_code(
            ok, require_all=False, residue={"memories": 1}, redaction=[], budget_exhausted=False
        )
        == 1
    )
    assert (
        main.exit_code(
            {"login": {"status": "not_configured"}},
            require_all=True,
            residue={},
            redaction=[],
            budget_exhausted=False,
        )
        == 2
    )
    assert (
        main.exit_code(ok, require_all=False, residue={}, redaction=[], budget_exhausted=True) == 1
    )


def test_preflight_problems_name_each_gap():
    probs = stack.preflight_problems(
        applied={"0001_initial.sql"},
        files={"0001_initial.sql", "0015_gateway_sessions.sql"},
        projections={"moved": 2, "deleted_stale": 0, "failures": 0},
        ragflow={"ping": "pong", "datasets_code": 0, "embedding": ""},
        env={"A2A_AGENT_LLM": "1", "AGENTS_MEMORY_DSN": "postgresql://a:b@127.0.0.1/am_qa"},
    )
    assert len(probs) == 5 and all(
        "=" not in p for p in probs
    )  # migrations, projections, migrate DSN, embedding, A2A_AGENT_LLM


def test_evidence_modes_and_latest_symlink(tmp_path):
    ctx = kit.Ctx.new(evidence_dir=tmp_path, budget=kit.Budget(1, 1))
    path = kit.write_evidence(ctx, residue={"memories": 0}, scenarios={})
    assert (
        stat.S_IMODE(path.stat().st_mode) == 0o600
        and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    )
    assert os.readlink(tmp_path / "latest") == path.parent.name


def test_registry_is_write_ahead_and_refuses_foreign(tmp_path):
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    for bad in ("alice", "acc.0123456789ab.admin", "acc.ffffffffffff.owner"):
        with pytest.raises(kit.ForeignTenant):
            reg.add_user(bad)
    assert kit.Registry.open(tmp_path, nonce="0123456789ab").tenants() == ["acc.0123456789ab.owner"]
    assert stat.S_IMODE((tmp_path / "registry.json").stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "dsn,ok",
    [
        ("postgresql://u:p@127.0.0.1:5432/am_qa", True),
        ("postgresql://u:p@db.internal:5432/am_qa", False),
        ("postgresql://u:p@localhost:5432/agents_memory", False),
    ],
)
def test_qa_guard(dsn, ok):
    if ok:
        kit.assert_loopback_qa(dsn, "X")
    else:
        with pytest.raises(RuntimeError):
            kit.assert_loopback_qa(dsn, "X")
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_kit.py`. Expected: `ModuleNotFoundError: No module named 'scripts.acceptance'`.
- [x] **Step 3: Implement.**
  - `kit`, `stack` and `main` as specified. `Ctx.new` draws the nonce from `secrets.token_hex(6)` and the run id from the UTC time plus the nonce, and creates `run_dir` with mode 0700.
  - `Budget.charge` releases `held`, adds the real `model_calls`, and adds `prompt_tokens + completion_tokens`; when both token fields are missing it adds `missing_tokens`. `exhausted` is true once either used value exceeds its maximum.
  - `Registry` rewrites `registry.json` (mode 0600) and `os.fsync`s it before returning from every `add_*`, so a create never happens before its entry is on disk.
  - `redaction_hits` scans `evidence.json` and every `*.log` in the run dir; a hit reports `{kind, file, offset}` and never the matched text. `kit --scan <dir>` prints `redaction ok` and exits 0, or prints the hit kinds and exits 1. Its secret values are `secret_values_from(read_secrets(...))` plus the `secrets.json` list the runner keeps only in memory and passes in-process; `--scan` alone reads `secrets.env`.
  - `main.main`: `--dry-run` prints `plan(...)` as JSON and returns 0 without any IO beyond reading `secrets.env` names. `--preflight` runs `stack.preflight` and returns 0 or 1. Otherwise: preflight (a failure exits 1 before any write), then the selected scenarios in `SCENARIOS` order (`personas` is always first), each imported lazily from `scripts.acceptance.scenarios.<name>`. A scenario whose `REQUIRES` names are missing is `not_configured`. The runner always sweeps and measures residue in `finally` (P8-3 supplies `cleanup`; until then residue is `{}`), writes evidence, runs the redaction scan, prints the final line and returns `exit_code(...)`.
  - `boot_platform` runs `$PY -m extensions.custom_services.langchain_agent` with `AGENT_PORT=<free port>`; `boot_gateway` runs `$PY -m uvicorn extensions.custom_services.langchain_agent.web_gateway_app:app --host 127.0.0.1 --port <free port>` with `AM_PLATFORM_URL` set to the given platform. Both are terminated in `finally`.
  - `fleet("up")` runs `docker ps -a --format '{{.Names}}'` first and returns False (refuses) when any `test_` name exists; otherwise `docker compose --env-file secrets.env -f docker-compose.test.yml up -d --build` with `child_env("fleet")`. `fleet("down")` runs `down -v` only for a fleet this run started.
  - `docs/usage/acceptance.md` gives the flag table, the exit codes, the worst-case spend table and the resume command (`$PY -m scripts.acceptance.cleanup --resume <run_id>`, from P8-3).
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance/test_kit.py` → `12 passed`. `.venv/bin/ruff check scripts/acceptance tests/acceptance conftest.py` → clean. `wc -l scripts/acceptance/*.py` → every file 500 lines or fewer.
- [x] **Step 5: Live check.** Standard preamble, then:
  - `RUN --dry-run | jq -c '[(.scenarios|length), .writes]'` → `[8,false]`; `ls .acceptance` shows no new run directory.
  - `RUN --preflight; echo rc=$?` → `{"ok": true, "problems": []}` and `rc=0`. With `AGENTS_MEMORY_MIGRATE_DSN` unset in a subshell (`env -u AGENTS_MEMORY_MIGRATE_DSN`): one problem naming `AGENTS_MEMORY_MIGRATE_DSN`, `rc=1`.
- [x] **Step 6: Commit.** `git add scripts/acceptance tests/acceptance conftest.py .gitignore docs/usage/acceptance.md docs/usage/README.md && git commit -m "test(acceptance): suite kit with read-only plan, preflight, budget, redaction, write-ahead registry and child env"`

### Task P8-2: RAGFlow service-tenant bootstrap with --check
**Findings:** none (the automation half of REPRO-04; its coverage row stays at P6-4)   **Depends on:** P8-1, P6-4, P6-1

**Files:**
- Create: `scripts/acceptance/ragflow_bootstrap.py`
- Modify: `scripts/gen_secrets.sh`: generate `AM_RAGFLOW_SERVICE_PASSWORD` and `A2A_WEB_KEY` (`sk_a2a_` prefix, like the other fleet keys) when absent; print names only.
- Modify: `secrets.env.example`: an `### ACCEPTANCE` block with `A2A_WEB_KEY=`, `AM_RAGFLOW_SERVICE_EMAIL=`, `AM_RAGFLOW_SERVICE_PASSWORD=`, `# RAGFLOW_REDIS_HOST=127.0.0.1`, `# RAGFLOW_REDIS_PORT=6379`, `# RAGFLOW_REDIS_DB=1`, `RAGFLOW_REDIS_PASSWORD=`, `AM_ACCEPT_LLM_MODEL=`, each with a one-line comment naming the scenario it enables.
- Modify: `docs/usage/ragflow-live-tests.md`: step 0 becomes `$PY -m scripts.acceptance.ragflow_bootstrap --write-secrets`; the P6-4 manual recipe stays below it as the fallback.
- Modify: `tests/test_compose_env.py` (append)
- Test: `tests/acceptance/test_ragflow_bootstrap.py`

**Interfaces:**
- Consumes: RAGFlow public REST only: `GET /api/v1/auth/public-key`, `POST /api/v1/users`, `POST /api/v1/auth/login` (JWT in the `Authorization` response header), `POST /api/v1/system/tokens`, the provider-instance add and `PATCH /api/v1/models/default` for embedding; the Redis proof key `otp:register:verified:<sha256(lowercased email)>` (P6-4); `redis` (installed); `cryptography` (declared in P5-1).
- Produces:

```python
def password_payload(password: str, public_key_pem: str) -> str   # b64(RSA_PKCS1v15(b64(password)))
def otp_verified_key(email: str) -> str
def write_secret(path: Path, name: str, value: str) -> None       # replaces only an empty NAME= line; keeps 0600;
                                                                  # ValueError on a non-empty value; refuses a symlink
def bootstrap(env: Mapping[str, str], *, secrets_path: Path | None = None) -> dict
    # booleans and reason codes only: {ready, reason?, token_created, provider_added, embedding_set}
def main(argv: list[str] | None = None) -> int   # --check (no writes) | --write-secrets; 0 ready, 1 failed, 2 missing input or registration disabled
```

Rules: a set `RAGFLOW_API_KEY` is the only credential used. A working key is never replaced or re-minted; only the provider instance and the default embedding are repaired with it. A set key that fails (`/datasets?page_size=1` not `code == 0`) returns `{"ready": False, "reason": "existing_key_unusable", ...}` and changes nothing. Only when the key is unset: set the proof key with `EX 600`, register, log in, mint the token, add the `Tongyi-Qianwen` instance, set the embedding default, and with `--write-secrets` write `RAGFLOW_API_KEY`. The proof key is deleted on any failure. "User registration is disabled!" exits 2; "Unable to create account" counts as an existing user and proceeds to login.

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_ragflow_bootstrap.py
import base64, os, pytest
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives import serialization
from scripts.acceptance import ragflow_bootstrap as rb


def test_password_payload_round_trip():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    blob = base64.b64decode(rb.password_payload("s3cret", pem))
    assert base64.b64decode(key.decrypt(blob, padding.PKCS1v15())) == b"s3cret"


def test_otp_key_lowercases_email():
    assert rb.otp_verified_key("Ops@Example.com") == rb.otp_verified_key("ops@example.com")
    assert rb.otp_verified_key("ops@example.com").startswith("otp:register:verified:")


def test_write_secret_fills_empty_and_keeps_mode(tmp_path):
    f = tmp_path / "secrets.env"
    f.write_text("A=1\nRAGFLOW_API_KEY=\n")
    f.chmod(0o600)
    rb.write_secret(f, "RAGFLOW_API_KEY", "ragflow-new")
    assert (
        f.read_text() == "A=1\nRAGFLOW_API_KEY=ragflow-new\n"
        and oct(f.stat().st_mode & 0o777) == "0o600"
    )


def test_write_secret_refuses_existing_value_and_symlink(tmp_path):
    f = tmp_path / "secrets.env"
    f.write_text("RAGFLOW_API_KEY=live\n")
    f.chmod(0o600)
    with pytest.raises(ValueError):
        rb.write_secret(f, "RAGFLOW_API_KEY", "other")
    link = tmp_path / "link.env"
    link.symlink_to(f)
    with pytest.raises(ValueError):
        rb.write_secret(link, "OTHER", "x")


def test_failing_existing_key_changes_nothing(free_port, tmp_path):
    f = tmp_path / "secrets.env"
    f.write_text("RAGFLOW_API_KEY=ragflow-xxxxxxxxxxxxxxxx\n")
    f.chmod(0o600)
    out = rb.bootstrap(
        {
            "RAGFLOW_API_KEY": "ragflow-xxxxxxxxxxxxxxxx",
            "RAGFLOW_BASE_URL": f"http://127.0.0.1:{free_port}",
        },
        secrets_path=f,
    )
    assert out == {
        "ready": False,
        "reason": "existing_key_unusable",
        "token_created": False,
        "provider_added": False,
        "embedding_set": False,
    }
    assert f.read_text() == "RAGFLOW_API_KEY=ragflow-xxxxxxxxxxxxxxxx\n"


def test_missing_inputs_exit_2(monkeypatch, capsys):
    for n in ("RAGFLOW_API_KEY", "AM_RAGFLOW_SERVICE_EMAIL", "AM_RAGFLOW_SERVICE_PASSWORD"):
        monkeypatch.delenv(n, raising=False)
    assert (
        rb.main(["--check"], env={}) == 2 and "AM_RAGFLOW_SERVICE_EMAIL" in capsys.readouterr().err
    )
```
```python
# tests/test_compose_env.py (append)
ACCEPTANCE_NAMES = {
    "A2A_WEB_KEY",
    "AM_RAGFLOW_SERVICE_EMAIL",
    "AM_RAGFLOW_SERVICE_PASSWORD",
    "RAGFLOW_REDIS_HOST",
    "RAGFLOW_REDIS_PORT",
    "RAGFLOW_REDIS_DB",
    "RAGFLOW_REDIS_PASSWORD",
    "AM_ACCEPT_LLM_MODEL",
}


def test_acceptance_names_documented_and_secrets_generated():
    example = (ROOT / "secrets.env.example").read_text()
    assert {n for n in ACCEPTANCE_NAMES if not re.search(rf"^#?\s*{n}=", example, re.M)} == set()
    gen = (ROOT / "scripts/gen_secrets.sh").read_text()
    assert "AM_RAGFLOW_SERVICE_PASSWORD" in gen and "A2A_WEB_KEY" in gen
```
(`main` takes an optional `env` mapping for tests; the CLI path reads `secrets.env` through `stack.read_secrets`.)
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_ragflow_bootstrap.py tests/test_compose_env.py`. Expected: `ModuleNotFoundError: scripts.acceptance.ragflow_bootstrap`, and the compose test lists all ten names.
- [x] **Step 3: Implement** the rules above with `httpx` and `redis.Redis(host, port, db, password)`. The RSA public key comes from `GET /auth/public-key`. `bootstrap` never logs or returns the token, the password or the JWT. `--check` sets `secrets_path=None` and performs only reads (ping, datasets, `/models/default`) when the key is set, or reports `{"ready": false, "reason": "no_key"}` when it is not.
- [x] **Step 4: Run to verify it passes.** The Step 2 command → `7 passed`. `$PYTEST tests/test_secrets_derivation.py tests/test_render_native_conf.py` → passed (both still parse `secrets.env.example`).
- [x] **Step 5: Live check.** Standard preamble, then on a host whose `RAGFLOW_API_KEY` is empty:
  - `$PY -m scripts.acceptance.ragflow_bootstrap --write-secrets` → `{"ready": true, "token_created": true, ...}`, with no token text in the output.
  - `$PY -m scripts.acceptance.ragflow_bootstrap --check` → `{"ready": true, "token_created": false, ...}`, rc 0; the token count of the service user (`GET /api/v1/system/tokens` with the key, `jq '.data|length'`) is unchanged by a second `--write-secrets`.
  - `curl -s -H "Authorization: Bearer $RAGFLOW_API_KEY" "$RAGFLOW_BASE_URL/api/v1/models/default" | jq .code` → `0`.
- [x] **Step 6: Commit.** `git add scripts/acceptance/ragflow_bootstrap.py tests/acceptance/test_ragflow_bootstrap.py scripts/gen_secrets.sh secrets.env.example docs/usage/ragflow-live-tests.md tests/test_compose_env.py && git commit -m "test(acceptance): OTP-free RAGFlow service tenant bootstrap that never replaces a working key"`

### Task P8-3: Personas, surface clients, guarded cleanup and the personas scenario
**Findings:** none (verifies USER-01, CRIT-01, REPRO-01 and TEST-07 live)   **Depends on:** P8-1, P0-9, P3-2, P3-6, P4-9, P4-11, P5-2, P6-7

**Files:**
- Create: `scripts/acceptance/personas.py`, `scripts/acceptance/surfaces.py`, `scripts/acceptance/cleanup.py`, `scripts/acceptance/scenarios/__init__.py`, `scripts/acceptance/scenarios/personas.py`
- Modify: `scripts/acceptance/main.py` (the `finally:` block calls `cleanup.sweep` and `cleanup.residue` through the owner DSN)
- Create: `tests/acceptance/conftest.py` (`qa_engine`, `seed_team`; see Deviations)
- Test: `tests/acceptance/test_cleanup.py`

**Interfaces:**
- Consumes: `am --profile local --as <user> keys create --label acc --json` (P4-9); `POST /am/v1/teams`, `POST /am/v1/teams/{t}/members {user_id}`, `DELETE /am/v1/teams/{t}/members/{user_id}` (P4-6); `POST /am/v1/keys {workspace_id}` (P4-5); `POST /am/v1/tools/{mcp}` and `/am/v1/mcp/` (P4-5, P6-7); `python -m extensions.memory mcp serve` (P4-8); `PUT`/`GET /workbench/session` (P5-2); `scripts/ci/memory_skill_selftest.py` (P4-11); `kit.Registry`, `kit.ForeignTenant` (P8-1); `RagflowIndex.from_env(bindings=...)`, `DocumentOps.delete_dataset` (P3-2).
- Produces:

```python
# scripts/acceptance/personas.py
@dataclass(frozen=True)
class Persona:
    label: Literal["owner", "member", "removed", "outsider"]; user_id: str; key: str; pinned_key: str | None
@dataclass(frozen=True)
class Cast:
    owner: Persona; member: Persona; removed: Persona; outsider: Persona; team_id: str; cookie_removed: str
def setup(ctx: Ctx, platform_url: str, gateway_url: str) -> Cast    # registers each user and the team before creating it
def remove_member(ctx: Ctx, platform_url: str, cast: Cast) -> None
# scripts/acceptance/surfaces.py  (each returns {"status": int | None, "exit": int | None, "code": str | None, "body": dict})
def rpc(ctx, platform_url, key, tool, args) -> dict
def mcp_remote(ctx, platform_url, key, tool, args) -> dict
def mcp_stdio(ctx, key, tool, args) -> dict
def cli(ctx, platform_url, key, *argv) -> dict          # am --profile default ... --json; exit code from the catalog
def skill(ctx, key, *argv) -> dict                      # the Skill driver with AGENTS_MEMORY_API_KEY
def gateway(ctx, gateway_url, method, path, *, cookie=None, json=None) -> dict
# scripts/acceptance/cleanup.py
SWEEP_ORDER: tuple[str, ...]
def sweep(engine: sa.Engine, registry: Registry, index: Any) -> dict[str, int]
def residue(engine: sa.Engine, registry: Registry) -> dict[str, int]
def main(argv: list[str] | None = None) -> int          # --resume <run_id> | --residue <run_id>; uses AGENTS_MEMORY_MIGRATE_DSN
```

`SWEEP_ORDER` (per registered tenant: personal rows by persona id, team rows by team id):

| Step | Tables |
|---|---|
| 1 | `document_annotations`, `prompt_templates`, `claim_provenance`, `sources`, `findings`, `ruled_out`, `memories`, `investigation_events` |
| 2 | `claim_content`, only ids captured from the rows deleted in step 1 (the reference guard from `retention.py`; no global orphan delete) |
| 3 | `api_keys` (tenant or `user_id`), `gateway_sessions` (`account_id`) |
| 4 | `team_invites`, `memberships`, `membership_events`, `team_policies` |
| 5 | each `scope_datasets` row of a registered scope (both purposes): `index.delete_dataset(dataset_id)`, then the row; then `teams` |

Guards: `assert_loopback_qa(AGENTS_MEMORY_MIGRATE_DSN)` before any statement; a team is swept only when its `teams.created_by` and every `memberships.user_id` match `PERSONA_RE` for this nonce (re-read inside the sweep transaction), otherwise `ForeignTenant` before any DELETE.

The personas scenario checks, for `removed` (after `remove_member`) and `outsider`, on the first request with no wait:

| Surface | Call | Expected |
|---|---|---|
| HTTP RPC | `recall_memory {workspace_id: team}` with the personal key | 404 `WORKSPACE_NOT_AVAILABLE` |
| Remote MCP | `tools/call recall_memory` with the personal key | error `WORKSPACE_NOT_AVAILABLE` |
| stdio MCP | the same tool, key in the child env | error `WORKSPACE_NOT_AVAILABLE` |
| CLI | `am --profile default --workspace <team> memory recall --json` | exit 6 |
| Skill | the driver's recall verb with `--workspace <team>` | `WORKSPACE_NOT_AVAILABLE` |
| Agent | `POST /am/v1/agent/messages {workspace_id: team}` | 404 `WORKSPACE_NOT_AVAILABLE` |
| Pinned key (`removed` only) | `GET /am/v1/me` | 401 `UNAUTHORIZED` |
| Gateway cookie (`removed` only) | `GET /api/v1/datasets`, then again | 403 `OUTSIDE_WORKSPACE`, then 401 `NO_SESSION` |
| Gateway session | `GET /workbench/session` | 404 `WORKSPACE_NOT_AVAILABLE` |

The `outsider` answers equal the `removed` answers code for code (no difference that reveals the team exists). Control checks: `owner` and `member` get 200 on the same calls, and `memory_skill_selftest.py` passes with the owner's key.

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_cleanup.py
import pytest, sqlalchemy as sa
from extensions.memory._repo_test_support import requires_db
from scripts.acceptance import cleanup, kit


def test_sweep_order_is_fk_safe():
    o = cleanup.SWEEP_ORDER
    assert (
        o.index("memberships") < o.index("membership_events") < o.index("teams")
        and o[-1] == "teams"
    )
    assert o.index("investigation_events") < o.index("claim_content") < o.index("api_keys")


@requires_db
def test_sweep_order_covers_every_table(qa_engine):
    with qa_engine.connect() as c:
        tables = {
            r[0]
            for r in c.exec_driver_sql(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='agents_memory'"
            )
        }
    assert tables - {"schema_migrations"} == set(cleanup.SWEEP_ORDER)


@requires_db
def test_team_with_foreign_member_is_refused(qa_engine, tmp_path, seed_team):
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    reg.add_team(seed_team(owner="acc.0123456789ab.owner", members=["bob"]))
    with pytest.raises(kit.ForeignTenant):
        cleanup.sweep(qa_engine, reg, index=None)
    assert cleanup.residue(qa_engine, reg)["memberships"] == 2  # nothing deleted


@requires_db
def test_sweep_zero_residue_and_foreign_orphan_untouched(qa_engine, tmp_path):
    from extensions.memory import keymint

    with qa_engine.begin() as c:
        foreign = c.exec_driver_sql(
            "INSERT INTO agents_memory.claim_content(content) VALUES ('x') RETURNING id"
        ).scalar()
        keymint.mint_key(c, sub="acc.0123456789ab.owner", tenant="acc.0123456789ab.owner")
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    cleanup.sweep(qa_engine, reg, index=None)
    assert set(cleanup.residue(qa_engine, reg).values()) == {0}
    with qa_engine.begin() as c:
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM agents_memory.claim_content WHERE id=%s", (foreign,)
            ).scalar()
            == 1
        )
        c.exec_driver_sql("DELETE FROM agents_memory.claim_content WHERE id=%s", (foreign,))


def test_non_qa_owner_dsn_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "AGENTS_MEMORY_MIGRATE_DSN", "postgresql://o:p@db.internal:5432/agents_memory"
    )
    assert cleanup.main(["--resume", "missing-run", "--evidence-dir", str(tmp_path)]) == 1
```
`tests/acceptance/conftest.py`: `qa_engine` (module scope, `extensions.memory.db.create_engine` on `AGENTS_MEMORY_TEST_QA_DSN`) and `seed_team(owner, members) -> team_id` (inserts `teams` and `memberships` rows; the test removes them).
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_cleanup.py`. Expected: `ImportError: cannot import name 'cleanup'`.
- [x] **Step 3: Implement.**
  - `personas.setup`: register all four user ids in the registry, then mint each personal key with the `cli` child (`--profile local --as <user_id> keys create --label acc --json`, local mode, `AGENTS_MEMORY_DSN` in its env); register the team name, then `POST /am/v1/teams {name: "acc <nonce>"}` as the owner and `registry.add_team`; add `member` and `removed` by `user_id` (both have personal keys, so P3-9 accepts them); mint pinned keys for `member` and `removed`; open a gateway session for `removed` with `PUT /workbench/session`. Every key and cookie goes into `ctx.secrets`.
  - `surfaces`: each client builds its child env with `stack.child_env` (no LLM names) and returns codes only. The CLI child gets `XDG_CONFIG_HOME=<run_dir>/cli` so it never reads the operator's profiles.
  - `scenarios/personas.py`: `REQUIRES = ("AGENTS_MEMORY_DSN", "AGENTS_MEMORY_MIGRATE_DSN")`. It runs the control calls, calls `remove_member`, then the table above, recording one `check` per row and persona.
  - `cleanup.sweep` runs in one owner-DSN transaction per scope in `SWEEP_ORDER`; `residue` counts every table for the registered tenants plus `ragflow_datasets_left` (bound ids still listed by RAGFlow). `main --resume <run_id>` reopens `.acceptance/<run_id>/registry.json` and sweeps.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance` → `0 failed, 0 skipped`.
- [x] **Step 5: Live check.** Standard preamble, then:
  - `RUN --only personas | tail -1` twice → `ACCEPTANCE PASS ... scenarios=1/1 ... residue=0`; `jq '[.checks[]|select(.id|startswith("personas."))]|length' .acceptance/latest/evidence.json` → at least 16 (9 rows for `removed`, 7 for `outsider`, plus the controls); every check `ok: true`.
  - Start `RUN --only personas` and `kill -9` it once `registry.json` lists the team; then `$PY -m scripts.acceptance.cleanup --resume <run_id>` → `{"residue": {...}}` all 0, rc 0.
- [x] **Step 6: Commit.** `git add scripts/acceptance tests/acceptance && git commit -m "test(acceptance): four personas, first-request revocation on every surface, write-ahead guarded cleanup"`

### Task P8-4: Documents scenario and search_documents input bounds
**Findings:** O5-F1, O5-F14   **Depends on:** P8-3, P3-1, P4-3, P4-4

**Files:**
- Modify: `extensions/memory/server_tools_documents.py` (`search_documents`: inline bounds before any index call)
- Create: `scripts/acceptance/scenarios/documents.py` (imports `build_docx`, `build_pdf` from `scripts.ci.realuser.builders` until P8-13 moves the module)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md` (§9 row: `search_documents.top_k` is 1..20, default 5, an exception to D-8's maximum of 200; `query` is 1..2000 characters after strip)
- Test: `extensions/memory/test_server_documents_bounds.py`

**Interfaces:**
- Consumes: `server_auth.acting_as`, `KeyResolver` (P4-3); `RagflowIndex.search_corpus` degraded on transport failure or `code != 0` (P3-1); `_guard`'s degraded-to-warning mapping (P4-3); `_ragflow_test_fake.FakeHttpClient` (P3-1); `repo.bind_dataset` (P3-2).
- Produces: `search_documents(query: str, top_k: int = 5, document_ids: list[str] | None = None, workspace_id: str | None = None)`. A stripped `query` outside 1..2000 characters, or `top_k` outside 1..20, returns `VALIDATION_ERROR` with `details.fields = [{"field": "query"|"top_k", "reason": "out_of_range"}]` and makes no index call. Constants `SEARCH_TOP_K_MAX = 20`, `SEARCH_QUERY_MAX = 2000` in the module.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_server_documents_bounds.py
import asyncio, pytest
from extensions.memory._ragflow_test_fake import FakeHttpClient, FakeResponse
from extensions.memory._repo_test_support import requires_db
from extensions.memory._server_test_support import tool_result
from extensions.memory.ragflow_index import RagflowIndex
from extensions.memory.server import build_server
from extensions.memory.server_auth import KeyResolver, acting_as


def _call(repo, api_key, index, **args):
    server = build_server(repo=repo, index=index)
    with acting_as(KeyResolver(repo).resolve(api_key)):
        return tool_result(asyncio.run(server.call_tool("search_documents", args)))


def _index(repo, base="http://rf", client=None):
    idx = RagflowIndex("ragflow-test-key", base)
    idx.attach_bindings(repo)
    if client is not None:
        idx._client = client
    return idx


@requires_db
@pytest.mark.parametrize(
    "args,field",
    [
        ({"query": "x", "top_k": 0}, "top_k"),
        ({"query": "x", "top_k": 21}, "top_k"),
        ({"query": "q" * 2001}, "query"),
        ({"query": "   "}, "query"),
    ],
)
def test_bounds_rejected_before_any_call(repo, api_key, personal_tenant, args, field):
    repo.bind_dataset(personal_tenant, "ds-1")
    fake = FakeHttpClient()
    out = _call(repo, api_key, _index(repo, client=fake), **args)
    assert (
        out["error"]["code"] == "VALIDATION_ERROR"
        and out["error"]["details"]["fields"][0]["field"] == field
    )
    assert fake.calls == []


@requires_db
def test_unreachable_ragflow_is_warning_without_text(repo, api_key, personal_tenant, free_port):
    repo.bind_dataset(personal_tenant, "ds-1")
    out = _call(repo, api_key, _index(repo, base=f"http://127.0.0.1:{free_port}"), query="x")
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    assert str(free_port) not in str(out) and "ConnectError" not in str(out)


@requires_db
def test_ragflow_code_nonzero_is_warning_without_message(repo, api_key, personal_tenant):
    repo.bind_dataset(personal_tenant, "ds-1")
    fake = FakeHttpClient().script(
        "POST",
        "/retrieval",
        [FakeResponse({"code": 102, "message": "You don't own the dataset ds-1."})],
    )
    out = _call(repo, api_key, _index(repo, client=fake), query="x")
    assert out["results"] == [] and out["warnings"][0]["code"] == "RAGFLOW_UNAVAILABLE"
    assert "own the dataset" not in str(out)
```
`personal_tenant` is the tenant of the `api_key` fixture; add it to `extensions/memory/conftest.py` next to `api_key` if P1-3 did not (one line).
- [x] **Step 2: Run it to verify it fails.** `$PYTEST extensions/memory/test_server_documents_bounds.py`. Expected: the four bounds cases fail (`top_k` 0 and 21 reach the fake; the long and blank queries reach the fake), and the two regression tests pass already (P3-1 and P4-3 closed that half of O5-F1 and all of O5-F14).
- [x] **Step 3: Implement.** At the top of `search_documents`: strip `query`, collect field errors for `query` and `top_k`, and raise `MemoryError(code=VALIDATION_ERROR, details={"fields": [...]})` before resolving the index; values are never echoed. Then write the documents scenario:
  - `REQUIRES = ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL")`; worst case 2 parsed documents.
  - As `owner` in the team: `remember` one note (so a memory projection exists); register then upload `acc-<nonce>-a.docx` and `acc-<nonce>-b.pdf` with `upload_document`; `registry.add_document(dataset_id, document_id)`; `parse_document` both; poll `list_documents` until both report `DONE` (at most 120 s).
  - As `member`: `search_documents` for a phrase from document A → at least 1 result, every `source_ref` is a file name, none matches `^[0-9a-f-]{36}\.txt$` (projections stay out, FEAT-09).
  - `search_documents {top_k: 21}` over HTTP RPC → 400 `VALIDATION_ERROR`, `details.fields[0].field == "top_k"`.
  - `member` passing a document id from the owner's personal workspace in `document_ids` → no results from it.
  - `create_annotation` on document A → success; on a random document id → `NOT_FOUND` with `details.object == "document"` (CRIT-05).
  - `outsider` with `workspace_id: team` → 404 `WORKSPACE_NOT_AVAILABLE`.
- [x] **Step 4: Run to verify it passes.** `$PYTEST extensions/memory/test_server_documents_bounds.py extensions/memory/test_server_schema.py extensions/memory/test_server_corpus_binding.py` → `0 failed`.
- [x] **Step 5: Live check.** Standard preamble, then `RUN --only documents | tail -1` → `ACCEPTANCE PASS ... residue=0`; `jq '.scenarios.documents.documents_parsed' .acceptance/latest/evidence.json` → `2`. And `curl -s -X POST http://127.0.0.1:8009/am/v1/tools/search_documents -H "Authorization: Bearer $AM_KEY" -H 'content-type: application/json' -d '{"query":"x","top_k":21}' | jq -r .error.code` → `VALIDATION_ERROR`.
- [x] **Step 6: Commit.** `git add extensions/memory/server_tools_documents.py extensions/memory/test_server_documents_bounds.py extensions/memory/conftest.py scripts/acceptance/scenarios/documents.py docs/plans/2026-11-19-release-rescue/interface-contract.md && git commit -m "fix(mcp): bound search_documents input before any RAGFlow call; acceptance documents scenario (O5-F1, O5-F14)"`

### Task P8-5: Idempotency-Key reuse with a different request returns CONFLICT
**Findings:** O5-F2   **Depends on:** P8-3, P2-2, P3-5, P4-2

**Files:**
- Create: `extensions/memory/idempotency.py`
- Modify: `extensions/memory/repo_base.py` (`_append_event` gains `request`; its conflict branch calls `idempotency.ensure_same_request`, 5 lines or fewer)
- Modify: `extensions/memory/repo_investigations.py` (`start_investigation`, `record_finding`, `record_ruled_out`, `record_claim_provenance` pass their request fields)
- Modify: `extensions/memory/repo_memories.py` (`record_memory` passes `{content, kind}`; new `memory_for_key`)
- Create: `scripts/acceptance/scenarios/investigations.py`
- Test: `extensions/memory/test_idempotency_conflict.py`

**Interfaces:**
- Consumes: the partial unique index on `investigation_events (tenant, user_id, investigation_id, idempotency_key)`; each projection's `event_id` column; `claim_content` for redactable text; `MemoryError`, `MemoryErrorCode.CONFLICT` (P4-2).
- Produces:

```python
# extensions/memory/idempotency.py
PROJECTED: dict[str, tuple[str, tuple[str, ...]]]   # verb -> (projection table, compared fields)
def fingerprint(fields: Mapping[str, Any]) -> str   # sha256 over canonical JSON: sorted keys, NFC, stripped strings
def stored_fingerprint(conn: sa.Connection, verb: str, event_id: str) -> str | None   # None when content is redacted or forgotten
def find_event(conn: sa.Connection, scope: Scope, key: str) -> tuple[str, str] | None   # (event_id, verb)
def ensure_same_request(conn: sa.Connection, *, event_id: str, stored_verb: str, verb: str,
                        request: Mapping[str, Any] | None) -> None
    # different verb, or fingerprints differ -> MemoryError(code=CONFLICT, details={"object": "idempotency_key"})
# repo_base._Base
def _append_event(self, conn, scope, verb, payload, idempotency_key, request: Mapping[str, Any] | None = None) -> tuple[str, bool]
# repo_memories._Memories
def memory_for_key(self, scope: Scope, idempotency_key: str) -> dict | None   # {memory_id, content, kind} or None
```

| Verb | Projection | Compared fields |
|---|---|---|
| `investigation_started` | `investigation_events` payload | `title` |
| `finding_recorded` | `findings` | `summary`, `status`, `detail` |
| `ruled_out_recorded` | `ruled_out` | `direction`, `reason` |
| `provenance_recorded` | `claim_provenance` + `claim_content` | `claim`, `stance`, `source_ref`, `quote` |
| `memory_recorded` | `memories` + `claim_content` | `content`, `kind` |

There is no fingerprint column, migration or secret: both sides are hashed at compare time. A projection whose content was redacted or forgotten returns `None`, and the replay returns the existing id.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_idempotency_conflict.py
import pytest
from extensions.memory._repo_test_support import requires_db
from extensions.memory.errors import MemoryError


def _conflict(fn):
    with pytest.raises(MemoryError) as e:
        fn()
    assert e.value.code.value == "CONFLICT" and e.value.details == {"object": "idempotency_key"}


@requires_db
def test_same_key_same_request_replays(repo, inv_scope):
    a = repo.record_finding(inv_scope, summary="s", detail={"a": 1}, idempotency_key="k1")
    b = repo.record_finding(inv_scope, summary="s", detail={"a": 1}, idempotency_key="k1")
    assert a["finding_id"] == b["finding_id"]


@requires_db
def test_finding_same_summary_different_detail_conflicts(repo, inv_scope):
    repo.record_finding(inv_scope, summary="s", detail={"a": 1}, idempotency_key="k2")
    _conflict(
        lambda: repo.record_finding(inv_scope, summary="s", detail={"a": 2}, idempotency_key="k2")
    )


@requires_db
def test_key_reused_by_another_verb_conflicts(repo, inv_scope):
    repo.record_finding(inv_scope, summary="s", idempotency_key="k3")
    _conflict(lambda: repo.record_ruled_out(inv_scope, direction="d", idempotency_key="k3"))


@requires_db
def test_remember_same_key_different_content_conflicts(repo, personal_scope):
    repo.record_memory(personal_scope, "alpha", idempotency_key="k4")
    _conflict(lambda: repo.record_memory(personal_scope, "beta", idempotency_key="k4"))
    assert repo.memory_for_key(personal_scope, "k4")["content"] == "alpha"


@requires_db
def test_forgotten_content_replays_existing_id(repo, personal_scope):
    m = repo.record_memory(personal_scope, "gamma", idempotency_key="k5")
    repo.forget_by_id(personal_scope, m["memory_id"])
    assert (
        repo.record_memory(personal_scope, "other", idempotency_key="k5")["memory_id"]
        == m["memory_id"]
    )


def test_fingerprint_normalizes():
    from extensions.memory.idempotency import fingerprint

    assert fingerprint({"b": " x ", "a": "é"}) == fingerprint({"a": "é", "b": "x"})
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST extensions/memory/test_idempotency_conflict.py`. Expected: the two replay tests pass, the three conflict tests fail with `DID NOT RAISE`, and `test_fingerprint_normalizes` fails with `ModuleNotFoundError`.
- [x] **Step 3: Implement.** `_append_event`'s conflict branch selects `(id, verb)` instead of `id` and calls `ensure_same_request(conn, event_id=..., stored_verb=..., verb=verb, request=request)` when `request` is given. Each record verb passes the compared fields of its row in the table. `memory_for_key` uses `find_event` and joins `memories` and `claim_content` on the event id. Then the investigations scenario:
  - `REQUIRES = ("AGENTS_MEMORY_DSN",)`; the narrative leg also needs `AM_ACCEPT_LLM_MODEL` and an LLM key, and reserves 1 call.
  - In the team workspace, through four surfaces: `start_investigation` (HTTP RPC) with key `K`; `record_finding` (remote MCP); `record_ruled_out` (CLI); `record_claim_provenance` (Skill).
  - Replaying each with the same key and request returns the same id; the Skill with `K` and a different `summary` exits 7 (`CONFLICT`); HTTP RPC with a different summary → 409 `CONFLICT`, `details.object == "idempotency_key"`.
  - `member` reads the owner's finding through `recall_investigation` (team shared reads).
  - Narrative leg: a stdio child built with `child_env("stdio", {"AGENTS_MEMORY_RECALL_MODEL": model}, llm=True)` calls `recall_investigation`; the check passes when there is no `NARRATIVE_FALLBACK` warning (P8-7); the budget is charged 1 call and the worst-case tokens.
- [x] **Step 4: Run to verify it passes.** `$PYTEST extensions/memory/test_idempotency_conflict.py extensions/memory/test_repo_recall.py extensions/memory/test_repo_provenance.py` → `0 failed`; `bash scripts/ci/run_memory_gates.sh` → `0 failed` (the idempotency gate still holds).
- [x] **Step 5: Live check.** Standard preamble, then `RUN --only investigations | tail -1` → `ACCEPTANCE PASS ... model_calls=<=1/20 ... residue=0`. The narrative leg's check is skipped as `not_configured` when `AM_ACCEPT_LLM_MODEL` is unset (it becomes required in P8-8's `--require all`).
- [x] **Step 6: Commit.** `git add extensions/memory/idempotency.py extensions/memory/repo_base.py extensions/memory/repo_investigations.py extensions/memory/repo_memories.py extensions/memory/test_idempotency_conflict.py scripts/acceptance/scenarios/investigations.py && git commit -m "fix(memory): idempotency key reuse with a different verb or request is CONFLICT; acceptance investigations (O5-F2)"`

### Task P8-6: Assistant hardening: replay after authorization, outage as a warning, deadline
**Findings:** O5-F3, O5-F4, O5-F5   **Depends on:** P8-5, P4-7, P4-2

**Files:**
- Modify: `extensions/custom_services/langchain_agent/agent_graph.py` (deadline, usage, a degraded recall becomes a warning with `corpus_dataset_id=""`, `persist` takes `idempotency_key`, failures carry a `reason`)
- Modify: `extensions/custom_services/langchain_agent/orchestrator.py` (`run_agent_step` replay and usage; `stored_reply`)
- Modify: `extensions/custom_services/langchain_agent/app_routes_agent.py` (`Idempotency-Key` header, replay after `resolve_workspace_for`, `MODEL_UNAVAILABLE` mapping, response fields)
- Modify: `extensions/memory/error_catalog.py` (`MODEL_UNAVAILABLE` row; see Deviations)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md` (§9 rows: the `Idempotency-Key` header and `usage`, `warnings`, `replayed` on `/am/v1/agent/messages`; `MODEL_UNAVAILABLE`; `AGENTS_MEMORY_AGENT_DEADLINE_S`)
- Test: `extensions/custom_services/langchain_agent/test_agent_budget.py`, `extensions/custom_services/langchain_agent/test_agent_route_replay_authz.py`

**Interfaces:**
- Consumes: `repo.memory_for_key`, the `CONFLICT` behavior of `record_memory` (P8-5); `resolve_workspace_for` (P0-8); P4-7's response `{thread_id, reply, citations, recalled, memory_id, engine, workspace_id}`.
- Produces:

```python
# agent_graph.py
REASONS = ("not_configured", "timeout", "rate_limited", "bad_response", "tool_limit", "citation_invalid")
class AgentUnavailable(RuntimeError):
    def __init__(self, message: str, *, reason: str = "bad_response") -> None
def deadline_seconds(env: Mapping[str, str]) -> float          # AGENTS_MEMORY_AGENT_DEADLINE_S, default 60, clamped 1..300
class Deadline:
    def __init__(self, seconds: float) -> None
    def call_timeout(self, cap: float = 30.0) -> float          # min(cap, remaining); <= 0 raises AgentUnavailable(reason="timeout")
def add_usage(usage: dict[str, int], response_json: Mapping | None) -> None   # model_calls += 1 always; tokens when present
def run_graph_step(principal, thread_id, message, repo, *, reply=None, system_prompt=None,
                   idempotency_key: str | None = None) -> dict   # adds usage, warnings
# orchestrator.py
def stored_reply(content: str, message: str) -> str | None     # exact prefix f"user said: {message}\nassistant said: "
def run_agent_step(principal, thread_id, message, repo, *, prompt_template=None,
                   idempotency_key: str | None = None) -> dict  # adds replayed, usage, warnings
```

Route rules for `POST /am/v1/agent/messages`:
- `Idempotency-Key` is optional, 1-128 characters of `[A-Za-z0-9._:-]`; otherwise 400 `VALIDATION_ERROR` with `field: "idempotency_key"`. The ledger key is `agent:<key>`.
- Order: live principal, then `resolve_workspace_for(identity, workspace_id)`, then the template, then `run_agent_step`. A removed member's replay therefore gets 404 `WORKSPACE_NOT_AVAILABLE` and never sees the stored reply.
- Replay, memory mode: the stored content must equal `user said: {message}`; the response returns the stored `memory_id`, a freshly rendered recall reply and `replayed: true`, and writes nothing. LLM mode: `stored_reply` must match; the reply is returned with no model call and `usage` zeros. A different message → 409 `CONFLICT`, `details.object == "idempotency_key"`.
- Two concurrent first requests with one key may both call the model; only one row is written (documented, not locked).
- `AgentUnavailable` → 503 `MODEL_UNAVAILABLE` with `details.reason` from `REASONS` and the catalog `Retry-After: 30`; no upstream or exception text.
- A RAGFlow failure in LLM mode → 200 with `warnings: [RAGFLOW_UNAVAILABLE]` and a memory-only reply (no tool path).
- Response: P4-7's fields plus `usage {model_calls, prompt_tokens, completion_tokens}`, `warnings` and `replayed`.

| Catalog row | http | exit | en | zh | hint_en | hint_zh |
|---|---|---|---|---|---|---|
| MODEL_UNAVAILABLE | 503 | 4 | The model did not return a usable answer. | 模型未返回可用的回答。 | See details.reason, then retry later. | 请查看 details.reason，稍后重试。 |

- [x] **Step 1: Write the failing test**
```python
# extensions/custom_services/langchain_agent/test_agent_budget.py
import pytest
from extensions.custom_services.langchain_agent import agent_graph as g, orchestrator as o
from extensions.memory._repo_test_support import requires_db
from extensions.memory.errors import MemoryError


def test_deadline_caps_call_timeout_and_expires():
    d = g.Deadline(0.05)
    assert 0 < d.call_timeout(cap=30) <= 0.05
    import time

    time.sleep(0.06)
    with pytest.raises(g.AgentUnavailable) as e:
        d.call_timeout()
    assert e.value.reason == "timeout"


@pytest.mark.parametrize(
    "raw,want", [(None, 60.0), ("0", 1.0), ("999", 300.0), ("abc", 60.0), ("12", 12.0)]
)
def test_deadline_seconds(raw, want):
    assert (
        g.deadline_seconds({} if raw is None else {"AGENTS_MEMORY_AGENT_DEADLINE_S": raw}) == want
    )


def test_add_usage_counts_calls_without_usage_field():
    u = {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    g.add_usage(u, None)
    g.add_usage(u, {"usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    assert u == {"model_calls": 2, "prompt_tokens": 10, "completion_tokens": 5}


def test_llm_reply_recovered_by_exact_prefix():
    msg = "q\nassistant said: tricky"
    assert o.stored_reply(f"user said: {msg}\nassistant said: real answer", msg) == "real answer"
    assert o.stored_reply("user said: other\nassistant said: x", msg) is None


@requires_db
def test_memory_mode_replay_returns_same_row_without_write(repo, team_principal, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    a = o.run_agent_step(team_principal, "t1", "hello", repo, idempotency_key="agent:K")
    n = _memory_count(repo, team_principal)
    b = o.run_agent_step(team_principal, "t1", "hello", repo, idempotency_key="agent:K")
    assert (
        b["recorded_memory_id"] == a["recorded_memory_id"] and b["replayed"] and not a["replayed"]
    )
    assert _memory_count(repo, team_principal) == n


@requires_db
def test_replay_with_other_message_conflicts(repo, team_principal, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    o.run_agent_step(team_principal, "t2", "one", repo, idempotency_key="agent:K2")
    with pytest.raises(MemoryError) as e:
        o.run_agent_step(team_principal, "t2", "two", repo, idempotency_key="agent:K2")
    assert e.value.code.value == "CONFLICT"


@requires_db
def test_llm_mode_ragflow_down_is_warning(repo, team_principal, free_port, monkeypatch):
    monkeypatch.setenv("RAGFLOW_BASE_URL", f"http://127.0.0.1:{free_port}")
    out = g.run_graph_step(
        team_principal, "t3", "q", repo, reply=lambda m, mem, corpus: "memory only answer"
    )
    assert out["corpus"] == [] and [w["code"] for w in out["warnings"]] == ["RAGFLOW_UNAVAILABLE"]
```
```python
# extensions/custom_services/langchain_agent/test_agent_route_replay_authz.py
@requires_db
def test_removed_member_replay_is_closed(
    team_with_member, monkeypatch
):  # _teams_api_support (P4-2)
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    body = {"thread_id": "t", "message": "secret plan", "workspace_id": team_with_member.team}
    ok = team_with_member.member.post(
        "/am/v1/agent/messages", json=body, headers={"Idempotency-Key": "K"}
    )
    assert ok.status_code == 200 and ok.json()["replayed"] is False and "usage" in ok.json()
    team_with_member.owner.delete(
        team_with_member.fmt("/am/v1/teams/{t}/members/") + team_with_member.member_id
    )
    r = team_with_member.member.post(
        "/am/v1/agent/messages", json=body, headers={"Idempotency-Key": "K"}
    )
    assert (
        r.status_code == 404
        and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
        and "secret plan" not in r.text
    )


@requires_db
def test_bad_key_and_model_failure_codes(team_with_member, monkeypatch):
    r = team_with_member.member.post(
        "/am/v1/agent/messages",
        json={"thread_id": "t", "message": "m"},
        headers={"Idempotency-Key": "has space"},
    )
    assert (
        r.status_code == 400
        and r.json()["error"]["details"]["fields"][0]["field"] == "idempotency_key"
    )
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "llm")
    for n in ("OPENAI_API_KEY", "RAGFLOW_LLM_API_KEY"):
        monkeypatch.delenv(n, raising=False)
    r = team_with_member.member.post(
        "/am/v1/agent/messages", json={"thread_id": "t", "message": "m"}
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "MODEL_UNAVAILABLE"
    assert (
        r.json()["error"]["details"]["reason"] == "not_configured"
        and r.headers["retry-after"] == "30"
    )
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST extensions/custom_services/langchain_agent/test_agent_budget.py extensions/custom_services/langchain_agent/test_agent_route_replay_authz.py`. Expected: `AttributeError: module ... has no attribute 'Deadline'`, `TypeError: run_agent_step() got an unexpected keyword argument 'idempotency_key'`, and the route tests fail on the missing `replayed` field and the old 503 code.
- [x] **Step 3: Implement** as listed. `run_graph_step` creates one `Deadline(deadline_seconds(os.environ))` and every `httpx.Client` call uses `timeout=deadline.call_timeout()`; the tool loop keeps its limit of 3 tool calls and raises `reason="tool_limit"` above it; the citation checks raise `reason="citation_invalid"`; a provider 429 raises `reason="rate_limited"`; missing credentials raise `reason="not_configured"`. `persist` and the memory-mode write pass `idempotency_key`. `run_agent_step` looks up `repo.memory_for_key` before any recall or model call.
- [x] **Step 4: Run to verify it passes.** The Step 2 command, then `$PYTEST extensions/custom_services/langchain_agent tests/test_agent_graph.py tests/test_orchestrator_slice_e2e.py tests/test_api_v1.py -m "not e2e"` → `0 failed`; `$PYTEST tests/test_error_catalog.py` → passed (the new row has both languages).
- [x] **Step 5: Live check.** Standard preamble, platform on `:8009` in memory mode:
  - `curl -s -X POST http://127.0.0.1:8009/am/v1/agent/messages -H "Authorization: Bearer $AM_KEY" -H 'Idempotency-Key: p86' -H 'content-type: application/json' -d '{"thread_id":"p86","message":"hi"}' | jq -c '[.replayed,.memory_id]'` → `[false,"<id>"]`; the same command again → `[true,"<same id>"]`; with `"message":"other"` → `jq -r .error.code` prints `CONFLICT`.
  - The LLM legs run in P8-8.
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/agent_graph.py extensions/custom_services/langchain_agent/orchestrator.py extensions/custom_services/langchain_agent/app_routes_agent.py extensions/memory/error_catalog.py extensions/custom_services/langchain_agent/test_agent_budget.py extensions/custom_services/langchain_agent/test_agent_route_replay_authz.py docs/plans/2026-11-19-release-rescue/interface-contract.md && git commit -m "fix(agent): deadline, usage, authorization-first idempotent replay, RAGFlow outage as a warning (O5-F3..F5)"`

### Task P8-7: Recall narrative bounds and fallback
**Findings:** O5-F6   **Depends on:** P2-1, P4-2, P4-3

**Files:**
- Modify: `extensions/memory/recall_llm.py` (`_narrate_body`, bounded payload, `max_tokens`, `warnings` on fallback)
- Modify: `extensions/memory/repo_models.py` (`Recall.warnings`) and `extensions/memory/repo_reads.py` (pass the narrative's `warnings` into `Recall`); see Deviations
- Modify: `extensions/memory/server_tools_investigations.py` (`recall_investigation` merges `Recall.warnings` into the result's `warnings`)
- Modify: `extensions/memory/error_catalog.py` (`WARNINGS["NARRATIVE_FALLBACK"]`)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md` (§9 row: the `NARRATIVE_FALLBACK` warning)
- Test: `extensions/memory/test_recall_llm_bounds.py`

**Interfaces:**
- Consumes: `error_catalog.warning(code)` (P4-2); `SalientSlice` (`recall_select.py`).
- Produces:

```python
NARRATIVE_MAX_TOKENS = 800
PROMPT_MAX_CHARS = 24_000        # serialized slice payload; each string field truncated to 2000 characters first
def _narrate_body(cfg: LLMConfig, payload: Mapping[str, Any]) -> dict   # the /chat/completions JSON body
def narrate(slice_, *, client=None, config=None) -> dict
    # unchanged envelope; adds "warnings": [warning("NARRATIVE_FALLBACK")] when a client existed (injected or
    # built from a usable config) and the heuristic was used because of an error, a non-JSON answer or invalid citations
# repo_models.Recall gains: warnings: list[dict] = field(default_factory=list)
```

`WARNINGS["NARRATIVE_FALLBACK"] = ("The model summary was unavailable; showing the structured summary.", "模型摘要不可用，显示结构化摘要。")`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_recall_llm_bounds.py
import json
from extensions.memory import recall_llm as r
from extensions.memory.recall_select import SalientSlice

CFG = r.LLMConfig(base_url="http://127.0.0.1:1/v1", api_key="k", model="m")


def test_body_caps_tokens_and_prompt():
    big = {"what_matters_now": ["x" * 50_000] * 20, "citations": []}
    body = r._narrate_body(CFG, big)
    assert body["max_tokens"] == 800
    assert len(body["messages"][1]["content"]) <= r.PROMPT_MAX_CHARS


def test_refused_connection_falls_back_with_warning(free_port):
    cfg = r.LLMConfig(base_url=f"http://127.0.0.1:{free_port}/v1", api_key="k", model="m")
    out = r.narrate(SalientSlice("inv-1"), config=cfg)
    assert out["what_matters_now"] and [w["code"] for w in out["warnings"]] == [
        "NARRATIVE_FALLBACK"
    ]
    assert str(free_port) not in json.dumps(out)


def test_invalid_citation_falls_back_with_warning():
    out = r.narrate(SalientSlice("inv-1"), client=lambda p: {"why": "see [99]"}, config=CFG)
    assert [w["code"] for w in out["warnings"]] == ["NARRATIVE_FALLBACK"]


def test_no_model_configured_is_not_a_fallback():
    out = r.narrate(
        SalientSlice("inv-1"), config=r.LLMConfig(base_url=None, api_key=None, model="m")
    )
    assert "warnings" not in out
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST extensions/memory/test_recall_llm_bounds.py`. Expected: `AttributeError: _narrate_body`, and `KeyError: 'warnings'` on the two fallback tests.
- [x] **Step 3: Implement.** Move the body construction out of `_build_httpx_client._call` into `_narrate_body` (truncate each string, then cap the serialized payload at `PROMPT_MAX_CHARS`, then `max_tokens: 800`). `narrate` adds the warning on each fallback branch. `repo_reads.recall` passes `envelope.get("warnings", [])` into `Recall`, and `recall_investigation` appends them to the result's `warnings`.
- [x] **Step 4: Run to verify it passes.** `$PYTEST extensions/memory/test_recall_llm_bounds.py extensions/memory/test_recall_llm.py extensions/memory/test_repo_recall.py` → `0 failed`; `$PYTEST extensions/memory -m "not e2e"` → `0 failed`.
- [x] **Step 5: Live check.** Standard preamble, then `AGENTS_MEMORY_RECALL_MODEL=does-not-exist RUN --only investigations` → `ACCEPTANCE FAIL` with the check `investigations.narrative` failing on `NARRATIVE_FALLBACK`; with `AGENTS_MEMORY_RECALL_MODEL` unset (the suite passes `$AM_ACCEPT_LLM_MODEL`) → `ACCEPTANCE PASS`.
- [x] **Step 6: Commit.** `git add extensions/memory/recall_llm.py extensions/memory/repo_models.py extensions/memory/repo_reads.py extensions/memory/server_tools_investigations.py extensions/memory/error_catalog.py extensions/memory/test_recall_llm_bounds.py docs/plans/2026-11-19-release-rescue/interface-contract.md && git commit -m "fix(memory): bound recall narrative tokens and flag the fallback (O5-F6)"`

### Task P8-8: Assistant scenario
**Findings:** none (verifies FEAT-06, ARCH-08 and INTE-04 live, and O5-F3 to O5-F5)   **Depends on:** P8-3, P8-6, P8-7

**Files:**
- Create: `scripts/acceptance/scenarios/assistant.py`
- Modify: `tests/acceptance/test_kit.py` (append)

**Interfaces:**
- Consumes: `POST /am/v1/agent/messages` with `usage`, `warnings`, `replayed` (P8-6); `stack.boot_platform` with `AGENTS_MEMORY_AGENT_MODE` and `AGENTS_MEMORY_AGENT_DEADLINE_S` overrides (P8-1); `POST /am/v1/tools/create_prompt_template` (P4-5).
- Produces: `scenarios/assistant.py` with `REQUIRES = ("AM_ACCEPT_LLM_MODEL",)` plus one of `OPENAI_API_KEY` / `RAGFLOW_LLM_API_KEY`, and `def reserve_or_fail(ctx: Ctx, check_id: str, calls: int) -> bool`, which records a failed check with `reason="budget_exhausted"` when `ctx.budget.reserve(calls)` is False.

Legs (call reservations are hard; tokens are charged from `usage`, or the worst case when it is missing):

| Leg | Platform | Reserve | Expected |
|---|---|---|---|
| memory | `AGENTS_MEMORY_AGENT_MODE=memory` | 0 | `member` in the team: 200, `engine` `memory-slice`; replay with the same key → `replayed: true`, same `memory_id`; `removed` replaying its earlier key → 404 `WORKSPACE_NOT_AVAILABLE` |
| llm.cite | `llm`, LLM env | 4 | 200, `engine` `langgraph`, every `[C<n>]` in the reply is in `citations`, `usage.model_calls` between 1 and 4 |
| llm.replay | `llm` | 0 | same key → `replayed: true`, same reply, `usage.model_calls == 0` |
| llm.template | `llm` | 4 | a team prompt template applies (200); `outsider` with the template id → 404 before any model call |
| llm.deadline | `llm`, `AGENTS_MEMORY_AGENT_DEADLINE_S=1` | 4 | 503 `MODEL_UNAVAILABLE`, `details.reason == "timeout"`, no new memory row; charged at worst case |
| llm.ragflow_down | `llm`, `RAGFLOW_BASE_URL` at a closed port | 1 | 200 with `warnings[0].code == "RAGFLOW_UNAVAILABLE"` and a memory-only reply |

Retrieval in the `llm.cite` leg still uses `ragflow_mcp` with the service key; P10-7 moves it to `repo.search_corpus` and updates this scenario.

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_kit.py (append)
def test_assistant_reserve_refuses_when_budget_low(tmp_path):
    from scripts.acceptance.scenarios import assistant

    ctx = kit.Ctx.new(
        evidence_dir=tmp_path, budget=kit.Budget(max_model_calls=2, max_tokens=80_000)
    )
    assert assistant.reserve_or_fail(ctx, "assistant.llm.cite", 4) is False
    assert ctx.checks[-1] == {"id": "assistant.llm.cite", "ok": False, "reason": "budget_exhausted"}
    assert ctx.budget.used["model_calls"] == 0


def test_assistant_worst_case_fits_default_budget():
    assert sum(main.WORST_CASE[s]["model_calls"] for s in main.SCENARIOS) <= 20
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_kit.py -k assistant`. Expected: `ImportError: cannot import name 'assistant'`.
- [x] **Step 3: Implement** the legs above. Each leg boots its own short-lived platform with `child_env("platform", overrides, llm=leg_needs_llm)`, so memory-mode and closed-port platforms never hold model keys. Every leg runs `reserve_or_fail` before its first request and `ctx.budget.charge(resp.json().get("usage", {}), held=n, missing_tokens=n * 4000)` after it; an exhausted budget stops the scenario.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance/test_kit.py` → `0 failed`.
- [x] **Step 5: Live check.** Standard preamble, then:
  - `RUN --only assistant | tail -1` → `ACCEPTANCE PASS ... model_calls=<u>/20 ... residue=0`, with `<u>` at most 13.
  - `RUN --only assistant --max-model-calls 2; echo rc=$?` → `ACCEPTANCE FAIL`, the evidence has the check `assistant.llm.cite` with `reason: budget_exhausted`, `residue=0`, `rc=1`.
- [x] **Step 6: Commit.** `git add scripts/acceptance/scenarios/assistant.py tests/acceptance/test_kit.py && git commit -m "test(acceptance): assistant scenario with a real model, authorization-first replay and the cost guard"`

### Task P8-9: A2A hardening and scenario
**Findings:** O5-F7, O5-F8, O5-F9, O5-F15, O5-F16   **Depends on:** P8-3, P4-7, P6-1

**Files:**
- Modify: `extensions/custom_services/langchain_agent/a2a_web.py` (workspace-aware ACL, `allowed_targets`, nested `ask_peer` check, 256 KiB peer body cap, `A2A_WEB_CALLER_ID` stays `agent_web`)
- Modify: `extensions/testing/demo_agent/demo_state.py` (`_load_config` and `verify_caller`: no `sk_test_key` fallback, no yaml `api_key` fallback, no `sk_a2a_` prefix bypass; `external_callers` load caller keys)
- Modify: `config/test_agents.yaml` (delete every `api_key` line and the comment that describes them; add `external_callers: [agent_web]`; add `agent_web` to `agent_alpha.can_be_called_by`)
- Modify: `docker-compose.test.yml` (every service: replace `env_file` with an explicit `environment:` list; agents get `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY` and the fleet DB password only)
- Modify: `tests/test_compose_env.py` (append), `docs/usage/platform-deployment.md` (the A2A peers section: `allowed_targets`, `A2A_WEB_KEY`, `external_callers`, and that fleet containers receive A2A keys only)
- Modify: `docs/plans/2026-11-19-release-rescue/interface-contract.md` (§9 row: optional `workspace_id` on the A2A routes, `allowed_targets`, the nested check and the 256 KiB cap)
- Create: `scripts/acceptance/scenarios/a2a.py`
- Test: `extensions/custom_services/langchain_agent/test_a2a_web.py`, `extensions/testing/test_demo_agent_auth.py`

**Interfaces:**
- Consumes: P4-7's `/am/v1/a2a/peers`, `/am/v1/a2a/peers/{peer_id}/skills`, `/am/v1/a2a/peers/{peer_id}/calls` and the `PEER_*` codes; `resolve_workspace_for` (P0-8).
- Produces:

```python
# a2a_web.py
MAX_PEER_BODY_BYTES = 262_144
def nested_allowed(peer: Mapping, action: str, params: Mapping) -> bool
    # action != "ask_peer" -> True; else params["action"] in peer["allowed_actions"], != "ask_peer",
    # and params["target"] in peer["allowed_targets"] (default [])
# peers JSON entries gain "allowed_targets": list[str] (optional, default [])
# GET /am/v1/a2a/peers?workspace_id=, GET .../skills?workspace_id=, POST .../calls {action, params, workspace_id?}
#   the ACL checks allowed_tenants against the resolved workspace and allowed_users against user_id
# nested check fails -> 403 PEER_ACL_DENIED; peer body over the cap -> 502 PEER_CALL_FAILED, details.reason "response_too_large"
# demo_state.py
#   own key: the agent's env key only (no A2A_API_KEY default); caller keys: env keys of agents and external_callers only
#   verify_caller: unknown caller -> False in every mode
```

- [x] **Step 1: Write the failing test**
```python
# extensions/custom_services/langchain_agent/test_a2a_web.py (append)
def test_ask_peer_nested_action_and_target_must_be_allowed():
    peer = {"allowed_actions": ["health_check", "ask_peer"], "allowed_targets": ["agent_beta"]}
    assert (
        a2a_web.nested_allowed(peer, "ask_peer", {"target": "agent_beta", "action": "health_check"})
        is True
    )
    assert (
        a2a_web.nested_allowed(peer, "ask_peer", {"target": "agent_beta", "action": "chat"})
        is False
    )
    assert (
        a2a_web.nested_allowed(
            peer, "ask_peer", {"target": "agent_gamma", "action": "health_check"}
        )
        is False
    )
    assert (
        a2a_web.nested_allowed(peer, "ask_peer", {"target": "agent_beta", "action": "ask_peer"})
        is False
    )
    assert a2a_web.nested_allowed(peer, "health_check", {}) is True


def test_nested_chat_is_403(client, recording_peer):
    r = client.post(
        "/am/v1/a2a/peers/alpha/calls",
        json={"action": "ask_peer", "params": {"target": "agent_beta", "action": "chat"}},
    )
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "PEER_ACL_DENIED"
        and recording_peer.calls == []
    )


def test_oversized_peer_body_is_502(client, peer_returning_bytes):
    peer_returning_bytes(300_000)
    r = client.post("/am/v1/a2a/peers/alpha/calls", json={"action": "health_check", "params": {}})
    assert r.status_code == 502 and r.json()["error"]["details"]["reason"] == "response_too_large"


@requires_db
def test_acl_follows_selected_workspace(
    member_client_with_team_peer,
):  # peer allowed_tenants == [team]
    c = member_client_with_team_peer
    assert c.get("/am/v1/a2a/peers").json()["peers"] == []
    assert [
        p["id"] for p in c.get("/am/v1/a2a/peers", params={"workspace_id": c.team}).json()["peers"]
    ] == ["alpha"]
```
```python
# extensions/testing/test_demo_agent_auth.py (append)
def test_no_sk_test_key_and_no_prefix_bypass(monkeypatch, load_state):
    for v in ("A2A_ALPHA_KEY", "A2A_API_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY"):
        monkeypatch.delenv(v, raising=False)
    st = load_state(agent_id="agent_alpha", config=None)
    assert st.verify_caller("agent_alpha", "sk_test_key") is False
    assert st.verify_caller("agent_x", "sk_a2a_anything_CHANGEME") is False


def test_external_caller_registered_from_env(monkeypatch, load_state):
    monkeypatch.setenv("A2A_WEB_KEY", "sk_a2a_web_CHANGEME")
    st = load_state(agent_id="agent_alpha")  # the repo config/test_agents.yaml
    assert st.verify_caller("agent_web", "sk_a2a_web_CHANGEME") and st.caller_allowed("agent_web")
    assert "agent_web" not in st.other_agents
```
```python
# tests/test_compose_env.py (append)
def test_fleet_has_no_env_file_and_only_a2a_keys():
    c = yaml.safe_load((ROOT / "docker-compose.test.yml").read_text())
    assert all("env_file" not in s for s in c["services"].values())
    env = c["services"]["agent-alpha"]["environment"]
    names = {e.split("=", 1)[0] for e in env} if isinstance(env, list) else set(env)
    assert not {
        n for n in names if re.search(r"RAGFLOW|OPENAI|SUPABASE|DASHSCOPE|AGENTS_MEMORY_DSN", n)
    }
    assert {"A2A_ALPHA_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY"} <= names
```
`load_state` is the existing demo-agent fixture in `test_demo_agent_auth.py`; it gains a `config` argument (`None` means no config file).
- [x] **Step 2: Run it to verify it fails.** `$PYTEST extensions/custom_services/langchain_agent/test_a2a_web.py extensions/testing/test_demo_agent_auth.py tests/test_compose_env.py`. Expected: `AttributeError: nested_allowed`; `sk_test_key` and the prefix bypass accepted; `agent_web` unknown; the compose test finds `env_file`.
- [x] **Step 3: Implement** as listed. `call_peer` checks `nested_allowed` before any peer request, streams the peer response with `client.stream(...)` and stops reading at `MAX_PEER_BODY_BYTES + 1`. The A2A routes call `resolve_workspace_for(identity, workspace_id)` and compare the resolved workspace with `allowed_tenants`. The scenario:
  - `REQUIRES = ("A2A_ALPHA_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY")` and `--fleet up` or `--fleet existing`.
  - It boots a platform whose `A2A_WEB_PEERS_JSON` holds one peer `alpha` at `http://127.0.0.1:8010` with `agent_id: agent_alpha`, `api_key: $A2A_WEB_KEY`, `allowed_actions: ["health_check", "ask_peer"]`, `allowed_targets: ["agent_beta"]`, `allowed_tenants: [<team>]`.
  - Checks: `member` with `workspace_id=team` lists `alpha`, `outsider` lists none and gets 404 on calls; `health_check` → 200 `status: success` with matching `trace_id`; `chat` → 403 `PEER_ACL_DENIED`; `ask_peer {target: agent_beta, action: health_check}` → 200; `ask_peer {action: chat}` → 403; `ask_peer {target: agent_gamma}` → 403; `removed` with `workspace_id=team` → 404 `WORKSPACE_NOT_AVAILABLE`.
  - `docker exec test_agent_alpha env` lists no name matching `RAGFLOW|OPENAI|SUPABASE|DASHSCOPE`, and `A2A_AGENT_LLM` is absent or `0`.
  - Peer outage, only under `--fleet up`: `docker stop test_agent_alpha`, then a call → 502 `PEER_UNAVAILABLE`; `docker start test_agent_alpha` and wait for `/health`.
- [x] **Step 4: Run to verify it passes.** The Step 2 command → `0 failed`; `$PYTEST extensions/testing tests/test_compose_env.py` → `0 failed`. `docker compose --env-file secrets.env.example -f docker-compose.test.yml config --quiet` reports only the `:?` required-key errors.
- [x] **Step 5: Live check.** Standard preamble, then `RUN --fleet up --only a2a | tail -1` → `ACCEPTANCE PASS ... residue=0`, then `docker ps -a --format '{{.Names}}' | grep -c '^test_'` → `0`. With a fleet already running, `RUN --fleet up --only a2a; echo rc=$?` refuses before any change (`rc=1`, a check `a2a.fleet_preexisting`), and the running fleet is untouched.
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/a2a_web.py extensions/custom_services/langchain_agent/test_a2a_web.py extensions/testing/demo_agent/demo_state.py extensions/testing/test_demo_agent_auth.py config/test_agents.yaml docker-compose.test.yml tests/test_compose_env.py docs/usage/platform-deployment.md docs/plans/2026-11-19-release-rescue/interface-contract.md scripts/acceptance/scenarios/a2a.py && git commit -m "fix(a2a): workspace-aware ACL, nested ask_peer check, capped peer bodies, registered agent_web, no placeholder keys, fleet env allowlist"`

### Task P8-10: Retention scenario
**Findings:** none (verifies FEAT-08, TEST-08, CRIT-05 and FEAT-09 live)   **Depends on:** P8-4, P3-7, P3-8, P4-6, P4-10, P6-6

**Files:**
- Create: `scripts/acceptance/scenarios/retention.py`

**Interfaces:**
- Consumes: `PUT /am/v1/teams/{t}/retention`, `POST /am/v1/teams/{t}/retention/runs` (P4-6); `am teams retention run <team-id> --dry-run` (P4-10); `retention.enforce_team_retention(bind, index, *, team, actor, dry_run, reference_time)` (P3-7); `retention_documents.purge_archived_team` (P3-8); `DELETE /am/v1/teams/{t} {confirm_name}` (P4-6); `kit.Registry.documents()`.
- Produces: `scenarios/retention.py` with `REQUIRES = ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL")` and `def native_delete_allowed(registry: Registry, bound_dataset_id: str, dataset_id: str, document_id: str) -> bool`.

Rules: documents are uploaded and never parsed (0 parsed documents, so no embedding cost). A native RAGFlow delete runs only when `native_delete_allowed` is true: `(dataset_id, document_id)` is in the registry and `dataset_id` equals the team's bound documents dataset. In-process enforcement runs only for the registry team, through `enforce_team_retention` with the existing `reference_time` seam; the all-teams `retention_job` is never run by the suite.

- [x] **Step 1: Write the failing check.** The scenario's check list, run before the module exists: `RUN --only retention; echo rc=$?` → `ACCEPTANCE FAIL ... scenarios=1/2` with `retention: not_built`, `rc=1`.
- [x] **Step 2: Run it to verify it fails.** As Step 1. Expected: the import of `scripts.acceptance.scenarios.retention` fails, so the scenario is reported `not_built`, while `personas` passes and residue is 0.
- [x] **Step 3: Implement** the scenario, each step a recorded check:
  1. In a fresh registry team: the owner remembers note M, uploads documents A and C (registered, unparsed) and creates a team annotation on each.
  2. Deletes C natively in RAGFlow (guarded by `native_delete_allowed`), so C's annotation is an orphan.
  3. `PUT .../retention {"retention_days": 1, "document_retention_days": null}`; `POST .../retention/runs {}` → `dry_run: true`, `documents: 0` (a policy without `document_retention_days` keeps documents, FEAT-08); `am teams retention run <t> --dry-run --json` returns the same counts (TEST-08).
  4. In-process `enforce_team_retention(..., dry_run=False, reference_time=now + 2 days)` for the registry team → M is gone, A is still listed, C's orphan annotation is purged, and M's projection is gone from the team's memory dataset while the documents dataset still lists A (FEAT-09).
  5. `PUT .../retention {"retention_days": 1, "document_retention_days": 1}`; upload B (registered, unparsed); enforce again with `reference_time = now + 2 days` → A and B are deleted from RAGFlow and their annotations are purged.
  6. A member creating an annotation on the deleted document A → `NOT_FOUND`, `details.object == "document"` (CRIT-05).
  7. `DELETE /am/v1/teams/{t} {confirm_name}` → 204; in-process `purge_archived_team(t)` → both bound datasets deleted and no `scope_datasets` row left for the team.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance` → `0 failed` (the kit, cleanup and assistant tests still hold).
- [x] **Step 5: Live check.** Standard preamble, then `RUN --only retention | tail -1` → `ACCEPTANCE PASS ... residue=0`, and `jq '.scenarios.retention.documents_parsed' .acceptance/latest/evidence.json` → `0`.
- [x] **Step 6: Commit.** `git add scripts/acceptance/scenarios/retention.py && git commit -m "test(acceptance): live retention over documents, annotations and memory projections"`

### Task P8-11: Login: native sign-in errors and scenario
**Findings:** O5-F10, O5-F11, O5-F12 (closed by GoTrue removal in P5-2; re-proved live here)   **Depends on:** P8-1, P4-2, P4-5, P3-10, P3-11, P5-2

**Files:**
- Create: `scripts/acceptance/scenarios/login.py`
- Modify: `extensions/custom_services/langchain_agent/error_handlers.py` (`render_error` sets `Retry-After` from `details.retry_after` when present, for the login throttle's 429; see Deviations)
- Test: `tests/acceptance/test_login_scenario.py`

**Interfaces:**
- Consumes: `accounts.create_account`, `accounts.disable` (P3-10); `POST /am/v1/auth/session`, `DELETE /am/v1/auth/session`; `POST /am/v1/auth/magic-link` (P3-11); catalog `INVALID_CREDENTIALS`, `ACCOUNT_DISABLED`, `RATE_LIMITED`, `STORE_UNAVAILABLE`.
- Produces: `scenarios/login.py` with `REQUIRES = ("AGENTS_MEMORY_DSN",)`. Setup creates `acc-<nonce>@example.invalid` with a random 24-character password via `accounts.create_account` on the platform DSN (the password goes only into `ctx.secrets`); cleanup deletes the account row (cascading its tokens) through the owner DSN. The scenario records `MAIL_BACKEND` in its config (value only, no keys).

- [x] **Step 1: Write the failing tests** (offline, real QA Postgres + `TestClient`) in `tests/acceptance/test_login_scenario.py`:
  - `test_wrong_password_is_fixed_text`: 401 `INVALID_CREDENTIALS`; the body contains neither the email nor the word `pending`.
  - `test_unknown_and_pending_emails_look_identical`: same status, code and message as a wrong password.
  - `test_throttle_sets_retry_after`: the 11th attempt → 429 `RATE_LIMITED` and a numeric `Retry-After`.
  - `test_store_down_is_503`: the platform pointed at a closed port via `free_port` → 503 `STORE_UNAVAILABLE`, `Retry-After: 30`.
  - `test_magic_link_unknown_email_is_202_and_creates_nothing`.
- [x] **Step 2: Run them to verify they fail.** `$PYTEST tests/acceptance/test_login_scenario.py`. Expected: the `Retry-After` assertion in `test_throttle_sets_retry_after` fails before the `render_error` line.
- [x] **Step 3: Implement** the one `render_error` line. Then the login scenario checks:
  - Wrong password → 401 with the catalog message. Right password → 200; `GET /am/v1/me` with the session → `auth_method: session`.
  - `DELETE /am/v1/auth/session` → 204; the same token afterwards → 401.
  - Magic link for the test account and for `acc-<nonce>-x@example.invalid` → both 202 `{}`, or both 429 `RATE_LIMITED` with `Retry-After` (the P3-11 per-address limit counts unknown emails the same). With `MAIL_BACKEND=none` both are 503 `MAIL_NOT_CONFIGURED` and the scenario records `mail: skipped`. Then the scenario mints a magic link with `auth_links.operator_link` through the owner DSN (never through HTTP), redeems it at `/am/v1/auth/magic-link/redeem` → 200, and redeems it again → 400 `LINK_INVALID`. The `emails` budget of 1 covers the test account's real send under `resend` or `smtp`; set the acceptance account's email to `delivered+<nonce>@resend.dev` when `MAIL_BACKEND=resend`. `kit.http` never retries these.
  - `accounts.disable`, then sign-in with the right password → 403 `ACCOUNT_DISABLED`.
  - The test account has 0 rows in every agents-memory table except `accounts`/`auth_tokens` (sign-in mints nothing), counted through the owner DSN.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance/test_login_scenario.py` → `0 failed`.
- [x] **Step 5: Live check.** Standard preamble, then `RUN --only login | tail -1` → `ACCEPTANCE PASS ... residue=0`, twice in a row.
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/error_handlers.py scripts/acceptance/scenarios/login.py tests/acceptance/test_login_scenario.py && git commit -m "test(acceptance): native login scenario; Retry-After from details (O5-F10..F12 re-proved)"`

### Task P8-12: Gateway and platform repro scenario
**Findings:** none (verifies PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-02 and REPRO-01 live)   **Depends on:** P8-3, P0-3, P5-1, P5-2, P6-8

**Files:**
- Create: `scripts/acceptance/scenarios/repros.py`
- Test: `tests/acceptance/test_repros_cases.py`

**Interfaces:**
- Consumes: `gateway.policy.DENIED_FAMILIES` (P0-3 earlier edit: `tuple[tuple[str, str], ...]` of `(method, path)`); the gateway error shape `{code, message, data, error}` (P0-3, P4-2); Postgres sessions (P5-1); the `decision=deny` log line (P6-8).
- Produces:

```python
@dataclass(frozen=True)
class Case:
    name: str
    kind: Literal["denied", "regression", "control"]
    method: str
    path: str
    expect_status: int
    expect_code: str | None


CASES: tuple[Case, ...]  # one "denied" case per DENIED_FAMILIES row, plus the named cases below
REQUIRES = ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL")
```

| Named case | Kind | Expected |
|---|---|---|
| `own_team_documents_control` | control | `member` cookie, `GET /api/v1/datasets/<bound>/documents` → 200, `code == 0` |
| `removed_pinned_key_agent` | regression | `removed`'s pinned key on `POST /am/v1/agent/messages` → 401 `UNAUTHORIZED` |
| `removed_pinned_key_prompt_templates` | regression | the same key on `POST /am/v1/tools/list_prompt_templates` → 401 |
| `service_token_never_returned` | regression | no response body or header in the run contains `RAGFLOW_API_KEY` (compared in memory only) |
| `dead_platform_503` | regression | a second gateway with `AM_PLATFORM_URL` at a closed port and the `member` cookie → 503 on `GET /api/v1/datasets`, and RAGFlow is not called |
| `session_survives_platform_restart` | regression | stop and reboot the suite's platform process; the `member` cookie on the first gateway → 200 again |

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_repros_cases.py
from extensions.custom_services.langchain_agent.gateway.policy import DENIED_FAMILIES


def test_cases_cover_every_denied_family_exactly():
    from scripts.acceptance.scenarios import repros

    denied = {(c.method, c.path) for c in repros.CASES if c.kind == "denied"}
    assert denied == set(DENIED_FAMILIES)
    assert all(
        c.expect_status == 403 and c.expect_code == "ROUTE_NOT_ALLOWED"
        for c in repros.CASES
        if c.kind == "denied"
    )


def test_named_cases_present():
    from scripts.acceptance.scenarios import repros

    assert {
        "own_team_documents_control",
        "removed_pinned_key_agent",
        "removed_pinned_key_prompt_templates",
        "service_token_never_returned",
        "dead_platform_503",
        "session_survives_platform_restart",
    } <= {c.name for c in repros.CASES}
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_repros_cases.py`. Expected: `ImportError: cannot import name 'repros'`.
- [x] **Step 3: Implement.** `CASES` is built at import time from `DENIED_FAMILIES`. Each denied case is sent with the `member` cookie and `Origin` set to the gateway URL; the path is sent raw (`httpx.Request` with a pre-built URL, so `%2e%2e` and `//` variants are not normalized). A pass needs status 403, body `code == 403`, `error.code == "ROUTE_NOT_ALLOWED"`, and no change in RAGFlow's dataset and token counts read before and after with the service key. Every response body passes through the `service_token_never_returned` comparison before it is discarded.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance/test_repros_cases.py tests/test_gateway_scopes.py` → `0 failed`.
- [x] **Step 5: Live check.** Standard preamble, then `RUN --only repros | tail -1` → `ACCEPTANCE PASS ... residue=0`; `jq '[.checks[]|select(.id|startswith("repros."))]|length' .acceptance/latest/evidence.json` → 24 denied cases plus 6 named cases, all `ok: true`. The suite's gateway log has one `decision=deny` line per denied case and `grep -c -E 'Bearer|sk_am_|am_workspace_session=' .acceptance/latest/gateway-*.log` → `0`.
- [x] **Step 6: Commit.** `git add scripts/acceptance/scenarios/repros.py tests/acceptance/test_repros_cases.py && git commit -m "test(acceptance): gateway deny-list, removed-key and dead-platform regression scenario"`

### Task P8-13: Retire the superseded live gates, update docs, release 0.2.2
**Findings:** O5-F13   **Depends on:** P8-1 to P8-12, P7-1

**Files:**
- Move: `git mv scripts/ci/realuser/builders.py scripts/acceptance/builders.py`; update the imports in `scripts/acceptance/scenarios/documents.py` and `retention.py`.
- Delete: the rest of `scripts/ci/realuser/` (including its `test_narrative.py`), `scripts/ci/gate_real_user_scenarios.py`, `scripts/ci/gate_team_shared_reads.py`, `scripts/ci/gate_team_corpus.py`, `scripts/ci/gate_four_surface_matrix.py`, `scripts/ci/gate_team_corpus_retention.py`, `scripts/ci/smoke_live_stdio.py`, `scripts/ci/strict_live_gate.py`, `scripts/run_gate.sh`, `tests/test_strict_live_gate.py`. `scripts/gate_local.sh` and `run_memory_gates.sh` call none of them.
- Modify: `tests/test_ragflow_live_preflight.py`: keep the 3 `dataset_list_error` tests; delete the stdio two-key test, the 2 retention-gate tests and the imports of the deleted modules.
- Modify: `tests/test_repository_layout.py` (drop `smoke_live_stdio.py` and `gate_team_corpus_retention.py` from `KNOWN_EXCEPTIONS`), `docs/issues/2026-10-03-modularity-target-structures.md` (drop both rows from "Accepted exceptions (CI harnesses)").
- Modify (code comments and Skill text the stale-reference test finds; post-plan names): `extensions/memory/retention.py` and `retention_documents.py`, `extensions/memory/test_cli*.py`, `extensions/custom_services/langchain_agent/test_provision_key*.py`, `test_teams_api*.py`, `tests/test_orchestrator_slice_e2e*.py`, `extensions/claude-code-skills/agents-memory/SKILL.md` and `memory_client.py`. Each now points at `scripts/acceptance/` (see Deviations).
- Modify (docs): `docs/usage/operations.md` and `docs/RUNBOOK_ANALYST_DOGFOOD.md` (the install self-check becomes `RUN --only investigations`, which needs only Postgres; other scenarios report `not_configured`), `docs/usage/README.md`, `docs/usage/ragflow-live-tests.md`, `docs/HANDOFF.md` (Next = P9), `docs/architecture/component-status.md` (an "Acceptance suite" row), `docs/architecture/four-surface-parity.md`, `docs/architecture/team-shared-memory.md`, `docs/architecture/testing-and-development.md` (the release oracle section), `tests/README.md`, `scripts/ci/README.md`.
- Create: `docs/changelogs/<tag-date>-live-acceptance-0.2.2.md`; modify `docs/changelogs/README.md`.
- Modify: `docs/plans/2026-11-17-github-refresh.md` (a `### 0.2.2` gate block), `pyproject.toml` (`version = "0.2.2"`), `uv.lock` (`uv lock`).
- Test: `tests/acceptance/test_no_stale_gates.py`

**Interfaces:**
- Consumes: `KNOWN_EXCEPTIONS` and the "Accepted exceptions" section check (P7-1); the P6-11 gate block pattern; owner decisions 18 and 19.
- Produces: the `### 0.2.2` gate block, with the P6-11 checkboxes plus:
  - [ ] `RUN --fleet up --require all` run 1: run id, `scenarios=8/8 not_configured=0 residue=0`, model calls and tokens
  - [ ] run 2 (consecutive): the same fields
  - [ ] `$PY -m scripts.acceptance.kit --scan` on both runs: `redaction ok`
  - [ ] no `test_*` containers left

- [x] **Step 1: Write the failing test**
```python
# tests/acceptance/test_no_stale_gates.py
import subprocess

STALE = (
    r"gate_real_user_scenarios|gate_team_shared_reads|gate_team_corpus|gate_four_surface_matrix|"
    r"smoke_live_stdio|strict_live_gate|scripts/ci/realuser|realuser\.|run_gate\.sh"
)


def test_no_live_reference_to_deleted_gates():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-nE",
            STALE,
            "--",
            ":!docs/changelogs",
            ":!docs/plans",
            ":!docs/review",
            ":!docs/issues",
            ":!tests/acceptance/test_no_stale_gates.py",
        ],
        capture_output=True,
        text=True,
    ).stdout
    assert out == ""
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_no_stale_gates.py`. Expected: the failure lists the gate files themselves plus every comment, doc and test reference (about 30 files at 0e8de3a; fewer after P4-2..P4-11 rewrote some).
- [x] **Step 3: Implement.** Move, delete and edit as listed until the grep is empty. Then the release:
  1. `$PYTEST -m "not e2e"`, `bash scripts/ci/run_memory_gates.sh`, `ruff check .` → clean.
  2. `RUN --fleet up --require all` twice in a row; paste both final lines and run ids into the gate block (decision 18).
  3. Bump `pyproject.toml` to 0.2.2 and run `uv lock`.
  4. Changelog: the suite, the O5-F1..F17 fixes (F17 in P4-5), the retired gates (decision 19), the new env names, the behavior changes (409 on key reuse with a different request, native sign-in errors (`INVALID_CREDENTIALS`, `ACCOUNT_DISABLED`, throttled 429), the 256 KiB peer cap, `search_documents` bounds, the agent deadline), and both acceptance run ids.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance tests/test_ragflow_live_preflight.py tests/test_repository_layout.py` → `0 failed`; `$PYTEST --collect-only -q tests/test_ragflow_live_preflight.py | grep -c '::'` → `3`; `.venv/bin/ruff check .` → clean; `git grep -n "KNOWN_EXCEPTIONS" tests/test_repository_layout.py` shows no deleted path.
- [x] **Step 5: Live check.** The phase exit check, items 2 to 7, on the local stack. Then `gh run list --branch <execution-branch> -L 1 --json conclusion,url,headSha` → `success` on HEAD.
- [x] **Step 6: Commit.** `git add -A scripts/acceptance scripts/ci scripts/run_gate.sh tests extensions docs pyproject.toml uv.lock && git commit -m "chore(acceptance): retire the superseded live gates; the acceptance suite is the release oracle; 0.2.2"`. The owner ticks the gate block and pushes the annotated tag `v0.2.2`; the worker does not tag.

## Phase exit
- [x] Exit check items 1-8 above pass on the execution branch; items 4-6 are pasted, redacted, into the `### 0.2.2` gate block.
- [x] `$PYTEST -m "not e2e"` and `bash scripts/ci/run_memory_gates.sh` report `0 failed` with no DB skips; `.venv/bin/ruff check .` prints `All checks passed!`.
- [x] Every file under `scripts/acceptance/` and every modified product file is 500 lines or fewer (`tests/test_repository_layout.py` passes with the two exceptions removed).
- [x] Every O5 finding has a test and a live check: F1, F14 (P8-4), F2 (P8-5), F3-F5 (P8-6, P8-8), F6 (P8-7), F7-F9, F15, F16 (P8-9), F10-F12 (P8-11), F13 (P8-13); F17 is re-checked live by the login scenario.
- [x] Interface contract §9 has the rows from P8-4, P8-6, P8-7, P8-9 and P8-11.
- [x] `docs/usage/acceptance.md`, `docs/usage/README.md`, `component-status.md`, `testing-and-development.md` and `docs/changelogs/README.md` match the tree; `docs/plans/README.md` and the rescue tracker mark P8 done with a history line.
- [ ] The owner has ticked the 0.2.2 gate and tagged `v0.2.2`.

## Deviations from skeleton
1. **P8-1 adds a `free_port` fixture to the root `conftest.py`.** Tests in three packages (`tests/acceptance`, `extensions/memory`, `langchain_agent`) use a real closed port instead of a fake for unreachable RAGFlow, the store and model providers.
2. **`Registry` and `ForeignTenant` live in `kit.py` (P8-1), not `cleanup.py`.** P8-1 owns the write-ahead registry; P8-3's `cleanup` consumes it. P8-3 also creates `tests/acceptance/conftest.py` for `qa_engine` and `seed_team`.
3. **`--dry-run` makes no network call, and the read-only preflight is `--preflight`.** The exit check requires a network-free dry run; O5 ran the preflight inside it. O5's `--deployed-url` probe is not built, because the release gate runs the suite against its own booted stack and P6 already checks the compose deploy. O5's per-check `ledger_id` mapping to `acceptance_case_gate.py` is dropped.
4. **P8-2 adds the whole acceptance env block** (`A2A_WEB_KEY`, the service account, the RAGFlow Redis names, `AM_ACCEPT_*`), because it is the only P8 task that edits `secrets.env.example` and `gen_secrets.sh`. P8-9 consumes `A2A_WEB_KEY`.
5. **P8-6 creates the `MODEL_UNAVAILABLE` catalog row.** The overhaul alignment assigns that code to P10-4, but the agent deadline and model failures need it in 0.2.2, and P8-6's file list already holds `error_catalog.py`. P10-4 reuses the row and adds its own `details.reason` values.
6. **P8-7 also edits `repo_models.py` and `repo_reads.py`.** `Recall` is a dataclass, so the narrative's warning is lost unless `Recall` carries a `warnings` field and `recall` passes it through.
7. **P8-11 also edits `error_handlers.py`.** P4-2 sets `Retry-After` only for 503 rows and the rate-limit middleware; a login-throttle 429 needs the header from `details.retry_after`. One line in `render_error`.
8. **P8-7, P8-9 and P8-11 also edit the interface contract** to add their §9 rows; the skeleton names only P8-4 and P8-6, but §9 must list every new code, warning and route change.
9. **P8-13 edits files the stale-reference test finds beyond the skeleton list:** the retention modules, the split `test_cli*.py`, `test_provision_key*.py`, `test_teams_api*.py` and `test_orchestrator_slice_e2e*.py`, and the Skill's `SKILL.md` and `memory_client.py`. Their comments named the deleted gates. `scripts/ci/realuser/test_narrative.py` is deleted with its package.
10. **Revocation is asserted on the first request with no polling.** O5 polled up to 5 s for the 3 s directory cache, which P0-3 deleted; the gateway codes are P0-3's (`OUTSIDE_WORKSPACE`, then `NO_SESSION`) and `GET /workbench/session` gives 404 `WORKSPACE_NOT_AVAILABLE`.
11. **The canvas-with-a-foreign-dataset repro is not a separate case.** `/agents*` is a denied family after P0-3, so the denied-family cases already cover it.
12. **No issue is filed for `tests/test_real_a2a.py`.** Test files are outside the P7-1 size guard.
13. **Exit-run corrections (2026-11-20).** Exit item 1 no longer names `tests/test_auth_lib.py` (deleted with GoTrue in P5-2; the native sign-in tests are `tests/acceptance/test_login_scenario.py`). Item 2's `jq` filter is parenthesized, because `[.scenarios | length, .writes]` parses as `.scenarios | (length, .writes)`. Item 8's `gh run list` is replaced by the full-mode `scripts/gate_local.sh` summary (no hosted CI, owner decision 4). Evidence: [Rescue Phase 8 closed](../../changelogs/2026-11-20-rescue-p8.md).
