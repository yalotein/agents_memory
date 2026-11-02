# Overview & Vision

> Prerequisite reading for everything else. For what is *actually built* vs. designed, see
> [`component-status.md`](component-status.md).

## What `agents_memory` is

A **self-hosted platform for memory-aware, multi-agent RAG**. The thesis (from `ragflow/memory.md`
and `ragflow/todo.md`) is that a RAG engine alone (RAGFlow) has no durable *agent* memory — no
conversation continuity, no cross-session user facts, no audit trail. `agents_memory` wraps RAGFlow
with a **stateful orchestrator that owns memory**, persisted in Postgres/Supabase, and adds the
operational pieces needed to run real multi-agent workloads (auth/identity, agent-to-agent comms,
caching, rate limiting, tracing).

## The three-layer model

The whole system is organized as three layers plus a backing datastore. This model is the single
most important thing to internalize — every subsystem doc maps back to it.

| Layer | Role | Where in the repo | Status |
|-------|------|-------------------|--------|
| **1. Claude Code skills** | Request entry / "remote control". A skill builds a structured request and hands it to the orchestrator. | `extensions/claude-code-skills/` | 🟡 only `auto_commit.py` (a git helper) is real; the skill→orchestrator flow is 📐 design |
| **2. LangGraph/LangChain orchestrator** | The **stateful** brain. Owns memory, runs the optional single-agent graph, and calls RAGFlow for capabilities. | `extensions/custom_services/langchain_agent/` | ✅ auth seam + deterministic `POST /agent` slice; 🟡 optional LangGraph memory/corpus path and tenant-bound read-only RAGFlow MCP retrieval are implemented with hermetic tests; live provider/MCP acceptance, durable checkpoints, and the full designed brain remain open |
| **3. RAGFlow capability layer** | Retrieval, document parsing, knowledge bases, chat assistants — exposed as MCP tools. | `ragflow/` (vendored) | 🔌 vendored, ✅ MCP server + local tools present |
| **Backing store** | Durable Postgres + auth/identity plane for memory and tenancy. | external **Pigsty** Supabase via its Kong gateway (`SUPABASE_URL` + `SUPABASE_ANON_KEY`) | 🔌 external, ✅ used via URL+anon key — auth in `extensions/custom-services/langchain_agent/auth/` |

A **lateral channel** crosses layer 2: **A2A (agent-to-agent)** lets agents call each other
directly over HTTP instead of routing everything through the orchestrator. See
[`multi-agent-a2a.md`](multi-agent-a2a.md).

```
Claude Code skill ──request──▶ Orchestrator ──MCP──▶ RAGFlow (retrieval/parse)
                                   │  └──────────────▶ Supabase/Postgres (memory)
                                   └──A2A──▶ peer agent (ask_opinion, …)
```

## Core principle: Memory ≠ Artifact

The design draws a hard line (`ragflow/memory.md`):

- **Memory** is for *agent reasoning and continuity*: conversation state, user preferences, facts,
  summaries. It belongs to the orchestrator and lives in Postgres/Supabase.
- **Artifact** is *business output*: processed PDFs, reports, extracted JSON. It belongs to the
  capability layer and lives in RAGFlow (MinIO + MySQL) or a dedicated artifact store, referenced
  from the event log.

Keeping these separate avoids binding agent memory to RAGFlow's internal schema and lets each scale
independently. Full treatment in [`memory-and-persistence.md`](memory-and-persistence.md).

## Identity model

Every request is scoped by three identifiers (`ragflow/memory.md`):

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

## Two roadmaps (and why they differ)

The repo carries **two overlapping roadmaps** — reconcile them when planning:

- **`ragflow/RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md`** — *agent-internal* optimization in
  3 phases: (1) state management / checkpointer, (2) query optimization, (3) vector caching. Its
  appendix claims Phases 1–3 are "100% test-passing" — **in the author's separate environment**.
- **`ragflow/todo.md`** — the broader *MCP × skills × orchestrator* integration plan (Phases 0–4).
  It shows Phase 1 (MCP tools) largely done but **blocked** on a RAGFlow embedding bind error, and
  the Phase 2 orchestrator **not started**.

When these conflict, trust `todo.md` for *integration* status and the proposal for *agent design
intent*. See [`orchestrator.md`](orchestrator.md).

## Glossary

| Term | Meaning |
|------|---------|
| **RAGFlow** | The vendored open-source RAG engine; the capability/Artifact layer. |
| **MCP server** | RAGFlow's Model Context Protocol server (`ragflow/mcp/server/server.py`, port 9382) exposing 49 tools. |
| **Orchestrator** | The LangChain service has a deterministic `/agent` memory slice and optional LangGraph/corpus retrieval path; durable graph state and the full multi-agent workflow remain incomplete. |
| **Checkpointer** | LangGraph short-term state store (thread-scoped); `InMemorySaver` → `PostgresSaver`. |
| **Store** | LangGraph long-term memory (cross-thread, namespaced); `InMemoryStore` → `PostgresStore`. |
| **interaction_events** | Custom append-only Supabase audit table for user/agent/tool events. |
| **A2A** | Agent-to-Agent HTTP protocol (`POST /a2a/call`, `X-Agent-API-Key`). |
| **Skill** | A registered capability. Two unrelated meanings here: Claude Code skills (entry) and the A2A demo-skill contract (`extensions/testing/a2a_skills_contract.py`, test-only). |
| **Provisioning** | In-app `tenant_for` resolution of a Supabase auth user to a tenant (`extensions/custom-services/langchain_agent/auth/provisioning.py`); `provisioned` is `False` for JWT-plane callers (no service-role upsert into RAGFlow) and `True` for `sk_am_` key-plane callers — the presented key **is** the provisioned credential. |
| **Demo agent** | The reference A2A-capable FastAPI agent (`extensions/testing/demo_agent/`). |
