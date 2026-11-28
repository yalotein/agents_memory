# Phase 12: Row-level security as defense in depth

**Release:** 0.3.0-rc3

**Goal:** Postgres enforces workspace isolation under the application role.
- Every tenant table has a policy keyed on the transaction-local `am.tenant` and `am.user`.
- Every connection path sets a checked context.
- Lookups made before a tenant is known go through definer functions.
- Rolling back the enable migration is the kill switch (SECU-10).

**Why this order:** This is the last code change, made over the final schema (0016 and 0017) and every connection path. The inert 0018 lands first so the call-site work can be tested before 0019 turns enforcement on. The rename and alias removal (Phase 13) come afterwards and are verified under RLS.

**Threat boundary** (stated the same way in the docs P12-8 writes). RLS catches a query with a missing or wrong `WHERE tenant`, a JOIN that crosses tenants, and a code path that sets a tenant context without a membership check. It does not protect against SQL injection or a compromised `am_app` process (any `am_app` session can call `set_config`), privacy inside a team (private annotations), or the RAGFlow corpus (isolated by per-workspace tenants from Phase 10). The primary controls stay `_read_filter`, `KeyResolver` membership on every request (P0-8) and the route-coverage gate.

**Depends on phases:**
- Phase 0: P0-7 created `app_routes_{auth,keys,agent,teams,invites}.py`. P0-8 created `auth/live_principal.py`, which resolves every `sk_am_` key through `KeyResolver` per request. P0-9 moved `respond_invite` to `team_invites.py` and made `remove_member` revoke team keys.
- Phase 1: P1-2 `AGENTS_MEMORY_REQUIRE_DB`. P1-3 `_server_test_support.py`. `run_memory_gates.sh` requires both QA DSNs.
- Phase 2: P2-1 `server_auth.KeyResolver` (`_lookup`, `_assert_membership` calling `teams.assert_membership`) and the `server_tools_*.py` registrars. P2-2 `repo_base._Base` (`_begin`, `_connect`, `bound`) and the mixins `repo_investigations`, `repo_reads`, `repo_redact`, `repo_documents`, `repo_memories`. P2-3 `cli/local.py`.
- Phase 3: 0012 `scope_datasets`; 0013 (`api_keys.revoked_reason`, `team_invites.expires_at`); the `migrations/rollback/` folder shipped as package data and asserted by `tests/test_migrate_packaging.py` (P3-2 edit); `move_projections.py` (P3-3); `team_lifecycle.py` (P3-6); `retention_documents.py` (P3-7, P3-8); `team_invites.list_invites_for_user`, whose rows carry `team_name` (P3-9).
- Phase 4: P4-2 catalog (`NOT_FOUND` -> 404, `INTERNAL_ERROR` -> 500); P4-7 `resolve_workspace_for` in `live_principal.py`; P4-11 `scripts/ci/memory_skill_selftest.py`.
- Phase 5: P5-1 `gateway_sessions` (0015) and the gateway's `am_app` DSN.
- Phase 6: P6-6 `retention_job.py` and the compose `retention` service; P6-7 `mcp_http.py`.
- Phase 8: P8-1 acceptance kit (`scripts/acceptance/stack.py` preflight, `AGENTS_MEMORY_MIGRATE_DSN` as the cleanup credential); P8-5 `idempotency.py`.
- Phase 10: 0016 `ragflow_tenants` and `ragflow_migration_items`; P10-5 `ragflow_tenants.py`, `ragflow_tenants_cli.py` and the compose `ragflow-tenants` service; P10-8 `gateway/tenant_tokens.py`; P10-9 and P10-10 `ragflow_migrate.py`, `ragflow_migrate_chats.py`.
- Phase 11: 0017 (`scope_datasets.workspace_id` generated column); P11-3 `workspace_datasets.py`; P11-4 `app_routes_datasets.py`.
- Owner decisions: 13 (lock and restart window for 0018/0019), 16 (owner DSN for maintenance, legacy-key re-mint), 18 (two acceptance passes per tag).

**Exit check:**
```bash
# 1) migrations
AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate --status | tail -2
#   [applied] 0018_rls_prepare.sql
#   [applied] 0019_rls_enable.sql
# 2) catalog and roles on the QA database
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "$NO_RLS_SQL"                      # accounts,auth_tokens,gateway_sessions,schema_migrations
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "$FORCE_RLS_SQL"                   # 0
psql "$AGENTS_MEMORY_DSN" -Atc "select rolbypassrls from pg_roles where rolname='am_app'"   # f
psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.memories"               # 0 (am_app, no context)
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) > 0 from agents_memory.memories"   # t (owner)
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "$LEGACY_KEYS_SQL"                 # 0
# 3) kill switch round trip
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f extensions/memory/migrations/rollback/0019_rls_enable.down.sql
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='agents_memory' and c.relrowsecurity"   # 0
AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate               # applied 0019_rls_enable.sql
# 4) tests, with 0019 applied
$PYTEST extensions/memory/test_migration_0017.py extensions/memory/test_rls_context.py \
  extensions/memory/test_rls_paths.py extensions/memory/test_rls_seed_helpers.py \
  extensions/memory/test_rls_isolation.py extensions/memory/test_rls_catalog.py \
  tests/test_rls_call_sites.py tests/test_rls_platform.py                  # 0 failed
$PYTEST -m "not e2e"; $PYTEST extensions/memory -m "not e2e"               # 0 failed, no DB skips
bash scripts/ci/run_memory_gates.sh; echo $?                               # 0 (includes the kill-switch rehearsal)
# 5) vendored tree untouched
git diff --stat v0.3.0-rc2 -- ragflow/ | tail -1                           # (empty)
# 6) acceptance under 0019, twice (owner decision 18)
scripts/acceptance/run.sh --fleet up --require all                         # 10/10 PASS, residue 0
scripts/acceptance/run.sh --fleet up --require all                         # 10/10 PASS, residue 0
# 7) v0.3.0-rc3 tagged by the owner after the gate block is filled in
```

**Conventions used below**
- `$PY` is `.venv/bin/python`. Commands run from the root of the execution worktree (Phases 0-11 landed). Never run them in `/Users/frankji/Projects/Yalotein/am-release`.
- `DBENV` is `AGENTS_MEMORY_TEST_QA_DSN=<qa app dsn> AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> AGENTS_MEMORY_REQUIRE_DB=1`. From P12-2 on, the DB fixtures need both DSNs; the root `conftest.py` already checks that the migrate DSN is the same loopback QA database.
- `PYTEST` is `env $DBENV $PY -m pytest -p no:cacheprovider -q`. DB tests run serially: `rls_conn` and `tests/test_rls_platform.py` take ACCESS EXCLUSIVE locks.
- Shell helpers for the QA database only (never production):
  ```bash
  rls_mode() { psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -Atc "DO \$\$DECLARE t text; BEGIN FOR t IN SELECT tablename FROM pg_tables WHERE schemaname='agents_memory' AND tablename NOT IN ('schema_migrations','gateway_sessions','accounts','auth_tokens') LOOP EXECUTE format('ALTER TABLE agents_memory.%I $1 ROW LEVEL SECURITY', t); END LOOP; END\$\$"; }   # rls_mode ENABLE | rls_mode DISABLE
  LEGACY_KEYS_SQL="select count(*) from agents_memory.api_keys where status='active' and tenant<>user_id and tenant !~ '^team_'"
  NO_RLS_SQL="select string_agg(c.relname, ',' order by c.relname) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='agents_memory' and c.relkind='r' and not c.relrowsecurity"
  FORCE_RLS_SQL="select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='agents_memory' and c.relforcerowsecurity"
  ```
- Local stack: the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing), RAGFlow native on :9380 with the admin server on 127.0.0.1:9381, the platform on :8009 and the gateway on :18081. Personas: A (owns team T), B (unrelated), C (member of T with a pinned team key). Live checks `source scripts/secrets.sh` first and record HTTP codes and counts only.
- A context refused by `am_set_context` surfaces as the catalog `NOT_FOUND` (404). On HTTP and MCP the live membership check (P0-8, P2-1) refuses first with 404 `WORKSPACE_NOT_AVAILABLE`, so tests through the platform assert that code; `NOT_FOUND` appears only where `rls.connect` is called directly. Any other policy violation is a code defect and surfaces as `INTERNAL_ERROR` (500), logged with SQLSTATE 42501.

## Tasks

### Task P12-1: Migration 0018 RLS prepare (inert), rollback, migrate --to, rls.py
**Findings:** none (SECU-10 closes in P12-7)   **Depends on:** P11-10, P10-2, P11-1

