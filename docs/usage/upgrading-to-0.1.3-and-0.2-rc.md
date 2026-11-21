# Upgrading to 0.1.3, 0.2.0-rc1 and 0.2.0-rc2

This page keeps the detailed steps for three older releases. Read it only if a deployment is
still on 0.1.x. [Upgrading to 0.2.0](upgrading-to-0.2.md) combines these steps into one run,
and [upgrading to 0.3.0](upgrading-to-0.3.md) covers the next step.

Before you start, load `secrets.env` as described in
[Operations](operations.md#before-you-start).

## Upgrading to 0.1.3

0.1.3 binds each workspace to its RAGFlow datasets by id (migration 0012). It also moves
memory projections (`<event_id>.txt`, the RAGFlow copy of each memory) out of the workspace
documents dataset into a hidden memory dataset for each workspace
(`agent-memory::<scope>::memory`). The gateway never pins that dataset, and `list_workspaces`
never returns it. Until the move runs, old projections stay visible in the documents dataset.

Run these steps once per deployment, with `secrets.env` loaded:

1. **Migrate:**
   `AGENTS_MEMORY_MIGRATE_DSN=<migrate dsn> .venv/bin/python -m extensions.memory.migrate`.
2. **Dry run:** `.venv/bin/python -m extensions.memory.move_projections --json`. It writes
   nothing (no `scope_datasets` rows, no RAGFlow calls that change data). It prints the counts
   it would apply: `scopes`, `bound`, `moved`, `deleted_stale`, `failures` and
   `unbound_with_annotations` (workspaces with annotations but no legacy dataset).
3. **Apply:** `.venv/bin/python -m extensions.memory.move_projections --apply --json`. Expect
   `"failures": 0`.
   - A live projection is copied to the memory dataset before its documents copy is deleted.
   - A projection of a forgotten or redacted event is deleted.
   - User files are never touched.
   - The exit code is 1 when `failures > 0` or `RAGFLOW_API_KEY` is not set. A failed
     projection keeps its documents copy; rerun `--apply` until `failures` is 0.
4. **Restart** the platform and the gateway, so no process holds a cached pre-move dataset.
5. **Check:** rerun `--apply --json` and expect `"moved": 0` and `"deleted_stale": 0`.

A legacy dataset name that is already bound to another workspace (squatted) is never bound or
touched. That workspace gets a fresh dataset on its next write.

## Upgrading to 0.2.0-rc1

0.2.0-rc1 has no migration. It renamed the interface. Through 0.2.x every old name kept
working and signalled its deprecation (HTTP `Deprecation` and `Link` headers, an MCP
`DEPRECATED_NAME` warning, a CLI and Skill stderr line). 0.3.0 removed the old names
([upgrading to 0.3.0](upgrading-to-0.3.md#removed-aliases)), so change these:

1. **MCP client configs:** `python -m extensions.memory` becomes
   `python -m extensions.memory mcp serve` (or `am mcp serve`). Tool schemas no longer take
   `api_key` or `key_alias`. The key comes from `AGENTS_MEMORY_API_KEY`, or from
   `AGENTS_MEMORY_KEY_ALIAS` over `AGENTS_MEMORY_KEYRING`. In 0.2.x, `tools/list` showed 26
   tools and the 12 retired names stayed callable.
2. **Retention:** `POST /teams/{t}/retention/enforce` became a dry run. To apply, use
   `POST /am/v1/teams/{t}/retention/runs` with
   `{"dry_run": false, "confirm_team_id": "<team-id>"}`, or `am teams retention run <team> --yes`.
3. **HTTP clients:** move to `/am/v1/...`. In 0.2.x the `Link` header on each old route named
   its successor. Errors are one envelope,
   `{"error": {"code", "message", "message_zh", "request_id", "details"}}`; in 0.2.x the old
   code was in `details.legacy_code`.
4. **Skill:** the folder moved from `extensions/claude-code-skills/memory/` to
   `extensions/claude-code-skills/agents-memory/`. Reinstall it.
5. **CLI scripts:** use the noun-verb command tree (`am --help`),
   [profiles](cli-profiles.md), and `--yes` on destructive commands in runs without a
   terminal.

## Upgrading to 0.2.0-rc2

1. **Migration 0015** (`agents_memory.gateway_sessions`): run
   `python -m extensions.memory.migrate` with the migration DSN. Its hand-run rollback is
   `extensions/memory/migrations/rollback/0015_gateway_sessions.down.sql`.
2. **Gateway database access:** the gateway keeps Workbench sessions in Postgres and needs
   `AGENTS_MEMORY_DSN`. Without it every `/workbench/session` route answers 503
   `STORE_UNAVAILABLE`. Sessions survive a gateway restart (8 h, 5 per account).
3. **No external identity provider:** delete the old external-auth settings from
   `secrets.env`. Accounts are native (`am admin users create --email <email>`), and a
   Workbench sign-in never creates an access key.
4. **Rate limits:** in 0.2.0-rc2 every Workbench request reached the platform from the
   gateway's address, so all browser users shared one per-IP budget (default 50 per minute,
   100 per minute overall). For a team deployment, set `RATE_LIMIT_IP_PER_MINUTE` and
   `RATE_LIMIT_PER_MINUTE` in `secrets.env`. `RATE_LIMIT_PER_SECOND` and
   `RATE_LIMIT_BURST_SIZE` also apply. From 0.2.0 the gateway forwards each browser's address
   ([behavior changes](upgrading-to-0.2.md#behavior-changes)).
5. **Language:** `PUT /workbench/language` sets the `am_ui_language` cookie, which RAGFlow's
   language menu also sets. The old `POST` was removed in 0.3.0.
