# Documentation Map

Entry point for all repository documentation. Routers (`CLAUDE.md`, `AGENTS.md`) stay thin;
everything substantive lives in one of these folders.

| Folder | What lives there | Start here |
|---|---|---|
| [`architecture/`](architecture/README.md) | How the system **is** — overview, component status (real vs design-only), repository layout, testing & development | [`component-status.md`](architecture/component-status.md) |
| [`usage/`](usage/README.md) | How to **use and operate** it — commands, install flows, integration, operator workflows | [`usage/README.md`](usage/README.md) |
| [`plans/`](plans/README.md) | What we are **changing** — dated plans that double as execution logs; the task board | [`plans/README.md`](plans/README.md) |
| [`review/`](review/) | Independent review reports — one folder per review, one file per aspect, `README.md` index | [`2026-11-19-release-candidate-review/`](review/2026-11-19-release-candidate-review/README.md) |
| [`issues/`](issues/README.md) | Concrete known problems and deferred work (incl. chunky-file modularity records) | [`issues/README.md`](issues/README.md) |
| [`changelogs/`](changelogs/README.md) | Dated change records — one file per ordinary change, a folder per large change | [`changelogs/README.md`](changelogs/README.md) |
| [`learning/`](learning/README.md) | Durable lessons learned | [`learning/README.md`](learning/README.md) |
| [`practices/`](practices/README.md) | Team practices and operating guides | [`technical-lead-dev-worker-ops.md`](practices/technical-lead-dev-worker-ops.md) |
| [`HANDOFF.md`](HANDOFF.md) | Plain-language pickup brief for a cold reader | — |

Root-level docs: [`RUNBOOK_ANALYST_DOGFOOD.md`](RUNBOOK_ANALYST_DOGFOOD.md) (analyst runbook),
[`SUPABASE_PIGSTY_INTEGRATION.md`](SUPABASE_PIGSTY_INTEGRATION.md) (Supabase wiring), plus
`README.md`, `AGENTS.md`, `CLAUDE.md`, `SECRETS.md` at the repository root.
