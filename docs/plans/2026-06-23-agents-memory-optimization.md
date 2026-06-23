# Plan: agents_memory optimization — comprehensive memory, multi-agent access, one-tap shared memory

> Status: **design proposal** · Branch `new-update` · Date 2026-06-23  
> Builds directly on the working memory wedge (`extensions/memory/`) and the now-operational RAGFlow back-engine.  
> Companion: `docs/learning/2026-06-23-ragflow-pigsty.md` (RAGFlow operationalization + the scoring-bug root-cause).

## Executive recommendation

Keep the shipped wedge exactly as it is — event-sourced Postgres as the single source of truth, `sk_am_` keys as the only credential the MCP verifies, `Scope` as the one isolation chokepoint — and grow it along three orthogonal axes:

1. **Generalize memory beyond investigations.** `Scope` becomes `(tenant, user, namespace, thread_id)`; investigations are just `namespace='investigation'`. Add agent-agnostic `remember / recall / forget` verbs and a generic `memories` projection, backed by the same event log.
2. **Make RAGFlow a derived, rebuildable semantic index over memory text.** RAGFlow never becomes a second store; it holds an embedded *copy* of memory text for cross-thread/cross-namespace semantic recall, with Postgres staying authoritative.
3. **Expose the wedge over streamable-HTTP with header auth** and add our own **magic-link auth facade** that hides Supabase from the user. One `am login` on any host returns a scoped `sk_am_` key pointing to `tenant=user=sub`; same Supabase account → same memory namespace everywhere.

Decisive choices:

- **Our own backend owns the user-facing login** (magic-link), wrapping Supabase GoTrue internally. The user/agent never sees Supabase URL or keys.
- **Key-exchange, not JWT-native MCP.** The short-lived JWT is used once at login to mint a long-lived `sk_am_` key; the key is per-host, individually revocable, and verified locally by hash.
- **Postgres authoritative, RAGFlow derived.** A RAGFlow wipe loses nothing; `am index rebuild` replays the event log.
- **One identity string.** `tenant = user = sub` is produced by our auth facade and is the only tenant value used in both Postgres `Scope` and RAGFlow `meta_fields`. That is the entire cross-host sharing mechanism.

## Target architecture

```
                         ┌──────────── ONE-TAP LOGIN (per host) ────────────┐
                         │  `am login`  ──email magic-link──▶  our backend  │
                         │       (our backend brokers Supabase GoTrue       │
                         │        internally; user never sees Supabase)     │
                         │       ├─ returns short-lived JWT (≈1h)          │
                         │       └─ /provision-key exchanges JWT for        │
                         │          scoped sk_am_ key ONCE                  │
                         │          → ~/.config/agents_memory/credentials   │
                         └──────────────────────────────────────────────────┘
                                                          │ key = only per-call credential
        Host A                       Host B               ▼                        Host C
   ┌────────────┐              ┌────────────┐      Authorization: Bearer sk_am_…   ┌────────────┐
   │ Claude Code│              │  OpenCode  │              │                       │   Hermes   │
   │ OpenClaw   │              │            │              │                       │            │
   └─────┬──────┘              └─────┬──────┘              │                       └─────┬──────┘
         │ stdio OR http             │ http                │                             │ http
         └──────────────┬───────────┴─────────────────────┴─────────────────────────────┘
                        ▼
        ┌───────────────────────────────────────────────────────────┐
        │  agents_memory MCP  (FastMCP) — published, globally-reachable│
        │  transport: stdio (local)  +  streamable-HTTP (remote)      │
        │  ├─ Starlette ASGI AuthMiddleware: Authorization → contextvar│
        │  ├─ _guard → KeyResolver.resolve → verify_key → Identity     │
        │  └─ tools in canonical order                                 │
        │       investigation verbs (existing 7)                       │
        │       general verbs: remember, recall, forget,              │
        │         recall_latest, list_my_memory                       │
        │       retrieval: search_memory (de-mocked),                 │
        │         search_corpus (thin proxy to RAGFlow :9382)         │
        └───────┬──────────────────────────────────────┬─────────────┘
                │ authoritative (sync, in-txn)          │ derived (best-effort, after commit)
                ▼                                        ▼
   ┌─────────────────────────────┐        ┌──────────────────────────────────────────┐
   │ Postgres  schema agents_memory        │ RAGFlow  (vendored, private to the       │
   │  SOURCE OF TRUTH · PITR-backed        │  memory service, not globally shared)    │
   │  ── investigation_events (append-only)│  REBUILDABLE semantic index              │
   │  ── projections: findings, ruled_out, │  dataset per tenant: agent-memory::{sub} │
   │       sources, claim_provenance       │  meta_fields: wedge_tenant, user,        │
   │  ── memories (generic projection)     │    namespace, thread_id, kind, status,   │
   │  ── claim_content / memory_content    │    event_id                              │
   │  ── api_keys (+ sub/label/host/...)   │  retrieval: metadata_condition           │
   │  ── rebuild_state                     │    wedge_tenant = sub → true cosine      │
   └─────────────────────────────┘        └──────────────────────────────────────────┘

   Identity triple:  tenant = sub  /  user = sub  /  (namespace, thread_id)
   Rule: tenant in Postgres Scope === wedge_tenant filtered in RAGFlow. Always.
```

