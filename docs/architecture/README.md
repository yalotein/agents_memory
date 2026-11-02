# agents_memory — Architecture Docs

This directory is the **source of truth** for how `agents_memory` is designed and how its
parts fit together. `CLAUDE.md` / `AGENTS.md` at the repo root stay deliberately thin and
point here; keep the depth in these files, not in the agent-instruction files.

> **Read [`component-status.md`](component-status.md) first.** This repo is a *partial snapshot*
> of a larger design: a lot of the system is described in the design docs but the code is **not
> vendored in this checkout** (the full multi-agent LangGraph brain, the Vue frontend, the
> `extensions/a2a/` server package). A partial `/agent` memory/corpus path exists under
> `extensions/custom_services/langchain_agent/`. The status matrix tells you what is real vs. aspirational so you don't go looking
> for files that aren't here.

## What this project is (one paragraph)

`agents_memory` is a **self-hosted RAG + multi-agent memory platform**. A vendored copy of
[RAGFlow](https://github.com/infiniflow/ragflow) provides retrieval / document capabilities,
exposed as tools through an MCP server. A (designed) **LangGraph/LangChain orchestrator** is
meant to sit on top as the *stateful* layer that **owns memory** — conversation checkpoints,
long-term facts, and an append-only event log — backed by an **external Supabase/Postgres**
stack (the Pigsty-hosted Supabase, reached over its Kong gateway using `SUPABASE_URL` +
`SUPABASE_ANON_KEY`). **Claude Code skills** are the request entry point, and an **A2A
(agent-to-agent)** HTTP protocol lets agents talk to each other directly. See
[`overview.md`](overview.md).

## System at a glance

```
        ┌────────────────────────────────────────────────────────────┐
        │ Layer 1 — Claude Code skills  (request entry / remote ctrl)  │
        │   extensions/claude-code-skills/  ·  (mostly design intent)  │
        └───────────────────────────┬────────────────────────────────┘
                                     │ structured request
                                     │ {tenant_id,user_id,thread_id,task_type,inputs}
                                     ▼
        ┌────────────────────────────────────────────────────────────┐
        │ Layer 2 — LangGraph/LangChain orchestrator  (OWNS MEMORY)    │
        │   • checkpointer (short-term)  • store (long-term)           │
        │   • interaction_events (audit) • query opt + vector cache    │
        │   ⚠ Full multi-agent brain remains incomplete                │
        │   partial /agent memory/corpus path: custom_services/langchain_agent│
        └───────┬───────────────────────────────────────┬────────────┘
                │ MCP tools (:9382)                       │ HTTPS (Kong gateway)
                ▼                                         ▼
   ┌──────────────────────────────┐        ┌──────────────────────────────────┐
   │ Layer 3 — RAGFlow capability │        │ Backing — external Supabase        │
   │ ragflow/  (vendored)          │        │ Pigsty-hosted (elsewhere)         │
   │ /v1 API :9380 · MCP :9382     │        │ reached via Kong gateway using    │
   │ 3 MCP tools · deepdoc parse   │        │ SUPABASE_URL + SUPABASE_ANON_KEY  │
   └──────────────────────────────┘        └──────────────────────────────────┘

   Lateral channel — A2A: agents call each other over HTTP POST /a2a/call
   (X-Agent-API-Key auth). Reference impl: extensions/testing/demo_agent/.
```

## The docs

| File | What it covers |
|------|----------------|
| [`overview.md`](overview.md) | The vision, the 3-layer model, "Memory ≠ Artifact", the identity model, glossary |
| [`component-status.md`](component-status.md) | **Reality check** — what's implemented vs. designed vs. referenced-but-absent; doc/code drift |
| [`repository-layout.md`](repository-layout.md) | Directory map (vendored vs. custom), branch landscape, tooling, runtime topology & ports |
| [`ragflow-capability-layer.md`](ragflow-capability-layer.md) | Vendored RAGFlow v0.27.2, its MCP server (3 tools post-sync), REST surface, team model |
| [`shared-memory-fit.md`](shared-memory-fit.md) | **Audit 2026-09-27** — does the app serve RAGFlow-backed team+personal shared memory, files-as-carriers, context compression? Fit matrix + follow-ups |
| [`personal-memory-scenarios.md`](personal-memory-scenarios.md) | **Audit 2026-09-27** — is personal memory sufficient? 3 personas (engineer / office / pharma), workflow walkthroughs, ranked gaps |
| [`four-surface-parity.md`](four-surface-parity.md) | **2026-09-27** — verb × surface matrix (API / MCP / CLI / Skill) for personal memory; closed / intentional / deferred gap ledger; **2026-09-29** real-user acceptance gate as live parity evidence + skill team-discovery gap ([`../issues/2026-09-29-skill-cli-team-verbs-gap.md`](../issues/2026-09-29-skill-cli-team-verbs-gap.md)) |
| [`team-shared-memory.md`](team-shared-memory.md) | **2026-09-27 design → 2026-09-28 implemented (M1–M4, all live gates green) → 2026-09-29 follow-ups ALL DONE (M1–M8, §10 fully resolved)** — team/shared memory: option (b) decision, key-bound team scopes, membership ACL (migration 0005), threat model T1–T13, M1–M4 contract |
| [`orchestrator.md`](orchestrator.md) | The LangGraph/LangChain agent design, the 3 optimization phases, agent modes, FastAPI |
| [`memory-and-persistence.md`](memory-and-persistence.md) | The 4-layer memory model, identity, table schemas, where state lives |
| [`agent-services.md`](agent-services.md) | Production-hardening modules: cache, rate-limit, tracing, error handling |
| [`multi-agent-a2a.md`](multi-agent-a2a.md) | The A2A wire protocol, agent registry & ACL, demo agent, test suites |
| [`supabase-stack.md`](supabase-stack.md) | The external Pigsty-hosted Supabase (URL + anon key over the Kong gateway); see [`../SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md) for the authoritative write-up |
| [`testing-and-development.md`](testing-and-development.md) | How to run it (two test paths), scripts, the existing plan docs, gotchas |

## Reading order

1. [`overview.md`](overview.md) — get the mental model.
2. [`component-status.md`](component-status.md) — learn what is and isn't actually here.
3. [`repository-layout.md`](repository-layout.md) — find your way around + ports.
4. Dive into the subsystem doc relevant to your task.

## Status legend (used across these docs)

- ✅ **Implemented** — code is present in this checkout and works (modulo the gotchas noted).
- 🟡 **Partial / stub** — present but incomplete, scaffolding, or returns canned data.
- 📐 **Design-only** — specified in design docs; code **not** vendored in this checkout.
- 🔌 **Vendored** — third-party code copied in (RAGFlow); we own only the local mods.

These docs were generated from a structured investigation of the `new-update` branch and are
accurate as of that snapshot. When you change architecture, **update the relevant file here** in
the same change.

## Also in this folder

- [dependencies.md](dependencies.md)
