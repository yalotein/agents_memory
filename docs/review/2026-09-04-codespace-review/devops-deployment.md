# DevOps & Deployment

**Verdict: 5.5/10.** The test-environment side of this repo is genuinely well
operated — pinned compose images, health-gated dependencies, a real Postgres-backed
CI security gate, and an unusually disciplined single-file secrets model with a
secret-scanning hard gate. But the *product* bring-up path is broken at the seams:
the only "start the stack" script cannot actually start the only real Layer-2
component (it launches a module that does not exist in this checkout), the stop
script kills processes by loose `pkill -f` patterns and tears down compose infra
that nothing in the repo starts, and a fresh machine still cannot bring the core
stack up because the orchestrator is design-only and the Supabase backing store is
an external hand-provisioned dependency. Several architecture docs actively
misdescribe current behavior (in both directions — claiming broken things work and
working things broken), which is an operational hazard. Everything below separates
"real and working" from "design-only/missing" explicitly.

## Strengths

- **Single-file secrets model is exemplary.** `secrets.env` (git-ignored) is the
  one source of truth; `scripts/gen_secrets.sh` mints strong randoms only into
  still-placeholder slots (never clobbers filled values, never echoes secrets,
  backs up first, requires only `openssl`/`python3`), and `scripts/secrets.sh`
  exports everything and *renders* `ragflow/conf/local.service_conf.yaml` via
  `scripts/render_ragflow_conf.py` — which correctly handles RAGFlow's shallow-merge
  config loader by copying whole base sections (`scripts/render_ragflow_conf.py:1-30`).
  `scripts/security/scan_secrets.py --tracked --fail-on-defaults` runs as a CI gate
  (`.github/workflows/ci.yml:37-38`).
- **The A2A test fleet compose file is production-quality for a test rig.**
  `docker-compose.test.yml` pins images to specific patches (`pgvector/pgvector:0.8.0-pg16`,
  `redis:7.4.5-alpine` — lines 159, 182, with an explicit comment explaining why),
  uses `depends_on` with `condition: service_healthy`, named volumes/network,
  `env_file` with `required: false` so `config`/`build` work before secrets exist
  (lines 32-36), per-service `:?` interpolation errors that tell the user exactly
  what to do (line 41), and documents the docker compose v2/v1 fallback in its
  header (lines 10-14).
- **CI has a real security floor.** The `memory-gates` job
  (`.github/workflows/ci.yml:46-101`) stands up a throwaway Postgres service
  container, provisions two roles (`am_migrate` DDL / `am_app` DML-only) via
  `scripts/ci/run_memory_gates.sh`, and runs cross-tenant isolation + idempotency
  gates *for real* — the comments explicitly call out that self-skipping DB tests
  would let a cross-tenant leak pass green. CI uses only throwaway DSNs, never the
  live Pigsty DSN. Concurrency cancellation and public-PyPI-only are set correctly.
- **Port allocation is coherent and documented.** `docs/architecture/repository-layout.md:85-100`
  has an explicit port table and calls out the real drift (agent on 8009 not 8008;
  Kong also wants 8000). The test fleet uses non-colliding host ports
  (8010-8012, 5433, 6380) deliberately offset from the core services.
- **`scripts/init-db.sql` is honest about its own wiring.** Its header
  (`scripts/init-db.sql:10-17`) states plainly that it is *not* auto-mounted by any
  compose service and gives both options (mount into `docker-entrypoint-initdb.d`
  or apply manually). This is exactly the right way to ship a reference schema.
- **`scripts/verify_supabase.sh` is a genuine smoke test** — reads keys from their
  source files (never hardcoded), runs a real negative verify (garbage token → 401),
  and exits non-zero on failure. More repos should have this.

## Findings

### High