**Four invariants**

1. **One identity string.** `tenant = user = sub` from our auth facade; used identically in Postgres and RAGFlow.
2. **Postgres authoritative, RAGFlow derived.** Authoritative writes commit in-txn; RAGFlow projection fires after commit, best-effort, off the critical path.
3. **One auth chokepoint.** `_guard → KeyResolver.resolve → verify_key`. HTTP feeds the key from `Authorization`; stdio from the tool arg/env.
4. **One isolation chokepoint.** `Scope` carries tenant/user into every query. Generalizing it adds dimensions without removing the guarantee.

## Q1 — Comprehensive memory with RAGFlow as the back engine

### Memory types beyond investigations

Today every fact hangs off an `investigation_id` and one of four investigation verbs. General agents need a place for "always use pytest" or "service runs on :8009".

- Generalize `Scope` from `(tenant, user_id, investigation_id)` to `(tenant, user_id, namespace, thread_id)`. Keep an `investigation_id` alias so existing queries keep working. Validate UUID format only when `namespace == 'investigation'`.
- Add one generic projection table `agents_memory.memories`:
  ```sql
  id, tenant, user_id, namespace, thread_id, kind, content,
  tags jsonb, event_id unique, status, content_id, created_at
  ```
  `kind in {preference|fact|episode|decision|note|summary}` (soft enum).
- PII routes through the existing redactable content pattern (generalize `claim_content` to a polymorphic `memory_content` table with `owner_type`/`owner_id`, or keep inline redaction for Phase 1 and add structured redaction in Phase 6).
- New `MemoryRepo` methods: `record_memory`, `recall_memories`, `forget_memory`, each appending via `_append_event` and writing the projection in the same txn with `ON CONFLICT(event_id) DO NOTHING`.

### RAGFlow as derived semantic index

New module `extensions/memory/ragflow_index.py` — thin, never-raising client:

| Method | Behavior |
|---|---|
| `ensure_dataset(tenant)` | idempotent; `name=f"agent-memory::{tenant}"`, `chunk_method='one'`, `embedding_model='openai/text-embedding-3-small'` |
| `upsert_memory(...)` | upload doc named `event_id`, set `meta_fields={wedge_tenant, user, namespace, thread_id, event_id, kind, status}`, add chunk with memory text |
| `search(tenant, question, ...)` | **tenant is a required positional arg**; structurally merges `wedge_tenant = tenant` condition and rejects overrides |
| `delete_memory(tenant, event_id)` | forget propagation to the index |
| `rebuild_from_events(repo, tenant)` | diff existing docs vs event log; only add missing; track progress in `rebuild_state` |

`RagflowIndex.from_env()` returns a no-op instance when `RAGFLOW_API_KEY` is unset — opt-in, zero risk to existing tests.

Write-through is **best-effort, after commit, on a background thread**: `record_finding`, `record_ruled_out`, `record_claim_provenance`, `record_memory` fire `upsert_memory` only after the Postgres txn commits, swallowing and logging failures. RAGFlow down → recall degrades to today's deterministic behavior.

### Recall blending

