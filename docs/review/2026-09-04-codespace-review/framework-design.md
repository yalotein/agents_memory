# Framework Design

**Dimension:** overall system framework — layering, separation of concerns, coupling/cohesion,
single source of truth for state/memory, technology choices, and the vendored-upstream strategy.
**Scope note:** `ragflow/` reviewed at integration level only, per repo convention.

## Verdict

The conceptual architecture is genuinely good — a clean three-layer model with a hard
"Memory ≠ Artifact" split, a single MCP seam into the capability layer, and an unusually
honest reality-check discipline (`component-status.md`) that most repos never achieve. But a
framework is judged by what stands up, and the load-bearing wall is missing: **Layer 2, the
LangGraph orchestrator that "owns memory," is entirely design-only**, so the platform's core
claim is currently carried by a standalone side-wedge (`extensions/memory/`) that was
explicitly built *outside* the orchestrator design and shares neither its identity model nor
its scoping dimensions. Around that absent keystone sit two unreconciled identity planes, two
unreconciled A2A implementations, hardening modules whose error path does a live `ImportError`
against the absent orchestrator package, and a retrieval path that is blocked end-to-end. The
vendored-upstream strategy is sound and well-disciplined; the layering *on paper* is sound;
the framework *as built* cannot yet deliver the stated vision, though the memory-first wedge
proves the team can execute when it narrows scope. **Score: 4/10** (7/10 for the design
documents, 2/10 for the assembled system).

## Strengths

1. **The three-layer model is the right shape, and it is written down as a contract.**
   `docs/architecture/overview.md:15-35` defines Layer 1 (skills/entry), Layer 2 (stateful
   orchestrator owning memory), Layer 3 (RAGFlow capability via MCP only), plus a backing
   store — and every subsystem doc maps back to it. `docs/architecture/orchestrator.md:21-57`
   goes further than most design docs: it specifies the intended package layout *and* the
   public API signature (`create_enhanced_agent(settings, memory, ragflow, use_cache,
   use_postgres)`), so whoever vendors the orchestrator has an unambiguous contract to code
   against. That is exactly what a design-only layer should look like.