1. **`start_all.sh` cannot start the component it exists to start.**
   `scripts/start_all.sh:134` runs `nohup python -m langchain_agent`, but after the
   P1 packaging change the importable package is
   `extensions.custom_services.langchain_agent` (served via
   `python -m extensions.custom_services.langchain_agent` on :8009 per
   `docs/architecture/component-status.md:28`). No top-level `langchain_agent`
   package with a `__main__` exists in this checkout — the script will
   `ModuleNotFoundError` into `/tmp/agent.log` and then print a green checkmark
   because `check_service` at `start_all.sh:129` only verifies the *old* process
   isn't running before launch and the final status check (line 147) races the
   3-second startup sleep. The one REAL Layer-2 component (the auth-seam FastAPI
   app) has no working start script. Related: `start_all.sh:53` unconditionally
   `export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"` *after* sourcing
   `secrets.sh` (lines 25-28), clobbering any real key the user set; lines 43-44
   use `:-` defaults correctly, so this one line is an inconsistency bug, not a
   pattern.

2. **No reproducible bring-up for the core stack; fresh machine is blocked.**
   `start_all.sh:83-110` only *precondition-checks* RAGFlow (:9380) and MCP
   (:9382) and `exit 1`s — it does not start them, and nothing in the repo does
   (the vendored RAGFlow bring-up is a manual conda recipe printed to the console,
   `start_all.sh:86-107`). The LangGraph orchestrator that `/agent` dispatches to is
   design-only (`docs/architecture/component-status.md:27`). The Postgres backing
   store is an external Pigsty Supabase reached by hand-filled `SUPABASE_URL` +
   `SUPABASE_ANON_KEY` placeholders (`secrets.env.example:108-111`). Net: of the
   two documented test paths, only **Path B** (the A2A demo fleet) is
   self-contained and runnable today; Path A — the actual product — is a manual,
   multi-hour, three-system assembly that cannot succeed end-to-end in this
   checkout (the `/agent` body is a placeholder). Deployment docs do not state this
   plainly enough at the entry point a new operator reads first.

3. **`stop_all.sh` kills by loose substring match and tears down infra it never started.**
   `scripts/stop_all.sh:11-17` uses `pkill -f "langchain_agent"`,
   `pkill -f "ragflow_server.py"`, `pkill -f "mcp/server/server.py"` with no
   pidfile, no `pgrep` preview, and no scoping. `pkill -f` matches any process
   whose full command line contains the pattern — on a dev machine with multiple
   checkouts, an IDE terminal running an editor on
   `extensions/custom_services/langchain_agent/...`, or any Python REPL with that
   string in its history, this kills innocent processes. Then lines 20-21
   `cd "$RAGFLOW_DIR" && docker compose -f docker/docker-compose-base.yml down` —
   but *no script in the repo starts that compose file* (AGENTS.md's own repo-reality
   note flags the asymmetry around `stop_all.sh`). The result is a teardown script
   whose blast radius is "anything matching three substrings on this host" plus
   "whatever Docker project happens to be up in ragflow/docker". Note also that
   AGENTS.md / `testing-and-development.md:5` still call `stop_all.sh` "hardcoded"
   to a previous developer's machine-specific paths — it now derives `REPO_ROOT` the
   same way `start_all.sh` does (`stop_all.sh:5`), so the *docs* are the stale half.

### Medium

4. **Architecture docs misdescribe current behavior in both directions — an
   operational hazard.** `docs/architecture/component-status.md:61-64` (drift item 4)
   claims `extensions/testing/demo_agent/sql/init.sql` uses "MySQL-style inline
   INDEX clauses — invalid in Postgres; it will fail". The current file uses valid
   standalone `CREATE INDEX IF NOT EXISTS` statements
   (`extensions/testing/demo_agent/sql/init.sql:13-14`) — the compose postgres init
   will succeed. Conversely, drift item 5 (lines 64-65) claims "A2A auth is a prefix
   check only; the `acl` block is not enforced" — but `extensions/testing/demo_agent/main.py:240-275`
   now implements constant-time per-caller key verification (`hmac.compare_digest`)
   with a fail-closed strict mode once any peer key or ACL is configured, and
   `caller_allowed` (line 277) enforces `can_be_called_by`. The compose fleet injects
   peer keys via env (`docker-compose.test.yml:41`) and sets
   `A2A_CONFIG_PATH=/app/config/test_agents.yaml`, so strict mode is active in the
   documented test path. A reviewer or operator trusting the status matrix will
   "fix" things that aren't broken and leave real gaps open.

