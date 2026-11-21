# Fakes in tests hid a row-level-security breakage

**Date:** 2026-11-21 · **Where:** 0.3.0 release review ([changelog](../changelogs/2026-11-20-release-0.3.0.md))

## What happened

Migration 0019 turned on row-level security. Every task's tests passed, yet with 0019
applied every team workspace's RAGFlow lookup failed with `NOT_FOUND`. That broke document
tools, `list_workspaces`, the agent turn and dataset create/delete for teams. The calls in
`ragflow_index.py` passed no acting user, so the scope id was used as the user, and
`am_set_context` refuses that for `team_*` scopes.

The tests missed it because they used a fake index (`for_scope` stubs, for example
`test_rls_paths._DatasetIndex`). The fake never opened a Postgres connection, so the
policies never ran. The final review found it by calling the real index as `am_app` on a QA
database. Fixed in `0e4a3c7`, with
`test_rls_paths.py::test_team_index_view_runs_as_the_member_under_rls` added.

## Lesson

- When the database enforces access (RLS, grants, definer functions), at least one test per
  connection path must use the real component as the application role, not a fake.
- Seed test data as the owner and run the code under test as `am_app`, the pattern from
  P12-6, so the policy is actually in the path.
- A green unit suite after a security migration proves the fakes still agree with each
  other. It does not prove that the policy allows the real calls.
