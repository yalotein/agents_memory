# migrations

This folder holds the SQL files that build the agents-memory database schema, in order.
Read it when you upgrade a database, check what a migration changed, or need to roll one
back.

`python -m agents_memory.memory.migrate` applies every top-level `*.sql` file here that the
database has not seen yet, in file-name order, and records each one in the
`schema_migrations` table. It connects with `AGENTS_MEMORY_MIGRATE_DSN`, the database
owner role (`am_migrate`) that is allowed to change the schema.

```bash
python -m agents_memory.memory.migrate            # apply pending migrations
python -m agents_memory.memory.migrate --status   # list applied and pending files only
```

A *workspace* below is a personal or team space whose data is kept apart from every other
workspace. A *tenant* is the id that marks which workspace a row belongs to.
*Row-level security* (RLS) is a Postgres feature that hides rows from a role unless a
policy allows them.

| File | What it adds |
| --- | --- |
| [0001_initial.sql](0001_initial.sql) | The first schema: investigation events, findings, ruled-out ideas, sources, claim content and provenance, and API keys |
| [0002_general_memory.sql](0002_general_memory.sql) | The `memories` table for general remember, recall and forget |
| [0003_apikey_identity.sql](0003_apikey_identity.sql) | Records which account an API key was issued for; older keys are marked `legacy` |
| [0004_sources_ref_version_uidx.sql](0004_sources_ref_version_uidx.sql) | A unique index so repeated citations of the same source reuse one row |
| [0005_team_shared_memory.sql](0005_team_shared_memory.sql) | Teams and memberships, and the check that a team key is only issued to a member |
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
| [0019_rls_enable.sql](0019_rls_enable.sql) | Enables row-level security on every table outside the exempt set after a policy and legacy-key preflight; repeats the claim_content tenant backfill. Kill switch: rollback/0019_rls_enable.down.sql |
| [0020_key_expiry.sql](0020_key_expiry.sql) | Optional key expiry (`api_keys.expires_at`, read by `am_key_lookup` as `expired`) and the `password_reset` revoke reason. Rollback refuses while an active key has an expiry or a key was revoked by a password reset |
| [0021_index_outbox.sql](0021_index_outbox.sql) | The `index_outbox` table: search-index copies still owed, retried by `python -m agents_memory.memory.index_outbox drain`. Rollback: after it, run `rebuild --workspace` for each workspace once 0021 is back |
| [0022_debate_tenant.sql](0022_debate_tenant.sql) | `am_member_role(tenant, user)`: a member's role in a team that is not archived, for agents-debate's context gate. No grants: `agents-debate provision` grants EXECUTE to `ad_migrate`. `am_maint` also gets EXECUTE through provision's default privileges on functions; that is expected, since `am_maint` is already `BYPASSRLS` and reads memberships directly. Rollback: roll agents-debate's gate back first |
| [0023_account_language.sql](0023_account_language.sql) | `accounts.language` (`en`, `zh` or NULL): the language a person saved with `PATCH /am/v1/me`; invite, reset and sign-in mail use it first. Rollback drops the saved languages |
| [0024_claim_id.sql](0024_claim_id.sql) | `claim_provenance.claim_id`: the claim id Python computes at insert time, so `get_provenance` looks a claim up by one id (SQL's whitespace and case rules differed for non-ASCII text). `migrate.py` then rewrites every existing row's id with Python's `claim_id()` in the same transaction. A trigger fills the id (SQL formula, exact for ASCII) for a platform build from before 0024 that still inserts without it; stop or upgrade the platform together with 0024. Rollback: roll the platform back first |
| [0025_key_shape.sql](0025_key_shape.sql) | `api_keys.key_prefix`, `key_last4` and `last_used_at`: a key's first characters (10 at most) and last four, written when it is minted or rotated, and when it was last verified (written at most once every five minutes for one key). Never enough to rebuild a key; a key minted before 0025 never shows a shape, and its `last_used_at` is filled the first time it is used. `am_app` gets UPDATE on `last_used_at` alone. Migrate before you deploy a platform built from 0025 on, whose key list reads the three columns. Rollback drops the three columns |
| [0026_claim_provenance_source_label.sql](0026_claim_provenance_source_label.sql) | `claim_provenance.source_label`: the label a citation was recorded with (`source_metadata.label`), one per citation, so recall attaches a source to the finding of that label. The shared `sources` row kept only the newest citation's label, so one document cited for two claims moved the first claim's citations to the second. Backfilled for a citation that is its source's only one; a source cited for several claims keeps NULL and recall matches it by the claim's text. Migrate before you deploy a platform built from 0026 on (its recall reads the column); a citation recorded by an earlier build in between carries no label. Rollback drops the column |
| [rollback/](rollback/) | Hand-run rollbacks (`<name>.down.sql`) |

## Rolling back

Every migration from 0011 on has a hand-run `rollback/<name>.down.sql`. Run it yourself with
the owner DSN (`AGENTS_MEMORY_MIGRATE_DSN`). It is never applied automatically, and
`migrate.py` never discovers it, because only top-level `*.sql` files are migrations.

The three most recent migrations need extra care. The sections below explain each one.

## 0017 pre-flight and rollback order

Before you apply 0017, run this query. It must return 0:

```sql
SELECT count(*) FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0;
```

If it returns more than 0, the `ADD CONSTRAINT` in 0017 fails and the whole migration run
rolls back.

To roll 0017 back, go in this order:

1. Delete every named dataset through
   `DELETE /am/v1/workspaces/{id}/datasets/{dataset_id}`.
2. Redeploy a platform and gateway build from before 0017. Those builds ignore the extra
   columns.
3. Run `rollback/0017_workspace_datasets.down.sql`.

The down file refuses to run while any named dataset row exists. A default dataset that was
renamed loses its name on rollback.

## 0018 rollback

0018 prepares row-level security but turns none of it on. It creates the policies without
enabling them, so the previous build keeps working after
`python -m agents_memory.memory.migrate --to 0018_rls_prepare.sql`.

0018 also narrows what the runtime role `am_app` may update. On `api_keys`, `team_invites`
and `memberships`, `am_app` keeps UPDATE only on the lifecycle columns (`status`,
`revoked_at`, `revoked_reason`; `status`, `responded_at`; `role`). Migration 0025 later adds one
column to that list, `api_keys.last_used_at`. And `auth_mail_log` joins
the exempt tables listed in `agents_memory/memory/rls.py`, because it is a sign-in throttle with
no workspace column.

Roll 0018 back only after the application is back on a build from before RLS, and after 0019
is rolled back:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f agents_memory/memory/migrations/rollback/0018_rls_prepare.down.sql
```

The down file refuses while any `agents_memory` table has RLS enabled. Otherwise it:

- drops every `am_*` policy and the helper functions,
- restores the 0005 trigger body and the table-level UPDATE grants,
- drops `team_invites_invitee_idx` and `claim_content.tenant`,
- deletes the 0018 `schema_migrations` row.

## 0019 enable and kill switch

0019 turns row-level security on for every `agents_memory` table except `schema_migrations`,
`gateway_sessions`, `accounts`, `auth_tokens` and `auth_mail_log`. Those tables are exempt
because sign-in, session-token, link-token and mail-throttle checks run before any
workspace is known.

No table is `FORCE`d. The definer lookups and the owner DSN rely on the table owner
bypassing RLS.

The migration refuses to run in two cases:

- a non-exempt table has no `am_app` policy, or
- this query returns more than 0:

```sql
SELECT count(*) FROM agents_memory.api_keys WHERE status = 'active' AND tenant <> user_id AND tenant !~ '^team_';
```

Those rows are active personal keys whose tenant is not their own user. Replace them first:
create a new key for each holder, hand it over and revoke the old one, as described in
[Preflight: legacy keys](../../../docs/usage/row-level-security.md#preflight-legacy-keys).

The kill switch turns RLS enforcement off without a redeploy. The application's own access
checks stay on. To turn RLS off, and later back on:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f agents_memory/memory/migrations/rollback/0019_rls_enable.down.sql
python -m agents_memory.memory.migrate   # re-applies 0019 (and its claim_content backfill)
```

The down file disables RLS on every table that has it and deletes the 0019
`schema_migrations` row. With RLS off, `am_set_context` also stops checking membership,
and the platform's `GET /ready` answers 503 `rls_inactive` until RLS is back or you set
`AM_RLS_OPTIONAL=1` on the platform.
For the full rollout and how to check it, see
[Row-level security](../../../docs/usage/row-level-security.md).