5. **`gen_secrets.sh` never fills `RAGFLOW_PG_PASSWORD`, which the rest of the
   model treats as required.** The generator's fill list (`scripts/gen_secrets.sh:105-116`)
   covers A2A keys, `RAGFLOW_SECRET_KEY`, `MYSQL_PASSWORD`, `MINIO_PASSWORD`,
   `ELASTIC_PASSWORD`, `OPENSEARCH_PASSWORD`, `REDIS_PASSWORD` — but not
   `RAGFLOW_PG_PASSWORD`, which `secrets.env.example:70-73` marks as needing to
   match the live `ragflow` Postgres role under `DB_TYPE=postgres`, and which
   `scripts/secrets.sh:92` includes in its placeholder-warning list. Every fresh
   bootstrap therefore ends with a permanent warning the provided tooling can never
   clear, and the one secret RAGFlow most needs to talk to the *real* backing store
   is the one the "safe to run repeatedly" automation silently skips.

6. **Doc/config references to `.env.a2a` are dead.** `config/test_agents.yaml:4-8`
   tells readers to "Copy .env.a2a.example -> .env.a2a for secrets" and says keys
   come "via the A2A_API_KEY env var (see docker-compose.test.yml -> .env.a2a)" —
   but the repo switched to the single `secrets.env` model and there is no
   `.env.a2a` mechanism in the compose file (it uses `env_file: secrets.env` +
   `${A2A_*_KEY}` interpolation). `.env.a2a.example` still exists at repo root,
   further confusing which file is canonical. Anyone following the yaml header's
   instructions produces a file nothing reads.

7. **`testing-and-development.md` Path B command line mentions a `postgrest`
   service that does not exist.** `docs/architecture/testing-and-development.md:66`
   says `docker compose -f docker-compose.test.yml up -d --build` brings up
   "alpha:8010 beta:8011 gamma:8012 + pg/redis/postgrest" — the compose file has
   exactly five services (3 agents, postgres, redis); there is no postgrest. Minor
   in isolation, but this doc is the canonical "how to run it" and every drift
   erodes trust in the rest.

8. **Fixed host ports + hardcoded `container_name` = one fleet per machine, no
   escape hatch.** `docker-compose.test.yml` hardcodes `container_name:
   test_agent_alpha` etc. (lines 25, 69, 113) and host ports 8010-8012/5433/6380
   with no `${VAR}` override. A second checkout, a parallel CI run on a self-hosted
   runner, or any local service already on 5433 will collide with a compose-level
   error that the file gives no guidance on. Low impact for a test rig; worth a
   comment or a `.env`-driven port prefix if self-hosted CI is ever planned.

### Low

9. **CI compose build is best-effort by design.** `.github/workflows/ci.yml:132-134`
   sets `continue-on-error: true` on the agent image build. Understandable for CI
   minutes, but it means a Dockerfile breakage (e.g. the noted root-relative COPY
   convention, `extensions/testing/demo_agent/Dockerfile:13-15`) surfaces only when
   someone runs Path B locally — the CI job most likely to catch it is the one that
   can't fail.

10. **`start_all.sh` launch hygiene.** Fixed log path `/tmp/agent.log` (line 134,
    overwritten on every start, world-readable tmp), no pidfile, 3-second sleep
    then an unverified green status banner (lines 137-147), and `pip install -e . -q`
    (line 125) run from `$AGENT_DIR` — which installs *that* directory, not the repo
    root `pyproject.toml`, so the installed package set depends on which directory
    the script happens to `cd` into. Each is small; together they mean "did the
    agent start?" is genuinely hard to answer from the script's own output.

11. **`tests/test_real_a2a.py` default keys are guaranteed-fail placeholders.**
    `tests/test_real_a2a.py:36-39` defaults to `sk_a2a_agent_alpha_CHANGEME` etc.
    when env vars are unset — but the demo agents in strict mode verify against the
    env-injected keys, so running the suite without `source scripts/secrets.sh`
    fails every authenticated call with 401 and no hint why. A skip-with-reason
    when keys are placeholders would be kinder than a red suite.

## Recommendations

Prioritized, actionable:

