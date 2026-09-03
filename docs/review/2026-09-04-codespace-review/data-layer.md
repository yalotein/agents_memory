# Data Layer — Postgres Schema, Supabase/Pigsty Integration, RLS & Migrations

**Reviewer perspective:** top-tier architect + full-stack. Scope: `scripts/init-db.sql`,
`scripts/create_provisioning_table.sql`, the Pigsty Supabase integration
(`docs/SUPABASE_PIGSTY_INTEGRATION.md`, `docs/architecture/supabase-stack.md`,
`docs/practices/2026-06-23-ragflow-on-pigsty-supabase.md`), RLS assumptions, migration
strategy, vendored RAGFlow storage vs. the platform store, and data-ownership boundaries.
Vendored `ragflow/` reviewed at integration level only.

## Verdict

The data layer is **two different stories stapled together**. The story that is real — the
`agents_memory` memory/provenance wedge — is genuinely well engineered: an event-sourced
schema with a proper migration runner, a disciplined two-role Postgres posture
(`am_migrate`/`am_app`), schema-qualified SQL, application-level tenant isolation that is
enforced by CI hard gates, and a clean "Postgres is the source of truth, RAGFlow is a
best-effort derived index" boundary. The rest of the data layer is drift: an orphan
reference schema (`init-db.sql`) whose tables no code references and which lands unqualified
in `public`, a dead provisioning table with RLS designed for a code path that was
deliberately disabled, three divergent and mostly untracked DDL strategies, and doc claims
that lag the code (including one component-status "known drift" item that is itself now
stale). Notably, **"Supabase via Kong" is only the auth plane** — all actual data traffic
is direct Postgres DSNs that bypass Kong, PostgREST, and RLS entirely; that is a defensible
architecture, but the docs blur it, and there is no database-level defense in depth if an
`am_app` DSN leaks. Overall: **7/10** — the real core earns an 8–9; the surrounding
untidiness and missing defense-in-depth pull it down.

## Strengths

1. **Real, versioned, idempotent migrations for the memory schema.** `extensions/memory/migrate.py`
   applies `migrations/0001_initial.sql` → `0003_apikey_identity.sql` lexicographically in a
   single transaction, records applied files in `agents_memory.schema_migrations`
   (`extensions/memory/migrate.py:61-87`), uses `IF NOT EXISTS` throughout, and separates the
   DDL role (`AGENTS_MEMORY_MIGRATE_DSN` → `am_migrate`) from the runtime DML role
   (`AGENTS_MEMORY_DSN` → `am_app`) (`extensions/memory/_dsn.py:18-19`). This is the only
   disciplined migration story in the repo — and it is a good one.
2. **Excellent event-sourced schema design.** `investigation_events` is append-only with a
   partial unique idempotency index (`extensions/memory/migrations/0001_initial.sql:40-42`),
   projections (`findings`/`ruled_out`/`sources`/`claim_provenance`) carry the same
   `(tenant, user_id, investigation_id)` scope columns and one-row-per-event unique indexes
   so replay is idempotent (`0001_initial.sql:63-67,80-83,98-101,140-146`). PII separation is
   principled: raw quote text lives **only** in redactable `claim_content`, referenced by
   `claim_provenance.content_id` (`0001_initial.sql:104-139`), and `memories` follows the same
   pattern (`0002_general_memory.sql:13-28`). CHECK constraints back the enums
   (`stance`, `status`, `kind`).
3. **Two-role posture, replicated faithfully in CI.** The live Pigsty provisioning
   (`am_migrate` owns the schema, `am_app` DML-only with `search_path=agents_memory`, revoked
   from `public`) is reproduced statement-for-statement in `scripts/ci/provision_test_db.sql:34-63`,
   and the hard gates (`scripts/ci/run_memory_gates.sh:31-45`) run the isolation/idempotency/
   DSN-down tests **as `am_app` against a real Postgres** in CI (`.github/workflows/ci.yml:76-77`).
   Tenant isolation is a tested invariant, not a hope.