- Keep the existing deterministic `select_salient()` slice (`what_matters_now`, `decided`, `still_open`, `why`).
- Add an optional semantic pass: after building the slice, if `index` is present, call `index.search(tenant, question)` and fold hits into a new `related_prior` axis **resolved back to authoritative Postgres rows** (never trust embedded snippets).
- Add `search_memory` tool for direct RAGFlow-backed memory search (tenant-filtered, honest `{degraded:true}` when unconfigured).

### Consolidation & decay (Phase 7)

- Episode → semantic summary events, citing source `event_id`s (auditable, additive).
- Soft-decay status events shrink the index; Postgres log is never touched.
- `am index rebuild --tenant` replays the log and proves the index is derived.

## Q2 — Easier for Claude Code / OpenCode / OpenClaw / Hermes

Three blockers today: stdio-only transport, no agent-agnostic verbs, no production onboarding.

### Transport: one hosted streamable-HTTP endpoint

FastMCP 1.28.0 already supports `streamable-http`/`sse`. Wrap `FastMCP.streamable_http_app()` in a Starlette app with an ASGI `AuthMiddleware` that:

- extracts `Authorization: Bearer sk_am_…` (or `api_key` header) into a contextvar,
- 401s missing/malformed headers fail-closed,
- covers `/mcp`, `/messages/`, and `/sse`,
- sets `stateless_http=True` so any replica can serve any request.

Keep stdio as the default so existing local Claude Code config keeps working; HTTP is additive.

### Agent-agnostic tool contract

Register after the existing 7 investigation verbs:

- `remember(text, kind?='note', namespace?='default', tags?)`
- `recall(query, namespace?='default', top_k?)`
- `forget(memory_id)`
- `recall_latest()` — most-recent active thread
- `list_my_memory()` — discover existing namespaces/threads
- `search_memory(query, top_k?)` — RAGFlow-backed memory search
- `search_memory(query, top_k?)` — RAGFlow-backed **memory index** search (tenant-filtered, honest `{degraded:true}` when unconfigured)
- `search_corpus(query, top_k?, dataset_id?)` — **thin proxy to RAGFlow's own MCP** for **document/artifact corpus search**; preserves the Memory≠Artifact boundary

Plain names read cleanly for any agent; the provenance moat remains available but is not the only door.

#### `search_corpus` is a RAGFlow artifact proxy, not memory search

`search_corpus` stays deliberately narrow: it forwards the query to RAGFlow's own MCP server (`ragflow/mcp/server/server.py` on :9382, or directly to `/api/v1/retrieval`) and returns document/artifact hits. It does **not** query the derived memory index. This keeps the architecture boundary clean:

- **Memory** (`remember`, `recall`, `search_memory`) = agent reasoning state, lives in Postgres, indexed in `agent-memory::{sub}` for semantic recall.
- **Artifacts** (`search_corpus`) = business documents, patents, PDFs, code, reports — RAGFlow's native corpus, with its own dataset-level ACLs.

Implementation: `search_corpus` calls `ragflow_retrieval` on the RAGFlow MCP (or `POST /api/v1/retrieval`) with the caller's query and optional `dataset_id`, and re-tags each hit with `"source": "ragflow_corpus"`. If RAGFlow is unreachable it returns an honest closed envelope (not memory results), so an agent never mistakes a prior note for a source document.

### Onboarding

- `am keys mint --tenant T --user U [--label]` — production key minting (admin/privileged DSN).
- `am login` — one-tap magic-link; writes `~/.config/agents_memory/credentials.json` (0600) and prints the MCP config block.
- `am onboard --agent claude-code|opencode|openclaw|hermes [--remote]` — mints/reuses key, prints the exact `.mcp.json` fragment.
- Commit `docs/.mcp.example.json` with both stdio and HTTP profiles.
- Add `docs/AGENT_AUTOCAPTURE.md` with per-agent copy-paste snippets: "call `recall_latest()` at session start; call `remember()` when you decide or rule something out."

## Q3 — One-tap login + shared memory across hosts

### Our backend owns the login

The user-facing surface is **our backend**, not Supabase. Our backend sends the magic link, validates the token, and brokers Supabase GoTrue internally. The user/agent host never sees Supabase URL, anon key, or JWT.