2. **"Memory ≠ Artifact" is a real architectural principle, consistently applied.**
   `docs/architecture/overview.md:37-48` and `memory-and-persistence.md:56-64` draw the line
   (agent reasoning state → orchestrator/Postgres; business output → RAGFlow/MinIO), and the
   code respects it: the RAGFlow integration seam is exclusively the MCP server
   (`docs/architecture/ragflow-capability-layer.md:44-48` — "The rest of the system reaches
   these capabilities **exclusively through the MCP server**"), and the memory wedge stores
   structure-only event payloads, never artifact content
   (`docs/architecture/memory-and-persistence.md:25-30`).

3. **The memory + provenance wedge is architecturally the best code in the repo.**
   Event sourcing with projections rebuilt in the same transaction
   (`memory-and-persistence.md:25-30`), forget-as-redaction via the separate `claim_content`
   table, two-database-role separation (`am_migrate` DDL / `am_app` DML with
   `search_path=agents_memory`, `memory-and-persistence.md:39-41`), repo-layer tenant/user
   isolation enforced as a CI hard-gate rather than promised via RLS
   (`component-status.md:39-43`), and recall that returns *compression* (four axes with real
   citations) instead of a raw timeline (`memory-and-persistence.md:43-47`). This is a
   coherent, defensible single source of truth for its domain.

4. **The decision-making process is exemplary.** The memory-first-flip design doc
   (`docs/plans/2026-06-22-memory-first-flip-design.md`) records weak demand evidence
   explicitly, rejects the "cathedral on an absent load-bearing pillar" build order, and
   chooses the cheapest test of the riskiest bet (Approach C, `:113-118`). A framework review
   rarely gets to cite a plan that documents its own epistemic status this honestly.

5. **Vendored-upstream strategy is disciplined.** The vendored RAGFlow local mods are
   enumerated (`ragflow-capability-layer.md:72-105`), the vendored `rag/` tree was added
   additively with no overwrites, `pyproject.toml:52-76` excludes `ragflow/` from both ruff
   and pytest so tooling never pretends vendored code is ours, and P3 hardening (allowlist
   file-read confinement, uniform destructive-tool gating, debug-off default, request
   timeouts) is applied at the integration seam where it counts.

6. **Externalizing Supabase to Pigsty via Kong URL+anon-key reduced the secrets surface.**
   The self-hosted Supabase Docker stack was decommissioned (`supabase-stack.md:1-9`);
   the app holds one URL and one anon key, verifies JWTs remotely against GoTrue
   (fails closed, `orchestrator.md:107-112`), and the design docs name the trade-off
   explicitly (`SUPABASE_PIGSTY_INTEGRATION.md:87`).

## Findings

### F1 — Critical: Layer 2, the system's raison d'être, is absent, and the two roadmaps disagree about it

The LangGraph orchestrator — `enhanced_agent_runner`, `supabase_memory`, `ragflow_mcp`,
`agent_graph`, `checkpointer`, `cache_sync` — is **not in this checkout**
(`component-status.md:27`, verified by the doc's own `ls`/`find`). What stands in its place is
an auth front door whose `POST /agent` "authenticates and resolves tenant, then returns a
structured placeholder `{status, note, echo}`" (`orchestrator.md:131-142`). Meanwhile the
optimization proposal's appendix claims Phases 1–3 are "100% test-passing" while `todo.md`
shows Phase 1 integration blocked by an embedding-bind error and Phase 2 not started
(`overview.md:67-79`, `component-status.md:81-83`). Two mutually exclusive status claims for
the same component, neither reconciled. Framework consequence: **every downstream design
artifact** (four-layer memory model, three-phase optimization, multi-agent graph
`Router → Ingestion → Retrieval → Writer → Verifier` at `orchestrator.md:86-91`) currently
describes a system that does not exist, and the only working memory in the repo
(`extensions/memory/`) was deliberately built *outside* that design as a hedge.

### F2 — Critical: Two parallel identity/auth planes with no bridge, and two scoping models that don't meet

Plane A: the auth seam authenticates **Supabase GoTrue user JWTs** (verified remotely,
`GET {SUPABASE_URL}/auth/v1/user` or HS256 via `JWT_SECRET`), and roots identity in the JWT
`sub` → `tenant_id == user_id` (`orchestrator.md:100-147`,
`component-status.md:28,37`). Plane B: the memory wedge authenticates **`sk_am_` API keys**,
hashed in `agents_memory.api_keys`, where "`am` is the authenticator/trust boundary — no
Supabase user-JWT in this path" (`component-status.md:42`,
`extensions/memory/server.py:8-17`). These are two different trust boundaries, two different
credential types, and two different identity stores — and nothing in the repo defines how a
GoTrue-authenticated user in the orchestrator front door gets scoped access to memory rows
keyed by API-key identities, or vice versa. Compounding it, the scoping dimensions differ:
the orchestrator design partitions by `(tenant_id, user_id, thread_id)`
(`memory-and-persistence.md:80-96`) while the wedge partitions by `(tenant, user,
investigation_id)` (`memory-and-persistence.md:32-37`). `thread_id` and `investigation_id`
are never reconciled. The "single source of truth for memory" is currently two sources with
no documented mapping between them.

### F3 — High: The hardening modules' cross-seams hard-import the absent orchestrator — the front door's error path is broken

`error_handlers.py` — wired into the "REAL & tested" `create_app()` at
`app.py:195-199` — lazily executes `from langchain_agent.supabase_memory import ...` and
`from langchain_agent.ragflow_mcp import ...` (`error_handlers.py:202,233,377`), i.e. the
**bare** package name that does not exist in this checkout (the real package is
`extensions.custom_services.langchain_agent.*`, `agent-services.md:9-16`). The happy path
tests pass because no exception reaches the handler; the first real error (a Supabase
timeout, an MCP transport failure — precisely the cases the module exists for) will hit the
lazy import and raise `ImportError` inside the exception handler. So the Layer-2 hardening
 façade is not just unwired — its failure path is a live crash, and the error taxonomy
(`ErrorCode` buckets for Supabase/RLS/RAGFlow at `error_handlers.py:35-52`) is keyed to
exception classes that were never committed. The same stale-name imports afflict
`test_vector_benchmark.py` (`agent-services.md:79-83`).

### F4 — High: A2A is two unreconciled implementations, and the lateral channel has no memory/identity story

The canonical A2A implementation is the *test demo agent* (`extensions/testing/demo_agent/main.py`), while the designed home — `extensions/a2a/{server,registry,client,models}` — is absent, so `extensions/testing/test_a2a_integration.py` "cannot be collected today" (`component-status.md:31-32`, `multi-agent-a2a.md:125-128`). P3 unified the demo server's `/a2a/skills` with `extensions/a2a/skills.py`'s `SkillRegistry` (`multi-agent-a2a.md:90-97`), but `component-status.md:33` still says the registry is "not wired into the demo agent" — the repo's own reality-check rows contradict each other. More fundamentally for framework design: the A2A demo agents keep **purely in-process memory** (per-session dict, last 5 turns, `memory-and-persistence.md:154-155`) and use plaintext shared-secret keys from env — so the lateral channel currently connects agents that share neither the memory substrate nor the identity plane of the rest of the system. As designed, A2A is a dead-end adjunct to the architecture, not a layer of it.

### F5 — High: The capability layer is dark end-to-end — the platform currently has no working retrieval

The `ragflow/rag/` vendor tree unblocked table init (`component-status.md:24-25`), but the
recorded blocker stands: `Fail to bind embedding model: 'NoneType' object is not iterable`
breaks parse/retrieval end-to-end (`component-status.md:76-80`), and the memory wedge's single
retrieval tool is an admitted mock — `search_corpus` "falls back to a small mock response so
the tool contract stays" stable (`extensions/memory/server.py:664-697`). Framework
consequence: **both halves of the "RAG + memory" name are simultaneously unproven in
combination** — retrieval has never run against the vendored stack in this checkout, and
memory has never run against real retrieval. Every integration assumption in the design docs
(artifacts written back to RAGFlow datasets, `artifact_ref` in `interaction_events`,
`ragflow:{tenant}:{user}:{conversation_id}` thread mapping at
`memory-and-persistence.md:86-89`) is unverified.

### F6 — Medium: Storage sprawl threatens the "single source of truth" principle

At full design the platform runs: RAGFlow's own infra (MySQL `rag_flow`, Redis,
Elasticsearch/Infinity, MinIO — `ragflow-capability-layer.md:39-42`), the Pigsty Supabase
Postgres with **three** app schemas in play (`ragflow` for RAGFlow relational metadata,
`agents_memory` for the wedge, plus app tables from `scripts/init-db.sql` —
`component-status.md:25,40`), a planned Qdrant vector cache (`orchestrator.md:79`), the
L1/L2 in-process cache (`agent-services.md:18-32`), and `document_vectors` pgvector table
(`memory-and-persistence.md:121-125`). None of this is wrong per se — the Memory≠Artifact
split justifies most of it — but the app-level tables in `scripts/init-db.sql`
(`agent_requests`, `session_history`, `agent_metrics`, `agent_heartbeats`) overlap
conceptually with the orchestrator's designed `interaction_events` and checkpointer tables,
and nobody has written down which store wins for a given fact. The risk is a slow slide into
"memory in five places," which is precisely what the architecture claims to prevent.