**Files:**
- Create: `extensions/memory/migrations/0018_rls_prepare.sql` (about 200 lines). It starts with `SET LOCAL lock_timeout = '5s'` and is idempotent (`CREATE OR REPLACE`, `IF NOT EXISTS`, `DROP POLICY IF EXISTS` + `CREATE POLICY`):
  1. `agents_memory.am_tenant()` and `am_user()`: `LANGUAGE sql STABLE`, `SELECT NULLIF(current_setting('am.tenant', true), '')` (and `am.user`).
  2. `am_is_member(p_tenant text, p_user text) RETURNS boolean` and `am_key_lookup(p_key_hash text) RETURNS TABLE(key_hash text, tenant text, user_id text, status text)`: `SECURITY DEFINER SET search_path = pg_catalog, pg_temp`, schema-qualified bodies, owned by `am_migrate` (the migration role), `REVOKE ALL ... FROM PUBLIC`, `GRANT EXECUTE ... TO am_app`.
  3. `am_set_context(p_tenant text, p_user text) RETURNS void`, invoker plpgsql, `REVOKE ... FROM PUBLIC`, `GRANT EXECUTE ... TO am_app`. The check runs only when RLS is active for the caller, so it arrives with 0019 and leaves with the kill switch:
     ```sql
     IF row_security_active('agents_memory.memories') AND p_tenant IS NOT NULL AND (
          (p_tenant ~ '^team_' AND NOT agents_memory.am_is_member(p_tenant, p_user))
       OR (p_tenant !~ '^team_' AND p_tenant IS DISTINCT FROM p_user)) THEN
       RAISE EXCEPTION 'no memory scope for this identity' USING ERRCODE = '42501';
     END IF;
     PERFORM set_config('am.tenant', coalesce(p_tenant, ''), true), set_config('am.user', coalesce(p_user, ''), true);
     ```
  4. `api_keys_shared_scope_check()`: the 0005 body with `NOT EXISTS (... memberships ...)` replaced by `NOT agents_memory.am_is_member(NEW.tenant, NEW.user_id)`. The message stays `shared-scope key rejected`.
  5. `ALTER TABLE agents_memory.claim_content ADD COLUMN IF NOT EXISTS tenant text` (no DEFAULT). Integrity guard: `RAISE EXCEPTION` if any `content_id` is referenced by more than one distinct tenant across `claim_provenance` and `memories`. Backfill (0019 repeats it):
     ```sql
     UPDATE agents_memory.claim_content c SET tenant = s.tenant
     FROM (SELECT content_id, tenant FROM agents_memory.claim_provenance WHERE content_id IS NOT NULL
           UNION SELECT content_id, tenant FROM agents_memory.memories WHERE content_id IS NOT NULL) s
     WHERE s.content_id = c.id AND c.tenant IS NULL;
     ```
  6. `CREATE INDEX IF NOT EXISTS team_invites_invitee_idx ON agents_memory.team_invites (invitee_sub)`.
  7. Column grants: `REVOKE UPDATE ON api_keys, team_invites, memberships FROM am_app`; `GRANT UPDATE (status, revoked_at, revoked_reason) ON api_keys`, `GRANT UPDATE (status, responded_at) ON team_invites`, `GRANT UPDATE (role) ON memberships`, all `TO am_app`.
  8. Policies, all `TO am_app`, created but not enabled. Every predicate wraps the helper as `(SELECT agents_memory.am_tenant())` / `(SELECT agents_memory.am_user())` so Postgres evaluates it once per statement:

     | Table | Policy | Command | USING | WITH CHECK |
     |---|---|---|---|---|
     | investigation_events, findings, ruled_out, sources, claim_provenance, claim_content, memories, document_annotations, prompt_templates, team_policies, membership_events (one `FOREACH` loop) | `am_tenant_rw` | ALL | `tenant = am_tenant()` | same |
     | memberships | `am_members_write` | ALL | `tenant = am_tenant()` | same |
     | memberships | `am_members_read` | SELECT | `user_id = am_user()` | - |
     | teams | `am_teams_write` | ALL | `tenant = am_tenant()` | same |
     | teams | `am_teams_read` | SELECT | `EXISTS (memberships m WHERE m.tenant = teams.tenant AND m.user_id = am_user()) OR EXISTS (team_invites i WHERE i.tenant = teams.tenant AND i.invitee_sub = am_user() AND i.status = 'pending')` | - |
     | team_invites | `am_invites_write` | ALL | `tenant = am_tenant()` | same |
     | team_invites | `am_invites_invitee_read` | SELECT | `invitee_sub = am_user()` | - |
     | team_invites | `am_invites_invitee_update` | UPDATE | `invitee_sub = am_user()` | `invitee_sub = am_user()` |
     | api_keys | `am_keys_rw` | ALL | `tenant = am_tenant() OR user_id = am_user() OR sub = am_user()` | same |
     | scope_datasets | `am_scope_datasets_rw` | ALL | `workspace_id = am_tenant()` (0017 generated column) | same |
     | ragflow_tenants, ragflow_migration_items | `am_scope_rw` | ALL | `scope_id = am_tenant()` | same |
     | schema_migrations, gateway_sessions, accounts, auth_tokens (0014) | exempt (`rls.RLS_EXEMPT_TABLES`; sign-in, session-token and link-token checks run before any workspace context exists) | | | |

     Permissive policies OR together per command, so reads see the write branch plus the read branch, and writes see only the write branch. `ragflow_tenants` keeps P10-2's missing DELETE grant for `am_app`.
- Create: `extensions/memory/migrations/rollback/0018_rls_prepare.down.sql`, in this order: `RAISE EXCEPTION 'disable RLS first (0019 down)'` if any `agents_memory` table has `relrowsecurity`; drop every `am_*` policy; restore the 0005 trigger body verbatim; drop `am_set_context`, `am_key_lookup`, `am_is_member`, `am_tenant`, `am_user`; `GRANT UPDATE ON api_keys, team_invites, memberships TO am_app`; drop `team_invites_invitee_idx`; `ALTER TABLE claim_content DROP COLUMN IF EXISTS tenant`; delete the `0018_rls_prepare.sql` row from `schema_migrations`. A header comment says: run only after the application is back on a pre-RLS build, with `psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f`.
- Create: `extensions/memory/rls.py` with only `RLS_EXEMPT_TABLES: frozenset[str] = frozenset({"schema_migrations", "gateway_sessions", "accounts", "auth_tokens"})` in this task.
- Modify: `extensions/memory/migrate.py`. Add `select_pending`; `apply_migrations(echo: bool = True, to: str | None = None)`; `main` parses `--to <filename>`.
- Modify: `extensions/memory/migrations/README.md`. Add the row `| [0018_rls_prepare.sql](0018_rls_prepare.sql) | RLS helpers, definer lookups, context gate, column grants, policies (not enabled); claim_content.tenant |` and its rollback note.
- Modify: `scripts/ci/provision_test_db.sql`. Add `GRANT am_app TO am_migrate;` (test provisioning only, see Deviations), so an owner session can `SET LOCAL ROLE am_app`.
- Modify (tests that UPDATE a column `am_app` loses): `extensions/memory/test_migration_0005.py` (the `UPDATE api_keys SET tenant` trigger test runs on a local owner connection, and a new assertion checks that `am_app` gets `permission denied`); `extensions/memory/test_migration_0006.py` (the `memberships SET created_by` update runs on a local owner connection); `extensions/memory/test_team_lifecycle.py` (the P3-6 `team_invites SET expires_at` update runs on a local owner connection). Local owner connections follow `test_migration_0009.py:51-67`.
- Test: `extensions/memory/test_migration_0017.py` (new), `tests/test_migrate_packaging.py` (append).

**Interfaces:**
- Consumes: `migrate._discover() -> list[Traversable]`, `_applied(conn) -> set[str]`; the 0005 trigger body; the 0012/0017 `scope_datasets` and 0016 `ragflow_*` tables.
- Produces:
  - SQL: `agents_memory.am_tenant() -> text`, `am_user() -> text`, `am_set_context(p_tenant text, p_user text) -> void` (SQLSTATE 42501 `no memory scope for this identity`), `am_key_lookup(p_key_hash text) -> TABLE(key_hash text, tenant text, user_id text, status text)`, `am_is_member(p_tenant text, p_user text) -> boolean`; column `claim_content.tenant`; the policy names in the table above.
  - `extensions.memory.rls.RLS_EXEMPT_TABLES`.
  - `migrate.select_pending(names: list[str], applied: set[str], to: str | None) -> list[str]`, which raises `ValueError("unknown migration: <name>")`.
  - CLI: `python -m extensions.memory.migrate --to <filename>` applies pending files up to and including `<filename>`. An unknown name prints `migrate: error: unknown migration: <name>` and exits 2.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_migration_0017.py (local migrate_engine/migrate_conn as in test_migration_0009.py)
MIGRATION = Path(__file__).parent / "migrations" / "0018_rls_prepare.sql"
DOWN = Path(__file__).parent / "migrations" / "rollback" / "0018_rls_prepare.down.sql"


def test_definer_functions_are_narrow(migrate_conn):
    rows = migrate_conn.execute(
        sa.text("""SELECT p.proname, p.prosecdef, pg_get_userbyid(p.proowner) AS owner, p.proconfig,
        has_function_privilege('am_app', p.oid, 'EXECUTE') AS app, has_function_privilege('public', p.oid, 'EXECUTE') AS pub
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'agents_memory' AND p.proname IN ('am_key_lookup', 'am_is_member')""")
    ).all()
    assert {r.proname for r in rows} == {"am_key_lookup", "am_is_member"}
    assert all(
        r.prosecdef
        and r.owner == "am_migrate"
        and r.proconfig == ["search_path=pg_catalog, pg_temp"]
        and r.app
        and not r.pub
        for r in rows
    )


def test_set_context_checks_only_under_rls(migrate_conn):
    team = f"team_{uuid.uuid4().hex}"
    migrate_conn.execute(sa.text("SET LOCAL ROLE am_app"))
    migrate_conn.execute(
        sa.text("SELECT agents_memory.am_set_context(:t, 'u1')"), {"t": team}
    )  # RLS off: inert
    migrate_conn.execute(
        sa.text(
            "RESET ROLE; ALTER TABLE agents_memory.memories ENABLE ROW LEVEL SECURITY; SET LOCAL ROLE am_app"
        )
    )
    for tenant, ok in [(team, False), ("u2", False), ("u1", True), (None, True)]:
        with migrate_conn.begin_nested() as sp:
            call = lambda: migrate_conn.execute(
                sa.text("SELECT agents_memory.am_set_context(:t, 'u1')"), {"t": tenant}
            )
            if ok:
                call()
            else:
                with pytest.raises(sa.exc.DBAPIError, match="no memory scope") as e:
                    call()
                assert e.value.orig.sqlstate == "42501"
            sp.rollback()


def test_column_grants(migrate_conn):
    priv = lambda t, c: migrate_conn.execute(
        sa.text("SELECT has_column_privilege('am_app', :t, :c, 'UPDATE')"),
        {"t": f"agents_memory.{t}", "c": c},
    ).scalar()
    assert (
        not priv("team_invites", "tenant")
        and not priv("api_keys", "tenant")
        and not priv("memberships", "tenant")
    )
    assert (
        priv("team_invites", "status")
        and priv("api_keys", "revoked_reason")
        and priv("memberships", "role")
    )


