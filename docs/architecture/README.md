# Architecture docs

This folder explains how agents-memory is built: which parts exist, how they fit together and
where the code lives. Read it when you need more than the [root README](../../README.md) gives
you, for example before you change code or deploy for a team. The agent-instruction files
(`CLAUDE.md` and `AGENTS.md`) stay short on purpose and point here.

To find out what actually works today, start with
[`component-status.md`](component-status.md). Some pages in this folder are dated design or
audit records; they explain past decisions but are not the current status.

## What agents-memory owns, and what RAGFlow owns

agents-memory owns who you are, which teams you belong to, which workspace you are in, and the
long-term memory of your AI agents. A *workspace* is where documents and memories live: everyone
has a personal workspace, and each team has one.

[RAGFlow](https://github.com/infiniflow/ragflow) is the open-source engine that stores, parses
and searches documents, and runs chats, Search and Agent workflows. agents-memory ships a copy
of it in `ragflow/`.

A person signs in to agents-memory, picks a personal or team workspace, and then works in the
normal RAGFlow pages. Between the browser and RAGFlow sits the *gateway*. It checks on every
request that the person is still a member of the workspace, and it calls RAGFlow with a
credential the server holds, so the browser never sees a RAGFlow key. Files in a team's
datasets are shared with the team. Chats and saved Search records stay private to the person
who made them.

The memory service can also be used without a browser: through its HTTP API, its MCP server,
the `am` command-line tool and the Claude Code Skill. New workspace and annotation features
appear the same way in the Workbench, MCP and the Skill. The optional agents-memory assistant
(`POST /am/v1/agent/messages`) is separate from RAGFlow's own Agent workflows.

## The system at a glance

```text
Person → agents-memory sign-in → choose a workspace (personal or team)
                                      ↓
                     native RAGFlow pages, through the workspace gateway
                                      ↓
               selected dataset · shared team files · private chats and Search

Workbench / MCP / CLI / Skill → agents-memory service → Postgres
                                  └→ RAGFlow document operations
```

## The pages in this folder

| Page | What it covers |
|------|----------------|
| [`overview.md`](overview.md) | The product boundary, how a person enters a workspace, why memory is kept apart from documents, the identity model and a glossary. Start here. |
| [`component-status.md`](component-status.md) | What each component is, whether it works today and where its code lives, plus the release history of that status. |
| [`repository-layout.md`](repository-layout.md) | A map of the folders (copied RAGFlow code versus our own code), the tooling and the ports each process uses. |
| [`dependencies.md`](dependencies.md) | How third-party Python dependencies are pinned and audited, and the record of the last audit. |
| [`ragflow-capability-layer.md`](ragflow-capability-layer.md) | The bundled RAGFlow v0.27.2: its MCP server (3 tools), its REST API and its team model. |
| [`ragflow-workspace-route-audit.md`](ragflow-workspace-route-audit.md) | How the workspace gateway treats each RAGFlow route, and which RAGFlow flows were shown to work through it. |
| [`shared-memory-fit.md`](shared-memory-fit.md) | Audit, 2026-09-27: does the product serve shared team and personal memory backed by RAGFlow? A fit matrix and follow-ups. |
| [`personal-memory-scenarios.md`](personal-memory-scenarios.md) | Audit, 2026-09-27: is personal memory enough? Three example users (engineer, office worker, pharma researcher), their workflows and the ranked gaps. |
| [`four-surface-parity.md`](four-surface-parity.md) | Which personal-memory actions exist on each entry point (HTTP API, MCP, CLI, Skill), with closed, intentional and deferred gaps. Includes the 2026-09-29 real-user acceptance run and the [Skill team-verbs gap](../issues/2026-09-29-skill-cli-team-verbs-gap.md). |
| [`memory-skill-design.md`](memory-skill-design.md) | Design of the agents-memory Skill (2026-11-20): MCP over stdio, commands and flags generated from the verb registry, credentials only in the server environment, checked workspace selection, confirmation and failure rules, and the self-test in `scripts/ci/`. |
| [`tool-surface-parity.md`](tool-surface-parity.md) | The full tool inventory (generated from the verb registry). New features must match across Workbench, MCP and Skill; older differences are recorded rather than retrofitted. |
| [`team-shared-memory.md`](team-shared-memory.md) | Team (shared) memory: the design decision, access keys bound to a team, membership checks, the threat model and how isolation is enforced. Implemented 2026-09-28, follow-ups finished 2026-09-29. |
| [`orchestrator.md`](orchestrator.md) | The LangGraph/LangChain assistant: its design, the three planned optimization phases, its modes and the FastAPI front door. |
| [`memory-and-persistence.md`](memory-and-persistence.md) | The memory model, identity, table schemas and where each piece of state is stored. |
| [`agent-services.md`](agent-services.md) | The hardening modules: rate limiting, tracing and error handling. |
| [`multi-agent-a2a.md`](multi-agent-a2a.md) | The frozen private agent-to-agent dialect and relay (not the product's A2A layer), the agent registry and access list, the demo agent and its tests. |
| [`testing-and-development.md`](testing-and-development.md) | How to run the code and the tests, the scripts, the older plan docs and common pitfalls. |

## Suggested reading order

1. [`overview.md`](overview.md) to get the mental model.
2. [`component-status.md`](component-status.md) to see what is finished and what is partial.
3. [`repository-layout.md`](repository-layout.md) to find your way around and learn the ports.
4. The page for the part you are working on.

## Status words

These docs describe each component with one of four status words:

| Status | Meaning | Symbol on older pages |
|--------|---------|:---------------------:|
| **Working** | The code is in this repository and works, apart from any limits noted next to it. | ✅ |
| **Partial** | The code is here but incomplete, a scaffold, or returns fixed data. | 🟡 |
| **Not in this checkout** | It exists only as a design; the code is not in this repository. | 📐 |
| **Vendored** | Third-party code copied into this repository (RAGFlow). We own only our local changes. | 🔌 |

Some older pages and dated records still use the symbols in the last column.

## Keeping these docs true

For current behavior, trust [`component-status.md`](component-status.md) and the dated
[changelogs](../changelogs/README.md). When you change the architecture, update the matching page
here in the same change, and flip the component's status if it changed.
