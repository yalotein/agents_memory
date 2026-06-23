# Build, Test & Tooling

## Findings

### Blocker — Repo-Root Pytest Gate Is Not Executable

P2 uses bare `pytest --collect-only` (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:125`). With
no root pytest config, pytest can collect vendored `ragflow/test/debug_test.py`, which makes live
requests at import time and exits on failure (`ragflow/test/debug_test.py:16`, `:35-52`).

**Team impact:** CI/local collection can fail or make network calls before reaching the intended
project tests.

**Correction:** in `pkg-pyproject`, add explicit pytest scope:

```toml
[tool.pytest.ini_options]
testpaths = ["tests", "extensions/testing"]
norecursedirs = ["ragflow", "supabase-project"]
asyncio_mode = "auto"
markers = ["e2e: requires running docker fleet"]
```

Change gates to:

```bash
pytest --collect-only tests extensions/testing
pytest -q tests extensions/testing -m "not e2e"
```

### Blocker — P2 A2A Skip Can Miss The Live Runtime Bug

The roadmap says to skip absent `extensions.a2a.server`
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:134`), but architecture says the runnable A2A
implementation is `extensions/testing/demo_agent/main.py`
(`docs/architecture/component-status.md:28-29`, `docs/architecture/multi-agent-a2a.md:11`). Unknown
A2A actions currently return an error payload while still returning `status="success"`
(`extensions/testing/demo_agent/main.py:349-355`).

**Team impact:** the absent package can skip cleanly while the real `/a2a/call` endpoint remains
wrong.

**Correction:** add a P2 runtime test task:

```md
pytest-demo-agent-unknown-action | Add a TestClient or compose-backed test against
`extensions/testing/demo_agent/main.py` `/a2a/call` | Done when unknown action returns HTTP 400 and
body `status="failed"`.
```

### High — Vector Benchmark Needs Real Skip Mechanics

The roadmap says to leave `vector_cache_v2` imports at the absent core "with a comment"
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:133`). Those imports execute inside fixtures/tests
(`extensions/testing/test_vector_benchmark.py:166`, `:244`, `:509`), and async tests require
`pytest-asyncio` (`:547`).

**Team impact:** targeted tests can fail instead of producing the intended PASS/SKIP split.

**Correction:** mark vector-cache-v2-dependent fixtures/classes/functions with `pytest.importorskip`
or explicit `pytest.mark.skip`, add `benchmark_runner`, add `pytest-asyncio`, and set
`asyncio_mode=auto`. Verify unified-cache tests pass and vector-cache-v2 tests skip.

### High — Docker Compose Command Gate Is Not Portable

The docs and roadmap use `docker compose`
(`docs/architecture/testing-and-development.md:35`, `CLAUDE.md:61`,
`docs/plans/2026-06-17-fix-and-improve-roadmap.md:126`). On this host, `docker compose` is not
available, while `docker-compose` v2 is available. The Dockerfile build break itself is real:
`docker-compose.test.yml:21-23` uses repo root as context, while
`extensions/testing/demo_agent/Dockerfile:13` and `:18` copy paths as if the context were the agent
directory.

**Team impact:** the documented gate can fail for tooling reasons before testing the actual build.

**Correction:** define a compose command preflight:

```bash
COMPOSE="${COMPOSE:-docker compose}"
$COMPOSE version || COMPOSE=docker-compose
$COMPOSE -f docker-compose.test.yml config
$COMPOSE -f docker-compose.test.yml build agent-alpha
```

### High — CI Floor Lacks Install/Test Sequencing

`imp-ci-workflow` says "ruff + non-e2e pytest + secret scan + compose build"
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:200`), but P1 creates the installable package
(`:117`) and P2 controls import rewrites/skips (`:133-135`).

**Team impact:** CI can be added before its commands are stable, creating noisy red builds.

**Correction:** expand the CI DoD:

```md
CI uses Python 3.11, runs `pip install -e .[dev]`, `ruff check .`,
`pytest --collect-only tests extensions/testing`,
`pytest -q tests extensions/testing -m "not e2e"`,
the secret scan after P0 exclusions, and compose config/build after Dockerfile fix.
```

### Medium — `create_app` Observability Task Is Not Executable Here

P5 requires a `create_app` integration test (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:198`),
but the orchestrator/FastAPI app is absent
(`docs/architecture/component-status.md:26`). The hardening modules are present but not wired.

**Team impact:** implementers may create stubs just to satisfy P5, contradicting the plan's
no-stubs rule (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:23-24`).

**Correction:** move `imp-app-factory-observability` to P6, or rewrite it as a contract-only docs
task until the orchestrator core lands.

### Medium — Path Cleanup Misses Runnable Test Scripts

P1 only gates `start_all.sh`/`stop_all.sh`
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:118`), but architecture notes additional
a previous developer's machine-specific paths and 8008 drift (`docs/architecture/component-status.md:40-45`). The runnable A2A
script writes report files to a foreign absolute path (`tests/test_real_a2a.py:394`, `:408`).

**Team impact:** a manual/e2e test run can complete the HTTP checks and then crash while saving
reports.

**Correction:** add `test-real-a2a-report-path` or broaden P1 to `tool-dehardcode-runtime-paths`:
start/stop scripts, `tests/test_real_a2a.py`, `ragflow/configure_timeout.sh`, and executable 8008
assumptions in tests.