### F7 — Medium: Operational topology is not codified — port collisions, doc drift, and a start script that doesn't start

Kong (Supabase ingress) and the documented agent both want host port 8000; the real agent
runs on 8009 (`repository-layout.md:84-98`). All five plan docs say 8008
(`component-status.md:55-57`). `start_all.sh` "only **precondition-checks** RAGFlow and MCP
and `exit 1`s if they're down, then launches just the LangChain agent"
(`component-status.md:58-60`) despite `QUICK_START.md` claiming it auto-starts everything.
Several docs and test scripts still hardcode a previous developer's machine-specific paths
(`component-status.md:48-54`). For a framework whose thesis is "self-hosted," the absence of
a single declarative topology (one compose file or one runbook that is actually executable)
means every environment reinvents the wiring — and the framework's layering exists only where
the wiring is right.

### F8 — Low: The hardening modules are façade-grade, not production-grade

Documented gaps (`agent-services.md`): the L3 vector cache is a no-op stub (`l3_hits` always
0); `invalidate_pattern` ignores the pattern and clears everything; eviction is
smallest-expiry, not LRU; rate limiting is entirely in-process "despite a docstring claiming
distributed/Redis limiting"; tracing has **no exporter** — spans are held in memory and
dropped on finish. These are acceptable for a dev-stage framework, but the docs' "production
hardening" framing oversells them, and each is a small silent divergence from the stated
architecture.

### F9 — Low: Fork-divergence risk on the vendored RAGFlow is unmanaged

`ragflow/` is a ~78 MB fork with growing local mods (24 `ragflow_web_*` MCP tools, PDF
annotation subsystem, timeout patch, P3 hardening — `ragflow-capability-layer.md:72-105`).
The docs enumerate the mods (good), but there is no recorded upstream-tracking mechanism (no
`vendor.md` patch series, no rebase cadence, no diff manifest), and P4 — locking down
RAGFlow's internal exec surfaces (sandbox `/run`, ExeSQL, crawler, `code_exec`) — is
explicitly deferred (`ragflow-capability-layer.md:129-133`). Since the "MCP-only" trust
boundary depends on the vendored copy behaving, unmanaged fork drift plus unhardened exec
surfaces is a latent framework risk, currently acceptable only because nothing production
runs on it.

## Recommendations

