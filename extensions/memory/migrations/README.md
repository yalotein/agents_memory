# migrations

Ordered SQL migrations applied by the memory CLI.

| Path | What it is |
| --- | --- |
| [0001_initial.sql](0001_initial.sql) | File |
| [0002_general_memory.sql](0002_general_memory.sql) | File |
| [0003_apikey_identity.sql](0003_apikey_identity.sql) | File |
| [0004_sources_ref_version_uidx.sql](0004_sources_ref_version_uidx.sql) | File |
| [0005_team_shared_memory.sql](0005_team_shared_memory.sql) | File |
| [0006_membership_events.sql](0006_membership_events.sql) | Membership audit events |
| [0007_team_invites.sql](0007_team_invites.sql) | Team invitations |
| [0008_team_policies.sql](0008_team_policies.sql) | Per-team retention policies |
| [0009_prompt_templates.sql](0009_prompt_templates.sql) | Tenant-scoped reusable prompt templates |
| [0010_document_annotations.sql](0010_document_annotations.sql) | Personal/team-visible document highlights and annotations |
| [0011_revoke_removed_member_keys.sql](0011_revoke_removed_member_keys.sql) | Revoke active team keys whose member was already removed (data-only backfill) |
| [0012_scope_datasets.sql](0012_scope_datasets.sql) | Workspace-to-RAGFlow dataset binding by id; annotation document index |
| [0013_membership_lifecycle.sql](0013_membership_lifecycle.sql) | Key revoke reason, invite expiry, document retention window, team archive columns |
| [0014_native_accounts.sql](0014_native_accounts.sql) | Native accounts, one-time auth tokens, session tokens and the mail rate-limit log; pending accounts backfilled from memberships and api_keys |
| [0015_gateway_sessions.sql](0015_gateway_sessions.sql) | Gateway browser sessions: cookie hash, workspace binding and the sealed credential |
| [0016_ragflow_tenants.sql](0016_ragflow_tenants.sql) | Per-workspace RAGFlow tenant state and sealed tokens; migration items. Rollback: rollback/0016_ragflow_tenants.down.sql (refuses while any token is sealed) |
| [0017_workspace_datasets.sql](0017_workspace_datasets.sql) | Named document datasets per workspace: generated workspace_id and is_default, name, created_by; key CHECK |
| [0018_rls_prepare.sql](0018_rls_prepare.sql) | RLS helpers, definer lookups, context gate, column grants, policies (not enabled); claim_content.tenant |
| [rollback/](rollback/) | Hand-run rollbacks (`<name>.down.sql`) |

Every migration from 0011 on has a hand-run `rollback/<name>.down.sql`. Run it with the owner
DSN; it is never applied automatically, and `migrate.py` never discovers it (only top-level
`*.sql` files are migrations).

## 0017 pre-flight and rollback order

Before applying 0017, this query must return 0; otherwise the `ADD CONSTRAINT` fails and the
whole migration run rolls back:

```sql
SELECT count(*) FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0;
```

Rollback order: delete every named dataset through
`DELETE /am/v1/workspaces/{id}/datasets/{dataset_id}`, redeploy the rc1 platform and gateway
(they ignore the extra columns), then run `rollback/0017_workspace_datasets.down.sql`. The down
file refuses while any named dataset row exists. A renamed default dataset loses its name on
rollback.

## 0018 rollback

0018 is inert for the previous build: it creates the RLS policies but enables none, so the
platform keeps working after `python -m extensions.memory.migrate --to 0018_rls_prepare.sql`.
`am_app` loses UPDATE on every column of `api_keys`, `team_invites` and `memberships` except the
lifecycle columns (`status`, `revoked_at`, `revoked_reason`; `status`, `responded_at`; `role`).
`auth_mail_log` joins the exempt tables listed in `extensions/memory/rls.py` (sign-in throttle,
no workspace column).

Roll back only after the application is back on a pre-RLS build and 0019 is rolled back:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f extensions/memory/migrations/rollback/0018_rls_prepare.down.sql
```

The down file refuses while any `agents_memory` table has RLS enabled, drops every `am_*` policy,
restores the 0005 trigger body, drops the helper functions, restores the table-level UPDATE
grants, drops `team_invites_invitee_idx` and `claim_content.tenant`, and deletes the 0018
`schema_migrations` row.
