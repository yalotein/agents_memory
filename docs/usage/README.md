# Usage

User-facing and operator-facing guidance: commands, install flows, integrations, entry points,
and day-to-day workflows. When a command, install path, integration, or workflow changes, update
the relevant file here in the same change.

## Index

| Topic | Doc | Audience |
|---|---|---|
| Platform foundation deployment, first owner and team onboarding, and browser workbench (full release acceptance pending) | [platform-deployment.md](platform-deployment.md) | developers / operators |
| RAGFlow Python SDK install, authentication, and cost boundaries | [`../../ragflow/sdk/python/README.md`](../../ragflow/sdk/python/README.md) | developers / Python integrators |
| Dev setup, lint, test, ports | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) | developers |
| A2A demo fleet (compose + scripted suite) — runnable today (README tier a) | [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) § A2A fleet | developers |
| Single-agent `/agent` path — **partial, not release-accepted** (deterministic memory slice plus optional LangGraph and tenant-bound RAGFlow retrieval) | [`../architecture/component-status.md`](../architecture/component-status.md) + [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md) § single-agent path | developers |
| Analyst memory MCP workflow (the flagship working path; README tier b) | [`../RUNBOOK_ANALYST_DOGFOOD.md`](../RUNBOOK_ANALYST_DOGFOOD.md) | analysts / operators |
| Browser Workbench first-use guide (memory tools, team sharing, and Agent start modes) | [`../../extensions/memory/web/guide.html`](../../extensions/memory/web/guide.html) | end users |
| Native accounts: first account, invites and resets (one-time links), disabling, moving pre-0014 users (`am admin users`) | [accounts.md](accounts.md) | operators |
| Secrets bootstrap and loading | [`../../SECRETS.md`](../../SECRETS.md) | everyone |
| Provider keys: create, store, verify, rotate (DashScope, OpenRouter, Resend mail) | [`keys/`](keys/README.md) and [`keys/resend/`](keys/resend/README.md) | everyone |
| Workspace document ingest via MCP (`upload_document`/`parse_document`/`list_documents`) | [`corpus-file-ingest.md`](corpus-file-ingest.md) | operators / agent integrators |
| Sign-in (no key minted), personal/team workspace selection and persistent document annotations, including inside the RAGFlow document viewer; [named datasets](workspaces-and-annotations.md#datasets) per workspace | [`workspaces-and-annotations.md`](workspaces-and-annotations.md) | end users / agent integrators |
| Using native RAGFlow pages from a Workspace | [`workspaces-and-annotations.md`](workspaces-and-annotations.md#using-ragflow-from-a-workspace) and [`../architecture/ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md) | end users / operators |
| RAGFlow live tests (unskipped `test_ragflow_index_live.py`, tenant embedding bootstrap) | [`ragflow-live-tests.md`](ragflow-live-tests.md) | developers / operators |
| Acceptance suite: the live release oracle (`scripts/acceptance/run.sh`), flags, exit codes, cost guards, provider-latency tolerance, private evidence, resume, per-scenario `secrets.env` names | [acceptance.md](acceptance.md) | developers / operators |
| Where the retired live gates (team lead gates M2-M4, real-user gate, team corpus retention gate, stdio smoke) moved in the acceptance suite; install self-check: `run.sh --only investigations` | [`ragflow-live-tests.md`](ragflow-live-tests.md#team-corpus-and-retention-live-checks) | developers / operators |
| Checked workspace + RAGFlow walkthrough video, demo data guidance, and coverage limits | [`demo-media-runbook.md`](demo-media-runbook.md) · [video and captions](../assets/demo-video/README.md) | end users / developers / operators |
| Agent app rate limiting behind a reverse proxy (the `AGENT_TRUSTED_PROXIES` XFF allowlist) | [`ragflow-live-tests.md`](ragflow-live-tests.md#agent-app-behind-a-reverse-proxy--agent_trusted_proxies) | operators |
| Upgrading from 0.2.x to 0.3.0: the four-step deploy order (backup, migrations through 0019, tenant status `legacy 0`, two acceptance passes), viewer annotations (rebuild the RAGFlow web bundle), tenants and migration (owner decisions 11-14, what the migration loses, ES shard cost, index drop), Agents, Memories and Files for members, datasets (0017 pre-flight, deploy and rollback order, owner decision 15), the row-level security kill switch (0018/0019, legacy-key preflight), the removed 0.2 aliases (old name, new name, what a 0.3.0 caller gets) and the `extensions/platform` module path | [upgrading-to-0.3.md](upgrading-to-0.3.md) | operators |
| Upgrading from 0.1.x to 0.2.0: renamed names and their 0.3.0 removal, behavior changes, deploy order (backup, migrate 0011 to 0015, projection move, retention dry run) | [upgrading-to-0.2.md](upgrading-to-0.2.md) | operators |
| Day-2 operations: CLI profiles and key precedence, all-teams retention job (cron), team deletion and purge, backup and restore, upgrading to 0.1.3 (projection move) and to 0.2.0-rc1 (renamed interface, aliases) and to 0.2.0-rc2 (gateway sessions in Postgres, rate-limit env), row-level security rollout and kill switch + secrets rotation runbook | [`operations.md`](operations.md) | operators |

> Status caveat: the README Quick Start is three tiers. The A2A demo fleet and memory MCP
> wedge have runnable paths. The `/agent` memory slice and optional corpus/retrieval path
> have partial implementation and local evidence, but live provider/RAGFlow acceptance,
> the full designed agent workflow, and the Web workbench release gates remain open. Check
> [`../architecture/component-status.md`](../architecture/component-status.md) before promising
> a flow to a user. Known front-door breakage is tracked in
> [`../issues/`](../issues/README.md) and the review at
> [`../review/2026-09-04-codespace-review/`](../review/2026-09-04-codespace-review/README.md).

## Also in this folder

- [2026-09-04-m7-deployment-validation.md](2026-09-04-m7-deployment-validation.md)
