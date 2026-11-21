# 2026-11-20 Live acceptance suite (0.2.2)

Phase 8 of the [release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([phase file](../plans/2026-11-19-release-rescue/phase-8-live-acceptance.md)) ships 0.2.2 on
`rescue/2026-11-19`: one live acceptance suite becomes the release oracle, the 17 O5 defects are
fixed, and the superseded live gates are retired.

## What changed

**The suite.** `bash scripts/acceptance/run.sh` ([usage](../usage/acceptance.md)) drives four
throwaway personas (`owner`, `member`, `removed`, `outsider`) over `/am/v1`, remote MCP, stdio MCP,
the CLI, the Skill and the gateway in eight scenarios: `personas`, `repros`, `documents`,
`investigations`, `assistant`, `a2a`, `retention`, `login`. It has a network-free `--dry-run`
plan, a read-only `--preflight`, a hard model-call cap (20) and a soft token cap (80,000), a
write-ahead registry with guarded cleanup (residue 0), and private redacted evidence under
`.acceptance/<run id>/` (files 0600, directories 0700). The RAGFlow service tenant is bootstrapped
by `python -m scripts.acceptance.ragflow_bootstrap` (`--check` mints nothing).

**O5 fixes**

| Finding | Task | Commit | Fix |
|---|---|---|---|
| F1, F14 | P8-4 | `7cc0587` | `search_documents` input bounds checked before any RAGFlow call |
| F2 | P8-5 | `100e26f` | `Idempotency-Key` reuse with a different verb or request is 409 `CONFLICT` |
| F3-F5 | P8-6, P8-8 | `8864b3d`, `6a3d37b` | agent replay only after authorization, `usage` in the response, a RAGFlow outage is a warning, the agent deadline |
| F6 | P8-7 | `c3dacc4` | recall narrative bounded; a bad model answer falls back with `NARRATIVE_FALLBACK` |
| F7-F9, F15, F16 | P8-9 | `f65cb7b` | workspace-aware peer ACL, nested `ask_peer` check, 256 KiB peer cap, registered `agent_web`, no placeholder keys, fleet env allowlist |
| F10-F12 | P8-11 | `fd95ee5` | GoTrue is gone since P5-2; the native login scenario re-proves the sign-in errors live |
| F13 | P8-13 | `814dd34` | the superseded live gates are retired (this entry) |
| F17 | P4-5 | earlier | the native magic link never creates an account; re-checked live by `login` |

The kit, bootstrap, personas and repros landed in `1b0c436`, `682a100`, `29f6111` and
`937c8f0`; retention in `137eca2`.

**Retired gates (owner decision 19).** Deleted: `scripts/ci/realuser/` (its `builders.py` moved to
`scripts/acceptance/builders.py`), `gate_real_user_scenarios.py`, `gate_team_shared_reads.py`,
`gate_team_corpus.py`, `gate_four_surface_matrix.py`, `gate_team_corpus_retention.py`,
`smoke_live_stdio.py`, `strict_live_gate.py`, `scripts/run_gate.sh` and
`tests/test_strict_live_gate.py`. `tests/acceptance/test_no_stale_gates.py` keeps their names out
of the live tree; `smoke_live_stdio.py` left `KNOWN_EXCEPTIONS`. The install self-check is now
`bash scripts/acceptance/run.sh --only investigations` (Postgres only).
[ragflow-live-tests.md](../usage/ragflow-live-tests.md#team-corpus-and-retention-live-checks)
maps each old proof to its scenario.

**Two defects found by the first full eight-scenario run (fixed in `814dd34`):**

- The suite's own platform kept the default 50 requests per minute per IP. All suite traffic
  comes from one loopback address, so `parse_document` polling was answered 429 and documents
  never parsed. The suite platform now sets `RATE_LIMIT_PER_MINUTE` and
  `RATE_LIMIT_IP_PER_MINUTE` to 6000; sign-in throttling is separate and unchanged.
- The gateway answered a dead platform with a 500 when its workspace-directory call could not
  connect. It is now 503 `STORE_UNAVAILABLE` (`details.reason=platform_unreachable`).

## Behavior changes

- `Idempotency-Key` reuse with a different request: 409 `CONFLICT`, `details.object='idempotency_key'`.
- Native sign-in errors: `INVALID_CREDENTIALS`, `ACCOUNT_DISABLED`, and 429 `RATE_LIMITED` with
  `Retry-After` when throttled per email; responses never echo the email or account state.
- A2A peer bodies over 256 KiB: 502 `PEER_CALL_FAILED`, `details.reason='response_too_large'`.
- `search_documents`: `query` 1-2000 characters, `top_k` 1-20, else `VALIDATION_ERROR`.
- `POST /am/v1/agent/messages`: `AGENTS_MEMORY_AGENT_DEADLINE_S` (default 60, clamped 1-300);
  a model failure or timeout is 503 `MODEL_UNAVAILABLE`.
- A dead platform behind the gateway: 503 `STORE_UNAVAILABLE` (was 500).

## New `secrets.env` names

Section 11 of [`secrets.env.example`](../../config/secrets.env.example): `A2A_WEB_KEY` (generated),
`AM_RAGFLOW_SERVICE_EMAIL`, `AM_RAGFLOW_SERVICE_PASSWORD` (generated), `RAGFLOW_REDIS_HOST`,
`RAGFLOW_REDIS_PORT`, `RAGFLOW_REDIS_DB`, `RAGFLOW_REDIS_PASSWORD`, `AM_ACCEPT_LLM_MODEL`.
Platform: `AGENTS_MEMORY_AGENT_DEADLINE_S`.

## Evidence

Run on `814dd34`, QA database `agents_memory_qa_2` (loopback), native RAGFlow `:9380`, the A2A
fleet started and torn down by the suite, `RAGFLOW_BASE_URL` and the OpenRouter base URL exported
for the run, `AM_ACCEPT_LLM_MODEL` set to the configured OpenRouter chat model.

| Check | Result |
|---|---|
| `ruff check .` | `All checks passed!` |
| `pytest -q -m "not e2e"` (`AGENTS_MEMORY_REQUIRE_DB=1`) | 1724 passed, 30 skipped (environment opt-ins), 0 failed |
| `run_memory_gates.sh` | 846 passed |
| `pytest tests/acceptance tests/test_ragflow_live_preflight.py tests/test_repository_layout.py` | 0 failed; preflight collects 3 tests |
| `run.sh --dry-run` | 8 scenarios, `writes: false`, rc 0 |
| `run.sh --preflight` | `{"ok": true, "problems": []}` |
| release run 1 | `ACCEPTANCE PASS run=20261120T094225Z-08c922192382 scenarios=8/8 not_configured=0 checks=118 model_calls=8/20 tokens=21750/80000 residue=0` |
| release run 2 (next run) | `ACCEPTANCE PASS run=20261120T094605Z-19d613308dad scenarios=8/8 not_configured=0 checks=118 model_calls=8/20 tokens=21719/80000 residue=0` |
| `kit --scan` on both runs | `redaction ok` |
| `test_*` containers after the runs | 0 |
| `run.sh --only assistant --max-model-calls 2` | `ACCEPTANCE FAIL ... model_calls=0/2 ... residue=0`, `assistant.llm.cite` reason `budget_exhausted`, rc 1 |
| evidence modes | `600` file, `700` directory |
| `am --version` | `am 0.2.2 (814dd34)` |
| `bash scripts/gate_local.sh` (full) | `result: PASS`, `dirty=no` on `814dd34` (summary in the [`### 0.2.2` gate block](../plans/2026-11-17-github-refresh.md#022)) |

Runs before the pair, on the same commit and the tree just before it: `20261120T092444Z-dbc43edaf75a`
(4/8; found the two defects above and a wrong model base URL in the operator shell),
`20261120T093313Z-891084c540b8` (8/8, uncommitted tree), and
`20261120T093943Z-68b0134d6e96` (7/8 on `814dd34`: `investigations.narrative` got one
`NARRATIVE_FALLBACK` from the real model, so the fallback worked but the check wants a narrative).
The narrative check depends on the model's answer, so it can fail on a pass-quality build; the
owner may want a retry rule for it.
