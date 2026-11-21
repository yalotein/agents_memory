# Upgrading to 0.2.0

For operators moving a deployment from 0.1.x to 0.2.0. It combines the 0.1.1 to 0.2.0-rc2
steps in [operations.md](operations.md#upgrading-to-013) into one run. What shipped is in the
[0.2.0 changelog](../changelogs/2026-11-20-interface-contract-0.2.0.md).

## Old names keep working through 0.2.x

0.2.0 renames the interface. Every old name keeps working through 0.2.x and signals that it is
deprecated:

- **HTTP:** each root route answers with `Deprecation: true` and
  `Link: </am/v1/...>; rel="successor-version"`.
- **MCP:** a retired tool name stays callable, hidden from `tools/list`, and its result carries
  a `DEPRECATED_NAME` warning.
- **CLI and Skill:** an old spelling is rewritten and prints one `... is deprecated; use ...`
  line on stderr.

**All aliases are removed in 0.3.0.** Phase 7 task P7-3 of the
[rescue plan](../plans/2026-11-19-release-rescue/phase-7-structure-docs.md) files the removal
ticket. The renames users hit most:

| Surface | 0.1 name | 0.2 name |
|---|---|---|
| MCP server command | `python -m extensions.memory` | `python -m extensions.memory mcp serve` (or `am mcp serve`) |
| MCP tool (deprecated alias) | `recall`, `recall_latest` | `recall_memory` |
| MCP tool (deprecated alias) | `list_my_memory` | `list_memory_threads` |
| MCP tool (deprecated alias) | `corpus_upload`, `corpus_parse`, `corpus_documents`, `search_corpus` | `upload_document`, `parse_document`, `list_documents`, `search_documents` |
| MCP tool (deprecated alias) | `list_my_teams`, `list_accessible_workspaces` | `list_workspaces` |
| MCP tool (deprecated alias) | `what_have_we_ruled_out`, `provenance_for` | `list_ruled_out`, `get_provenance` |
| MCP tool argument | `api_key`, `key_alias` | none; the key comes from `AGENTS_MEMORY_API_KEY` or `AGENTS_MEMORY_KEY_ALIAS` |
| HTTP | `GET /tenant` | `GET /am/v1/me` |
| HTTP | `POST /provision-key`, `GET /keys` | `POST /am/v1/keys`, `GET /am/v1/keys` |
| HTTP | `POST /memory/tools/{name}` | `POST /am/v1/tools/{name}` |
| HTTP | `POST /teams/{t}/retention/enforce` | `POST /am/v1/teams/{t}/retention/runs` |
| HTTP | `POST /agent` | `POST /am/v1/agent/messages` |
| HTTP error body | the old code at the top level | `{"error": {"code", ...}}`; the old code is in `details.legacy_code` |
| CLI (after `am`) | `keys mint` | `keys create` |
| CLI (after `am`) | `teams add-member`, `teams remove-member` | `teams members add`, `teams members remove` |
| CLI (after `am`) | `teams retention enforce` | `teams retention run` |
| CLI (after `am`) | `remember`, `forget` | `memory remember`, `memory forget` |
| CLI flags | `--identity`, `--created-by`, `--by`, `--local`, `--team` | `--as`, `--profile local`, `--workspace` |
| Skill folder | `extensions/claude-code-skills/memory/` | `extensions/claude-code-skills/agents-memory/` (reinstall it) |

## Behavior changes

- **Removing a member revokes their pinned keys.** A team key pinned to a removed member stops
  working at once (migration 0011), and the next request after removal is denied.
- **Retention keeps documents unless `document_retention_days` is set.** Policies created
  before 0.1.3 purge memories only. To purge documents too, an owner runs
  `am teams retention set <team-id> <days> --document-days <days>`.
- **A retention run is a dry run unless confirmed.** `am teams retention run <team-id>` needs
  `--yes`, and `POST /am/v1/teams/{t}/retention/runs` needs `{"dry_run": false,
  "confirm_team_id": "<team-id>"}`. The old `/retention/enforce` route only counts.
- **Sign-in uses native accounts.** Accounts live in the `agents_memory` schema (migration
  0014); there is no external identity provider. Sign-up is invite-only or created by an
  operator (`python scripts/platform_deploy.py create-user --email <email>`). A Workbench
  sign-in never creates an access key; sessions are kept in Postgres (migration 0015).
- **Team delete archives the team.** The owner confirms with the team name; keys, invites and
  memberships go at once, and the next retention run purges the data and both RAGFlow
  datasets. There is no undo except a restore from backup.
- **Rate limits are per browser behind the gateway.** The gateway sends each browser's address
  as `X-Forwarded-For`, and the platform honors it only from `AGENT_TRUSTED_PROXIES`. Unset or
  empty now means loopback only (it meant no proxy before); compose sets `gateway`. A reverse
  proxy in front of the platform must be listed there.
- **Signing out of RAGFlow ends the Workbench session too.** Both logout paths revoke the
  platform `ams_` session token.

## Deploy order

`DC` below stands for
`docker compose --project-name agents-memory-platform --env-file secrets.env -f docker-compose.platform.yml`
(add `-f docker-compose.platform.ragflow.yml` when `AM_RAGFLOW_DOCKER_NETWORK` is set). The
host needs Docker Compose 2.20 or newer; `python scripts/platform_deploy.py check` says so
before anything runs.

1. **Back up.** `pg_dump -n agents_memory "<owner dsn>" > agents_memory.sql`, and snapshot
   RAGFlow's MySQL and MinIO in the same window ([backup and restore](operations.md#backup-and-restore)).
   Migrations are forward-only: a failed upgrade is undone by restoring this backup. The
   hand-run rollbacks in `extensions/memory/migrations/rollback/` are a last resort.
2. **Deploy.** `python scripts/platform_deploy.py up`. The `migrate` service applies 0011 to
   0015 before the platform restarts.
3. **Move memory projections.** Dry run first, then apply, and expect `"failures": 0`:

   ```bash
   $DC run --rm platform python -m extensions.memory.move_projections --json
   $DC run --rm platform python -m extensions.memory.move_projections --apply --json
   ```

4. **Restart.** `python scripts/platform_deploy.py up` again, so no process holds a cached
   pre-move dataset.
5. **Retention dry run per team.** Check the counts before the daily job deletes anything:

   ```bash
   $DC run --rm retention am --profile local --as ops-retention teams retention run <team-id> --dry-run
   ```

   Then schedule `python scripts/platform_deploy.py retention` daily
   ([scheduled retention](operations.md#scheduled-retention-enforcement)).

## Also update

- **`secrets.env`:** compare it with `secrets.env.example`. New in 0.2.0: `MAIL_BACKEND` and
  its Resend or SMTP settings, `AM_PUBLIC_URL`, and the `RATE_LIMIT_*` limits. Delete the old
  external-auth settings.
- **Vendored RAGFlow:** run `python scripts/platform_deploy.py ragflow-env` to render
  `ragflow/docker/.env`; every published RAGFlow port binds to `127.0.0.1`.
- **Remote MCP clients** can use streamable HTTP at `/am/v1/mcp/` with
  `Authorization: Bearer <personal-key>` instead of a local stdio server.
