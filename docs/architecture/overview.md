# Overview & Vision

> For current implementation state, see [`component-status.md`](component-status.md). This overview
> describes the product boundary and the implemented agents-memory → workspace → native RAGFlow path.

## What `agents_memory` is

`agents_memory` is the account, team-membership, and shared-memory layer around a native RAGFlow
workspace. A user signs in to agents-memory, chooses an accessible personal or team workspace, and
enters RAGFlow's familiar UI through the workspace gateway. The gateway restores the verified
agents-memory session and uses a server-held RAGFlow credential. Team dataset files are shared;
chat and saved Search records are private to the signed-in agents-memory account.

## Product layers

| Layer | Role | Where in the repo |
|-------|------|------------------|
| **Agents-memory entry and authorization** | Login, accessible workspace list, team membership, selected workspace session, and native RAGFlow gateway | `extensions/memory/web/`, `extensions/custom_services/langchain_agent/web_gateway.py`, `extensions/custom_services/langchain_agent/app.py` |
| **Agents-memory memory service** | Durable personal/team memory, provenance, corpus tools, workspace discovery, and persistent annotations through API, MCP, CLI, and Skill | `extensions/memory/`, `extensions/claude-code-skills/agents-memory/` |
| **RAGFlow tool layer** | Native dataset/files, parsing, retrieval, Chat, Search, Agent workflows, and settings through the preserved RAGFlow UI and APIs | `ragflow/` (vendored) |
| **Backing stores** | Postgres stores agents-memory identity, membership, events, and annotations; RAGFlow's configured stores hold datasets, parsed files, and indexes | `extensions/memory/migrations/`, RAGFlow deployment configuration |

The gateway keeps agents-memory as the membership authority. Dataset operations are bound to the
selected workspace; native RAGFlow operations use the configured service identity. The bilingual
walkthrough demonstrates team membership, shared-document upload and parsing, retrieval, cited
chat, Search, and native Agent retrieval. The optional agents-memory `POST /agent` orchestration
endpoint is separate from RAGFlow's native Agent interface.

```text
User → agents-memory login → choose Personal / Team A / Team B
                                  ↓
                    native RAGFlow UI (same-origin gateway)
                                  ↓
              workspace dataset · shared files · personal Chats/Search

Workbench / MCP / CLI / Skill → agents-memory memory and annotation service → Postgres
                                  ↘ RAGFlow-backed corpus operations
```

A2A is an optional agent-to-agent demo/test surface, separate from the workspace entry. See
[`multi-agent-a2a.md`](multi-agent-a2a.md).

## Core principle: Memory ≠ Artifact

The product keeps durable agents-memory records separate from RAGFlow documents and indexes:

- **Memory** stores personal/team notes, findings, provenance, and annotations in Postgres.
- **Documents and retrieval artifacts** live in the selected RAGFlow dataset and its configured
  storage/index services.
- **Memory projections** (the semantic copy of each memory, `<event_id>.txt`) live in a hidden
  per-workspace RAGFlow dataset, bound by id as `(<scope>, 'memory')` in
  `agents_memory.scope_datasets`. The gateway never pins it and `list_workspaces` never returns
  it, so the separation is enforced, not a convention. Projections written before 0.1.3 are moved
  once by `python -m extensions.memory.move_projections --apply`
  ([`operations.md`](../usage/operations.md#upgrading-to-013)).
- **Chat history** is private to the signed-in agents-memory account, including inside a team
  workspace.

See [`memory-and-persistence.md`](memory-and-persistence.md) and
[`team-shared-memory.md`](team-shared-memory.md).

## Identity model

Agents-memory requests are authenticated by a personal key or verified account identity and resolved to a personal/team scope. The legacy agent API also uses these identifiers:

- **`tenant_id`** — organization / company scope (optional in single-tenant mode).
- **`user_id`** — stable end-user id. **Primary root (2026-09-27 decision): the `sk_am_`
  API-key identity**, verified against the Postgres `agents_memory.api_keys` table — plain
  PostgreSQL only, no Supabase required; a locally minted identity string serves as `sub`
  (`am keys mint --local --identity <name>`). The **optional** alternative is a GoTrue JWT
  `sub` issued by a Pigsty Supabase auth service, verified remotely
  (`GET {SUPABASE_URL}/auth/v1/user`) when that integration is configured.
- **`thread_id`** — one conversation/task thread. Recommended deterministic format:
  `"<product>:<tenant_id>:<user_id>:<session_or_task_id>"`
  (e.g. `claudecode:acme:user_42:chat_20260128_001`).

This triple partitions the memory layers (checkpointer by `thread_id`, store by a namespace
containing `tenant_id`+`user_id`) and flows through A2A headers (`X-Caller-Agent`,
`X-Agent-API-Key`). See [`../SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md) for
the (now optional) JWT integration; the Postgres-native path is documented in
[`orchestrator.md`](orchestrator.md#auth-seam-real-the-orchestrator-front-door).

## Historical design roadmaps

The vendored `ragflow/` directory contains two design-era roadmaps. Treat them as
historical intent, not current integration status:

- **`ragflow/RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md`** — *agent-internal* optimization in
  3 phases: (1) state management / checkpointer, (2) query optimization, (3) vector caching. Its
  appendix claims Phases 1–3 are "100% test-passing" — **in the author's separate environment**.
- **`ragflow/todo.md`** — a broader *MCP × skills × orchestrator* integration plan (Phases 0–4),
  also written before the current agents-memory workspace gateway and memory service.

Neither file is the status authority. For the current checkout, use
[`component-status.md`](component-status.md); the proposal and `todo.md` remain design/history
references. See [`orchestrator.md`](orchestrator.md) for the current implemented slice and gaps.

## Glossary

| Term | Meaning |
|------|---------|
| **RAGFlow** | The vendored open-source RAG engine; the capability/Artifact layer. |
| **RAGFlow MCP server** | Upstream's 3-tool Model Context Protocol server (`ragflow/mcp/server/server.py`, port 9382): retrieval, dataset listing, and chat listing. |
| **Orchestrator** | The LangChain service has a deterministic `/agent` memory slice and optional LangGraph/corpus retrieval path; durable graph state and the full multi-agent workflow remain incomplete. |
| **Checkpointer** | LangGraph short-term state store (thread-scoped); `InMemorySaver` → `PostgresSaver`. |
| **Store** | LangGraph long-term memory (cross-thread, namespaced); `InMemoryStore` → `PostgresStore`. |
| **`interaction_events`** | Table from the earlier orchestrator design; the current memory service stores its own investigation events and projections. |
| **A2A** | Agent-to-Agent HTTP protocol (`POST /a2a/call`, `X-Agent-API-Key`). |
| **Memory Skill** | Claude Code integration that calls the agents-memory MCP server. The separate A2A demo-skill contract (`extensions/testing/a2a_skills_contract.py`) is test-only. |
| **Provisioning** | The optional legacy JWT path resolves a Supabase identity via `tenant_for` (`extensions/custom_services/langchain_agent/auth/provisioning.py`). For `sk_am_` callers, the presented key is the provisioned credential. |
| **Demo agent** | The reference A2A-capable FastAPI agent (`extensions/testing/demo_agent/`). |
