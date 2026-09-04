# 2026-09-04 — Deployment validation (M7)

Work branch: `review-and-fix`. Governing plan:
[`docs/plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).
Full evidence: [`../usage/2026-09-04-m7-deployment-validation.md`](../usage/2026-09-04-m7-deployment-validation.md).

## Verdict: PASS (3/3 surfaces)

Validated against the **live Pigsty-derived Supabase** running on this Mac via Apple
container (Kong `:8000`, Postgres `:5436`) — no mock substitutes.

1. **Agent app** — booted the canonical module with the real deployment DSN;
   authenticated `POST /agent` persisted a fact and a second request recalled it through
   the orchestrator path (`session_id == thread_id`, M4 alias contract visible on the wire).
2. **Memory wedge** — authenticated `/provision-key` minted an `sk_am_` key resolving to the
   same canonical namespace as the JWT principal; record → recall → forget exercised via
   the `investigation_id` alias; redaction verified at store level.
3. **A2A fleet** — `docker compose` up, `tests/test_real_a2a.py` **7 passed**, `down -v`.

## Deployment bring-up performed (all on the local Pigsty stack)

- Created (nothing pre-existed): `agents_memory` database + `am_migrate`/`am_app` roles
  (via `scripts/ci/provision_test_db.sql`), migrations 0001–0003 applied (9 tables).
- One `pg_hba.conf` line added inside the container so the new DB accepts TCP from the
  app network (backup `pg_hba.conf.m7bak`); **must be re-applied if Pigsty rewrites pg_hba**.
- Cleanup verified: throwaway GoTrue user deleted, `sk_am_` key revoked, validation
  memories forgotten, temp credential files removed.

## Operational notes

- Docker Desktop was started for the fleet check (`open -a Docker`, ~50 s).
- The committed `docker-compose.test.yml` uses long-form `env_file`, which needs
  **Docker Compose ≥ 2.24.1** (host CLI is 2.15.1); the validation rendered an equivalent
  file in `/tmp`. Consider documenting the minimum compose version or flattening the
  `env_file` when that file is next touched.
