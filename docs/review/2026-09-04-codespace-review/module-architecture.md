# Module Architecture

**Reviewer dimension:** internal module structure of repo-authored code —
`extensions/` (auth, memory, testing, custom_services/langchain_agent, a2a),
`scripts/`, `config/`, `pyproject.toml` packaging. Vendored `ragflow/` assessed
only at integration level.

## Verdict

**Score: 6.5/10.** The module architecture of what is *actually present* is
better than one would expect from a partial snapshot: the import graph is
acyclic and verified clean, the packaging story is real (a fresh `pip install
-e .[dev]` in a throwaway venv imports every package and boots the app
factory), and the memory wedge (`extensions/memory/`) is a genuinely
well-factored vertical with disciplined lazy imports and a structural
tenant-isolation boundary. But three things keep this from a higher score:
(1) the wired-in global error handler is broken in this snapshot — I verified
empirically that any unhandled exception produces an **empty-body 500** instead
of the advertised closed error envelope, because the handler's first statement
imports an absent module via an import path that will *still* be wrong after
the orchestrator lands; (2) memory ownership is split-brain — the designed
Layer-2 LangGraph orchestrator (absent) and the shipped event-sourced store in
`extensions/memory/` (real, and deliberately bypassing the orchestrator) have
no defined integration contract, and the orchestrator's front door already
couples itself to the wedge's key store; (3) naming and doc drift is
accumulating (`langchain_agent` contains no LangChain, `claude-code-skills` is
not importable under its documented name, stale "not wired" comments). None of
these are fatal; all are cheap to fix now and expensive to fix after the
orchestrator core is vendored.

Scope note: findings below distinguish **real** (present, tested, runnable)
from **design-only/missing** per `docs/architecture/component-status.md`.

## Strengths

- **Acyclic, one-directional dependency graph.** Verified by grepping all
  intra-repo imports:
  `extensions/auth` (leaf, zero internal deps) ← `extensions/memory` ←
  `extensions/custom_services/langchain_agent`. Nothing imports back toward
  auth from below, `extensions/memory` never touches `custom_services`, and
  there is no cycle anywhere. The partial snapshot (missing orchestrator core,
  missing A2A server package) does **not** break the module graph — it degrades
  it gracefully (see Finding 1 for the one exception).
- **Packaging is real and verified.** `pyproject.toml:25-33` declares a minimal,
  honestly-commented core dependency set (fastapi/pydantic/pyjwt/httpx for the
  auth seam, sqlalchemy/psycopg/mcp for the wedge) with heavy/optional imports
  kept lazy (redis in `unified_cache.py:230`, FastMCP in `server.py:247`,
  `ragflow_sdk`/`httpx` in `ragflow_index.py:28-43`). I confirmed in a fresh
  Python 3.11 venv: `pip install -e .[dev]` succeeds, `create_app()` boots and
  wires all three hardening middleware (`['tracing', 'rate_limit',
  'error_handlers']`), and 133 unit tests pass / 13 skip (e2e/DB-gated).
- **The memory wedge is the architectural highlight.** Clean internal layering:
  `server.py` (MCP front door, auth resolution) → `repo.py` (event-sourced
  store, all SQL) → `errors.py`/`_dsn.py` (cross-cutting, no upward deps), with
  `keymint.py` owning the *only* INSERT path into `api_keys` (single-writer
  discipline, `keymint.py:1-11`), `recall.py` as a pure compression layer with
  injectable LLM + deterministic fallback, and `migrate.py` split from `repo.py`
  to mirror the two Postgres roles (`am_migrate` DDL vs `am_app` DML). Tenant
  isolation is structural — `Scope(tenant, user, investigation_id)` threaded
  through every repo method — not a convention.
- **Single-source-of-truth discipline in the A2A seam.** The demo agent imports
  the canonical `DEMO_A2A_SKILLS` from `extensions/a2a/skills.py:260` (with a
  documented file-load fallback for its container build,
  `demo_agent/main.py:24-49`) and the constant-time comparator from
  `extensions/auth/apikey.py:115` — one audited primitive for two fleets, with a
  drift-guard test asserting the endpoint stays in sync.
