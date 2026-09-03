# AI Agent Design Review (ai-agent-design)

**Reviewer perspective:** AI software developer — agent/LLM engineering quality: the LangGraph/LangChain
orchestrator hardening modules, the memory subsystem, the A2A surface, agent definitions, integration
scripts, prompt/context management, and the credibility of the "orchestrator owns memory" claim.

## Verdict

**Score: 5.5/10.** The *memory engineering* in this repo is genuinely good — the event-sourced store,
tenant isolation model, API-key auth, recall compression, and closed error envelopes in
`extensions/memory/` are real, tested (live Postgres CI gates), and designed with the discipline of
someone who has been burned by agent memory failures before. But the *agent* half of this "AI agent
memory platform" is essentially absent: there is no LangGraph orchestrator, no agent loop, no prompt or
context management, no tool-coding agent, and no code path connecting the authenticated `/agent` HTTP
entry point to the memory store it is supposed to own. What exists in `extensions/custom_services/langchain_agent/`
is a production-grade *front door* (auth seam + hardening middleware) with an honest echo stub behind it —
the docs say this plainly, and the code is honest too (`app.py:141-148` never fabricates an answer), which
earns trust. What holds the score back is not the missing code (a partial snapshot is fine) but the
dormant integration debt in the hardening modules: imports pointing at paths that no longer exist, an A2A
skill surface that is disconnected from the only real A2A implementation, and an ACL/rate-limit design that
would not survive first contact with a real deployment. As an AI engineer reviewing this, my headline is:
**the memory wedge is pilot-ready; the agent layer is a well-documented hole, and several hardening modules
have bit-rotted against their own package layout.**

**Real and working:** memory event-sourced store + recall, API-key auth/keymint, auth seam (login/JWT/tenant),
demo A2A fleet over HTTP, CI memory gates, cache/rate-limit/tracing middleware (L1 path).
**Design-only / missing:** LangGraph orchestrator core (`enhanced_agent_runner`, `agent_graph`,
`checkpointer`, `supabase_memory`, `ragflow_mcp`), all prompt/context management, A2A `extensions/a2a/`
server/registry/client, Claude Code skill → orchestrator request flow.

## Strengths

- **The memory subsystem is the real deal.** `extensions/memory/repo.py:1-28` implements an append-only
  event log as source of truth with same-transaction projections, idempotency keys with `ON CONFLICT DO
  NOTHING`, and a `Scope` frozen dataclass whose `__post_init__` validates all four scope dimensions
  (`repo.py:85-121`) — a structural, not conventional, guard against cross-tenant leaks. Every read filters
  by scope columns; a cross-tenant read collapses to `InvestigationNotFound`, not an empty list.
- **Recall returns compression, not a timeline dump.** `extensions/memory/recall.py:1-39` builds four
  genuinely distinct axes (`what_matters_now`, `decided`, `still_open`, `why`) with real citations, a
  deterministic selection layer (no model in the loop), and an optional injectable LLM narrative with a
  deterministic fallback. The four-axis envelope is documented as a stable contract agents can code against
  — that is exactly the right way to design an agent-facing memory interface.
- **Honest stub, honest docs.** `app.py:126-148` `_run_agent` returns `{status: "accepted", note: "agent
  core not wired in this checkout", echo: message}` — it never fabricates model output. `component-status.md`
  is unusually accurate about what is real vs. aspirational, and the code matches it (I verified the
  `ls`/`find` claims myself). This honesty makes the design docs trustworthy as intent statements.
- **Auth engineering is careful.** `jwt_verify.py:80-130` fails closed on every path, distinguishes
  "bad token" (401) from "auth down" (502), enforces audience, and documents the remote-verification
  trade-off. `extensions/auth/apikey.py:152-199` is a textbook constant-time, hash-at-rest, fail-closed
  key verifier with revocation support. `keymint.py:56-69` caps active keys per user (10) against
  runaway minting. Two-role DB posture (`am_migrate` DDL vs `am_app` DML) is enforced in migrations.
