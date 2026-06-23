# Memory Wedge — Build Log & Status Tracker

> Living execution record for the `agents_memory` memory wedge. The **plan** is
> [`2026-06-22-memory-first-flip-design.md`](2026-06-22-memory-first-flip-design.md) (Approach C, eng-reviewed);
> the **T7 runbook** is [`2026-06-22-ragflow-ragflow-schema-config.md`](2026-06-22-ragflow-ragflow-schema-config.md).
> This file tracks **what was actually done, the current state, and what's next**. Keep it updated as work continues.

**Status as of 2026-06-23:** ✅ Pilot-ready. Built, live-smoke-verified, recall is real compression,
the near-duplicate citation over-attach residual is fixed, and **T5 (`am` CLI) is shipped**. Branch
`feat/agents-memory-wedge` (`04f77ee` → `aff395b` → `4814e91` → this increment), **local only (not
pushed)**. The remaining work is the **demand bet (T0)** — a real analyst — not engineering.

---

## What was done (chronological)

### 1. DB foundation — Pigsty Supabase Postgres
- Schemas `agents_memory` (memory service) + `ragflow` (T7). Never `public`, never SQLite.
- Roles: **`am_migrate`** (DDL owner of `agents_memory`) + **`am_app`** (runtime DML, `search_path=agents_memory`,
  REVOKEd from `public`; cannot read supabase `auth`/`storage` — verified `permission denied`).
  - ⚠️ Trap proven & reverted: granting `am_app` the pigsty `dbrole_readonly` group over-grants SELECT on
    `auth.users`. Do **not** grant service roles any pigsty role group.
- Connectivity: loopback `127.0.0.1:5432` (scram). DSNs in `secrets.env` (git-ignored):
  `AGENTS_MEMORY_DSN` (am_app), `AGENTS_MEMORY_MIGRATE_DSN` (am_migrate).
- **Inventory drift handled:** the committed `~/pigsty/pigsty.yml` is the *stock* template (`10.10.10.10`, unreachable).
  The live cluster is `pg-meta-1 @ 100.77.136.33` (+ a `kong` app). Reconstructed the faithful inventory at
  `~/pigsty/pigsty-dev/pigsty.reconstructed-live.yml`; HBA granted via the **managed** path
  (`pgsql.yml -t pg_hba` templates only → diff byte-faithful + the one new rule → `pg_reload_conf()`).
  `--check` does not work on pigsty (its `node_id` shell fact task is skipped in check mode).

### 2. Memory wedge build (workflow `wf_19da1159`, 11 agents)
- **T1** `extensions/auth/apikey.py` — shared constant-time API-key auth (hashed `sk_am_` keys, rotation/revocation,
  key→`(tenant,user)`); `demo_agent` refactored to reuse it (A2A un-regressed).
- **T2** `extensions/memory/migrations/0001_initial.sql` — 8 tables in `agents_memory`: `investigation_events`
  (structure-only payload + `event_version` + `idempotency_key`), projections (`findings`/`ruled_out`/`sources`),
  rich `claim_provenance`, redactable `claim_content` (the only place raw PII lives), hashed `api_keys`, `schema_migrations`.
- **T3** `extensions/memory/repo.py` — SQLAlchemy over `am_app`; every read scoped by `(tenant,user,investigation_id)`;
  append-event + project; idempotency (DB partial-unique backstop); DSN-down → structured error.
- **T4** `extensions/memory/server.py` — FastMCP; memory verbs first, `search_corpus` mock last; proactive-capture UX;
  closed error envelope. Entry: `python -m extensions.memory` (stdio).
- **T6** `.github/workflows/ci.yml` `memory-gates` job (postgres:16) runs isolation + idempotency + dsn-down for real.
- Result: 41 tests; **all 5 adversarial gates pass** (tenant-isolation, idempotency, dsn-down, recall-compression, positioning).