4. **RAGFlow relational consolidation done carefully.** The vendored engine's 23 peewee
   tables were created in a dedicated `ragflow` schema as a dedicated `ragflow` login role with
   role-level **and** connection-level `search_path=ragflow`, verified to leak nothing into
   `public`/`agents_memory` (`docs/practices/2026-06-23-ragflow-on-pigsty-supabase.md:15-34`,
   `docs/architecture/component-status.md:25`). The runbook also honors the "don't disrupt the
   Supabase MinIO" rule with a scoped, deny-by-default MinIO policy
   (`2026-06-23-ragflow-on-pigsty-supabase.md:43-50`).
5. **Clean data-ownership boundary in the real code.** Postgres is authoritative; the RAGFlow
   semantic index is a derived, best-effort projection that runs off the critical path and can
   never fail a memory write (`extensions/memory/repo.py:272-298`,
   `extensions/memory/ragflow_index.py:93-98`). This matches the documented "Memory ≠ Artifact"
   split (`docs/architecture/memory-and-persistence.md:56-64`).
6. **Secrets hygiene at the data layer.** DSNs are read from env/`secrets.env` only, never
   committed (`extensions/memory/_dsn.py:27-39`); the anon-key-only auth plane deliberately
   dropped `JWT_SECRET`/`SERVICE_ROLE_KEY` (`docs/SUPABASE_PIGSTY_INTEGRATION.md:36-52`).

## Findings

### F1 — No defense-in-depth at the database level: zero RLS, DSN = tenant master key — **High**

No table in the `agents_memory` schema has `ENABLE ROW LEVEL SECURITY` — a repo-wide grep for
RLS finds nothing outside this report. Isolation is enforced **only** in `MemoryRepo`
(every query carries `(tenant, user_id, …)` scope, `extensions/memory/repo.py:13-17,691-712`)
and by the `am_app` role being DML-only within one schema. That is a deliberate pilot decision
and it is honestly documented (`docs/architecture/memory-and-persistence.md:36-37`), but the
consequence deserves stating plainly: **any process holding `AGENTS_MEMORY_DSN` can read and
write every tenant's data.** The same is true for the `ragflow` role and RAGFlow's schema.
The docs' own security section says "use Supabase RLS if DB access is exposed beyond the
orchestrator service" (`memory-and-persistence.md:143`) — that exposure already exists: the
MCP server, the CLI, and the analyst dogfood flow all connect directly with `am_app`
(`docs/RUNBOOK_ANALYST_DOGFOOD.md:20`). The CI gates prove the repo layer is correct today;
they prove nothing about the next client someone points at the DSN.

### F2 — `scripts/init-db.sql` is an orphan schema that breaks the repo's own `public`-hygiene rule — **Medium**

`init-db.sql` creates `agent_requests`, `session_history`, `agent_metrics`,
`agent_heartbeats`, `document_vectors` with **unqualified names** (`scripts/init-db.sql:28,62,78,93,108`),
no tenant columns, no RLS, a sample-data `INSERT` (`init-db.sql:160-162`), and — decisively —
**zero references from any code in the repo** (grep for all five table names across
`extensions/`, `scripts/`, `tests/` outside the file itself: nothing). Its own header admits it
is a "REFERENCE schema … NOT auto-mounted" (`init-db.sql:10-17`), yet
`component-status.md:36` records it as ✅ "applied separately against the external Pigsty
Supabase Postgres" — i.e., dead tables were likely hand-created in `public` on the shared
instance, in direct contradiction to the "never `public`" discipline enforced everywhere
else (`scripts/ci/provision_test_db.sql:54-56`). It is also stale design: the interaction-event
role it plays is better served by the wedge's event log, and `document_vectors`
(hardcoded `vector(1536)`, ivfflat at `init-db.sql:113,119`) duplicates RAGFlow's actual
vector store (Infinity, `docs/practices/2026-06-23-ragflow-on-pigsty-supabase.md:20`).

### F3 — Three divergent DDL/migration strategies, two of them untracked — **Medium**

