# Retention and team deletion

This page is for operators. It shows how to schedule the daily retention job, what a
retention run deletes, and how deleting a team works from start to finish.

A few terms first:

- A *team* is a group of people who share one workspace. A team *owner* manages it.
- A *retention window* is the number of days a team keeps its memories, meaning the notes an
  agent stores with `remember`. An owner can also set a separate window for documents.
  Investigations, a published debate included, are outside the window: see
  [What the window does not reach](#what-the-window-does-not-reach).
- *Enforcing* retention means deleting what is older than the window. The platform does this
  only when the retention job runs.
- *Archiving* a team is the first step of deleting it. The team disappears at once, and the
  next retention run deletes its data.

Before you start, load `secrets.env` as described in
[Operations](operations.md#before-you-start).

## Scheduled retention enforcement

### Set a team's window

A team owner sets the window:

```bash
am teams retention set <team-id> <days> [--document-days <days>]
```

On the host, an operator can do the same in local mode:
`am --profile local --as <owner> teams retention set <team-id> <days>`.

### Schedule the job

The platform has no built-in scheduler. Retention is enforced only when the job runs, so run
the all-teams job once a day from cron or a systemd timer.

`scripts/platform_deploy.py retention` runs the compose `retention` service. That service has
the profile `ops`, so `up` never starts it. It enforces every team that has a policy, archived
teams included, and records the actor `ops-retention`.

```cron
# /etc/cron.d/agents-memory-retention — purge expired memories + team corpus docs, daily 03:17
17 3 * * * root cd /opt/agents_memory && python3 scripts/platform_deploy.py retention >> /var/log/agents-memory-retention.log 2>&1
```

### What the job prints

The job prints one JSON document with three fields:

| Field | Meaning |
|---|---|
| `teams` | the summary for each team |
| `purged` | memories plus documents deleted, over all teams |
| `failed` | `[{"team", "error"}]`; the error is an exception type or `failures`, and messages are never echoed |

It exits 0 when `failed` is empty and 1 otherwise. It exits 2 without running any team when
`RAGFLOW_API_KEY` is set but `AM_RAGFLOW_TOKEN_KEYS` or `AM_RAGFLOW_TENANT_SALT` is not,
because it could not reach any workspace's documents.

Without `RAGFLOW_API_KEY` the job warns `RAGFLOW_UNCONFIGURED` on stderr. Every expired memory
then stays for the next run and is counted as an index failure.

### Other ways to run it

- **Outside compose:** run `python -m agents_memory.memory.retention_job --by <actor>`. It
  connects over `AGENTS_MEMORY_MAINT_DSN`, or over the owner DSN `AGENTS_MEMORY_MIGRATE_DSN`
  when that is unset (see [the maintenance role](row-level-security.md#maintenance-role)).
- **One team:** run `am teams retention run <team-id> --yes`. Add `--dry-run` to preview the
  counts without deleting anything.
- **Over HTTP:** `POST /am/v1/teams/{team_id}/retention/runs` is a dry run by default. A real
  run sends `{"dry_run": false, "confirm_team_id": "<team-id>"}`.
- **From Python:** `retention.enforce_team_retention` is a dry run by default. It only counts
  and writes nothing.

## What a retention run deletes

- **Memories** older than the team's window are deleted. The index copy goes first, then the
  stored row, then the audit events.
- **Documents** are deleted only when the owner opted in with `--document-days`. Then team
  documents whose RAGFlow `create_time` is older than that window are deleted: the document
  first, then its audit event. The dataset itself always stays. Policies created before 0.1.3
  have no document window, so they keep their documents.
- **Annotations** (notes on documents) are deleted in three cases: with their document, by age
  (older than the memory window), and as orphans. An annotation is an orphan when a complete
  listing of the team dataset no longer contains its document. Annotations in other datasets
  are never swept as orphans.

### What the window does not reach

A run purges memories, opted-in documents and annotations only. An investigation holds its
findings, ruled-out lines, sources and their quotes in other tables, and no run reads them for
a team that is not archived. A debate a team published through agents_debate is such an
investigation: it stays, and is recalled in full, however long ago it was published. Those
rows go when the team is archived, in [Purge the data](#purge-the-data). Extending the window
to investigations is an open decision in
[`retention-window-skips-investigations`](../issues/2026-11-27-retention-window-skips-investigations.md).

The summary reports what matched (`memories`, `documents` and `annotations_purged`) next to
the deletion counters `purged`, `corpus_purged`, `index_failures` and `corpus_failures`.

A run works in small batches and commits each one. It is idempotent, so it is safe to rerun.
Teams with no policy are skipped, so the job is safe even before every team sets a window. The
`--as` user is recorded as the actor in the run's audit summary.

To check the whole mechanism end to end, run the `retention` scenario of the
[acceptance suite](acceptance.md): `bash scripts/acceptance/run.sh --only retention`.

## Team deletion and purge

Deleting a team takes two steps. An owner **archives** the team, which takes effect at once.
The **next retention run** then deletes the team's data. There is no hard delete and no
database trigger.

### Archive the team

An owner archives a team with `am teams delete <team-id>`, which asks for confirmation (scripts
pass `--yes`). Over HTTP it is `DELETE /am/v1/teams/{team_id}` with the body
`{"confirm_name": "<team name or id>"}`, which answers `204`. Both call
`team_lifecycle.archive_team`.

The owner confirms by typing the team's name (or its id) as `confirm_name`. Only surrounding
whitespace and Unicode normalization (NFC) are forgiven. In one transaction the archive:

1. stamps `teams.archived_at` and `archived_by`. From then on every team command answers
   `TeamNotFoundError` for this team, and it is gone from `am teams list` and from the
   members' team lists;
2. revokes every active team key (`revoked_reason = 'team_deleted'`) and every pending invite;
3. deletes every membership (the 0006 trigger writes one `membership_events` revoke row each);
4. sets the team policy to `retention_days = 1` and `document_retention_days = 1`.

If the archive is refused, nothing changes:

| Who asks | Result |
|---|---|
| a member who is not an owner | `OwnerRequiredError` |
| a non-member, or an unknown or already archived team | the closed `TeamNotFoundError` |
| an owner who types the wrong name | `ValidationError` (`field: confirm_name`) |

### Purge the data

An archived team no longer appears in `am admin teams list`, so a cron loop over that list skips
it. Run enforcement on the archived team's id explicitly. The id is in the archive result, or
you can look it up:

```sql
select tenant from agents_memory.teams where archived_at is not null
```

For an archived team both retention windows are zero, so everything goes, in this order:

1. memories, opted-in documents and annotations, as in a normal run;
2. every remaining row of the team in `claim_provenance`, `sources`, `findings`, `ruled_out`,
   `prompt_templates` and `document_annotations`, plus orphaned `claim_content`;
3. **both RAGFlow datasets** of the team (documents and the hidden memory dataset), but only
   when the run had `failures == 0` and a complete document listing. Each binding in
   `scope_datasets` is dropped once its dataset is gone. A failed dataset delete keeps the
   binding, so the next run retries it. A dataset that is already gone counts as deleted.

The `investigation_events` ledger survives by design: its payloads hold structure, not
content. The summary adds `archived`, `rows_purged` and `datasets_deleted`.

### Preview, then purge

Preview first. Either run
`am --profile local --as ops teams retention run <team-id> --dry-run --json`, or call the
library, which is a dry run by default and reports the counts it would delete without writing
anything:

```bash
.venv/bin/python - <<'PY'
from agents_memory.memory import db, retention
from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.ragflow_index import RagflowIndex
engine = db.create_engine(resolve_dsn(MIGRATE_DSN_ENV))  # owner DSN: "ops" is not a member
print(retention.enforce_team_retention(engine, RagflowIndex.from_env(bindings=MemoryRepo(engine)),
                                       team="<team-id>", actor="ops"))
PY
```

Then run the purge for real:

```bash
am --profile local --as ops --yes --json teams retention run <team-id>
```

In local mode this command connects with the maintenance role (`AGENTS_MEMORY_MAINT_DSN`), or
with the owner connection (`AGENTS_MEMORY_MIGRATE_DSN`) when that is not set. It needs one of
them because an archived team has no members left, and row-level security would otherwise
hide the team's data. `--as` only names who ran it in the audit record. In Docker Compose, run
it in the `retention` service, which already has the maintenance connection.