1. **Fix `start_all.sh` to launch the real package and tell the truth.** Change
   line 134 to `python -m extensions.custom_services.langchain_agent`, run
   `pip install -e .[dev]` from `$REPO_ROOT` (or drop the auto-install), poll
   `/health` until it returns `{"ok": true}` or time out with a red status, write
   logs to `$REPO_ROOT/logs/agent.log` with a pidfile, and gate the final banner on
   the actual health response. Remove the unconditional `OPENROUTER_API_KEY`
   clobber at line 53.
2. **Rewrite `stop_all.sh` around pidfiles and project-scoped compose.** Record
   PIDs at start; stop by pidfile with fallback to a `pgrep -f` *preview* and
   confirmation; make the `docker compose down` step target only the project the
   repo actually starts (or drop it and document Path B's `down -v` as the teardown).
   Update AGENTS.md / `testing-and-development.md` once it's done — the current
   "stop_all.sh is hardcoded" note is itself stale.
3. **Add a one-command Path B verification to CI that can fail.** Either give the
   compose `build` step a real gate (remove `continue-on-error`) or add a job that
   runs `docker compose -f docker-compose.test.yml up -d` + `pytest -m e2e tests/test_real_a2a.py`
   with dummy keys on a runner with Docker. Today the only fully runnable path has
   no automated verification.
4. **Refresh `component-status.md` drift items 4 and 5** (demo init.sql is valid;
   A2A auth is per-caller + ACL-enforced in strict mode), the `.env.a2a` references
   in `config/test_agents.yaml`, the `postgrest` mention in `testing-and-development.md:66`,
   and the `stop_all.sh` "hardcoded" notes in AGENTS.md / CLAUDE.md. The status
   matrix is explicitly the "read first" doc; stale entries there poison every
   downstream decision.
5. **Add `RAGFLOW_PG_PASSWORD` to `gen_secrets.sh`'s fill list** (or remove it from
   `secrets.sh`'s warning list if it is genuinely operator-supplied-only) so a fresh
   bootstrap ends clean with no un-clearable warnings.
6. **Document the bring-up reality at the front door.** README or a
   `docs/architecture/runbook.md` section that states, in order: what a fresh
   machine can run today (Path B only, one command), what it cannot (Path A — needs
   the vendored orchestrator, a manually started RAGFlow backend + MCP, and a
   hand-provisioned Pigsty Supabase), and the exact port map. `RUNBOOK_ANALYST_DOGFOOD.md`
   is a good model for tone; the deployment story needs the same treatment.
7. **Parameterize compose host ports** (`"${A2A_ALPHA_PORT:-8010}:8000"` etc.) if
   parallel environments are ever needed; otherwise add a comment documenting the
   one-fleet-per-machine constraint.
8. **Make `test_real_a2a.py` skip with a reason** when `A2A_*_KEY` are unset or
   placeholders, instead of failing 401 across the suite.

## Summary

- **What works today:** the A2A test fleet (Path B) is genuinely one-command and
  well-built — pinned images, health-gated deps, hardened auth; the secrets
  toolchain (`gen_secrets.sh` / `secrets.sh` / `render_ragflow_conf.py` / scan
  gate) is a model worth keeping; CI's Postgres-backed `memory-gates` job is a real
  security floor, not theater.
- **What does not:** the primary bring-up path — `start_all.sh` launches a module
  that doesn't exist (and can't, until the design-only orchestrator lands),
  clobbers a real API key with a placeholder, and reports green without verifying;
  `stop_all.sh` kills by loose substring and downs compose infra nothing starts.
- **Fresh-machine verdict:** a new operator can bring up the demo fleet in minutes
  and nothing else; the core stack requires manual assembly of three external
  systems plus code that is not in this checkout.
- **Doc health is the sleeper risk:** the component-status drift list — the doc
  everyone is told to read first — now misdescribes the demo-agent DDL, the A2A
  auth model, and `stop_all.sh` portability, in both directions.
- **Top three fixes:** (1) make `start_all.sh` launch the real package with a real
  health gate, (2) rewrite `stop_all.sh` around pidfiles, (3) re-run and correct
  the drift list — then add a CI gate that actually exercises Path B.