### `/provision-key` lives on the MCP server, not the orchestrator

After the critique, the right place to mint memory keys is the **memory service itself** (once it has HTTP transport), because the `:8009` orchestrator has no database role for `agents_memory.api_keys`. The MCP server already runs as `am_app` and owns `api_keys`.

Flow:

1. `am login` → our backend (magic-link) → returns a short-lived **access token** minted by our backend (not the Supabase JWT).
2. `am login` calls `POST https://memory-host:8013/provision-key` with that access token.
3. MCP server's `AuthMiddleware` verifies the access token with our backend (or validates it locally if it's a signed JWT from our backend).
4. `tenant = user = sub` from the token.
5. `generate_key('sk_am_')` + `INSERT api_keys(key_hash, tenant, user_id, sub, label, host, status)`.
6. Return plaintext key **once** → saved to `~/.config/agents_memory/credentials.json`.

If the access token is a Supabase JWT instead, verify it remotely via `GET {SUPABASE_URL}/auth/v1/user` (URL+anon only, no service-role key on the MCP server). The MCP server only needs `SUPABASE_URL` + `SUPABASE_ANON_KEY` for verification; it never exposes them to users.

### Cross-host sharing

Host A `am login` → `sk_am_KEY_A`; Host B `am login` → `sk_am_KEY_B`. Different hashes, but both resolve through `KeyResolver` to `Identity(tenant=sub, user=sub)` because `tenant_for` is deterministic. Both hosts write/read the same event log and the same `agent-memory::{sub}` RAGFlow dataset. Shared memory by construction — no shared key, no key transport between hosts.

### Lifecycle

- `am logout` / `DELETE /provision-key/{key_id}` revokes that host's key (`status='revoked'`).
- `am keys revoke --all` for compromise.
- Magic-link session revocation blocks new mints but does not auto-kill existing keys (intentional; document this).

### Schema additions

Migration `0002` (additive):

```sql
ALTER TABLE agents_memory.api_keys
  ADD COLUMN sub text,
  ADD COLUMN label text,
  ADD COLUMN host text,
  ADD COLUMN revoked_at timestamptz,
  ADD COLUMN tenant_origin text NOT NULL DEFAULT 'legacy',
  ADD CONSTRAINT provisioned_sub_required
    CHECK (sub IS NOT NULL OR tenant_origin = 'legacy');
CREATE INDEX api_keys_sub_idx ON agents_memory.api_keys(sub);
UPDATE agents_memory.api_keys SET tenant_origin='legacy' WHERE tenant_origin IS NULL;
```

Existing hand-seeded keys keep working under `tenant_origin='legacy'` but log a deprecation warning.

## Phased roadmap

| Phase | Scope | Files | Effort | Exit criteria |
|---|---|---|---|---|
| **0a** | `RagflowIndex` skeleton (opt-in no-op) | NEW `extensions/memory/ragflow_index.py`; `repo.py` ctor | S | `from_env()` no-key → no-op; all tests green |
| **0b** | Live RAGFlow integration test | `ragflow_index.py` tests | M | `pytest.mark.ragflow` passes/skips cleanly |
| **1** | General memory verbs | `repo.py`, `server.py`, NEW `migrations/0002_general_memory.sql` | L | Agent stores "always use pytest" without investigation_id; cross-tenant reads still NOT_FOUND |
| **2** | `search_memory` + RAGFlow write-through | `server.py`, `repo.py`, `ragflow_index.py` | M | Two tenants never cross-retrieve; RAGFlow down → writes still succeed; search honest-empty |
| **3** | HTTP transport + header auth | `server.py`, NEW `start_memory_mcp.sh`, NEW `docs/.mcp.example.json` | M | Remote agent connects via HTTPS; missing header → 401; stdio unchanged |
| **3.5** | HTTP hardening (dev-only gate) | `server.py` middleware | M | TLS required unless `INSECURE=1`; per-IP rate limit; network ACL; documented as dev-only without this |
| **4** | One-tap magic-link + `/provision-key` | our backend, `app.py` or MCP server, NEW `keymint.py`, `cli.py`, `migrations/0002` extension | M | Same account on two hosts shares memory; per-host revoke works; agent_id in payload only (not Scope) |
| **5** | JWT-native MCP (optional, env-gated) | `server.py` resolver branch | S | With `AGENTS_MEMORY_ACCEPT_JWT=1`, JWT reaches MCP and lands on `tenant=sub`; default remains sk_am_-only |
| **6** | RLS + edge hardening | NEW `migrations/0003_rls.sql`, `repo.py` txn GUC, infra | L | Dropped Scope WHERE still cannot cross tenants; edge rate-limit + TLS |
| **7** | Consolidation, decay, rebuild, DR | `cli.py`, `ragflow_index.py`, `recall.py`, infra | L | `am index rebuild` regenerates index from log; redaction removes embedded copy; PITR drill run |

