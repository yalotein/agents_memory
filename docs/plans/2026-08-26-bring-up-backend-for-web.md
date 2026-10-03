# Plan: Bring up all backend services for the Web frontend (2026-08-26)

*Translated to English 2026-09-27 per the English-only docs rule; content otherwise unchanged.*

> **Historical context (added 2026-10-03):** executed on the Pigsty admin node as user
> `xiaozhou` (repo at `/home/xiaozhou/Projects/agents_memory`, branch `master`). Those
> absolute paths and ports are not portable — per the repo rule, ignore absolute paths in
> docs and derive locations from the repo root. Current bring-up truth:
> [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md).
> The log below is an honest execution record; do not follow its paths/ports literally.

> Goal: start all backend dependencies on this machine so the user can open the
> RAGFlow Web UI in a browser and use it end to end
> (register/login → knowledge base → chat), together with this repo's MCP (9382) /
> orchestrator (8009) / memory layer. Everything integrates against the **online Pigsty
> Supabase stack** — incremental operations only, zero destructive operations.

## Current state of this machine (measured 2026-08-26; measured values win over docs where they disagree)

- Repo path: `/home/xiaozhou/Projects/agents_memory` (branch `master`).
- **This machine is the Pigsty admin node** (`100.77.136.33`, host aliases `i.pigsty`,
  `sss.pigsty`): Patroni + Postgres run on `:5432` (data dir `/pg/data`), pgbouncer
  `:6432`, natively deployed MinIO `:9000/:9001`, Kong `:8000/:8443`, and the full set of
  supabase-* containers are healthy.
- User `xiaozhou` is in the `docker` group but **has no passwordless sudo**.
- The conda environment `ragflow` already exists.
- Per the earlier T7 plan, already configured: Postgres roles `ragflow` (owns the
  `ragflow` schema), `am_app`/`am_migrate` (own the `agents_memory` schema); the loopback
  scram HBA already includes these roles.
- Lost since June / not running: `secrets.env` (git-ignored, does not exist),
  `ragflow/conf/local.service_conf.yaml` (generated artifact, does not exist), RAGFlow
  not running, no Redis, no Infinity, and no `ragflow` user seen in MinIO.

## Steps

- [x] 1. Map out the online stack and recover credentials (completed 2026-08-26)
- [x] 2. Rebuild `secrets.env` + render the RAGFlow config (`conf/local.service_conf.yaml`
      generated; consistent with the secrets.env/valkey container passwords, verified
      2026-08-27)
- [x] 3. Deploy incremental infrastructure: both containers `ragflow-valkey` (127.0.0.1:6379)
      and `ragflow-infinity` (127.0.0.1:23817) are Up.
- [x] 4. MinIO `ragflow` user configured (RAGFlow healthz reports storage:ok).
- [x] 5. RAGFlow backend (9380) running: `/v1/system/healthz` all green
      (db/doc_engine/redis/storage all ok). Note: task_executor needs the
      `NLTK_DATA=$RAGFLOW_DIR/nltk_data` environment variable (otherwise wordnet fails to
      load and it crashes); restarted with that variable on 2026-08-27 (PID visible in ps).
- [x] 6. Web frontend (umi dev): up on 2026-08-27, but with two gotchas:
      - **Must use node v20** (`~/Softwares/node20/bin`; node 24 errors with a missing
        `http_parser`).
      - **Must be started with stdin kept open**: tailwind `--watch` exits immediately on
        stdin EOF (tailwindcli's zombie-prevention mechanism), and umi's tailwindcss plugin
        spawns it with `stdio:inherit`, so launching it in the background with
        `< /dev/null` makes tailwind exit within seconds → the plugin hits its 5s timeout →
        umi `process.exit(1)`.
        Start command: `sleep infinity | npx cross-env UMI_DEV_SERVER_COMPRESS=none umi dev`.
      - umi actually binds **9222** (`PORT=8080` did not take effect; 9222 is its built-in
        port). The frontend → 9380 proxy is verified.
- [x] 7. MCP self-host (9382, api-key `ragflow-mcp-test-token`) + orchestrator (8009,
      `python -m langchain_agent`, PYTHONPATH=ragflow+extensions/custom_services) both running.
- [ ] 8. Full browser-flow verification (register/login → knowledge base → chat):
      **pending user testing in the browser**.

## Safety guardrails

- Do not blindly modify Pigsty-managed files; prefer resetting a password via ALTER ROLE
  over creating a new role.
- In MinIO, only use `mcli admin user add` / policy binding to add the `ragflow` user;
  never touch s3user_data/pgbackrest.
- Infinity binds to 127.0.0.1 only, and a docker memory limit is set.
- Secrets must never be printed to logs or committed to the repo.
