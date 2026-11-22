# Overview

This page gives the mental model of agents-memory: what it is, what its layers do, and the
words the other docs use. Read it first if you are new to the code. For what works today, see
[`component-status.md`](component-status.md).

## What agents-memory is

agents-memory adds accounts, teams and long-term memory around
[RAGFlow](https://github.com/infiniflow/ragflow), an open-source document search and chat
engine.

A person signs in to agents-memory and picks a *workspace*. A workspace is where documents and
memories live: everyone has a personal workspace, and each team has one. agents-memory then
opens RAGFlow's normal pages for that workspace through the *workspace gateway*.

The gateway does two things on every request. It restores the person's verified agents-memory
session, and it calls RAGFlow with a credential the server holds, so the browser never sees a
RAGFlow key. Files in a team's datasets are shared with the team. Chats and saved Search
records stay private to the person who made them, even inside a team workspace.

## The layers

| Layer | What it does | Where in the repo |
|-------|--------------|-------------------|
| **Sign-in and access control** | Sign-in, the list of workspaces you can open, team membership, the session for the selected workspace, and the gateway into RAGFlow. | `agents_memory/memory/web/`, `agents_memory/platform/gateway/`, `agents_memory/platform/app.py` |
| **Memory service** | Long-lived personal and team memory, the sources behind each conclusion, document tools, workspace discovery and saved annotations. Reached through the HTTP API, MCP, the `am` CLI and the Skill. | `agents_memory/memory/`, `agents_memory/claude-code-skills/agents-memory/` |
| **RAGFlow** | Datasets and files, parsing, retrieval, Chat, Search, Agent workflows and settings, through RAGFlow's own pages and APIs. | `ragflow/` (vendored: a copy of upstream code) |
| **Storage** | Postgres holds agents-memory accounts, membership, memory events and annotations. RAGFlow's own stores hold datasets, parsed files and search indexes. | `agents_memory/memory/migrations/`, RAGFlow deployment settings |

agents-memory is always the authority on who belongs to which workspace. Each personal and
team workspace has its own *tenant* in RAGFlow: a private space with its own data and its own
API token. The gateway forwards every RAGFlow call with the selected workspace's tenant token.
So the members of a workspace share its Agents, Memories and Files, and see nothing from any
other workspace. This has been true since version 0.3.0.

The recorded walkthrough (in English and Chinese) shows the whole path: team membership,
uploading and parsing a shared document, retrieval, chat with citations, Search, and a RAGFlow
Agent that retrieves from the workspace.

```text
User → agents-memory sign-in → choose Personal / Team A / Team B
                                  ↓
                    native RAGFlow pages (same-origin gateway)
                                  ↓
              workspace dataset · shared files · private Chats and Search

Workbench / MCP / CLI / Skill → agents-memory memory and annotation service → Postgres
                                  ↘ document operations in RAGFlow
```

Two optional pieces sit beside this path:

- **The agents-memory assistant** (`POST /am/v1/agent/messages`) answers from memory and can
  retrieve from the workspace's documents. It is separate from RAGFlow's own Agent pages. See
  [`orchestrator.md`](orchestrator.md).
- **The private A2A relay and demo fleet** (agent-to-agent) are a frozen test protocol for
  agents calling each other. They are not the product's A2A layer: remote agents join debates
  through agents_debate's A2A 1.0 seats. See [`multi-agent-a2a.md`](multi-agent-a2a.md).

## Core rule: memory is not a document

agents-memory keeps its own records apart from RAGFlow's documents and indexes:

- **Memory** (personal and team notes, findings, their sources, and annotations) is stored in
  Postgres.
- **Documents and their search indexes** live in the selected RAGFlow dataset and RAGFlow's
  storage and index services.
- **Memory projections** are the searchable copy of each memory, one file per memory named
  `<event_id>.txt`. They live in a hidden RAGFlow dataset, one per workspace, recorded as
  `(<scope>, 'memory')` in `agents_memory.scope_datasets`. The gateway never opens this
  dataset and `list_workspaces` never returns it, so the separation is enforced by code, not
  by convention. If you upgrade from a version before 0.1.3, move older projections once with
  `python -m agents_memory.memory.move_projections --apply` (see
  [Upgrading to 0.1.3](../usage/upgrading-to-0.1.3-and-0.2-rc.md#upgrading-to-013)).
- **Chat history** is private to the signed-in person, including inside a team workspace.

More detail: [`memory-and-persistence.md`](memory-and-persistence.md) and
[`team-shared-memory.md`](team-shared-memory.md).

## Identity model

Every request to agents-memory carries one of two credentials:

- An **access key** that starts with `sk_am_`. Its hash is checked against the Postgres table
  `agents_memory.api_keys`. An operator can create one locally with
  `am --profile local --as <name> keys create`.
- A **session token** that starts with `ams_`. A person gets one by signing in with email and
  password to a native account (stored in `agents_memory.accounts`).

The credential is then resolved to a personal or team scope. Accounts are explained in
[`../usage/accounts.md`](../usage/accounts.md), and the sign-in code path in
[`orchestrator.md`](orchestrator.md#the-front-door-what-runs-today).

The assistant and the A2A demo also use three identifiers:

- **`tenant_id`**: the organization or company scope (optional when there is only one).
- **`user_id`**: a stable id for the person. It comes from the verified access key or session
  above.
- **`thread_id`**: one conversation or task. A deterministic format is recommended:
  `"<product>:<tenant_id>:<user_id>:<session_or_task_id>"`, for example
  `claudecode:acme:user_42:chat_20260128_001`.

These three values partition the memory layers: short-term state is keyed by `thread_id`, and
long-term memory by a namespace that contains `tenant_id` and `user_id`. A2A calls carry the
caller in the `X-Caller-Agent` and `X-Agent-API-Key` headers.

## Older design roadmaps

The `ragflow/` folder contains two design-era plans. They describe intent from before the
current gateway and memory service, not today's status:

- **`ragflow/RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md`** plans three phases of
  assistant optimization: (1) state management with a checkpointer, (2) query optimization,
  (3) vector caching. Its appendix says phases 1 to 3 are "100% test-passing", but that was in
  the author's own environment.
- **`ragflow/todo.md`** is a broader plan to integrate MCP, skills and the assistant
  (phases 0 to 4).

For current status, use [`component-status.md`](component-status.md). For what the assistant
does today and what is missing, see [`orchestrator.md`](orchestrator.md).

## Glossary

| Term | Meaning |
|------|---------|
| **Workspace** | Where documents and memories live. Everyone has a personal workspace, and each team has one. |
| **Team** | A group of accounts that share a workspace. Owners add and remove members. |
| **Tenant** | A workspace's private space inside RAGFlow, with its own data and API token. |
| **Dataset** | A RAGFlow collection of documents. A workspace has a default dataset and can have named ones. |
| **Access key** | A credential that starts with `sk_am_`, used by agents and the CLI. |
| **Session** | A signed-in browser or CLI login, identified by a token that starts with `ams_`. |
| **RAGFlow** | The vendored open-source RAG engine. It stores, parses and searches documents. |
| **RAGFlow MCP server** | Upstream RAGFlow's Model Context Protocol server with 3 tools: retrieval, dataset listing and chat listing (`ragflow/mcp/server/server.py`, port 9382). |
| **Orchestrator** | The LangChain service behind `POST /am/v1/agent/messages`. By default it runs a fixed, memory-only step; an optional LangGraph mode also retrieves from the workspace's documents. Durable graph state and the full multi-agent workflow are not built yet. |
| **Checkpointer** | LangGraph's short-term state, kept per thread: `InMemorySaver`, later `PostgresSaver`. |
| **Store** | LangGraph's long-term memory, shared across threads and split by namespace: `InMemoryStore`, later `PostgresStore`. |
| **`interaction_events`** | A table from the earlier assistant design. The current memory service keeps its own investigation events and projections instead. |
| **A2A** | Here: the frozen private 0.1 agent-to-agent dialect of the demo fleet and relay (`POST /a2a/call`, `X-Agent-API-Key`), not the public A2A 1.0 protocol. |
| **Memory Skill** | The Claude Code integration that calls the agents-memory MCP server. The separate A2A demo-skill contract (`agents_memory/testing/a2a_skills_contract.py`) is used only by tests. |
| **Provisioning** | Creating a native account, by an operator or through an invite. For `sk_am_` and `ams_` callers, the credential they present is their provisioned identity. |
| **Demo agent** | The reference FastAPI agent that speaks A2A (`agents_memory/testing/demo_agent/`). |