### 3. T7 — RAGFlow relational DB → Supabase `ragflow` schema (applied & verified)
- `ragflow` login role (owns `ragflow` schema, `search_path=ragflow`, locked out of `public`/`agents_memory`/`auth`/
  `storage`/`realtime`; can't connect to `kong`/`meta` DBs). HBA rule added via the managed render.
- Config: `ragflow/conf/service_conf.yaml` `postgres:` block + `scripts/render_ragflow_conf.py` mapping + `secrets.env`
  (`RAGFLOW_PG_PASSWORD`, `DB_TYPE=postgres`) + `.example`/`secrets.sh` mirrors.
- Verified: rendered `local.service_conf.yaml`'s exact params connect, create-in-schema, and stay isolated.
- **Not done:** booting RAGFlow (it isn't running) — on next boot with `DB_TYPE=postgres`, peewee creates its tables in
  `ragflow`. Scope held: only the relational metadata DB moved; vector store / MinIO / Redis unchanged.

### 4. Commit `04f77ee` — wedge + T7 + Supabase decommission (102 files, branch `feat/agents-memory-wedge`)

### 5. Live end-to-end smoke test (workflow `wf_01114f36`)
- Seeded a persistent `sk_am_` demo key → `secrets.env` as `AGENTS_MEMORY_DEMO_KEY` (git-ignored).
- Drove a real **stdio** MCP two-session FTO investigation (record in session 1, recall in a *fresh* session 2).
- **Integration PASS:** real transport, persistent auth (all rejection paths fail closed), **cross-session persistence**
  (fresh subprocess recalled session-1 data from Postgres), real provenance citations. No silent failures.
- **Recall judged 4/10** — a relabeled row-projection: `what_matters_now == still_open` (bug), findings dumped verbatim,
  `why` = count tally. → triggered round 6.
- Live demo investigation **`3fcd7e1d-50f4-4100-89d1-eb0f92cf88e1`** (tenant `pilot`, user `owner`) left in place to inspect.
- `scripts/ci/smoke_live_stdio.py` written; `mcpServers` config validated; README quickstart fixed.

### 6. Hybrid recall (workflow `wf_62ff6100`) → commit `aff395b`
- `extensions/memory/recall.py` (new): deterministic `select_salient()` → four **distinct** axes (what_matters_now =
  salience-ranked priorities; decided = settled + ruled-out w/ reasons; still_open = evidence gaps; why = real citations)
  + `narrate()` (injectable OpenAI-compatible LLM client via httpx) with deterministic **heuristic fallback** when no key.
- Fixed: de-alias bug; `start_investigation` non-uuid → `VALIDATION_ERROR` (server mints uuid on empty id).
- **Recall re-judged 8/10** (real compression). Tests 41 → **60**; all 5 gates still pass; ruff clean.
- LLM narrative is **built + mocked-tested but dormant** (no real LLM key configured) — the live win is the selection layer.

### 7. Citation attachment hardening + analyst dogfood runbook → commit `4814e91`
- Fixed the remaining recall-quality residual: one provenance claim no longer attaches to every near-duplicate finding.
  `recall.py` now scores relatedness (exact > containment > token-overlap) and assigns each claim to its **single
  best-matching finding**; ties are deterministic by lowest `seq` then summary. Result: no duplicate quotes in `why`,
  no over-tagging `[contested]`, while genuinely distinct findings keep their own citations.
- Added focused regression tests:
  `test_near_duplicate_findings_do_not_over_attach_quote`,
  `test_near_duplicate_tie_breaks_to_lowest_seq_deterministically`, and
  `test_distinct_findings_each_keep_their_own_citation`.
- Synced status docs and added the analyst-facing runbook:
  [`../RUNBOOK_ANALYST_DOGFOOD.md`](../RUNBOOK_ANALYST_DOGFOOD.md).
- Gates run live: `ruff check .` clean, `pytest -q` **131 passed / 10 skipped**, and
  `scripts/ci/smoke_live_stdio.py` exit 0 (two-session cross-process persistence, memory-first tool order,
  recall/provenance verified). Secret scan remains a **pre-existing baseline red** in unrelated docs (5 findings
  already present at `aff395b`); this increment added zero scanner findings.

### 8. T5 — `am` CLI over the same memory core
- Added `MemoryRepo.list_investigations(tenant, user_id)` using the real event/projection tables,
  strictly filtered by both owner dimensions, with counts and `last_activity` ordered newest-first.
- Added `extensions/memory/cli.py` with stdlib `argparse` subcommands:
  `am investigations` and `am recall <investigation_id>`, `--json`, `--api-key`, and demo-key fallback
  (`AGENTS_MEMORY_API_KEY` → `AGENTS_MEMORY_DEMO_KEY`).
- CLI uses the same `KeyResolver(repo).resolve(...)` auth seam as MCP and emits the same closed JSON
  error envelopes to stderr with typed exit codes: auth 2, not-found/validation 3, store-unavailable 4.
- Added console entry point in `pyproject.toml`: `am = "extensions.memory.cli:main"`.
- Added focused tests in `extensions/memory/test_cli.py` for list isolation, recall parity, JSON output,
  auth failure envelopes, unknown-id `NOT_FOUND`, and DSN-down `MEMORY_STORE_UNAVAILABLE`.

---

## Current state
- **Code:** branch `feat/agents-memory-wedge` (`04f77ee`, `aff395b`, `4814e91`, plus this T5 increment),
  **local, not pushed**. T5 CLI is available as `python -m extensions.memory.cli ...` or installed
  console script `am`. Latest gates: `ruff check .` clean; memory/auth suite **72 passed**; default
  non-e2e suite **124 passed / 10 skipped / 7 deselected**.
- **Live infra (not in the repo):** DB roles `am_migrate`/`am_app`/`ragflow`; loopback HBA rules; seeded demo
  investigation + `AGENTS_MEMORY_DEMO_KEY` (in git-ignored `secrets.env`). Reconstructed inventory in `~/pigsty/pigsty-dev/`.
- **Connectable now:** register `python -m extensions.memory` (mcpServers block in the smoke report / README), pass the
  `sk_am_` key as the `api_key` tool arg, `recall_investigation` the demo id above. For CLI dogfood:
  `source scripts/secrets.sh && python -m extensions.memory.cli investigations`, then
  `python -m extensions.memory.cli recall 3fcd7e1d-50f4-4100-89d1-eb0f92cf88e1`.

## Known residuals (non-blocking)
- **Secret scanner baseline:** `scripts/security/scan_secrets.py --tracked --fail-on-defaults` returns rc=1 because of
  five pre-existing documentation references to known insecure defaults in unrelated plan/review files. This is not from
  the memory wedge increment, but it is still a repo hygiene blocker before treating the scanner as a green release gate.
- **LLM narrative dormant** — needs a real key in `secrets.env` (`OPENAI_API_KEY` or `RAGFLOW_LLM_API_KEY`; model via
  `AGENTS_MEMORY_RECALL_MODEL`) to turn the 8/10 structured slice into prose briefs.
- One agent briefly printed a partial DSN in its *own* workflow log (ephemeral, not committed; `secrets.env` intact).

## What's next
1. **T0 — the demand bet (the real bar):** one real analyst, one real FTO/pipeline task, watch for unprompted reuse.
   This is the thing that decides the strategy; everything else is optional polish.
2. **Push branch + open a PR** (nothing is pushed yet).
3. **Activate the LLM narrative** — add a key, set `AGENTS_MEMORY_RECALL_MODEL`.
4. **Resolve the pre-existing secret-scanner baseline** — either allowlist documentation-of-defaults or rewrite the
   offending doc snippets so `--fail-on-defaults` can be a hard green gate.
5. **Boot RAGFlow** with `DB_TYPE=postgres` to confirm it creates its tables in `ragflow` (T7's final step).

## Workflow run IDs (for resume/audit)
- `wf_19da1159` — wedge build (T1–T4, T6, T7 doc)
- `wf_01114f36` — live smoke/dogfood
- `wf_62ff6100` — hybrid recall

---

## Execution Log

### 2026-06-23 — T5 CLI shipped
- Implemented the `am` CLI as a thin wrapper over the existing repo/auth core, not a parallel path.
  `investigations` lists only the authenticated caller's investigations; `recall` returns the same
  compressed slice as MCP/server recall.
- Added `list_investigations` to the repo for owner-scoped listing without weakening `Scope`'s
  `investigation_id` validation.
- Gates run:
  `ruff check .` clean;
  `python -m pytest -q extensions/memory extensions/auth` → **72 passed**;
  `python -m pytest -q tests extensions/testing -m "not e2e"` → **124 passed / 10 skipped /
  7 deselected**;
  `source scripts/secrets.sh && python scripts/ci/smoke_live_stdio.py` → exit 0.
- Optional CLI dogfood run succeeded with `AGENTS_MEMORY_DEMO_KEY`: `investigations --json` listed the
  seeded demo investigation `3fcd7e1d-50f4-4100-89d1-eb0f92cf88e1`, and `recall --json` returned its
  compressed state.
