# feature-implementation — score 8.0

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

## Feature-implementation review — branch `main` @ a859ed4 + working tree

**Method.** For every feature the README and `docs/architecture/component-status.md`
advertise, I read the implementing function, not the doc: all 20 MCP tools in
`extensions/memory/server.py`, the four surfaces (HTTP `:8009` / MCP / CLI /
Skill), team shared memory (teams, keys, retention, corpus), recall compression
budgets, provenance/redaction, the corpus ingest trio, the `scripts/ci/gate_*`
live gates, rate limiting, the caching layers, and tracing. Where docs and code
disagreed, I verified against the working tree and, for the rate-limiter
wiring, against a live probe of the real `create_app()` stack.

### Feature inventory (advertised → verdict)

| Advertised feature | Verdict | Implementing function / gap |
|---|---|---|
| 20 MCP tools | **IMPLEMENTED** | `server.py::build_server` — `TOOL_ORDER` (server.py:475-496) enumerates exactly 20 and the live registration matches; all delegate to `MemoryRepo` behind the single `_guard` choke point (server.py:263-297) that maps every failure to the closed envelope. Tool descriptions match behavior (verified per tool). |
| Investigation verbs (start/record×3/recall/ruled-out/provenance/redact/list) | **IMPLEMENTED** | `repo.py:520-1406`; redaction is author-only plus audited in-transaction owner override; quote text is suppressed on the read paths once `redacted` is set. |
| Personal memory verbs (remember/recall/forget/recall_latest/list_my_memory/search_memory) | **IMPLEMENTED** | `repo.py:1440-1866`; `forget` soft-deletes and reports the RAGFlow index purge honestly (`index_purged`/`index_warning`, server.py:348-389). |
| Corpus ingest trio + search_corpus | **IMPLEMENTED** | `server.py:1137-1341` over `ragflow_index.py:562-861`; dataset bound server-side to the authenticated tenant; degraded envelopes are honest (no fabricated results). |
| Recall compression budgets | **IMPLEMENTED** | `recall.py::select_salient` (four genuinely distinct axes, single-best-finding citation assignment) + `pack_envelope` with an honest `{limit, used, dropped, fetch}` report; wired via `repo.recall(budget_chars=)` (repo.py:1070-1178), tool default 6000. The LLM narrative path exists but is dormant (no key configured); the deterministic heuristic is what runs, and it is real compression, not a transcript dump. |
| Four surfaces at parity | **IMPLEMENTED with documented gaps** | `four-surface-parity.md` is ground truth and matches code: Skill wraps all 16 personal tools + `list-my-teams` (`memory_client.py:235-273`), CLI is an operator-shaped subset (11 memory verbs + `teams *` admin + `keys` + retention; `record-finding`/`provenance` are DEFERRED and say so), API is the auth front door + `/agent` + team management routes, not a raw verb surface. |
| Team shared memory (teams/keys/reads/corpus/retention) | **IMPLEMENTED** | Migrations 0005-0008 present; SQL trigger makes shared-scope keys unmintable without membership; per-request membership exchange in `KeyResolver.resolve` (server.py:155-193); shared read filter `repo.py:145`; owner override forget/redact audited in-tx; team corpus bound per team dataset; `enforce_team_retention` (retention.py:310) hard-deletes expired projections and corpus docs with ledger events. |
| Live CI gates | **IMPLEMENTED but local-only** | `gate_four_surface_matrix`, `gate_real_user_scenarios` (86 checks), `gate_team_corpus`, `gate_team_corpus_retention`, `gate_team_shared_reads`, `smoke_live_stdio` are rigorous (PASS/FAIL lines, residue assertions, FK-safe cleanup) but wired into no GitHub workflow (scout-confirmed), and each exits 0 SKIP without a live stack — see FEAT-04. |
| Rate limiting + circuit breaking | **IMPLEMENTED** (two gaps) | Wired via `_wire_hardening` (app.py:562-570). Live probe of the real app: 7 unhandled 500s trip that route's breaker to 503; 7×401 leaves the breaker CLOSED with failure_count 0 — per-route scoping works. Gaps: per-process only (documented), and the full-table lockout (FEAT-01). |
| Caching layers | **PARTIAL / UNWIRED** | `unified_cache.py` is tested but has zero production consumers; `create_app` wires tracing/rate_limit/error_handlers only — agent-services.md says so plainly. L3 is a stub (FEAT-02). |
| Tracing | **IMPLEMENTED with documented gap** | `TracingMiddleware` wired; spans emit as structured INFO logs by design; no OTel exporter; the documented context-leak caveat has a regression test (`tests/test_tracing_leak.py`). `finish_trace` is double-called on the error path but is idempotent (pop-based), so no defect. |
| LangGraph orchestrator / web UI / tier c | **DOCS-ONLY (📐), honestly labeled** | Absent by design; `orchestrator.run_agent_step` is the real M6 slice (deterministic recall→compose→persist); README banner and component-status both say tier c is not runnable. The one place the honesty slips is the README comparison table (FEAT-03). |
| L3 VectorCacheBackend | **STUB that fabricates success** | get() always None; set()/delete()/clear() report success without work (FEAT-02). |
| RagflowIndex.rebuild_from_events | **STUB (honest)** | explicit `NotImplementedError` (ragflow_index.py:861), documented in docs/issues — the right pattern FEAT-02 should copy. |