**Smallest valuable first cut (~1 week):** Phases 0a + 1 + 2 + 4 give general agents real memory, RAGFlow semantic recall, and one-tap shared memory **over stdio**.

## Key risks & decisions

Decisions are now locked:

1. **Magic-link backend form.** Our own backend owns the user-facing login (magic-link), wrapping **Supabase GoTrue** internally. The user/agent never sees Supabase URL, anon key, or JWT. We can swap the identity provider later without touching the MCP auth contract.
2. **Hosted memory service placement.** The memory MCP service is **co-located on the Pigsty host** with Supabase/Postgres, exposed via one HTTPS endpoint to the world. Knowledge/RAGFlow stays private to the service; it is **not** globally shared.
3. **Corpus search scope.** `search_corpus` remains a **thin proxy to RAGFlow's own MCP** for document/artifact retrieval. `search_memory` handles the memory index. The Memory≠Artifact boundary is preserved.

### Top risks

| Risk | Mitigation |
|---|---|
| `Scope` generalization leaks across tenants | Keep `investigation_id` alias; UUID check only for `namespace='investigation'`; CI tests assert cross-tenant/cross-namespace NOT_FOUND (Phase 1) |
| `agent_id` accidentally enters `Scope` and fragments memory | `agent_id` lives only in event payload / RAGFlow `source_agent` meta; pinned test: same sub, different agent_id → identical recall (Phase 4) |
| RAGFlow becomes hidden SPOF for capture | Opt-in no-op default; after-commit background write; honest degraded reads; `am index rebuild` (Phases 0/2/7) |
| Open HTTP port attack surface | Phase 3.5 hardening: TLS mandate, per-IP rate limit, network ACL; Phase 3 without 3.5 is dev-only |
| PITR vs. right-to-be-forgotten | Bounded retention; `forget` → `delete_memory`; documented "redaction guaranteed beyond N days" (Phase 7) |
| Long-lived key on disk | 0600 perms; per-host revocable keys; `am keys revoke --all`; recommend env on shared machines (Phase 4) |
| Legacy hand-seeded key collision | `tenant_origin='legacy'` sentinel; `sub NOT NULL` for new keys; deprecation warning for legacy keys (Phase 4) |
| RAGFlow tenant filter bypass | `tenant` required positional arg in `search()`; structural merge of `wedge_tenant` condition; reject overrides; pinned cross-tenant test (Phase 2) |

## Files this plan touches

- `extensions/memory/repo.py` — `Scope` generalization, new repo methods
- `extensions/memory/server.py` — new tools, HTTP transport, header auth
- `extensions/memory/recall.py` — semantic blending (optional pass)
- `extensions/memory/cli.py` — `am login`, `am keys mint`, `am onboard`
- NEW `extensions/memory/ragflow_index.py` — RAGFlow client
- NEW `extensions/memory/keymint.py` — shared key-minting helper
- `extensions/memory/migrations/0001_initial.sql` + NEW `0002_general_memory.sql`, `0002_apikey_identity.sql`, `0003_rls.sql`
- `extensions/auth/apikey.py` — contract unchanged
- `extensions/custom_services/langchain_agent/app.py` — potentially our auth facade entrypoint, or a new dedicated auth service
- `scripts/supabase_login.py` — rewire to our backend / one-tap flow
- NEW `docs/.mcp.example.json`
- NEW `docs/AGENT_AUTOCAPTURE.md`
- RAGFlow back-engine via `ragflow/sdk/python/ragflow_sdk/ragflow.py`