- **Seams for the absent orchestrator are explicit, not implicit.**
  `app.py:126-148` `_run_agent` is a documented, single extension point; the
  hardening wiring in `_wire_hardening` (`app.py:156-205`) is per-module
  guarded so a missing sibling degrades to a logged skip rather than a boot
  failure. `test_a2a_integration.py:17-21` self-skips via `importorskip` rather
  than failing collection (note: `component-status.md:32` is stale on this — it
  claims the file "cannot be collected"; it collects fine and skips).

## Findings

### 1. High — The wired global error handler is broken: unhandled exceptions return an empty-body 500, and the import path is wrong even after the orchestrator lands

`error_handlers._handle_known_exceptions` begins with an **unconditional**
`from langchain_agent.supabase_memory import ...` (`error_handlers.py:202-206`)
and later `from langchain_agent.ragflow_mcp import ...` (`error_handlers.py:233-237`).
Both target modules are design-only/absent, which the code acknowledges — but
the mitigation in `app.py:194-201` only protects *wiring*, not *firing*. I
verified empirically (FastAPI TestClient against `add_error_handlers`): raising
a plain `RuntimeError` in a route yields `status 500` with an **empty body** —
the handler itself raises `ModuleNotFoundError` on line 202 while handling the
original exception, so the promised closed envelope (`ErrorCode.INTERNAL_ERROR`
+ `request_id`, `error_handlers.py:297-303`) never reaches the client. Today
this is masked because `app.py` routes catch most exceptions and re-raise
`HTTPException`, but the first genuinely unhandled exception (a middleware
bug, a pydantic edge, a future route without a try block) silently loses the
error contract.

Worse, the import path is wrong **independent of the snapshot**: it is
top-level `langchain_agent.*`, but P1 made the package importable only as
`extensions.custom_services.langchain_agent.*` (`pyproject.toml:52-56`), and
the designed orchestrator location is `ragflow/langchain_agent/` — neither
puts bare `langchain_agent` on `sys.path`. When the orchestrator is vendored,
these imports still fail. This is the one place where the partial snapshot
*does* break the module graph — a wired, advertised contract whose handler
body is unexercisable.

### 2. High — Memory ownership is split-brain: the real store and the designed orchestrator have no integration contract, and the front door already couples to the wedge

Per `component-status.md`, Layer 2's designed memory (LangGraph checkpointer +
store + `interaction_events`) is 📐 design-only. What actually shipped is a
*parallel* memory system — the event-sourced `agents_memory` schema served
directly over MCP stdio (`extensions/memory/server.py`), which by design never
passes through the orchestrator and uses API-key auth, not Supabase JWT
(`server.py:1-35`). Meanwhile the orchestrator's front door already imports
the wedge and mints keys into its store: `app.py:37-38` imports
`extensions.memory.keymint` and the private-ish `extensions.memory._dsn`;
`app.py:292-327` implements `/provision-key` on top of the wedge's
`api_keys` table. So the seam of the *absent* component is build-time coupled
to the *present* component that is architecturally supposed to sit behind it.
When the LangGraph core lands, who owns memory — the checkpointer/store design
or the `investigation_events` event log? Is the wedge a sidecar, a replacement,
or a substrate? No doc or interface answers this, and the risk is two
divergent memory truths per tenant. Decide and document the boundary *before*
vendoring the orchestrator, or the integration will be decided ad hoc by
whoever wires `_run_agent` first.

### 3. Medium — Packaging edge cases: non-package "skill", tests shipped inside the installed package, and a default-test-run gap

Three smaller packaging/module-boundary issues, all verified:

- `extensions/claude-code-skills/` is hyphenated and has no `__init__.py`, so
  it is not importable and is silently excluded from
  `pyproject.toml:56`'s `include = ["extensions*"]`. Yet the module docstring
  documents `python -m extensions.claude_code_skills.auto_commit`
  (`auto_commit.py:15-16`) — an invocation that can never work. The test suite
  works around it by loading the file by path
  (`tests/test_auto_commit_porcelain.py:17-24`). Rename to
  `claude_code_skills`, add an `__init__.py`, or fix the doc; the current state
  lies to readers.