### What works unusually well

The memory wedge is the real product and it shows: the registration order is
load-bearing and test-asserted; the error envelope is closed on every path I
exercised; the recall pipeline separates deterministic selection from optional
narration so the feature degrades to something still useful; team isolation is
enforced at three independent layers (trigger, resolver exchange, read filter)
so a single bug can't open a cross-tenant read. The docs' willingness to print
📐 and "not wired" next to its own features is rare and worth protecting.

### Findings (8; two Medium, six Low)

Full details in the findings array. Headline: **FEAT-01** — the 2026-10-03 fix
that bounded `ip_limiters` at 10,000 entries also made the table fail closed
forever (`rate_limit.py:614-616` returns False → hard 429 for any new IP) with
no eviction anywhere, and the X-Forwarded-For trust (default bind `0.0.0.0`)
makes filling it cheap. This is a second-order defect in a reviewed fix, not a
re-litigation of the original unbounded-table finding. **FEAT-02** —
`VectorCacheBackend` violates the repo's own honest-reporting contract by
returning success from set/delete/clear without doing anything; it is the only
place in the product I found a fabricated success. **FEAT-03/04** are
advertising-precision issues: the comparison table claims a web UI the same
README declares not runnable, and the flagship acceptance gates can never run
in CI by construction. **FEAT-05..08** are consistency lows: Chinese
user-facing error strings, a dead L2-init guard around a consumer-less cache,
a split RAGFlow config source in `search_corpus`, and stale line counts in the
ground-truth services doc.

### Features to stop advertising until fixed

1. **L3 / Qdrant vector cache tier** — a no-op stub that fabricates success; the
   module docstring still lists it as a feature.
2. **"Caching layers" as a runtime property of `:8009`** — `unified_cache` is a
   library with no consumer; advertise it as available-for-integration only.
3. **"Ready-to-use web UI ✅" / "Agent workflow canvas ✅" in the comparison
   table** — not runnable in this snapshot; the banner already admits it.
4. **"CI gates" for the five `gate_*.py` scripts** — they are local live gates;
   either wire a real runner or rename `scripts/ci` and reword the claims
   (component-status.md:48's "CI two-key stdio smoke" is the worst offender).
5. **LLM-narrated recall** — the code path is real but dormant; the headline
   "compressed recall" claim should say the live path is deterministic
   heuristics until a key is configured.

### Verdict

Feature implementation is the strongest dimension of this repo: nearly every
advertised capability traces to working code with honest degradation, and the
two 📐 items (orchestrator, web UI) are labeled as such. Nothing Critical; the
Mediums are a self-DoS table and a lying stub, both small diffs. Fix FEAT-01
first.


## What this role would do first

Fix the ip_limiters lockout (FEAT-01): add a last-seen timestamp per entry, evict on access and on the full-table path, and only then revisit XFF trusted-proxy gating — it is a ~40-line change that removes a permanent self-DoS reachable from the default 0.0.0.0 bind.
