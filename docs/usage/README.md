# Usage

How-to guides for people who install, run and use agents-memory. Find the task you want
to do in the table below and open its page.

When a command, install step or workflow changes, update its page here in the same change.

## Find the right guide

| I want to... | Read |
|---|---|
| Set up agents-memory for a team: deploy it, create the first account, open the Workbench | [platform-deployment.md](platform-deployment.md) |
| Get, store, check and rotate model and mail keys (DashScope, OpenRouter, Resend) | [keys/](keys/README.md) |
| Understand each setting in `secrets.env` | [Secrets guide](secrets.md) |
| Create accounts, invite people, reset passwords, disable an account | [accounts.md](accounts.md) |
| Use workspaces, teams, datasets and annotations in the browser, including RAGFlow's own pages | [workspaces-and-annotations.md](workspaces-and-annotations.md) |
| Read the short first-use guide that the Workbench shows | [guide.html](../../agents_memory/memory/web/guide.html) |
| Give an AI agent memory without RAGFlow (Postgres, an access key, MCP or `am`) | [agent-memory-only.md](agent-memory-only.md) |
| Follow one real investigation that uses agent memory, step by step | [analyst guide](../RUNBOOK_ANALYST_DOGFOOD.md) |
| Upload, parse and search workspace documents from an agent | [corpus-file-ingest.md](corpus-file-ingest.md) |
| Set up the `am` command line: profiles, sign-in, which key it sends | [cli-profiles.md](cli-profiles.md) |
| Schedule retention, or delete a team and purge its data | [retention.md](retention.md) |
| Run it day to day: scheduled jobs, backups, secret rotation (start here) | [operations.md](operations.md) |
| Set up the RAGFlow provisioner, look after workspace tenants, migrate pre-0.3.0 workspaces | [ragflow-tenants.md](ragflow-tenants.md) |
| Roll out, check or switch off row-level security in Postgres | [row-level-security.md](row-level-security.md) |
| Upgrade from 0.2.x to 0.3.0, or from 0.3.0 to 0.3.1 | [upgrading-to-0.3.md](upgrading-to-0.3.md) |
| Upgrade from 0.1.x to 0.2.0 | [upgrading-to-0.2.md](upgrading-to-0.2.md) |
| See the detailed 0.1.3, 0.2.0-rc1 and 0.2.0-rc2 upgrade steps | [upgrading-to-0.1.3-and-0.2-rc.md](upgrading-to-0.1.3-and-0.2-rc.md) |
| Run the live acceptance suite before a release | [acceptance.md](acceptance.md) |
| Run the RAGFlow tests against a real RAGFlow, or put the platform behind a reverse proxy | [ragflow-live-tests.md](ragflow-live-tests.md) |
| Watch or re-record the demo video | [demo-media-runbook.md](demo-media-runbook.md) |
| Set up a development machine, lint, test, or run the multi-agent demo | [Testing and development](../architecture/testing-and-development.md) |
| Call RAGFlow from Python with its SDK | [RAGFlow Python SDK](../../ragflow/sdk/python/README.md) |

Before you promise a feature to a user, check
[component-status.md](../architecture/component-status.md). It says what is finished and
what is still partial, such as the single-agent `/agent` path. Known problems are tracked in
[`../issues/`](../issues/README.md).

## Older records in this folder

- [2026-09-04-m7-deployment-validation.md](2026-09-04-m7-deployment-validation.md): the
  deployment checks from September 2026, kept as a dated record.