- `extensions/memory/test_*.py` (7 files, ~3.3k lines of tests) and
  `conftest.py` live *inside* the installed package, so they ship in the wheel
  and are importable as `extensions.memory.test_repo` in production installs.
  Separately, `pyproject.toml:71` `testpaths = ["tests", "extensions/testing"]`
  means a plain `pytest` **silently skips the entire wedge test suite**; those
  tests only run when invoked explicitly via `scripts/ci/run_memory_gates.sh`
  (which requires a live Postgres) or `pytest extensions/memory`. A developer
  running the "standard" command gets false confidence.
- `_dsn.py:22-29` resolves the repo-root `secrets.env` via
  `Path(__file__).parents[2]` — correct only in an editable checkout. In a
  wheel install the path points into `site-packages` and the fallback silently
  vanishes. More fundamentally, a *library* reading a git-ignored secrets file
  couples runtime code to repo layout and weakens the env-only config
  discipline the rest of the codebase follows (`app.py:13-18`). Env-first with
  a clear error (which `resolve_dsn` already raises) is enough; drop the file
  fallback or confine it to the CLI/dev tooling.

### 4. Medium — Cross-layer imports reach into private modules; auth lookup bypasses the repo API

`app.py:38` imports `extensions.memory._dsn` — a private-by-convention module —
from another top-level package, and `server.py:102` has `KeyResolver` calling
`self._repo._connect()` (acknowledged with `# noqa: SLF001`). Both are
pragmatic today, but they are boundary violations that will ossify: the moment
a third consumer wants DSN resolution or a raw connection, the "private"
modules become de facto public with no designed API. Extract a small shared
config/connection module (e.g. `extensions/platform/`) that both `memory` and
`custom_services` depend on, and give `MemoryRepo` a first-class
`lookup_key_record()` or context-managed connection for the auth seam instead
of private-member access.

### 5. Medium — Naming and comment drift is accumulating around the absent orchestrator

The package `extensions/custom_services/langchain_agent/` contains zero
LangChain/LangGraph code — it is an auth seam plus hardening middleware — yet
its name is the strongest claim in the repo about where the orchestrator
lives. Inside it: `add_error_handlers`'s docstring claims "It is not invoked
by any app in this partial snapshot" (`error_handlers.py:310-317`) — stale;
`app.py:194-199` wires it. `keymint.py:6-7` says its callers are "the memory
service's HTTP `/provision-key` endpoint" — actually the auth seam's
(`app.py:292`). These look trivial but they are exactly the breadcrumbs a
future integrator follows when wiring in the orchestrator core; wrong ones
steer the integration. `component-status.md`'s claim that
`test_a2a_integration.py` "cannot be collected" (line 32) is also stale
(it self-skips cleanly). A sweep is cheap.

### 6. Low — `extensions/a2a/skills.py` is a placeholder package wearing a real package's clothes

`skills.py` is real and functional as a registry, but: the registry is a
class-level mutable global (`skills.py:78-83`) with no isolation between
importing processes; the built-in skills return canned data
(`skills.py:302-354`, already flagged 🟡 in component-status); `Skill.handler`
holds a raw `Callable` inside a pydantic model — `model_dump()` succeeds but
embeds a function object, so the `GET /a2a/skills/{name}` helper
(`skills.py:375-381`) would fail JSON serialization at runtime if ever mounted;
and the only production consumer of this module is the `DEMO_A2A_SKILLS`
constant, not the registry. It is fine as scaffolding, but it should not be
presented (in docs or naming) as the A2A layer — that remains 📐 absent.

### 7. Low — `scripts/` is an unbounded grab-bag with undeclared dependencies

