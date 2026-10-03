# testing — score 7.5

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

# Testing review — agents_memory @ a859ed4 + working tree

Scope: every test root (`tests/`, `extensions/memory/test_*.py`,
`extensions/testing/`, the credential-endpoint tests beside the app),
`pyproject.toml` pytest config, `.github/workflows/ci.yml`, and
`scripts/ci/*`. I ran collection, the full not-e2e suite (283 passed / 14
skipped / 6 deselected), the coverage job's exact command with forensics on
the denominator, the memory suite standalone, and — decisively —
`tests/test_real_a2a.py` with synthetic keys against a dead fleet.

## What is genuinely good

The 2026-10-03 wave asserts behavior rather than smoke. `tests/test_rate_limit.py`
pins the D2 fix over real HTTP: 429 + Retry-After on burst, per-route breaker
scoping, `/health` and `/_internal/*` exempt, bounded `_state_history` and IP
tables, transitions on the logger not `print`. `tests/test_cache_correctness.py`
proves `invalidate_pattern` invalidates only matched keys (count == 2, not a
flush). `tests/test_tracing_leak.py` hammers `@traced` 200 times and asserts the
context map stays bounded. The crown jewel is `tests/test_orchestrator_slice_e2e.py`:
real app, real Postgres, no mocks on the memory path, and a cleanup block that
deletes in FK-safe order with orphan-only `claim_content` pruning and
existence-guarded sweeps for migrations that may not be applied. Hermeticity is
designed in, not hoped for: `extensions/memory/conftest.py` strips live-LLM env
so recall tests always take the deterministic path, and the root `conftest.py`
skips exactly the DSN-touching provision-key tests when no DSN is configured
while letting the DSN-free auth tests run. The five `scripts/ci` live gates are
honest gates — SKIP with exit 0 only when the stack is absent, exit 1 on any
FAIL or residue — and the memory-gates CI job runs the entire memory suite for
real on a service-container Postgres, so the cross-tenant isolation tests are a
live security floor, not a skipped one. The new A2A skip guard itself is correct:
unset/CHANGEME keys skip with a bootstrap hint, and a direct `python
tests/test_real_a2a.py` run exits 2 with the reason instead of a traceback.

## The one finding that matters most

`tests/test_real_a2a.py` is a script wearing a test costume. Its seven test
functions never assert: they record verdicts into a module-global
`test_results` list and return booleans, which pytest silently ignores —
`test_01_health_checks` ends in `return all_success`, and `test_07_error_handling`
hardcodes `record_result("error_handling", True, ...)`. I proved the
consequence: with synthetic non-CHANGEME keys exported and nothing listening
on :8010–:8012, `pytest -q tests/test_real_a2a.py` reports **7 passed in
0.46s**. Every health check failed; every A2A call failed; pytest exited 0.
The failure signal only exists on the direct-run path (`main()` → exit 1).
This matters twice over: developers get false confidence locally, and the
guard's own comment — "a future CI job may inject synthetic (non-CHANGEME)
keys and must still run" — describes a CI job that would be permanently green
while the fleet is broken. The fix is small: assert the recorded verdicts
inside each test function and keep the JSON/Markdown report as a side effect
of `main()` only.

## Coverage: the floor measures file locations

`--cov=extensions` in ci.yml reports 12,060 statements at 27.05% against the
27 floor. Forensics on the same data: 7,272 of those statements — 60% of the
denominator — are the test files living under `extensions/`, and they are
counted at 0% because the coverage job's `testpaths` do not include
`extensions/memory` (its ~6,000 statements of test code are never collected
there). Omit test files and product coverage is 46.9%. The ratchet is
therefore coupled to where test files sit, not to product coverage: moving a
test from `tests/` into `extensions/` — an documented convention — moves the
number with zero product change, and the team's "27%" belief understates
reality by 20 points. Exclude test files from `--cov` and re-baseline.

## The skip census

Of 14 skips with env unset, 5 are legitimate environmental gates (A2A fleet
keys ×1, `RAGFLOW_API_KEY` ×3, embedding API ×1) and 9 are structural: eight
tests in `test_vector_benchmark.py` skip on "langchain_agent.vector_cache_v2
not vendored" and all of `test_a2a_integration.py` skips on the absent a2a
server — 1,141 lines testing components this checkout declares missing. They
will never run here; they only add skip noise that camouflages future
regressions and dead weight in the coverage denominator. Quarantine them
outside default `testpaths` until the modules land.

## Smaller holes

The `ragflow` mark is used three times but never registered — every CI
collection step emits PytestUnknownMarkWarning. The e2e deselect in lint-test
is compensated by the memory-gates job naming exactly one file
(`tests/test_orchestrator_slice_e2e.py`), so a future Postgres-only e2e file
runs in no CI job at all. The three gate inventories disagree: `scripts/ci/README.md`
lists 3 of 5 gates with two placeholder "File" rows, the architecture doc
names a different subset, and `run_memory_gates.sh`'s comment claims
"extensions/auth (key auth)" coverage where `pytest extensions/auth` collects
zero tests. Four CI steps are named "Set up Python 3.11" while installing
3.13. Operator-facing strings in `test_real_a2a.py` (docstring, logs, report
header) and one skip reason in `test_vector_benchmark.py` are Chinese, which
the 2026-10-03 English-ification pass missed. And the cache-reliability fake
`_RaisingRedisClient.scan_iter` is an `async def` rather than an async
generator, so every suite run emits two "coroutine was never awaited"
RuntimeWarnings from `unified_cache.py:308/331` — the tests still pass through
the intended `_record_failure` path, but the standing noise would hide a real
unawaited-coroutine warning from product code.

## The three tests that earn their keep

If I could keep only three, they would be:
`tests/test_rate_limit.py::test_breaker_is_scoped_per_route_path` — it would
have caught the original D2 incident (one route's 500s 503-ing the whole
service, `/health` included) and now makes it impossible to reintroduce;
`extensions/memory/test_server.py::test_remember_cross_tenant_is_isolated` —
run for real on Postgres in the memory-gates CI job, it guards the platform's
core promise that one tenant's memory never surfaces in another's; and
`tests/test_orchestrator_slice_e2e.py::test_agent_recall_is_scoped_to_thread` —
end-to-end proof through the real HTTP app and real store that recall cannot
leak across threads. Close runner-up:
`test_invalidate_pattern_invalidates_only_matched_keys`, which caught a
flush-everything invalidation bug by asserting the count, not just the API
shape.

## Verdict

The suite's spine is sound — real assertions, honest skips, live security
gates in CI. Two structural repairs are needed before the numbers can be
trusted: make the A2A fleet tests actually fail, and point the coverage floor
at product code. Both are small diffs with immediate, verifiable payoff.


## What this role would do first

Fix TESTING-01: convert the seven scenario functions in tests/test_real_a2a.py
into asserting pytest tests. It is a ~120-line change, it removes a fake-green
gate that the file's own skip-guard comment actively invites CI to build, and
it is independently verifiable — point pytest at a dead fleet and demand red.