**P0 — Decide the identity unification before writing another memory feature.**
Write a one-page contract answering: which plane (GoTrue-JWT `sub` or `sk_am_` keys, or a
mapping table between them) authenticates the memory wedge when it is called from the
orchestrator, and how `thread_id` ↔ `investigation_id` relate (e.g. `investigation_id` as a
namespaced superset of thread, or an explicit join table). Without this, every future feature
deepens F2. The pieces to reuse exist: `extensions/auth/apikey.py`'s `Identity` and
`auth/provisioning.py`'s `tenant_for`.

**P0 — Vendor or write the orchestrator behind `/agent`, but smallest-first.** Follow the
wedge philosophy the repo already endorsed (`2026-06-22-memory-first-flip-design.md`): one
`create_agent` + `PostgresSaver` + `load_mcp_tools`, not the 60-route REST cathedral. Until
then, downgrade the claims: the proposal appendix's "Phases 1–3 100% test-passing" and
`todo.md`'s "blocked" must be reconciled in one place (`component-status.md` is the right
one), and the two roadmap docs should point at it as the arbiter.

**P1 — Make the hardening seams abstract interfaces, not hard imports.** Replace
`from langchain_agent.supabase_memory import ...` in `error_handlers.py:202,233,377` with
registration-based exception mapping (or `try/except ImportError` degradation), and fix the
stale bare-package imports in `extensions/testing/test_vector_benchmark.py`. The error
envelope is the framework's outermost contract; it must not crash on the first real error.

**P1 — Resolve the retrieval blocker or formally defer it.** Either fix the
`Fail to bind embedding model` bind error and prove one end-to-end
ingest→parse→retrieve round-trip against the vendored stack, or mark retrieval as
explicitly out of scope in the architecture docs until it is fixed — the current state (real
RAG claimed, mock `search_corpus` shipped, blocker recorded only in `todo.md`) lets every
consumer guess wrong.

**P1 — Consolidate A2A on one implementation.** Either promote the demo agent's
auth+ACL+dispatch into `extensions/a2a/` as the real package (its code is the better of the
two), or delete the absent package's integration test and demote `extensions/a2a/` to
"contract scaffolding" in the status table. Fix the contradictory status rows
(`component-status.md:31-33` vs `multi-agent-a2a.md:90-97`) in the same change.

**P2 — Write the store-assignment matrix.** One table: fact type → owning store → schema
→ why. Decide the fate of `scripts/init-db.sql`'s `session_history`/`agent_requests` vs the
orchestrator's `interaction_events` now, before both exist in production. This is a
two-hour doc that prevents the F6 sprawl from calcifying.

**P2 — Codify the runtime topology.** One executable compose (or a corrected `start_all.sh`
+ `stop_all.sh` pair) plus a port map that matches reality (8009, Kong 8000, MCP 9382,
RAGFlow 9380); sweep the five plan docs and `tests/test_real_a2a.py` for the stale
machine-specific paths and port 8008. A self-hosted framework that can't be started from a
clean checkout is a design, not a framework.

**P3 — Manage the fork.** Add a `ragflow/vendor.md` patch manifest (or vendor-tracking
branch) listing each local mod as a named patch with intent, and schedule the P4 exec-surface
lockdown before any real tenant data flows through the MCP tools.

## Summary

- **The design is better than the build.** The three-layer model, Memory≠Artifact split,
  MCP-only capability seam, and honest status docs are top-quartile architecture writing —
  but Layer 2 (the orchestrator that owns memory) is entirely absent, so the framework's core
  claim currently rests on a side-wedge built outside that design.
- **Identity is the most urgent architectural debt.** Two parallel auth planes (GoTrue JWT
  vs `sk_am_` keys) and two unreconciled scoping dimensions (`thread_id` vs
  `investigation_id`) mean there is no single source of truth for *who a request is* — fix
  this contract before building more on either plane.
- **Every seam to the absent orchestrator is a live break, not a clean interface.** The error
  handler of the "real and tested" front door hard-imports missing modules; the L3 cache,
  tracing exporter, and distributed rate limiting are stubs or in-process only.
- **Neither half of "RAG + memory" has been proven in combination.** Retrieval is blocked by
  an embedding-bind error and the shipped retrieval tool is a mock; A2A exists twice, with
  the canonical version being a test demo agent with in-process memory.
- **The wedge strategy itself is validated.** `extensions/memory/` (event sourcing, two-role
  DB, CI-gated isolation, recall compression) proves the team can execute the framework
  vision when scope is narrow — the recommendation is to apply exactly that discipline to the
  orchestrator, identity unification, and one working retrieval path, in that order.