- **Tool descriptions as prompt engineering.** `extensions/memory/server.py:270-310` writes
  proactive-capture instructions into the MCP tool descriptions ("PROPOSE this proactively… do not make
  them ask"), and `TOOL_ORDER` (`server.py:218-233`) deliberately registers memory verbs before the
  retrieval mock — someone understands that for MCP agents, tool metadata *is* the system prompt.
- **Hardening middleware is real and tested where it matters.** `unified_cache.py` has a true LRU L1
  (`:114-160`), weak-ref anti-thunder locks (`:462-476`) to avoid unbounded lock growth, null-caching,
  and pattern invalidation; `rate_limit.py` documents its per-process limitation honestly in the module
  docstring (`:11-19`); `tracing.py` bounds active trace contexts with an LRU (`:39, :157`). There are
  dedicated test suites (`tests/test_cache_*.py`) for the cache layers.

## Findings

### F1 — The orchestrator core is absent; "orchestrator owns memory" is not yet credible — **Critical**

The architecture's central claim — a LangGraph/LangChain orchestrator that owns memory (checkpoints,
long-term store, event log) — has **no implementation** in this checkout. `app.py:267-277` `POST /agent`
authenticates, resolves the tenant, and calls `_run_agent`, which echoes the message back
(`app.py:141-148`). There is no graph, no agent loop, no tool binding, no checkpointing, no prompt
assembly — and nothing in `extensions/custom_services/langchain_agent/` imports `extensions.memory.repo`
or `MemoryRepo` for agent purposes (only `keymint` for the key-management routes, `app.py:37`). The
memory store is reachable only through a **separate** MCP stdio server (`extensions/memory/server.py`)
that authenticates with `sk_am_` API keys — a completely parallel identity system (key→`(tenant,user)`
vs JWT→`tenant=sub`). Nothing connects a `/agent` chat session (opaque `session_id`, `app.py:95-97`) to
an investigation or to the general-memory `remember`/`recall`/`forget` verbs. So today, the only "agent"
that can use this memory is an external MCP client (e.g., Claude Code with the wedge connected) — the
platform's own orchestrator cannot.

*Mitigation in docs:* `component-status.md:27` marks this 📐 and the docs are honest. The finding is
**against the product claim**, not against the docs. Score impact remains: a memory platform whose memory
is only usable out-of-band is an integration, not a platform.

*Evidence:* `app.py:126-148`, `app.py:267-277`; `extensions/memory/server.py:46-53` (MCP-only auth path);
absence of any `MemoryRepo`/`recall` usage in `extensions/custom_services/langchain_agent/`.

### F2 — `error_handlers.py` imports from a package path that will never exist — **High**

