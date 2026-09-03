# Usage

User-facing and operator-facing guidance: commands, install flows, integrations, entry points,
and day-to-day workflows. When a command, install path, integration, or workflow changes, update
the relevant file here in the same change.

## Index

| Topic | Doc | Audience |
|---|---|---|
| Dev setup, lint, test, ports | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) | developers |
| A2A demo fleet (compose + REPL + scripted suite) | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) § A2A fleet | developers |
| Single-agent RAG path (`start_all.sh`, `chat_with_agent.py`) | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) § single-agent path | developers |
| Analyst memory MCP workflow (the flagship working path) | [`../RUNBOOK_ANALYST_DOGFOOD.md`](../RUNBOOK_ANALYST_DOGFOOD.md) | analysts / operators |
| Supabase login, JWT minting, platform wiring | [`../SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md) | developers / operators |
| Secrets bootstrap and loading | [`../../SECRETS.md`](../../SECRETS.md) | everyone |

> Status caveat: several documented flows depend on components that are design-only in this
> snapshot (orchestrator core, Vue frontend). Check
> [`../architecture/component-status.md`](../architecture/component-status.md) before promising
> a flow to a user. Known front-door breakage is tracked in
> [`../issues/`](../issues/README.md) and the review at
> [`../review/2026-09-04-codespace-review/`](../review/2026-09-04-codespace-review/README.md).