def test_every_non_exempt_table_has_an_am_app_policy_and_none_is_enabled(migrate_conn):
    tables = set(
        migrate_conn.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE schemaname='agents_memory'")
        ).scalars()
    )
    covered = set(
        migrate_conn.execute(
            sa.text(
                "SELECT tablename FROM pg_policies WHERE schemaname='agents_memory' AND 'am_app' = ANY(roles)"
            )
        ).scalars()
    )
    assert tables - RLS_EXEMPT_TABLES <= covered
    assert {
        "scope_datasets",
        "ragflow_tenants",
        "ragflow_migration_items",
        "claim_content",
    } <= covered
    assert (
        migrate_conn.execute(
            sa.text("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='agents_memory' AND c.relrowsecurity""")
        ).scalar()
        == 0
    )


def test_backfill_sets_claim_content_tenant(
    migrate_conn,
): ...  # NULL-tenant content referenced by a memory of "u_a" -> re-exec MIGRATION -> tenant == "u_a"
def test_shared_content_aborts_backfill(
    migrate_conn,
): ...  # one content_id referenced by tenants u_a and u_b -> re-exec raises
def test_shared_scope_trigger_uses_am_is_member(
    migrate_conn,
): ...  # prosrc contains 'am_is_member'; am_app mint for a non-member team -> 'shared-scope key rejected'
def test_reapply_is_noop(migrate_conn): ...  # exec MIGRATION twice, no error
def test_rollback_then_reapply(migrate_conn):
    # if a 0019_rls_enable.sql row exists, exec rollback/0019_rls_enable.down.sql first (all inside this rolled-back transaction)
    migrate_conn.exec_driver_sql(DOWN.read_text())
    assert (
        migrate_conn.execute(
            sa.text("SELECT to_regprocedure('agents_memory.am_key_lookup(text)')")
        ).scalar()
        is None
    )
    assert migrate_conn.execute(
        sa.text("SELECT has_column_privilege('am_app','agents_memory.api_keys','tenant','UPDATE')")
    ).scalar()
    migrate_conn.exec_driver_sql(MIGRATION.read_text())


# tests/test_migrate_packaging.py (append)
def test_select_pending_stops_at_target():
    names = ["0017_workspace_datasets.sql", "0018_rls_prepare.sql", "0019_rls_enable.sql"]
    assert select_pending(names, {"0017_workspace_datasets.sql"}, "0018_rls_prepare.sql") == [
        "0018_rls_prepare.sql"
    ]
    assert select_pending(names, set(), None) == names
    with pytest.raises(ValueError, match="unknown migration: 9999.sql"):
        select_pending(names, set(), "9999.sql")


def test_every_migration_from_0011_ships_a_rollback(
    built_wheel,
): ...  # rollback/<stem>.down.sql exists for every NNNN >= 0011
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_migration_0017.py tests/test_migrate_packaging.py`. Expected: `FileNotFoundError: ... 0018_rls_prepare.sql`, `ImportError: cannot import name 'select_pending'`, and the rollback-presence test naming `0018_rls_prepare.down.sql`.
- [x] **Step 3: Implement.** Write the two SQL files as listed. `select_pending` keeps discovery order, drops applied names and slices up to and including `to`; `apply_migrations` applies that slice in its existing single transaction; `main` maps `ValueError` to exit 2. Add the provisioning grant and move the three test UPDATEs to owner connections.
- [x] **Step 4: Run to verify it passes.** Re-provision the QA database (`psql "$SUPERUSER_DSN" ... -f scripts/ci/provision_test_db.sql`), then `AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate --to 0018_rls_prepare.sql` prints `applied 0018_rls_prepare.sql`. Run `$PYTEST extensions/memory/test_migration_0017.py tests/test_migrate_packaging.py extensions/memory/test_migration_0005.py extensions/memory/test_migration_0006.py extensions/memory/test_team_lifecycle.py`, then `$PYTEST extensions/memory -m "not e2e"` and `$PYTEST -m "not e2e"`. Expected: `0 failed`, no DB skips. `$PY -m extensions.memory.migrate --to 9999.sql; echo $?` prints the error line and `2`.
- [x] **Step 5: Live check.** With the 0.3.0-rc2 platform still running on :8009 against the QA database after `--to 0018_rls_prepare.sql`: A's `POST /am/v1/tools/recall_memory` returns the same rows as before; `POST /am/v1/keys/{key_id}/revoke` returns 200; an invite accept returns 200. `psql "$AGENTS_MEMORY_DSN" -Atc "select has_column_privilege('am_app','agents_memory.team_invites','tenant','UPDATE')"` prints `f`. This proves 0018 is inert for the previous build.
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0018_rls_prepare.sql extensions/memory/migrations/rollback/0018_rls_prepare.down.sql extensions/memory/migrations/README.md extensions/memory/rls.py extensions/memory/migrate.py scripts/ci/provision_test_db.sql extensions/memory/test_migration_0017.py extensions/memory/test_migration_0005.py extensions/memory/test_migration_0006.py extensions/memory/test_team_lifecycle.py tests/test_migrate_packaging.py && git commit -m "feat(rls): inert policies, context gate, definer lookups and column grants (0018) with rollback and migrate --to"`

### Task P12-2: Context helper, repo transactions and key lookups
**Findings:** none   **Depends on:** P12-1, P2-1, P2-2

**Files:**
- Modify: `extensions/memory/rls.py` (about 100 lines in total): `set_context`, `context`, `connect`, `_unchecked_context`.
- Modify: `extensions/memory/repo_base.py`. `_begin` and `_connect` take required keywords `tenant` and `user`. Engine mode opens through `rls.connect`; bound mode opens its savepoint and enters `rls.context` inside it, so the outer test transaction's context is restored afterwards.
- Modify the repo mixins, every opener passing `tenant=scope.tenant, user=scope.user_id`:
  - `extensions/memory/repo_investigations.py` (4 openers, originally `repo.py:641,676,728,827`). The `claim_content` INSERT in `record_claim_provenance` (originally `:859`) writes `tenant`.
  - `extensions/memory/repo_reads.py` (4 openers, originally `:1052,1202,1302,1327`).
  - `extensions/memory/repo_redact.py` (1 opener, originally `:1419`).
  - `extensions/memory/repo_memories.py` (4 openers, originally `:1618,1765,1828,1985`). The `claim_content` INSERT in `record_memory` (originally `:1636`) writes `tenant`.
  - `extensions/memory/repo_documents.py` (the P3-2/P11-1 binding reads).
- Modify: `extensions/memory/server_auth.py`. `KeyResolver._lookup` runs `SELECT * FROM agents_memory.am_key_lookup(:key_hash)` under `self._repo._connect(tenant=None, user=None)`. `_assert_membership` opens `_connect(tenant=None, user=identity.user)` and keeps calling `teams.assert_membership`.
- Modify: `extensions/memory/teams.py`. `assert_membership` runs `SELECT agents_memory.am_is_member(:team, :user_id)`; its closed `NOT_FOUND` stays byte-identical.
- Modify: `extensions/memory/server_tools_investigations.py`, `server_tools_memory.py`, `server_tools_documents.py`, `server_tools_annotations.py`, `server_tools_workspaces.py`. Every `deps.repo._begin()`/`_connect()` (originally `server.py:1457-1724`, 9 sites) passes `tenant=ident.tenant, user=ident.user` of the selected identity (see Deviations).
- Modify: `extensions/memory/_repo_test_support.py`. Add `_OWNER_URL` from `AGENTS_MEMORY_MIGRATE_DSN`; `requires_db` skips unless both URLs are set and names both variables in its reason; add `as_owner` and `set_rls_tables`.
- Modify: `extensions/memory/conftest.py`. Add `owner_engine` (module scope, `connect_args` as today). `conn` becomes an owner-engine transaction followed by `SET LOCAL ROLE am_app`, rolled back at teardown. Add `rls_conn`: the same, plus `set_rls_tables(conn, enabled=True)` before the role switch.
- Test: `extensions/memory/test_rls_context.py` (new).

**Interfaces:**
- Consumes: 0018 SQL functions; `MemoryError`, `MemoryErrorCode.NOT_FOUND`; `repo_models.Scope(tenant, user_id, ...)`; `server_auth.Identity(tenant, user)`.
- Produces:
```python
# extensions/memory/rls.py
def set_context(conn: sa.Connection, *, tenant: str | None, user: str | None) -> None
    # SELECT agents_memory.am_set_context(:t, :u); DBAPIError with sqlstate 42501 -> MemoryError(code=NOT_FOUND)
@contextmanager
def context(conn: sa.Connection, *, tenant: str | None, user: str | None) -> Iterator[sa.Connection]
    # saves am_tenant()/am_user(), sets, restores only on normal exit (a failed statement keeps its own error)
@contextmanager
def connect(bind: sa.Engine | sa.Connection, *, tenant: str | None, user: str | None) -> Iterator[sa.Connection]
    # Engine: engine.connect() + set_context; Connection: begin_nested() + context
def _unchecked_context(conn: sa.Connection, *, tenant: str, user: str) -> None
    # raw set_config pair; allowlisted to teams.py and team_invites.py (P12-4 guard)
# extensions/memory/repo_base.py
def _begin(self, *, tenant: str | None, user: str | None) -> ContextManager[sa.Connection]
def _connect(self, *, tenant: str | None, user: str | None) -> ContextManager[sa.Connection]
# extensions/memory/_repo_test_support.py
@contextmanager
def as_owner(conn: sa.Connection) -> Iterator[sa.Connection]   # RESET ROLE ... SET LOCAL ROLE am_app
def set_rls_tables(conn: sa.Connection, *, enabled: bool) -> list[str]   # ENABLE/DISABLE every non-exempt table; returns names
```
  A context lives for one transaction. After `conn.commit()` the next statement runs with no context and fails closed.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_rls_context.py