`error_handlers.py:202-206` and `:233-237` lazily import `from langchain_agent.supabase_memory import …`
and `from langchain_agent.ragflow_mcp import …`. Both problems: (a) those sibling modules **do not exist**
in this snapshot, so the *catch-all* `Exception` handler (`add_error_handlers`, wired in `app.py:194-201`)
raises `ModuleNotFoundError` **while handling another exception** — the exact scenario it exists for.
Today most routes catch their own exceptions, so this is latent; but any unexpected error (a SQLAlchemy
bug outside the `except Exception` envelope, a FastAPI serialization error) turns a 500 into a raw
traceback leak. (b) Even when the orchestrator lands, the absolute import `langchain_agent.*` contradicts
the P1 package layout (`extensions.custom_services.langchain_agent.*`, per `pyproject.toml` and the
module's own relative imports) — so the wiring will *still* be broken the day the siblings arrive, unless
the sibling package is literally importable as top-level `langchain_agent` (nothing installs it that way).

*Evidence:* `error_handlers.py:202`, `error_handlers.py:233`; `app.py:194-201` (wires it); `AGENTS.md`
(P1 packaging section).

### F3 — Two disconnected "skill" systems; A2A package surface is placeholder — **High**

`extensions/a2a/skills.py` defines a `SkillRegistry` plus six built-in skills that return **canned
placeholder data** (`skills.py:305-353`: `{"agents": []}`, `{"reply": "回复内容"}`, `{"opinion": "我的看法是..."}`),
and `add_skills_endpoint` is never called anywhere. The *actual* A2A implementation is the demo agent in
`extensions/testing/demo_agent/main.py`, which dispatches `chat` / `ask_opinion` / `health_check` /
`get_capabilities` / `list_agents` (`main.py:508-527`) — a different action set than `DEMO_A2A_SKILLS`
advertises (`skills.py:260-281`, missing `get_capabilities`/`list_agents`) and different again from the
`capabilities` in `config/test_agents.yaml:19-23` (`technical_discussion`, `code_review`,
`architecture_design` — none of which any agent implements). An LLM-based agent doing capability-based
routing from these sources would hallucinate a coherent picture that does not exist. Only the drift-guard
test keeps the demo's advertised skills ≤ dispatched actions; the registry and the YAML are unguarded.

*Evidence:* `skills.py:260-281`, `skills.py:302-353`; `config/test_agents.yaml:19-47`;
`extensions/testing/demo_agent/main.py:508-527`.

### F4 — A2A auth is a prefix check; ACL in `test_agents.yaml` is unenforced — **High**

`demo_agent/main.py:272` accepts any `X-Agent-API-Key` starting with `sk_a2a_` when no caller map is
configured ("so the demo runs without a config file"), and `:281` skips caller authorization entirely when
no ACL block exists. The rich `acl:` section in `config/test_agents.yaml:51-62` (`can_call` /
`can_be_called_by`) is only loaded if present in the server's own copy of config — the prefix-only branch
means the committed YAML's ACL is decorative in the default path. `interactive_test.py:52-56` even falls
back to the literal placeholder `"sk_a2a_agent_alpha_CHANGEME"` when env vars are unset — which the
prefix check accepts. This is fine for an integration test fleet; it is **not** an agent-security boundary,
and `docs/architecture/multi-agent-a2a.md` should not be read as describing an enforced one.

*Evidence:* `demo_agent/main.py:255-281`; `interactive_test.py:52-56`; `config/test_agents.yaml:51-62`;
`component-status.md:64-65` (acknowledged drift, still open).

### F5 — Rate limiter trusts `X-Forwarded-For` and grows `ip_limiters` unboundedly — **Medium**

`rate_limit.py:554-569` takes `X-Forwarded-For` at face value with no trusted-proxy gating, and
`_check_ip_limit` (`rate_limit.py:571-578`) creates a `SlidingWindowLimiter` per client IP **with no
eviction**. Spoofed XFF values (cheap, since the header is trusted) mint a new limiter per fake IP —
unbounded memory growth in exactly the component meant to absorb abuse. Additionally, the limits are
global/IP-only: despite per-user auth being available on every `/agent` call, there is no per-tenant or
per-user token budget — the thing you most want to rate-limit on an LLM-backed endpoint (cost) has no
per-principal throttle.

*Evidence:* `rate_limit.py:473` (`self.ip_limiters: dict`), `rate_limit.py:554-578`; `app.py:267-277`
(no per-user limit on `/agent`).

### F6 — Internal stats endpoint mounted unauthenticated on the public app — **Medium**

`add_rate_limiting` registers `GET /_internal/rate_limit_stats` with no auth (`rate_limit.py:617-620`),
exposing bucket/window/circuit-breaker internals and per-IP request counts to anyone. Low data
sensitivity, but it is on the same public-facing app as `/agent` and `/_internal/` paths are exactly what
scanners probe. Guard it or mount it on a separate internal app.

### F7 — `UnifiedCache.get` origin-fill counted as a "hit"; `@cached` swallows fetch errors to `None` — **Medium**

`unified_cache.py:560-562` returns `CacheResult(hit=True, source="origin")` for a computed value, so
`hit_rate` (`:656-663`) is inflated by construction (first-fetches count as hits). Worse, the `@cached`
decorator (`:719-736`) returns `result.value` unconditionally — when `fetch_func` raises inside
`get` (`:564-566`), the caller silently receives `None` instead of the exception. A cache decorator that
converts application errors into `None` is a classic source of agent-tool "the tool returned nothing"
heisenbugs. Also `VectorCacheBackend` (`:354-382`) is a no-op stub with `set` returning `True` — kept
disabled by default and honestly commented (`:401-404`), but `get_stats` still tracks `l3_hits` that can
never occur.

*Evidence:* `unified_cache.py:562`, `:564-566`, `:704-736`, `:354-382`.

### F8 — Chat client generates a fresh `session_id` per run; backend ignores it anyway — **Medium**

`chat_with_agent.py:47` mints `str(uuid.uuid4())` as the session id each invocation, so multi-session
continuity is impossible client-side; meanwhile the backend stub returns it verbatim without persistence
(`app.py:141-148`). Both sides are honest about the placeholder, but the seam is underspecified for the
real orchestrator: there is no documented contract for how `session_id` maps to LangGraph `thread_id` /
checkpointer config, and the memory wedge's `Scope` (`tenant,user,namespace,thread_id`) has no defined
mapping from a Supabase-JWT identity (`tenant=sub`) to the API-key identity (`tenant=sub`) the MCP server
uses. These two identity models must be reconciled *before* the orchestrator lands, or the first
integration will discover they don't match.

*Evidence:* `chat_with_agent.py:45-47`; `app.py:95-97,141-148`; `repo.py:85-101` vs `server.py:192-199`.

### F9 — Circuit breaker wraps `call_next`, so it trips on handler bugs, not dependency health — **Low**

`rate_limit.py:542` puts the *entire downstream app* behind one circuit breaker named `"api"`. Circuit
breakers are for external dependency failure (GoTrue, Postgres, RAGFlow, LLM API); here any unhandled
500 from any route increments `failure_count` and will eventually 503 the whole service — the breaker
amplifies a localized bug into a global outage. Also `_transition_to` logs via `print` (`rate_limit.py:394`)
instead of the module logger. Design for per-dependency breakers instead.

### F10 — Tracing is in-memory only; spans die with the process — **Low (documented)**

`tracing.py:12-19` explicitly documents no OpenTelemetry export and spans living only in memory. Fine for
a dev wedge; but an agent platform without a span/exporter story will have no way to debug agent runs
(tool latencies, token counts, MCP round-trips) in production. Track as known gap before pilot.

### F11 — MCP tools take the API key as a per-call argument — **Low (accepted trade-off)**

Every memory tool accepts `api_key: str | None` as an explicit argument (`server.py:67-70,288-291`).
This means secrets flow through MCP tool arguments, where they are typically logged by clients/servers and
retained in conversation transcripts. The env-var fallback exists; a header/session-level auth context
would be cleaner. Accepted pattern in MCP today, but worth revisiting.

## Recommendations

1. **(Blocks everything) Vendor or build the orchestrator core against the existing seams.** The hooks are
   in the right places: `_run_agent` (`app.py:126`), the `Scope` model, the recall contract. Minimum
   credible slice: a LangGraph graph whose config maps `(tenant_id, session_id)` → `Scope`, that calls
   `recall` before the model and proposes `record_*` after — proving the "orchestrator owns memory" claim
   end-to-end on one thread. Reconcile the two identity models (JWT `tenant=sub` vs `sk_am_` key identity)
   as part of this slice, not after.
2. **Fix `error_handlers` before it bites.** Make the absent-module imports lazy *and* defensive
   (`try/except ImportError` per class, or define the exception classes in a module that exists), and use
   the real package path `extensions.custom_services.langchain_agent.*` (or relative imports) so the
   handler works the day the siblings land. Add a test that an unexpected exception in a route yields the
   closed envelope, not a traceback.
3. **Collapse the three "skill/capability" vocabularies into one generated source.** Make
   `config/test_agents.yaml` capabilities generated from the demo agent's actual dispatch actions (or vice
   versa), extend the existing drift-guard test to cover the YAML and `DEMO_A2A_SKILLS`, and either delete
   the placeholder `SkillRegistry` built-ins or mark the module as test-only. An agent-facing registry
   that returns `{"opinion": "我的看法是..."}` is worse than none.
