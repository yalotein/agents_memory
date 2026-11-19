# Operations — scheduled retention, upgrades and secrets rotation

Day-2 operator runbook for the memory platform. Ruled 2026-10-03 (Wave 4, SEC-04/REL-12):
retention runs as an **operator-scheduled job**, not an in-app scheduler; secret rotation is a
documented procedure, not a feature. Prerequisites: `secrets.env` is populated
(`./scripts/gen_secrets.sh` on first setup) and loaded (`set -a; . secrets.env; set +a`).

## Scheduled retention enforcement

Retention windows are set per team by a team owner
(`am teams retention set <team-id> --days <days> [--document-days <days>] --by <owner> --local`). **Enforcement is manual/scheduled** — the
platform deliberately ships no in-process scheduler (pilot ruling; revisit if multi-operator
scheduling becomes a requirement). Run enforcement daily from cron or a systemd timer, once
per team:

```cron
# /etc/cron.d/agents-memory-retention — purge expired memories + team corpus docs, daily 03:17
17 3 * * * root cd /opt/agents_memory && set -a && . secrets.env && set +a && \
  .venv/bin/python -m extensions.memory.cli teams retention enforce <team-id> --local \
  --by ops-retention --json >> /var/log/agents-memory-retention.log 2>&1
```

Semantics (0.1.3):

- **Memories** older than the team's window are purged (index copy first, then the store
  row, then audit events).
- **Documents are purged only when the owner opted in with `--document-days`.** Then team
  corpus documents whose RAGFlow `create_time` outlives that window are deleted (document
  delete first, then the audit event; the dataset always survives). Policies created before
  0.1.3 have no document window, so they keep documents.
- **Annotations** are purged with their document, by age (older than the memory window), and
  as orphans: on a complete listing of the team dataset, annotations on documents that are no
  longer listed go. Annotations in other datasets are never orphan-swept.
- The summary reports `memories`, `documents` and `annotations_purged` (matches) next to the
  deletion counters `purged`, `corpus_purged`, `index_failures` and `corpus_failures`.

Bounded committing batches; **idempotent — safe to rerun**. The `--by` value is recorded as
the actor in the run's audit summary. Teams with no policy are a no-op, so the job is safe
even before every team sets a window. To cover all teams, loop the team ids
(`am teams list --local --json`). The library entry point
`retention.enforce_team_retention` is a dry run by default (it only counts and writes
nothing); `am teams retention enforce` and `POST /teams/{tenant}/retention/enforce` run for
real.

Evidence that the mechanism works end-to-end:
[`ragflow-live-tests.md#team-corpus-retention-live-gate`](ragflow-live-tests.md#team-corpus-retention-live-gate).

## Upgrading to 0.1.3

0.1.3 binds each workspace to its RAGFlow datasets by id (migration 0012) and moves memory
projections (`<event_id>.txt`) out of the workspace documents dataset into a hidden
per-workspace memory dataset (`agent-memory::<scope>::memory`) that the gateway never pins and
`list_workspaces` never returns. Until the move runs, old projections stay visible in the
documents dataset. Run once per deployment, with `secrets.env` loaded:

1. Migrate: `AGENTS_MEMORY_MIGRATE_DSN=<migrate dsn> .venv/bin/python -m extensions.memory.migrate`.
2. Dry run: `.venv/bin/python -m extensions.memory.move_projections --json`. It writes nothing
   (no `scope_datasets` rows, no RAGFlow calls that change data) and prints the counts it would
   apply: `scopes`, `bound`, `moved`, `deleted_stale`, `failures` and
   `unbound_with_annotations` (workspaces with annotations but no legacy dataset).
3. Apply: `.venv/bin/python -m extensions.memory.move_projections --apply --json`. Expect
   `"failures": 0`. A live projection is copied to the memory dataset before its documents copy
   is deleted; a projection of a forgotten or redacted event is deleted; user files are never
   touched. The exit code is 1 when `failures > 0` or `RAGFLOW_API_KEY` is not set.
4. Restart the platform and the gateway, so no process holds a cached pre-move dataset.
5. Rerun `--apply --json` and expect `"moved": 0` and `"deleted_stale": 0`.

A legacy dataset name already bound to another workspace (squatted) is never bound or touched;
that workspace gets a fresh dataset on its next write.

## Secrets rotation runbook

Two classes, different procedures. The golden rule stands: secrets live only in the
git-ignored root `secrets.env`; never commit or quote it.

**Local secrets** (Postgres passwords, A2A fleet keys, anything `gen_secrets.sh` generated):

1. `cp secrets.env secrets.env.bak.$(date +%Y%m%d)` (same directory, still git-ignored).
2. Rotate the underlying credential first where one exists outside the file — e.g.
   `ALTER ROLE am_app PASSWORD '...'` for the DSN roles (role names in
   [`../../scripts/provision_schema.sql`](../../scripts/provision_schema.sql)).
3. Regenerate or edit the matching entries in `secrets.env`.
4. Restart consumers: the agent app (`bash scripts/stop_all.sh && bash scripts/start_all.sh`),
   and any MCP client sessions (they read env at spawn).
5. Re-run the smoke check: `.venv/bin/python scripts/ci/smoke_live_stdio.py`.
6. Delete the backup once green.

**Provider keys** (OpenRouter and any future LLM-provider keys):

1. Rotate at the provider console — this is the only step that actually revokes a leaked key.
2. Update the value in `secrets.env`; no restart needed for CLI/MCP (read per invocation),
   restart the agent app if it holds the key in process.
3. Record the rotation date in
   [`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md)
   — historical values are treated as compromised until rotation is confirmed there.

**A2A fleet keys** (`A2A_*_KEY`): edit `config/test_agents.yaml` consumers +
`secrets.env` together, then `docker compose -f docker-compose.test.yml up -d --force-recreate`.
