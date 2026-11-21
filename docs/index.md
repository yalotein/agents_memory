# Documentation map

This page is the starting point for all agents-memory documentation. It is for anyone new
to the project, whether you want to use it, run it for a team, or change the code. Find
what you want to do in the first table; the second table explains what each folder holds.

If you have not read it yet, start with the root [README](../README.md). It explains what
agents-memory is and gets a team set up.

## Start here

| I want to... | Read |
|---|---|
| Set up agents-memory for a team | [README: Get started](../README.md#get-started), then [Deployment](usage/platform-deployment.md) |
| Understand each setting in `secrets.env` | [Secrets guide](usage/secrets.md) |
| Use workspaces, teams, datasets and annotations | [Workspaces and annotations](usage/workspaces-and-annotations.md) |
| Give my AI agent memory, without shared documents | [Agent memory without RAGFlow](usage/agent-memory-only.md) |
| Follow one real investigation with an AI assistant | [Analyst guide](RUNBOOK_ANALYST_DOGFOOD.md) |
| Run it day to day: retention, backups, key rotation | [Operations](usage/operations.md) |
| Find any other how-to guide | [Usage guides](usage/README.md) |
| See what is finished and what is still partial | [Component status](architecture/component-status.md) |
| Understand how the system is built | [Architecture](architecture/README.md) |
| Change the code and run the tests | [CONTRIBUTING.md](CONTRIBUTING.md) and [Testing and development](architecture/testing-and-development.md) |
| Write or edit a doc | [Writing docs](practices/writing-docs.md) |
| Pick up the work currently in progress | [Handoff](HANDOFF.md) |

## Folders

The first three folders describe the product as it is today. The rest are records: each
file is dated and keeps the wording it had on that date.

| Folder | What it holds | Start with |
|---|---|---|
| [`usage/`](usage/README.md) | How to install, run and use agents-memory: commands, setup steps and operator tasks. | [`usage/README.md`](usage/README.md) |
| [`architecture/`](architecture/README.md) | How the system works: overview, what is real and what is design-only, repository layout, testing. | [`component-status.md`](architecture/component-status.md) |
| [`practices/`](practices/README.md) | How the team works: writing docs, and the technical-lead and dev-worker guide. | [`writing-docs.md`](practices/writing-docs.md) |
| [`plans/`](plans/README.md) | Dated plans for changes in progress. Each plan is also its execution log; the README is the task board. | [`plans/README.md`](plans/README.md) |
| [`changelogs/`](changelogs/README.md) | Dated records of what changed: one file per ordinary change, one folder per large change. | [`changelogs/README.md`](changelogs/README.md) |
| [`review/`](review/README.md) | Independent review reports: one folder per review, one file per aspect, with a `README.md` index. | [`2026-11-19-release-candidate-review/`](review/2026-11-19-release-candidate-review/README.md) |
| [`issues/`](issues/README.md) | Known problems and deferred work, including notes on files that need splitting. | [`issues/README.md`](issues/README.md) |
| [`learning/`](learning/README.md) | Lessons worth keeping. | [`learning/README.md`](learning/README.md) |
| [`assets/`](assets/demo-video/README.md) | Captions and the README for the demo video. The video itself is a GitHub Release asset. | [`assets/demo-video/README.md`](assets/demo-video/README.md) |

## Other pages

- [`HANDOFF.md`](HANDOFF.md): a plain-language brief on what the team is finishing now.
- [`RUNBOOK_ANALYST_DOGFOOD.md`](RUNBOOK_ANALYST_DOGFOOD.md): the analyst guide above.
- [`README_zh.md`](README_zh.md): the Chinese twin of the root [`README.md`](../README.md).
- [`CONTRIBUTING.md`](CONTRIBUTING.md): how to set up, test and get a change merged.
- [`usage/secrets.md`](usage/secrets.md): every setting in `secrets.env`.
- At the repository root: [`README.md`](../README.md) and the coding-agent rules in
  [`CLAUDE.md`](../CLAUDE.md) and [`AGENTS.md`](../AGENTS.md). Those two files stay short
  and point back here. Every other root folder has its own `README.md`, for example
  [`deploy/`](../deploy/README.md) (Docker files) and [`config/`](../config/README.md);
  [Repository layout](architecture/repository-layout.md) maps them all.