@pytest.fixture
def app_engine_single():  # one pooled backend, so a leaked GUC would be visible
    eng = sa.create_engine(_support._APP_URL, pool_size=1, max_overflow=0)
    yield eng
    eng.dispose()


def test_context_is_transaction_local(app_engine_single):
    with rls.connect(app_engine_single, tenant="t_a", user="t_a") as c:
        assert tuple(
            c.execute(sa.text("SELECT agents_memory.am_tenant(), agents_memory.am_user()")).one()
        ) == ("t_a", "t_a")
    with app_engine_single.connect() as c:
        assert c.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() is None


def test_context_cleared_after_commit(app_engine_single):
    with rls.connect(app_engine_single, tenant="t_a", user="t_a") as c:
        c.commit()
        assert c.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() is None


def test_context_restore_does_not_mask_errors(rls_conn):
    with pytest.raises(sa.exc.ProgrammingError, match="row-level security"):
        with rls.context(rls_conn, tenant="t_x", user="t_x"):
            with rls_conn.begin_nested():
                rls_conn.execute(
                    sa.text(
                        "INSERT INTO agents_memory.teams (tenant, display_name, created_by) VALUES ('team_other', 'x', 't_x')"
                    )
                )


def test_repo_round_trip_and_claim_content_tenant(rls_conn):
    repo = MemoryRepo.bound(rls_conn)
    u = f"u_{uuid.uuid4().hex[:8]}"
    s = Scope(tenant=u, user_id=u, namespace="default", thread_id="th")
    mid = repo.record_memory(s, "rls note")["memory_id"]
    assert [m["content"] for m in repo.recall_memories(s)] == ["rls note"]
    o = f"u_{uuid.uuid4().hex[:8]}"
    assert (
        repo.recall_memories(Scope(tenant=o, user_id=o, namespace="default", thread_id="th")) == []
    )
    with as_owner(rls_conn):
        assert (
            rls_conn.execute(
                sa.text("""SELECT c.tenant FROM agents_memory.claim_content c
            JOIN agents_memory.memories m ON m.content_id = c.id WHERE m.id = :i"""),
                {"i": mid},
            ).scalar()
            == u
        )


def test_key_resolver_works_before_tenant_known(
    rls_conn,
): ...  # mint a personal key under rls.context(u, u); KeyResolver(repo).resolve(key) == Identity(u, u)
def test_removed_member_team_key_not_found(
    rls_conn,
): ...  # as_owner: team, membership, team key, then DELETE the membership row (no revoke); resolve -> MemoryError NOT_FOUND
def test_set_context_maps_42501_to_not_found(rls_conn):
    with pytest.raises(MemoryError) as e:
        rls.set_context(rls_conn, tenant="team_" + uuid.uuid4().hex, user="u_x")
    assert e.value.code == MemoryErrorCode.NOT_FOUND


def test_repo_openers_require_context():
    for name in ("_begin", "_connect"):
        params = inspect.signature(getattr(MemoryRepo, name)).parameters
        assert (
            params["tenant"].default is inspect.Parameter.empty
            and params["user"].default is inspect.Parameter.empty
        )
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_rls_context.py`. Expected: `AttributeError: module 'extensions.memory.rls' has no attribute 'connect'`, then (after the helper exists) `KeyError: 'tenant'` from the signature test and `new row violates row-level security policy` from the round trip.
- [x] **Step 3: Implement** as listed. `git grep -nE "\._(begin|connect)\(\)" -- extensions scripts` must print nothing afterwards.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_rls_context.py extensions/memory/test_repo_*.py extensions/memory/test_server*.py extensions/memory/test_teams*.py extensions/memory/test_migration_0017.py`, then `$PYTEST extensions/memory -m "not e2e"` and `$PYTEST -m "not e2e"`. Expected: `0 failed`, no DB skips. `.venv/bin/ruff check extensions/memory` is clean and `wc -l extensions/memory/rls.py extensions/memory/repo_*.py extensions/memory/server_*.py` shows every file at 500 lines or fewer.
- [x] **Step 5: Live check.** Restart the platform on this branch (0018 applied, RLS not enabled). `curl -s -X POST http://127.0.0.1:8009/am/v1/tools/remember -H "Authorization: Bearer <personal-key A>" -H 'content-type: application/json' -d '{"content":"rls live","thread_id":"rls-live"}'` returns a `memory_id`. `psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select tenant is not null from agents_memory.claim_content order by created_at desc limit 1"` prints `t`.
- [x] **Step 6: Commit.** `git add extensions/memory/rls.py extensions/memory/repo_base.py extensions/memory/repo_investigations.py extensions/memory/repo_reads.py extensions/memory/repo_redact.py extensions/memory/repo_memories.py extensions/memory/repo_documents.py extensions/memory/server_auth.py extensions/memory/server_tools_*.py extensions/memory/teams.py extensions/memory/_repo_test_support.py extensions/memory/conftest.py extensions/memory/test_rls_context.py && git commit -m "feat(rls): checked transaction-local context in MemoryRepo; key and membership lookups via definer functions"`

### Task P12-3: Memory package connection paths
**Findings:** none   **Depends on:** P12-2, P8-5, P10-5, P11-3

**Files:**
- Modify: `extensions/memory/teams.py`. `create_team` calls `rls._unchecked_context(conn, tenant=team, user=created_by)` right after it generates `team_<uuid4>` and before the INSERT. The `list_teams` docstring says it is used only over the owner DSN (`teams list --local`).
- Modify: `extensions/memory/team_invites.py`. `respond_invite` calls `rls._unchecked_context(conn, tenant=row.tenant, user=responder_sub)` after the invitee-guarded `UPDATE ... RETURNING tenant, role, invited_by`; the column grants keep `tenant` immutable for `am_app`.
- Modify: `extensions/memory/retention.py`. `_batch_scope(bind, *, tenant: str, user: str)` opens through `rls.connect`; the policy read opens `rls.connect(bind, tenant=team, user=actor)`. The comment above the orphan sweep (originally `:108`) says `claim_content` is tenanted.
- Modify: `extensions/memory/retention_documents.py`. The document sweep and `purge_archived_team` open `rls.connect(bind, tenant=team, user=actor)`.
- Modify: `extensions/memory/workspace_datasets.py`. Every engine use opens `rls.connect(engine, tenant=workspace_id, user=actor)`.
- Modify: `extensions/memory/ragflow_tenants.py`. Request-time status and token reads open `rls.connect(engine, tenant=scope_id, user=user)` with the caller's user; lifecycle writes run in the creating transaction's context. The reconciler moves to the owner DSN in P12-5.
- Covered without edits (each takes the caller's connection and opens none, which P12-4's scan proves): `team_lifecycle.py`, `annotations.py`, `prompt_templates.py`, `scope_datasets.py`, `keymint.py`, `idempotency.py`, and the `server_tools_*.py` registrars already done in P12-2. A failing case below is fixed in its module in this commit.
- Test: `extensions/memory/test_rls_paths.py` (new). Every test uses `rls_conn`, and seeds go through `as_owner` or the existing seed helpers wrapped in `as_owner`.

**Interfaces:**
- Consumes: `rls.connect`, `rls.context`, `rls._unchecked_context` (P12-2); `teams.create_team`, `team_invites.respond_invite/list_invites_for_user`, `team_lifecycle.leave_team/transfer_ownership/archive_team`, `retention.enforce_team_retention(bind, index, *, team, actor, dry_run=True)`, `workspace_datasets` (P11-3), `idempotency` (P8-5), `_ragflow_test_fake.FakeHttpClient` (P3-1).
- Produces: `retention._batch_scope(bind: sa.Engine | sa.Connection, *, tenant: str, user: str) -> ContextManager[sa.Connection]`. Public signatures are otherwise unchanged.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_rls_paths.py
def test_create_team_and_owner_membership_under_rls(rls_conn):
    team = teams.create_team(rls_conn, display_name="RLS Team", created_by="u_o")["tenant"]
    with rls.context(rls_conn, tenant=team, user="u_o"):
        assert (
            rls_conn.execute(
                sa.text(
                    "SELECT role FROM agents_memory.memberships WHERE tenant=:t AND user_id='u_o'"
                ),
                {"t": team},
            ).scalar()
            == "owner"
        )


def test_accept_invite_under_user_only_context(rls_conn):
    team, inv = _seed_team_with_invite(rls_conn, owner="u_o", invitee="u_b")  # via as_owner
    with rls.context(rls_conn, tenant="u_b", user="u_b"):
        rows = team_invites.list_invites_for_user(rls_conn, user_id="u_b")
        assert [(r["team_id"], r["team_name"]) for r in rows] == [(team, "Invite Team")]
        team_invites.respond_invite(rls_conn, invite_id=inv, responder_sub="u_b", accept=True)
    with as_owner(rls_conn):
        assert (
            rls_conn.execute(
                sa.text(
                    "SELECT count(*) FROM agents_memory.membership_events WHERE tenant=:t AND user_id='u_b'"
                ),
                {"t": team},
            ).scalar()
            == 1
        )


def test_invitee_cannot_rewrite_invite_tenant(rls_conn):
    team, inv = _seed_team_with_invite(rls_conn, owner="u_o", invitee="u_b")
    other = teams.create_team(rls_conn, display_name="Other", created_by="u_x")["tenant"]
    with (
        rls.context(rls_conn, tenant="u_b", user="u_b"),
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
    ):
        with rls_conn.begin_nested():
            rls_conn.execute(
                sa.text("UPDATE agents_memory.team_invites SET tenant=:o WHERE id=:i"),
                {"o": other, "i": inv},
            )