`scripts/` mixes platform tooling (`gen_secrets.sh`, `ci/`, `security/`),
DB bootstrap (`init-db.sql`, `create_provisioning_table.sql`), client CLIs
(`chat_with_agent.py`, `supabase_login.py`), and one-off demo/recording
artifacts (`record_demo_video.py`, `record_hybrid.py`, `capture_screenshots.py`,
`burn_cursor.py`, `record_one_take.sh`). The demo-recording scripts pull
`playwright` and `PIL`; `chat_with_agent.py:14` and `supabase_login.py:26`
import `requests`, which is in **no** dependency list (core or dev) — they
only work in an environment where it happens to be installed. Scripts are
excluded from packaging, so nothing breaks the build, but as the repo's
"operating manual" lives here, the lack of any boundary (or a
`scripts/README` taxonomy) makes the runtime topology hard to reconstruct.
`stop_all.sh` remains hardcoded to a machine-specific path (noted in
`AGENTS.md`; `start_all.sh` was fixed). Consider `scripts/{platform,clients,
demo}/` and declaring `requests`/`pyyaml` in `[dev]`.

## Recommendations

Prioritized, actionable:

1. **Fix the error-handler catch-all now** (Finding 1). Guard the
   `langchain_agent.*` imports in `try/except ImportError` and fall through to
   the generic `INTERNAL_ERROR` envelope, and/or correct the import path to the
   real package (`extensions.custom_services.langchain_agent.*`). Add a unit
   test that raises a non-HTTP exception through `create_app()` and asserts a
   structured JSON body — today nothing covers the catch-all, which is why the
   breakage is silent.
2. **Decide and document the memory-ownership boundary before vendoring the
   orchestrator** (Finding 2). Write the contract for how the LangGraph
   checkpointer/store relates to the `agents_memory` event log (sidecar?
   substrate? successor?), and record it in `docs/architecture/memory-and-persistence.md`.
   Until then, treat `app.py`'s key-management routes as explicitly provisional.
3. **Tighten packaging hygiene** (Finding 3): move `extensions/memory/test_*.py`
   to `tests/extensions/memory/` (or add `extensions/memory` to `testpaths`
   with clear DB-gate markers); stop shipping tests/conftest in the wheel via
   `packages.find` exclusions or an `extensions.memory` src layout; fix or
   remove the `python -m extensions.claude_code_skills...` docstring; drop the
   `secrets.env` file-read fallback from `_dsn.py` (env-only, fail loudly).
4. **Extract a shared lower layer** (Finding 4): create `extensions/platform/`
   (config/DSN + connection management) that `extensions.memory` and
   `extensions.custom_services` both depend on; give `MemoryRepo` a public
   method for the key lookup `KeyResolver` needs. This inverts the current
   awkward edge from the orchestrator seam into the wedge's private modules.
5. **Rename or re-scope `langchain_agent`** (Finding 5) — e.g.
   `extensions/agent_seam/` or `extensions/front_door/` — so the name stops
   pre-claiming the orchestrator's home, and sweep stale status comments
   (`error_handlers.py`, `keymint.py`, `component-status.md:32`) in the same
   pass.
6. **Declare script dependencies and taxonomize `scripts/`** (Finding 7):
   add `requests` (and `pyyaml` if promoted) to `[dev]`, split demo-recording
   scripts into `scripts/demo/`, and finish porting `stop_all.sh` the way
   `start_all.sh` was.

## Summary

- The real module graph is **acyclic, importable, and pip-installable** — I
  verified `pip install -e .[dev]`, app boot, and 133 passing unit tests in a
  clean venv; the partial snapshot does not break the graph except in one
  place.
- **Top flag:** the wired global error handler returns an empty-body 500 on
  any unhandled exception because it unconditionally imports absent modules via
  an import path that stays wrong even after the orchestrator ships
  (`error_handlers.py:202`, verified empirically) — fix and add a catch-all
  test.
- **Top structural risk:** memory ownership is split-brain between the shipped
  `extensions/memory` event-sourced store and the design-only LangGraph
  orchestrator, with the orchestrator's front door already coupled to the
  wedge (`app.py:37-38`); the boundary must be decided before the core lands.
- The memory wedge is the model citizen: clean layering, lazy heavy imports,
  single-writer key minting, structural tenant isolation, two-role DB posture
  enforced in CI hard-gates.
- Debt to pay down: packaging hygiene (tests shipped in the wheel, hyphenated
  non-package "skill" dir, secrets-file fallback in library code), private-module
  imports across layers, and accumulating naming/comment drift around the
  absent orchestrator. Overall **6.5/10** — solid bones, a few load-bearing
  cracks to seal before the missing core arrives.
