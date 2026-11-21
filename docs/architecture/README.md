# agents_memory — Architecture Docs

This directory documents the current `agents_memory` product architecture and retains dated
design/audit records for context. `CLAUDE.md` / `AGENTS.md` at the repo root stay deliberately thin and
point here; keep the depth in these files, not in the agent-instruction files.

> **Read [`component-status.md`](component-status.md) for implementation details.** The product
> entry is agents-memory login and workspace selection; the authenticated gateway then opens the
> native RAGFlow UI. Team dataset files are shared, while chats and saved Search records are private
> to the signed-in account.

## Product boundary

`agents_memory` owns account identity, team membership, durable memory, and workspace authorization.
RAGFlow is the native document and agent tool layer. Users choose an accessible personal or team
workspace in agents-memory, then continue in the familiar RAGFlow interface. The gateway forwards
native RAGFlow operations with a server-held service credential and applies agents-memory membership
and workspace checks.

The memory service is also available through its HTTP API, MCP server, CLI, and Skill. New workspace
and annotation capabilities are exposed consistently across Workbench, MCP, and Skill; the separate
legacy surfaces keep their documented intentional differences. The optional agents-memory
`POST /agent` endpoint is distinct from RAGFlow's native Agent workflow.

## System at a glance

```text
Person → agents-memory login → accessible workspace chooser
                                      ↓
                     native RAGFlow UI via workspace gateway
                                      ↓
               selected dataset · shared team files · personal chat/Search

Workbench / MCP / CLI / Skill → agents-memory service → Postgres
                                  └→ RAGFlow corpus operations
```

## The docs

| File | What it covers |
|------|----------------|
| [`overview.md`](overview.md) | Product boundary, workspace entry, memory/artifact separation, identity model, glossary |
| [`component-status.md`](component-status.md) | Current implementation status and historical design distinctions |
| [`repository-layout.md`](repository-layout.md) | Directory map (vendored vs. custom), branch landscape, tooling, runtime topology & ports |
| [`ragflow-capability-layer.md`](ragflow-capability-layer.md) | Vendored RAGFlow v0.27.2, its MCP server (3 tools post-sync), REST surface, team model |
| [`ragflow-workspace-route-audit.md`](ragflow-workspace-route-audit.md) | Workspace gateway behavior and demonstrated native RAGFlow flows |
| [`shared-memory-fit.md`](shared-memory-fit.md) | **Audit 2026-09-27** — does the app serve RAGFlow-backed team+personal shared memory, files-as-carriers, context compression? Fit matrix + follow-ups |
| [`personal-memory-scenarios.md`](personal-memory-scenarios.md) | **Audit 2026-09-27** — is personal memory sufficient? 3 personas (engineer / office / pharma), workflow walkthroughs, ranked gaps |
| [`four-surface-parity.md`](four-surface-parity.md) | **2026-09-27** — verb × surface matrix (API / MCP / CLI / Skill) for personal memory; closed / intentional / deferred gap ledger; **2026-09-29** real-user acceptance gate as live parity evidence + skill team-discovery gap ([`../issues/2026-09-29-skill-cli-team-verbs-gap.md`](../issues/2026-09-29-skill-cli-team-verbs-gap.md)) |
| [`memory-skill-design.md`](memory-skill-design.md) | **2026-11-20 (rescue P4-11)** — agents-memory Skill design: MCP stdio transport, registry-generated verbs and flags, credentials only in the server env, checked workspace selection, confirmation and failure contract, selftest in `scripts/ci/` |
| [`tool-surface-parity.md`](tool-surface-parity.md) | **2026-11-13** — integrated tool inventory; new capabilities must align across Workbench, MCP, and Skill, while existing entry-point differences are recorded rather than blanket-retrofitted |
| [`team-shared-memory.md`](team-shared-memory.md) | **2026-09-27 design → 2026-09-28 implemented (M1–M4, all live gates green) → 2026-09-29 follow-ups ALL DONE (M1–M8, §10 fully resolved)** — team/shared memory: option (b) decision, key-bound team scopes, membership ACL (migration 0005), threat model T1–T13, M1–M4 contract |
| [`orchestrator.md`](orchestrator.md) | The LangGraph/LangChain agent design, the 3 optimization phases, agent modes, FastAPI |
| [`memory-and-persistence.md`](memory-and-persistence.md) | The 4-layer memory model, identity, table schemas, where state lives |
| [`agent-services.md`](agent-services.md) | Production-hardening modules: cache, rate-limit, tracing, error handling |
| [`multi-agent-a2a.md`](multi-agent-a2a.md) | The A2A wire protocol, agent registry & ACL, demo agent, test suites |
| [`supabase-stack.md`](supabase-stack.md) | The external Pigsty-hosted Supabase (URL + anon key over the Kong gateway); see [`../SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md) for the authoritative write-up |
| [`testing-and-development.md`](testing-and-development.md) | How to run it (two test paths), scripts, the existing plan docs, gotchas |

## Reading order

1. [`overview.md`](overview.md) — get the mental model.
2. [`component-status.md`](component-status.md) — review the implemented components and product paths.
3. [`repository-layout.md`](repository-layout.md) — find your way around + ports.
4. Dive into the subsystem doc relevant to your task.

## Status legend (used across these docs)

- ✅ **Implemented** — code is present in this checkout and works (modulo the gotchas noted).
- 🟡 **Partial / stub** — present but incomplete, scaffolding, or returns canned data.
- 📐 **Design-only** — specified in design docs; code **not** vendored in this checkout.
- 🔌 **Vendored** — third-party code copied in (RAGFlow); we own only the local mods.

Architecture docs include both current implementation guides and dated design/audit records. Use
`component-status.md` and the dated changelog entries for current code behavior. When architecture
changes, **update the relevant file here** in the same change.

## Also in this folder

- [dependencies.md](dependencies.md)