def test_retention_run_under_rls_touches_only_its_team(
    rls_conn,
): ...  # owner actor, dry_run=False: memories == 1 for T, the other team's expired memory survives
def test_retention_non_member_actor_not_found(rls_conn): ...  # actor "u_x" -> MemoryError NOT_FOUND
def test_leave_transfer_archive_under_team_context(
    rls_conn,
): ...  # leave_team keys_revoked == 1; transfer_ownership owner flips; archive revokes team keys
def test_annotations_and_prompts_under_rls(
    rls_conn,
): ...  # create/list/delete under personal context; list under a foreign context == []
def test_key_mint_and_revoke_under_rls(
    rls_conn,
): ...  # keymint.mint_key personal + pinned team key for a member; revoke_key sets revoked_reason 'user'
def test_dataset_lifecycle_under_rls(
    rls_conn,
): ...  # workspace_datasets create/rename with the recording fake; scope_datasets row visible only under its workspace
def test_ragflow_tenant_status_scoped(
    rls_conn,
): ...  # an active ragflow_tenants row for T is readable under (T, member) and invisible under (B, B)
def test_idempotent_replay_under_rls(
    rls_conn,
): ...  # same Idempotency-Key + body -> same id; another tenant reusing the key is not CONFLICT
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_rls_paths.py`. Expected: `new row violates row-level security policy for table "teams"` on create, the same for `memberships` on accept, and `memories == 0` with an empty context in the retention test.
- [x] **Step 3: Implement** the edits listed under Files.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_rls_paths.py extensions/memory/test_teams*.py extensions/memory/test_team_lifecycle.py extensions/memory/test_retention*.py extensions/memory/test_workspace_datasets.py extensions/memory/test_ragflow_tenants.py extensions/memory/test_idempotency_conflict.py extensions/memory/test_server*.py`, then `$PYTEST extensions/memory -m "not e2e"`. Expected: `0 failed`, no DB skips.
- [x] **Step 5: Live check.** On the local stack (RLS still off), MCP `list_workspaces` with A's key lists T with `ragflow_status` and `datasets[]`; `list_documents` for T returns RAGFlow documents; `am teams retention run <T> --dry-run --json` returns a summary with `failures` empty. With RAGFlow stopped, `list_documents` returns the `degraded` envelope and `recall_memory` still works.
- [x] **Step 6: Commit.** `git add extensions/memory/teams.py extensions/memory/team_invites.py extensions/memory/retention.py extensions/memory/retention_documents.py extensions/memory/workspace_datasets.py extensions/memory/ragflow_tenants.py extensions/memory/test_rls_paths.py && git commit -m "feat(rls): set tenant context on every memory-package connection path"`

### Task P12-4: Platform, CLI and gateway connection paths
**Findings:** none   **Depends on:** P12-3, P0-8, P6-7, P10-8, P11-4

**Files:**
- Modify: `extensions/custom_services/langchain_agent/app_routes_agent.py`, `app_routes_auth.py`, `app_routes_invites.py`, `app_routes_keys.py`, `app_routes_teams.py`, `app_routes_datasets.py`. Every `engine().connect()`/`.begin()` becomes `rls.connect(engine(), tenant=..., user=principal.user_id)`:
  - personal routes use `tenant=principal.tenant_id`;
  - team routes use the path `team_id`/`workspace_id`, which the checked context gates;
  - `/ready` uses `tenant=None, user=None`.
  A route that commits mid-connection runs no statement after the commit.
- Modify: `extensions/custom_services/langchain_agent/auth/live_principal.py`. `resolve_workspace_for` opens its membership check through `rls.connect(engine, tenant=None, user=identity.user)` and `teams.assert_membership`.
- Modify: `extensions/custom_services/langchain_agent/gateway/tenant_tokens.py`. The per-request reads of `ragflow_tenants` and `scope_datasets` open `rls.connect(engine, tenant=workspace_id, user=account_id)`, so a non-member account is refused by the database as well as by the platform lookup.
- Modify: `extensions/memory/cli/local.py`. `_local_store(*, tenant: str | None, user: str | None)` at every call site; `--profile local teams list` uses `_owner_store()` over `AGENTS_MEMORY_MIGRATE_DSN`, and a missing DSN raises the existing `resolve_dsn` error naming that variable.
- Covered without edits: `a2a_web.py` and `mcp_http.py` reach the database only through `require_live_principal` and the tools; `tests/test_rls_platform.py` pins both.
- Test: `tests/test_rls_call_sites.py` (new), `tests/test_rls_platform.py` (new).

**Interfaces:**
- Consumes: `rls.connect` (P12-2); `live_principal.require_live_principal(request) -> Identity`, `require_personal_identity`, `resolve_workspace_for(identity, workspace_id)`; P4-2 `render_error` (NOT_FOUND -> 404); `_repo_test_support.set_rls_tables` and `as_owner`.
- Produces: `cli.local._local_store(*, tenant: str | None, user: str | None) -> MemoryRepo`, `cli.local._owner_store() -> sa.Engine`. No route, schema or CLI output change.

- [x] **Step 1: Write the failing test**
```python
# tests/test_rls_call_sites.py (no DB)
OPENERS = re.compile(r"(\w*eng\w*(\(\))?|engine_factory\(\)|\bbind)\.(connect|begin)\(")
ALLOW = {  # owner DSN (P12-5), the exempt gateway_sessions table, or the helpers themselves
    "extensions/memory/rls.py",
    "extensions/memory/repo_base.py",
    "extensions/memory/migrate.py",
    "extensions/memory/retention_job.py",
    "extensions/memory/move_projections.py",
    "extensions/memory/ragflow_tenants_cli.py",
    "extensions/memory/ragflow_migrate.py",
    "extensions/memory/ragflow_migrate_chats.py",
    "extensions/custom_services/langchain_agent/gateway/sessions.py",
}


def _src_files():
    for p in Path("extensions").rglob("*.py"):
        if (
            p.name.startswith("test_")
            or p.name == "conftest.py"
            or p.name.endswith("_test_support.py")
            or p.name == "_ragflow_test_fake.py"
        ):
            continue  # no "ragflow" substring filter: ragflow_*.py modules are scanned
        yield p.as_posix(), p.read_text().splitlines()


def test_no_raw_connections_outside_rls():
    hits = [
        f"{s}:{i}"
        for s, lines in _src_files()
        if s not in ALLOW
        for i, line in enumerate(lines, 1)
        if OPENERS.search(line)
    ]
    assert hits == []


def test_unchecked_context_and_raw_guc_are_confined():
    files = dict(_src_files())
    assert {s for s, ls in files.items() if any("_unchecked_context(" in l for l in ls)} <= {
        "extensions/memory/rls.py",
        "extensions/memory/teams.py",
        "extensions/memory/team_invites.py",
    }
    assert [
        s
        for s, ls in files.items()
        if s != "extensions/memory/rls.py"
        and any(re.search(r"set_config\('am\.(tenant|user)'", l) for l in ls)
    ] == []


# tests/test_rls_platform.py (real QA Postgres; RLS switched on for the module, committed seeds via the owner engine)
@pytest.fixture(scope="module")
def rls_on(
    owner_engine,
):  # before 0019 it switches RLS on for the module; after 0019 it changes nothing
    with owner_engine.begin() as c:
        already = c.execute(
            sa.text(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'agents_memory.memories'::regclass"
            )
        ).scalar()
        if not already:
            set_rls_tables(c, enabled=True)
    yield
    if not already:
        with owner_engine.begin() as c:
            set_rls_tables(c, enabled=False)


def test_personal_remember_and_recall(
    rls_on, platform_client, key_a
): ...  # remember 200; recall_memory returns it; key_b on the same thread -> []
def test_owner_team_routes(
    rls_on, platform_client, key_a, team_t
): ...  # GET members 200, PUT retention 200, POST invites 201, GET datasets 200 with the default row
def test_non_member_path_team_404(
    rls_on, platform_client, key_b, team_t
): ...  # GET /am/v1/teams/{T}/members -> 404 WORKSPACE_NOT_AVAILABLE (app check first)
def test_removed_member_pinned_key_404(
    rls_on, platform_client, key_c_pinned, team_t
): ...  # owner deletes C's membership row directly; /am/v1/agent/messages -> 404 WORKSPACE_NOT_AVAILABLE; /am/v1/mcp tools/call -> WORKSPACE_NOT_AVAILABLE
def test_cli_teams_list_local_uses_owner(
    rls_on, two_teams
): ...  # `am --profile local --json teams list` lists both seeded teams
def test_gateway_tenant_read_refuses_non_member(
    rls_on, team_t
): ...  # tenant_tokens read for (T, member) returns the status; for (T, "u_x") raises NOT_FOUND
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST tests/test_rls_call_sites.py tests/test_rls_platform.py`. Expected: the scan lists the hits in `app_routes_*.py`, `auth/live_principal.py`, `gateway/tenant_tokens.py` and `cli/local.py`; the platform tests get 500 `INTERNAL_ERROR` or empty lists under `rls_on`.
- [x] **Step 3: Implement** the mechanical replacement listed under Files.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST tests/test_rls_call_sites.py tests/test_rls_platform.py extensions/custom_services/langchain_agent tests/test_api_v1.py tests/test_auth_app.py tests/test_web_gateway_identity.py tests/test_gateway_native.py extensions/memory/test_cli_admin.py extensions/memory/test_cli_data.py`, then `$PYTEST -m "not e2e"`. Expected: `0 failed`, no DB skips. Then `psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "$NO_RLS_SQL"` still lists every table (the module fixture restored the state).
- [x] **Step 5: Live check.** Run `rls_mode ENABLE` on the QA database and restart the platform and gateway. `curl -s http://127.0.0.1:8009/am/v1/teams -H "Authorization: Bearer <personal-key A>"` lists T; `.venv/bin/am --profile local --json teams list` lists every team; signing in to the gateway on :18081 as A and opening T's dataset lists its documents; `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8009/am/v1/teams/<T>/members -H "Authorization: Bearer <personal-key B>"` prints `404`. Then `rls_mode DISABLE`.
- [x] **Step 6: Commit.** `git add extensions/custom_services/langchain_agent/app_routes_*.py extensions/custom_services/langchain_agent/auth/live_principal.py extensions/custom_services/langchain_agent/gateway/tenant_tokens.py extensions/memory/cli/local.py tests/test_rls_call_sites.py tests/test_rls_platform.py && git commit -m "feat(rls): platform routes, gateway tenant reads and local CLI open connections through checked rls.connect"`

