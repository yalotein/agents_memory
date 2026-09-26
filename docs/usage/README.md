# Usage

User-facing and operator-facing guidance: commands, install flows, integrations, entry points,
and day-to-day workflows. When a command, install path, integration, or workflow changes, update
the relevant file here in the same change.

## Index

| Topic | Doc | Audience |
|---|---|---|
| Dev setup, lint, test, ports | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) | developers |
| A2A demo fleet (compose + scripted suite) — runnable today (README tier a) | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) § A2A fleet | developers |
| Single-agent RAG path (`start_all.sh`, `chat_with_agent.py`) — **NOT runnable in this snapshot** (orchestrator core design-only; README tier c) | [`../architecture/component-status.md`](../architecture/component-status.md) + [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) § single-agent path | developers |
| Analyst memory MCP workflow (the flagship working path; README tier b) | [`../RUNBOOK_ANALYST_DOGFOOD.md`](../RUNBOOK_ANALYST_DOGFOOD.md) | analysts / operators |
| Supabase login, JWT minting, platform wiring | [`../SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md) | developers / operators |
| Secrets bootstrap and loading | [`../../SECRETS.md`](../../SECRETS.md) | everyone |

> Status caveat: the README Quick Start is three honest tiers — the A2A demo fleet and the
> memory MCP wedge are runnable today; the single-agent RAG path is marked NOT runnable
> (orchestrator core, Vue frontend). Check
> [`../architecture/component-status.md`](../architecture/component-status.md) before promising
> a flow to a user. Known front-door breakage is tracked in
> [`../issues/`](../issues/README.md) and the review at
> [`../review/2026-09-04-codespace-review/`](../review/2026-09-04-codespace-review/README.md).

## Also in this folder

- [2026-09-04-m7-deployment-validation.md](2026-09-04-m7-deployment-validation.md)