The repo has (1) the memory wedge's tracked, transactional runner (good); (2) vendored
RAGFlow's peewee auto-migration, which reconciles its 23 tables at boot outside any repo
migration framework; and (3) hand-applied standalone SQL (`init-db.sql`,
`create_provisioning_table.sql`, plus Pigsty-side `pig` provisioning) with **no tracking
table, no CI application, no rollback**. Nothing in CI or `migrate.py` applies or validates
(2) or (3); there is no single `psql`/migrate entry point an operator can run to know the
database's true state. For a platform whose pitch is "owns memory," the memory schema's
provisioning is solid but everything else is tribal knowledge in plan docs.

### F4 — Dead provisioning DDL with RLS designed for a disabled code path — **Medium**

`create_provisioning_table.sql` defines `user_provisioning` with two RLS policies — a
service-role all-access policy and an `auth.jwt()->>'sub'` self-read policy
(`scripts/create_provisioning_table.sql:15-32`). But the only runtime path was deliberately
disabled: `tenant_for` returns `provisioned: False` and never writes
(`extensions/custom_services/langchain_agent/auth/provisioning.py:6-8,21-34`), the doc's
"Option B" revival (upsert via PostgREST behind RLS, `docs/SUPABASE_PIGSTY_INTEGRATION.md:77-83`)
is unimplemented, and the service-role key it was built around was removed from config
(`SUPABASE_PIGSTY_INTEGRATION.md:44-47`). The table, its policies, and the
`scripts/supabase_login.py` broker flow are vestigial — and this is the **only** place in the
repo that bothered with RLS, on a table nothing writes to. Also: `CREATE POLICY` has no
`IF NOT EXISTS` (`create_provisioning_table.sql:18,28`), so re-running the script errors.

### F5 — "Supabase via Kong" is the auth plane only; the data plane bypasses it entirely — **Medium (architectural clarity / future risk)**

The architecture README describes the backing store as "external Supabase … reached over its
Kong gateway using `SUPABASE_URL` + `SUPABASE_ANON_KEY`" (`docs/architecture/README.md:19-23`),
and `component-status.md` repeats it. In reality Kong carries only GoTrue auth calls
(`docs/SUPABASE_PIGSTY_INTEGRATION.md:60-87`); **all data access is direct Postgres DSNs**
(`am_app`, `am_migrate`, `ragflow` role — `secrets.env.example:70-73`,
`extensions/memory/_dsn.py:9-11`). PostgREST, Realtime, Storage, and RLS are unused. This is a
legitimate pattern (a dedicated-app database with role-based access), but the docs blur the
boundary, and it quietly forecloses the "revoke access via Supabase" and "per-user RLS"
escape hatches the design docs gesture at. New contributors will misread the topology.

### F6 — Doc/code drift inside the data layer's own documentation — **Low**

- `SUPABASE_PIGSTY_INTEGRATION.md:149-150` references `scripts/setup_provisioning.py` as
  "not used by this URL+anon path" — the file **no longer exists** in `scripts/`.