### Task P12-5: Maintenance jobs on the owner DSN
**Findings:** none   **Depends on:** P12-2, P3-3, P4-11, P6-6, P10-5, P10-9, P10-10

**Files:**
- Modify: `extensions/memory/retention_job.py`, `move_projections.py`, `ragflow_tenants_cli.py` (CLI and reconciler), `ragflow_migrate.py`, `ragflow_migrate_chats.py`. Each builds its engine in one module-level `_engine() -> sa.Engine` from `db.create_engine(resolve_dsn(MIGRATE_DSN_ENV))`. `_batch_scope` keeps calling `rls.set_context`; for the owner, `am_set_context` skips its check because RLS is not active for owners.
- Modify: `docker-compose.platform.yml`. The `retention` and `ragflow-tenants` services replace `AGENTS_MEMORY_DSN` with `AGENTS_MEMORY_MIGRATE_DSN: postgresql://am_migrate:${AM_MIGRATE_PASSWORD}@postgres:5432/agents_memory`, as the `migrate` service already does.
- Modify: `scripts/ci/memory_skill_selftest.py`. The selftest mint and cleanup (originally `memory_client.py:546-557,593-631`) open the owner DSN; the selftest's MCP calls stay on the platform.
- Modify: `scripts/acceptance/kit.py`. The Skill child-process env allowlist adds `AGENTS_MEMORY_MIGRATE_DSN` (see Deviations).
- Test: `extensions/memory/test_retention_job.py` (append), `tests/test_compose_env.py` (append).

**Interfaces:**
- Consumes: `_dsn.MIGRATE_DSN_ENV`, `_dsn.resolve_dsn`, `db.create_engine`; `retention_job.enforce_all(bind, index, *, actor) -> dict` (P6-6).
- Produces: `_engine() -> sa.Engine` in each of the five modules. A missing DSN raises the existing `RuntimeError` naming `AGENTS_MEMORY_MIGRATE_DSN`. CLI flags and JSON output are unchanged.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_retention_job.py (append)
MAINT = [
    "retention_job",
    "move_projections",
    "ragflow_tenants_cli",
    "ragflow_migrate",
    "ragflow_migrate_chats",
]


@requires_db
@pytest.mark.parametrize("name", MAINT)
def test_maintenance_engine_is_the_owner(name):
    eng = importlib.import_module(f"extensions.memory.{name}")._engine()
    try:
        with eng.connect() as c:
            assert c.execute(sa.text("SELECT current_user")).scalar() == "am_migrate"
    finally:
        eng.dispose()


def test_enforce_all_over_app_role_fails_closed(rls_conn):
    _seed_policy_team(rls_conn, days=30)  # via as_owner
    assert enforce_all(rls_conn, None, actor="ops-retention")["teams"] == []


def test_enforce_all_over_owner_covers_policy_teams(
    owner_conn_with_rls,
):  # owner transaction with RLS enabled inside it
    a = _seed_policy_team(owner_conn_with_rls, days=30)
    b = _seed_policy_team(owner_conn_with_rls, days=30)
    assert {a, b} <= {
        s["team"] for s in enforce_all(owner_conn_with_rls, None, actor="ops-retention")["teams"]
    }


# tests/test_compose_env.py (append)
def test_maintenance_services_use_the_owner_dsn():
    svc = yaml.safe_load(Path("docker-compose.platform.yml").read_text())["services"]
    for name in ("retention", "ragflow-tenants"):
        env = svc[name]["environment"]
        assert (
            env["AGENTS_MEMORY_MIGRATE_DSN"].startswith("postgresql://am_migrate:")
            and "AGENTS_MEMORY_DSN" not in env
        )
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_retention_job.py tests/test_compose_env.py -k "owner or fails_closed or maintenance"`. Expected: `AssertionError: 'am_app' == 'am_migrate'` (or `AttributeError: _engine`) per module, and `KeyError: 'AGENTS_MEMORY_MIGRATE_DSN'` for both services.
- [x] **Step 3: Implement** the swap listed under Files. `owner_conn_with_rls` is a local fixture: an `owner_engine` transaction, `set_rls_tables(conn, enabled=True)`, rolled back.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_retention_job.py extensions/memory/test_move_projections.py extensions/memory/test_ragflow_tenants.py extensions/memory/test_ragflow_migrate.py extensions/memory/test_ragflow_migrate_chats.py tests/test_compose_env.py tests/test_memory_skill_selftest.py`. Expected: `0 failed`. `docker compose --env-file secrets.env.example -f docker-compose.platform.yml config --quiet` reports only the known `AM_*_PASSWORD` init errors.
- [x] **Step 5: Live check.** With `rls_mode ENABLE` on the QA database: `$PY -m extensions.memory.retention_job --by ops-retention; echo $?` prints JSON with `"failed": []`, then `0`; `$PY -m extensions.memory.move_projections --json` reports `failures: 0`; `$PY -m extensions.memory.ragflow_tenants_cli status --json` reports the same counts as with RLS off; `$PY scripts/ci/memory_skill_selftest.py` exits 0 and leaves no `selftest` rows (`psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from agents_memory.api_keys where tenant like 'selftest%'"` prints `0`). Then `rls_mode DISABLE`.
- [x] **Step 6: Commit.** `git add extensions/memory/retention_job.py extensions/memory/move_projections.py extensions/memory/ragflow_tenants_cli.py extensions/memory/ragflow_migrate.py extensions/memory/ragflow_migrate_chats.py docker-compose.platform.yml scripts/ci/memory_skill_selftest.py scripts/acceptance/kit.py extensions/memory/test_retention_job.py tests/test_compose_env.py && git commit -m "feat(rls): run cross-tenant maintenance over the owner DSN (decision 16)"`

### Task P12-6: Test seeding under RLS
**Findings:** none   **Depends on:** P12-2, P12-5

**Files:**
- Modify: `extensions/memory/_repo_test_support.py`. `_insert_memory_at`, `_insert_finding_at` and every other writer wrap their SQL in `as_owner(conn)`.
- Modify: `extensions/memory/_server_test_support.py`. `_seed_team`, `_seed_membership`, `_seed_team_key` and `_remove_membership` wrap their writes in `as_owner(conn)`.
- Modify: `extensions/memory/_retention_test_support.py`. `_seed_team` and `_seed_policy` likewise.
- Modify: `extensions/memory/conftest.py`. Fixtures that commit seeds or clean up (the platform and CLI fixtures that use an engine directly) use `owner_engine`.
- Modify: every test file listed by `git grep -lE "(INSERT INTO|UPDATE|DELETE FROM) agents_memory\." -- 'extensions/**/test_*.py' 'tests/**/*.py'` whose raw write crosses tenants or seeds another tenant's rows: rolled-back writes move into `as_owner` or a seed helper, committed ones onto `owner_engine`. A touched file over 500 lines is split by topic in this commit, proven by identical collected node ids.
- Test: `extensions/memory/test_rls_seed_helpers.py` (new).

**Interfaces:**
- Consumes: `as_owner`, `set_rls_tables`, `owner_engine`, `rls_conn` (P12-2).
- Produces: unchanged helper signatures; each helper works under both `conn` and `rls_conn`.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_rls_seed_helpers.py
def test_server_seed_helpers_work_under_rls(rls_conn):
    team = f"team_{uuid.uuid4().hex}"
    _server_support._seed_team(rls_conn, team)
    _server_support._seed_membership(rls_conn, team, "u_o", role="owner")
    key = _server_support._seed_team_key(rls_conn, team, "u_o")
    with rls.context(rls_conn, tenant=team, user="u_o"):
        assert (
            rls_conn.execute(
                sa.text("SELECT count(*) FROM agents_memory.api_keys WHERE tenant=:t"), {"t": team}
            ).scalar()
            == 1
        )
    assert key.startswith("sk_am_")


def test_repo_seed_helpers_work_under_rls(rls_conn):
    u = f"u_{uuid.uuid4().hex[:8]}"
    mid = _repo_support._insert_memory_at(
        rls_conn, Scope(tenant=u, user_id=u, namespace="default", thread_id="th"), "x", days_ago=3
    )
    with rls.context(rls_conn, tenant=u, user=u):
        assert (
            rls_conn.execute(
                sa.text("SELECT count(*) FROM agents_memory.memories WHERE id=:i"), {"i": mid}
            ).scalar()
            == 1
        )


def test_retention_seed_helpers_work_under_rls(
    rls_conn,
): ...  # _seed_team(owner="u_o") + _seed_policy(days=30) visible under (team, u_o)