4. **Harden the A2A auth path or narrow its claims.** Require the caller-key map (fail closed when no
   caller keys are configured — the demo fleet already injects real keys via env), enforce the ACL when
   present, and drop the prefix-only fallback except behind an explicit `A2A_INSECURE_DEMO=1` flag. Until
   then, describe the fleet in docs as "unauthenticated demo," not "prefix-authenticated."
5. **Fix the IP limiter:** only trust `X-Forwarded-For` behind a configurable trusted-proxy count, evict
   idle `ip_limiters` entries (TTL map), and add a per-user/per-tenant token budget on `/agent` keyed off
   `require_user` claims — LLM cost control needs per-principal limits, not just global/IP ones.
6. **Guard `/_internal/rate_limit_stats`** (Bearer admin key or separate internal listener), and move the
   circuit breaker off `call_next` onto the actual outbound dependencies (GoTrue, Postgres, RAGFlow, LLM).
7. **Tighten `UnifiedCache` semantics:** count `source="origin"` separately from hits (or fix `hit_rate`
   to exclude it), and re-raise fetch exceptions out of `@cached` instead of returning `None`.
8. **Specify the session contract now:** document how `AgentRequest.session_id` maps to LangGraph
   `thread_id`/checkpointer config and to `Scope.thread_id`, and make `chat_with_agent.py` persist its
   session id (e.g., in `~/.config/agents_memory/`) so multi-run conversations survive.

## Summary

- **The memory subsystem is the standout work in this repo** — event-sourced, tenant-isolated by
  construction, idempotent, with a real four-axis recall compression and live Postgres CI gates. It is
  genuinely pilot-ready as an MCP-facing memory wedge.
- **The agent layer the platform is named for does not exist yet**: `/agent` is an authenticated echo
  stub, so "the orchestrator owns memory" is currently an honest aspiration, not a property of the code —
  the two are connected only by docs, never by an import.
- **Highest-risk defects are integration-drift, not algorithmic:** the catch-all error handler imports
  modules from a path that will never resolve; three different "skill/capability" vocabularies disagree;
  A2A auth is a prefix check while the YAML promises an ACL; and the rate limiter trusts spoofable headers
  with an unbounded per-IP table.
- **The engineering culture is a strength:** fail-closed auth, structured error envelopes, honest
  placeholder behavior, and docs that match the code are all present and consistent. The fixes above are
  small relative to the foundation already laid.
- **Fastest path to a credible demo:** one LangGraph thread that recalls before answering and records
  after — vendored behind the existing `_run_agent` hook and `Scope` model — would turn 80% of the
  design docs from 📐 into ✅ in a single change.