- `component-status.md:61-64` (drift item #4) warns that
  `extensions/testing/demo_agent/sql/init.sql` uses invalid MySQL-style inline `INDEX` DDL —
  **this is now stale**; the current file is valid Postgres (separate `CREATE INDEX`
  statements, `extensions/testing/demo_agent/sql/init.sql:13-14,32-34`). The drift ledger
  itself has drifted.
- The A2A demo fleet connects to its throwaway Postgres as `postgres:postgres` superuser
  (`docker-compose.test.yml:43,162-165`). Acceptable for an isolated test net, but it is the
  third, weakest credential posture in the repo and unremarked anywhere.

### F7 — `record_memory` idempotent-replay path leaks an orphan PII row per replay — **Low**

On replay (`created=False`), `record_memory` still executes an unconditional
`INSERT INTO claim_content (content)` before the `ON CONFLICT (event_id) DO NOTHING`
memory insert, then discards the returned `content_id` when the conflict path runs
(`extensions/memory/repo.py:1044-1055,1057-1101`). Each replayed `remember` call therefore
inserts one **unreferenced** `claim_content` row holding the raw memory text — PII that
`forget_memory` will never redact, because redaction follows `memories.content_id`
(`repo.py:1264-1274`) and the orphan has none. Small but real: a correctness bug in exactly
the table the schema treats as the PII moat.

### F8 — End-to-end retrieval still blocked; the data layer's RAG half is provisioned but unproven — **Low (status, not defect)**

The `ragflow` schema tables exist and connections smoke green
(`docs/practices/2026-06-23-ragflow-on-pigsty-supabase.md:5-6,66-69`), but the
embedding-bind bug (`Fail to bind embedding model`, `component-status.md:76-80`) still blocks
parse/embed/retrieve — so the vector-store path (Infinity), the `RagflowIndex` write-through,
and `search_corpus` have never run end-to-end against real data. `document_vectors` in
`init-db.sql` (F2) looks like a hedge against exactly this, which is worse than no table:
it tempts someone to route embeddings into an unowned, untracked store.

## Recommendations

Prioritized, actionable:

1. **(F1, High)** Add defense-in-depth at the database before the pilot grows tenants: either
   (a) enable RLS on `agents_memory` tables with a `current_setting('am.tenant')`-style
   application GUC injected per connection (keeps direct-psql power users honest), or (b)
   mint **per-tenant** `am_app` roles/views so a DSN is no longer a master key. Even a
   documented "break-glass" audit of who holds `AGENTS_MEMORY_DSN` today would close the
   current blind spot. Do the same assessment for the `ragflow` role.
2. **(F2, F3)** Decide the fate of `scripts/init-db.sql`: delete it, or move its still-wanted
   ideas (`interaction_events` audit shape) into the tracked `extensions/memory/migrations/`
   chain under the `agents_memory` schema. If it was applied to Pigsty, drop those `public`
   tables and record that in the practices doc. One migration runner should be the only way
   DDL lands.
3. **(F4)** Delete `create_provisioning_table.sql` + `supabase_login.py`'s dead provisioning
   branch, or implement the documented Option B (PostgREST upsert behind the existing RLS
   policy). Half-deleted features with security-policy DDL are the worst kind of inventory.
4. **(F5)** Fix the architecture docs to state the topology precisely: Kong = auth plane
   only; data plane = direct Postgres with three dedicated roles. Update
   `docs/architecture/README.md:19-23` and the `component-status.md` auth-seam row.
5. **(F6)** Scrub the drift: remove the `setup_provisioning.py` reference, retire stale
   drift-item #4 in `component-status.md` (verify the demo init.sql in CI by actually running
   the compose Postgres init), and consider a non-superuser `DATABASE_URL` for the test fleet.
6. **(F7)** In `record_memory`, only insert the `claim_content` row on the `created` path
   (or reuse the existing row's `content_id` on replay), and add a regression test asserting
   replay creates no new `claim_content` rows.
7. **(F8)** Track the embedding-bind blocker as a data-layer work item with an owner; until
   it closes, mark `RagflowIndex` and `search_corpus` "provisioned, unverified" in
   `component-status.md` rather than ✅.

## Summary

- **The real data layer is the `agents_memory` wedge, and it is good:** tracked idempotent
  migrations, a two-role (`am_migrate`/`am_app`) posture faithfully reproduced in CI, an
  event-sourced schema with PII isolated in a redactable sidecar, and tenant isolation
  enforced as a CI-gated invariant — 8–9/10 work.
- **Everything around it is drift:** `init-db.sql` is an orphan, untracked, unqualified
  (`public`) schema no code touches; `user_provisioning` is dead DDL whose RLS guards a
  disabled path; the repo runs three uncoordinated migration strategies.
- **The biggest architectural gap is the absence of any database-level enforcement (no RLS,
  no per-tenant roles):** isolation lives entirely in one Python repo class and in the secrecy
  of the `am_app` DSN — fine for a pilot, not fine unacknowledged.
- **"Supabase via Kong" describes only auth.** All data traffic is direct Postgres DSNs that
  bypass Kong/PostgREST/RLS; the docs oversell the Supabase-ness of the backing store.
- **Top fixes, in order:** per-tenant (or GUC-scoped) DB enforcement; delete or migrate the
  orphan schemas into the one tracked runner; fix the `record_memory` replay-orphan PII bug;
  scrub the drift ledger — including the drift items that have themselves gone stale.