def test_as_owner_restores_app_role(rls_conn):
    with as_owner(rls_conn):
        assert rls_conn.execute(sa.text("SELECT current_user")).scalar() == "am_migrate"
    assert rls_conn.execute(sa.text("SELECT current_user")).scalar() == "am_app"
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_rls_seed_helpers.py`. Expected: `new row violates row-level security policy for table "teams"` (and `"memories"`).
- [x] **Step 3: Implement** the wrapping and the per-file switches listed under Files.
- [x] **Step 4: Run to verify it passes.** Run `$PYTEST extensions/memory/test_rls_seed_helpers.py`, then `$PYTEST -m "not e2e"` and `$PYTEST extensions/memory -m "not e2e"` (RLS off). Expected: `0 failed`, no DB skips. `wc -l` on every touched test file is 500 or fewer.
- [x] **Step 5: Live check (rehearsal of the whole suite under RLS).** `rls_mode ENABLE`; `$PYTEST -m "not e2e"; $PYTEST extensions/memory -m "not e2e"` reports `0 failed`, no DB skips; `rls_mode DISABLE`. A failure here is a missing context on a product path and is fixed in its module before this commit.
- [x] **Step 6: Commit.** `git add extensions tests && git commit -m "test(rls): seed and clean up as owner; code under test runs as am_app"`

### Task P12-7: Migration 0019 RLS enable, isolation proof, catalog test
**Findings:** SECU-10   **Depends on:** P12-1, P12-2, P12-3, P12-4, P12-5, P12-6

**Files:**
- Create: `extensions/memory/migrations/0019_rls_enable.sql` (about 45 lines), starting with `SET LOCAL lock_timeout = '5s'`:
  1. Policy preflight: `RAISE EXCEPTION 'rls preflight: table % has no am_app policy'` for any `agents_memory` table outside `('schema_migrations', 'gateway_sessions', 'accounts', 'auth_tokens')` with no `pg_policies` row whose roles include `am_app`.
  2. Legacy-key preflight (owner decision 16): `RAISE EXCEPTION 'rls preflight: % active legacy keys; re-mint them first (docs/usage/operations.md)'` when `LEGACY_KEYS_SQL` is above 0.
  3. The 0018 `claim_content` backfill again, for rows an older build wrote after 0018 or behind the kill switch.
  4. A loop that runs `ALTER TABLE agents_memory.%I ENABLE ROW LEVEL SECURITY` on every table outside the exempt set (`gateway_sessions`, and `accounts` and `auth_tokens` from 0014, stay without RLS because sign-in, session-token and link-token checks run before any workspace context exists). No `FORCE`: the definer functions and the owner DSN rely on owner bypass.
- Create: `extensions/memory/migrations/rollback/0019_rls_enable.down.sql`, the kill switch: a loop that runs `DISABLE ROW LEVEL SECURITY` on every `agents_memory` table with `relrowsecurity`, then `DELETE FROM agents_memory.schema_migrations WHERE filename = '0019_rls_enable.sql'`. With RLS off, `am_set_context` also stops checking membership; the application checks (P0-8, P2-1) stay.
- Modify: `extensions/memory/migrations/README.md` (the 0019 row and the kill-switch command).
- Test: `extensions/memory/test_rls_isolation.py` (new), `extensions/memory/test_rls_catalog.py` (new). Both use real login roles: `am_app` from the QA DSN and the owner from the migrate DSN. `seeded_ab` commits two personal tenants A and B, team T with owner A and member C (pinned key), through `owner_engine`, and a finalizer removes them.

**Interfaces:**
- Consumes: 0018 policies and functions; `rls.RLS_EXEMPT_TABLES`; `rls.connect`; `KeyResolver.resolve`; the platform test client from `tests/test_rls_platform.py`'s pattern.
- Produces: migration `0019_rls_enable.sql` and its down file. No Python interface changes.

- [x] **Step 1: Write the failing test**
```python
# extensions/memory/test_rls_isolation.py
TENANT_COL = {
    "scope_datasets": "workspace_id",
    "ragflow_tenants": "scope_id",
    "ragflow_migration_items": "scope_id",
}  # default "tenant"


def _rls_tables(c):
    return [
        t
        for t in c.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE schemaname='agents_memory'")
        ).scalars()
        if t not in RLS_EXEMPT_TABLES
    ]


def test_no_context_reads_nothing(app_engine, seeded_ab):
    with app_engine.connect() as c:
        assert {
            t: c.execute(sa.text(f"SELECT count(*) FROM agents_memory.{t}")).scalar()
            for t in _rls_tables(c)
        } == {t: 0 for t in _rls_tables(c)}


def test_missing_where_cannot_cross_tenants(app_engine, seeded_ab):
    with rls.connect(app_engine, tenant=seeded_ab.a, user=seeded_ab.a) as c:
        for t in (
            "memories",
            "investigation_events",
            "claim_content",
            "prompt_templates",
            "document_annotations",
            "scope_datasets",
        ):
            col = TENANT_COL.get(t, "tenant")
            assert set(
                c.execute(sa.text(f"SELECT DISTINCT {col} FROM agents_memory.{t}")).scalars()
            ) <= {seeded_ab.a}


def test_cross_tenant_insert_rejected(app_engine, seeded_ab):
    with (
        rls.connect(app_engine, tenant=seeded_ab.a, user=seeded_ab.a) as c,
        pytest.raises(sa.exc.ProgrammingError, match="new row violates row-level security policy"),
    ):
        c.execute(
            sa.text("INSERT INTO agents_memory.claim_content (content, tenant) VALUES ('x', :b)"),
            {"b": seeded_ab.b},
        )


def test_removed_member_refused_by_the_database(
    app_engine, owner_engine, seeded_ab, platform_client
):
    with owner_engine.begin() as o:  # bypass revocation on purpose: RLS alone must refuse
        o.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant=:t AND user_id=:c"),
            {"t": seeded_ab.team, "c": seeded_ab.c},
        )
    with pytest.raises(MemoryError) as e:
        with rls.connect(app_engine, tenant=seeded_ab.team, user=seeded_ab.c):
            pass
    assert e.value.code == MemoryErrorCode.NOT_FOUND
    r = platform_client.post(
        "/am/v1/tools/recall_memory",
        json={"thread_id": "rls"},
        headers={"Authorization": f"Bearer {seeded_ab.c_key}"},
    )
    assert (
        r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
    )  # KeyResolver (P0-8) answers first


def test_forget_redacts_window_written_content(owner_engine, app_engine, seeded_ab):
    ...
    # as owner: claim_content(content) with NULL tenant + a memory of A referencing it (an old build after 0018);
    # re-exec 0019 inside a rolled-back owner transaction (down file first) -> tenant == A;
    # forget_memory under A's context -> redacted is true


def test_kill_switch_round_trip(owner_engine, seeded_ab):
    ...
    # one rolled-back owner transaction: exec the down file -> no relrowsecurity; SET LOCAL ROLE am_app;
    # am_set_context(T, C) succeeds and memories count > 0; RESET ROLE; exec 0019 -> am_set_context(T, C) raises 42501


def test_recall_plan_uses_scope_index(app_engine, seeded_ab):
    with rls.connect(app_engine, tenant=seeded_ab.a, user=seeded_ab.a) as c:
        c.execute(sa.text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(
            c.execute(
                sa.text(
                    "EXPLAIN SELECT * FROM agents_memory.memories WHERE tenant=:a AND user_id=:a"
                ),
                {"a": seeded_ab.a},
            ).scalars()
        )
    assert "memories_scope_idx" in plan and "SubPlan" not in plan


# extensions/memory/test_rls_catalog.py
def test_every_table_enforces_rls_except_exempt(owner_conn):
    rows = owner_conn.execute(
        sa.text("""SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='agents_memory' AND c.relkind='r'""")
    ).all()
    assert {r.relname for r in rows if not r.relrowsecurity} <= RLS_EXEMPT_TABLES
    assert not any(r.relforcerowsecurity for r in rows)


def test_pre_context_tables_are_exempt_and_readable(
    owner_conn,
): ...  # relrowsecurity false for accounts, auth_tokens, gateway_sessions; am_app (QA DSN) reads each with no context set
def test_every_rls_table_has_an_am_app_policy(
    owner_conn,
): ...  # pg_policies covers every relrowsecurity table
def test_am_app_cannot_bypass(
    owner_conn,
): ...  # rolbypassrls is false and am_app owns no agents_memory table
def test_no_null_tenant_referenced_content(
    owner_conn,
): ...  # referenced claim_content rows with tenant IS NULL == 0
```
- [x] **Step 2: Run it to verify it fails.** Run `$PYTEST extensions/memory/test_rls_isolation.py extensions/memory/test_rls_catalog.py`. Expected: the no-context counts are above 0, the cross-tenant INSERT `DID NOT RAISE`, and the catalog lists every table without RLS.
- [x] **Step 3: Implement** the two SQL files and the README row as listed.
- [x] **Step 4: Run to verify it passes.** `psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "$LEGACY_KEYS_SQL"` prints `0`; `AGENTS_MEMORY_MIGRATE_DSN=<qa migrate dsn> $PY -m extensions.memory.migrate` prints `applied 0019_rls_enable.sql`. Then run `$PYTEST extensions/memory/test_rls_isolation.py extensions/memory/test_rls_catalog.py extensions/memory/test_migration_0017.py`, and the full suite `$PYTEST -m "not e2e"; $PYTEST extensions/memory -m "not e2e"`. Expected: `0 failed`, no DB skips.
- [x] **Step 5: Live check.**
  1. Apply 0019 to the local stack database and restart the platform and gateway.
  2. A's `recall_memory` on `thread_id=rls-live` returns the P12-2 note; B's returns `[]`.
  3. `psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.memories"` prints `0`; the same over `$AGENTS_MEMORY_MIGRATE_DSN` prints a count above 0.
  4. Delete C's membership row in T directly over the owner DSN. `curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8009/am/v1/agent/messages -H "Authorization: Bearer <pinned-key C>" -H 'content-type: application/json' -d '{"message":"hi"}'` prints `404`.
  5. Gateway on :18081: A opens T's dataset and lists its documents; B's session gets `403` on T's dataset.
  6. Kill switch: `psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f extensions/memory/migrations/rollback/0019_rls_enable.down.sql`; the am_app count above is now above 0 and A's recall still works; `$PY -m extensions.memory.migrate` re-applies 0019 and the count is `0` again.
- [x] **Step 6: Commit.** `git add extensions/memory/migrations/0019_rls_enable.sql extensions/memory/migrations/rollback/0019_rls_enable.down.sql extensions/memory/migrations/README.md extensions/memory/test_rls_isolation.py extensions/memory/test_rls_catalog.py && git commit -m "feat(rls): enable row-level security on agents_memory (0019) with kill-switch rollback (SECU-10)"`

### Task P12-8: Kill-switch gate, runbook, docs and 0.3.0-rc3
**Findings:** none   **Depends on:** P12-7

**Files:**
- Modify: `scripts/ci/run_memory_gates.sh`. After the migrations (now including 0019), run the DB suites serially with `AGENTS_MEMORY_REQUIRE_DB=1`. Then rehearse the kill switch: apply `rollback/0019_rls_enable.down.sql` with `psql -v ON_ERROR_STOP=1 -1 -f`, assert that the `relrowsecurity` count is 0, run `python -m extensions.memory.migrate`, and rerun `test_rls_isolation.py test_rls_catalog.py`. The header comment lists the step.
- Modify: `scripts/acceptance/stack.py`. The preflight adds `check_rls_roles(app_dsn: str, owner_dsn: str) -> list[str]`: the owner DSN must see `row_security_active('agents_memory.memories')` false, and the app DSN must see it true with `rolbypassrls` false. Any problem stops the run with exit 1.
- Modify: `docs/usage/operations.md`, a "Row-level security" section:
  - the legacy-key preflight (`LEGACY_KEYS_SQL` must print 0; otherwise re-mint those keys inside the window, decision 16);
  - the bare-metal order: preflight, `python -m extensions.memory.migrate --to 0018_rls_prepare.sql`, deploy the build, `python -m extensions.memory.migrate`, smoke;
  - the compose order: preflight, `docker compose -f docker-compose.platform.yml stop platform gateway`, `docker compose -f docker-compose.platform.yml up -d --build` (the `migrate` service applies 0018 and 0019 before the platform starts; no re-provisioning);
  - the kill switch command and its effect;
  - the symptom: a missing context shows up as empty results or a 404, never as another tenant's data;
  - the NULL-orphan report query (the exit check `claim_content` query) and the operator inventory `am --profile local teams list` over the owner DSN (the 0.2 `--local` alias is removed in P13-2).
- Modify: `docs/usage/upgrading-to-0.3.md` (an "RLS (rc3)" section linking the runbook), `docs/architecture/team-shared-memory.md` ("Isolation enforcement": the threat boundary above, the policy matrix and the checked context), `docs/architecture/component-status.md` (RLS row: "enforced since 0.3.0-rc3; kill switch documented").
- Create: `docs/issues/<exec-date>-rls-maint-role.md`. The deferred `am_maint BYPASSRLS` role, with target (a role owned by no table, used by the five maintenance modules and the acceptance cleanup) and a fix prompt; adopting it is a DSN swap. Add its row to `docs/issues/README.md`.
- Create: `docs/changelogs/<tag-date>-rls-0.3.0-rc3.md` (behavior changes: removed members' unrevoked keys and active legacy keys are refused by the database; the compose restart; the kill switch; the gate summary block and both acceptance run ids). Add its row to `docs/changelogs/README.md`.
- Modify: `docs/plans/2026-11-17-github-refresh.md` (the `### 0.3.0-rc3` gate block), `pyproject.toml` and `uv.lock` (version `0.3.0rc3`).
- Test: `tests/acceptance/test_kit.py` (append; see Deviations).

**Interfaces:**
- Consumes: the P8-1 preflight in `scripts/acceptance/stack.py`; `rls.RLS_EXEMPT_TABLES`; the 0019 down file.
- Produces: `stack.check_rls_roles(app_dsn: str, owner_dsn: str) -> list[str]` (empty when the roles are right).

- [x] **Step 1: Write the failing test and check**
```python
# tests/acceptance/test_kit.py (append)
@requires_db
def test_rls_role_preflight():
    assert (
        stack.check_rls_roles(
            os.environ["AGENTS_MEMORY_TEST_QA_DSN"], os.environ["AGENTS_MEMORY_MIGRATE_DSN"]
        )
        == []
    )
    assert (
        stack.check_rls_roles(
            os.environ["AGENTS_MEMORY_MIGRATE_DSN"], os.environ["AGENTS_MEMORY_MIGRATE_DSN"]
        )
        != []
    )
```
```bash
grep -c "rls_enable.down.sql" scripts/ci/run_memory_gates.sh                     # expect 0 now
grep -ci "row-level security" docs/usage/operations.md                           # expect 0 now
```
- [x] **Step 2: Run it to verify it fails.** `$PYTEST tests/acceptance/test_kit.py -k rls_role` fails with `AttributeError: module 'scripts.acceptance.stack' has no attribute 'check_rls_roles'`, and both greps print `0`.
- [x] **Step 3: Implement** the script, preflight and docs as listed, in English, with clickable relative links and no secrets or project refs.
- [x] **Step 4: Run to verify it passes.** `$PYTEST tests/acceptance/test_kit.py tests/test_docs_truth.py` reports `0 failed`; the first grep prints `1` and the second at least `1`; `bash scripts/ci/run_memory_gates.sh; echo $?` prints `0`; `.venv/bin/ruff check .` prints `All checks passed!`.
- [ ] **Step 5: Live check.**
  1. Runbook end to end on a scratch loopback Postgres restored from a 0.3.0-rc2 snapshot: preflight `0`, `--to 0018_rls_prepare.sql`, restart on this build, `migrate`, smoke (A recall, B empty, gateway dataset open).
  2. Compose sequence on a `docker-compose.platform.yml` stack started from the rc2 image with its existing volume: `platform` and `gateway` reach healthy without re-provisioning, and `docker compose -f docker-compose.platform.yml --profile ops run --rm retention` exits 0.
  3. Two consecutive `scripts/acceptance/run.sh --fleet up --require all` runs report 10/10 PASS and residue 0; record both run ids in the gate block.
  4. `bash scripts/gate_local.sh` on the exact commit prints `result: PASS` (mode full, dirty=no) and its `memory-gates` log shows the kill-switch rehearsal; paste the summary block into the changelog. The owner ticks the gate and tags `v0.3.0-rc3`; the worker does not tag.
- [x] **Step 6: Commit.** `git add scripts/ci/run_memory_gates.sh scripts/acceptance/stack.py tests/acceptance/test_kit.py docs/usage/operations.md docs/usage/upgrading-to-0.3.md docs/architecture/team-shared-memory.md docs/architecture/component-status.md docs/issues docs/changelogs docs/plans/2026-11-17-github-refresh.md pyproject.toml uv.lock && git commit -m "docs(rls): rollout runbook, kill-switch gate, isolation enforcement; release 0.3.0-rc3"`

## Phase exit
- [ ] Exit check items 1-7 in the header pass on the execution branch, and their output (secrets redacted) is pasted into the rc3 changelog. Items 1-5 pass; 6-7 skipped under decision 23 ([P12 exit record](../../changelogs/2026-11-20-rescue-p12.md)).
- [x] SECU-10 has its proof: `test_rls_isolation.py`, `test_rls_catalog.py` and the kill-switch rehearsal in `run_memory_gates.sh`.
- [x] `tests/test_migrate_packaging.py` passes: 0011-0019 are contiguous and each ships `rollback/<name>.down.sql`.
- [x] Every touched product file is 500 lines or fewer (`rls.py` about 100, `0018_rls_prepare.sql` about 200).
- [x] `git diff v0.3.0-rc2 -- ragflow/` is empty, so `ragflow/UPSTREAM.md` is untouched.
- [x] The tracker step for P12 is done, its history line appended, and `docs/plans/README.md` shows Phase 12 done.
- [ ] The rc3 changelog is indexed, and the `rls-maint-role` issue is indexed with status Open. No rc3 changelog (decision 23); the issue row is indexed and Open.

## Deviations from skeleton
1. **P12-1 edits `scripts/ci/provision_test_db.sql` and three existing tests.** The owner-session fixtures (`SET LOCAL ROLE am_app` from `am_migrate`) need `GRANT am_app TO am_migrate`; this is test provisioning only, and production roles are unchanged. The 0018 column grants break three test statements that update `api_keys.tenant`, `memberships.created_by` and `team_invites.expires_at` as `am_app`, so they move to owner connections in the same commit.
2. **The `teams` read policy has a pending-invite branch.** P3-9's `list_invites_for_user` returns `team_name`, which an invitee could not read under a membership-only policy. `test_accept_invite_under_user_only_context` pins it.
3. **P12-2's file list differs from the skeleton.** `repo_index.py` has no connection opener, `repo_scope.py` does not exist (`test_repo_scope.py` is a test), and `repo_verbs.py` was `cli/repo_verbs.py`, deleted in P4-8. `repo_redact.py` has one opener and is added. Because `_begin`/`_connect` gain required keywords, the 9 `server_tools_*.py` callers change in the same commit, and `_repo_test_support.py` gains the owner URL, `as_owner` and `set_rls_tables` that the new fixtures need.
4. **P12-3 edits fewer files than it lists.** `team_lifecycle.py`, `annotations.py`, `prompt_templates.py`, `scope_datasets.py`, `keymint.py` and `idempotency.py` take the caller's connection, and the `server_tools_*.py` sites moved into P12-2. They are covered by `test_rls_paths.py` and P12-4's scan instead of edits.
5. **P12-4 does not edit `a2a_web.py` or `mcp_http.py`.** Neither opens a connection; `test_rls_platform.py` pins both paths. `live_principal.py` changes only in `resolve_workspace_for`.
6. **The call-site scan is broader than O4's.** The regex matches any `*eng*` or `bind` opener, and the "ragflow" substring exclusion is dropped, because `ragflow_tenants.py` and the migrators live under `extensions/memory/`.
7. **P12-5 also edits `scripts/acceptance/kit.py`,** because the selftest now needs the owner DSN in the Skill child env allowlist (P8-1).
8. **0019 refuses to run while active legacy keys exist.** Decision 16 makes the re-mint part of the window; a hard stop turns a silent lockout into a clear migration error that names the runbook.
9. **The kill-switch rehearsal checks the database gate, not a key being served again.** Since P0-8, `KeyResolver` refuses a removed member on every request with RLS on or off. The rehearsal therefore deletes the membership row directly and shows that `am_set_context` refuses it under RLS and allows it after the down file runs.
10. **`rls.connect` accepts an Engine or a Connection,** so `retention`, the bound repo and the tests share one helper instead of two.
11. **P12-8 adds `tests/acceptance/test_kit.py`** to test the new `check_rls_roles` preflight.
