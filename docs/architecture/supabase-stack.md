# Self-Hosted Supabase Stack & Provisioning

> **Status:** 🔌 vendored official Supabase self-hosting stack, ✅ present. Provides the durable
> Postgres datastore + auth/identity plane that back [agent memory](memory-and-persistence.md).
> Location: `supabase-project/`. P3 runtime hardening applied: data ports (analytics `4000`, pooler
> `5432`/`6543`) loopback-bound, `FUNCTIONS_VERIFY_JWT=true` default, a per-user RLS SELECT policy on
> the provisioning table, and a secret preflight before `up`. ⚠ secrets in `.env.example` are still
> insecure `CHANGEME` placeholders — rotate before any real use.

## Why it's here

The orchestrator owns memory but needs somewhere durable to put it. This stack provides:
- **Postgres 15 + pgvector** — where long-term memory, interaction/session history, agent telemetry,
  and RAG embeddings persist.
- **GoTrue + Kong** — issue/validate the JWTs whose `sub` is the platform identity (→
  `tenant_id`/`user_id`).
- **A provisioning layer** — maps a Supabase auth user to a RAGFlow user so memory and artifacts are
  scoped per identity.

## Service topology (`supabase-project/docker-compose.yml`)

Thirteen services, fronted by **Kong** (the single ingress). Ports are host:container where
published.

| Service | Image | Port | Role |
|---------|-------|------|------|
| **kong** | `kong:2.8.1` | **8000** / 8443 | API gateway; DB-less declarative config (`volumes/api/kong.yml`); plugins: cors, key-auth, acl, basic-auth, … |
| **db** | `supabase/postgres:15.8.1.085` | 5432 (internal only) | Postgres + Supabase extensions; runs init scripts on first boot; data in `volumes/db/data` |
| **supavisor** (pooler) | `supabase/supavisor:2.7.4` | **127.0.0.1**:5432 (session) / **127.0.0.1:6543** (transaction) | connection pooler; **app DB entrypoint** (use 6543 for SQLAlchemy/LangGraph); P3: loopback-bound, never on `0.0.0.0` |
| **auth** | `supabase/gotrue:v2.185.0` | 9999 (via Kong `/auth/v1`) | mints/validates HS256 JWTs (`JWT_SECRET`, `aud=authenticated`, exp 3600); the `sub` issuer |
| **rest** | `postgrest/postgrest:v14.3` | 3000 (via Kong `/rest/v1`,`/graphql/v1`) | turns Postgres into REST; enforces RLS from the JWT |
| **realtime** | `supabase/realtime:v2.72.0` | 4000 (via Kong `/realtime/v1`) | websocket change-feed |
| **storage** | `supabase/storage-api:v1.33.5` | 5000 (via Kong `/storage/v1`) | file storage (+ imgproxy; optional MinIO S3 overlay) |
| **imgproxy** | `darthsim/imgproxy:v3.30.1` | 5001 | image transforms |
| **meta** | `supabase/postgres-meta:v0.95.2` | 8080 (via Kong `/pg`) | Postgres admin API |
| **functions** | `supabase/edge-runtime:v1.70.0` | 9000 (via Kong `/functions/v1`) | Deno edge functions; P3: `FUNCTIONS_VERIFY_JWT=true` is the secure default — every call needs a valid JWT |
| **analytics** | `supabase/logflare:1.30.3` | **127.0.0.1:4000** | log analytics (most services depend on it healthy); P3: loopback-bound data port |
| **vector** | `timberio/vector:0.28.1-alpine` | 9001 (health) | log pipeline → Logflare |
| **studio** | `supabase/studio:2026.01.27-sha-6aa59ff` | 3000 (via Kong, basic-auth) | dashboard |

Kong routes (strip_path): `/auth/v1→auth:9999`, `/rest/v1→rest:3000`, `/graphql/v1→rest/rpc/graphql`,
`/realtime/v1→realtime:4000`, `/storage/v1→storage:5000`, `/functions/v1→functions:9000`,
`/analytics/v1→analytics:4000`, `/pg→meta:8080`, `/`→studio (basic-auth). Consumers: `anon`,
`service_role`, `DASHBOARD`.

**Overlays:** `docker-compose.s3.yml` swaps file Storage for MinIO; `dev/docker-compose.dev.yml`
adds Inbucket mail, a fresh ephemeral DB, exposes `meta:5555`, seeds `dev/data.sql`.

## DB initialization (first-boot order)

`supabase/postgres` runs, lexically from `volumes/db/`:
- **init-scripts:** `webhooks.sql` (pg_net + `supabase_functions` schema/hooks/`http_request` trigger),
  `roles.sql` (reserved-role passwords), `jwt.sql` (writes JWT secret/exp into GUCs
  `app.settings.jwt_secret`/`jwt_exp`).
- **migrations:** `_supabase.sql` (creates the separate `_supabase` DB), `realtime.sql` (`_realtime`
  schema), `logs.sql` (`_analytics` schema), `pooler.sql` (`_supavisor` schema).

Keys/passwords: `utils/generate-keys.sh` (HMAC-SHA256 signs anon/service_role JWTs from
`JWT_SECRET`); `utils/db-passwd.sh` rotates admin passwords on the live stack. `.env.example` ships
**insecure demo** secrets — rotate before any real use. `reset.sh` destroys containers+volumes and
restores `.env` from `.env.example`.

> **The app schema is applied separately.** `scripts/init-db.sql` (the agents_memory tables —
> `agent_requests`, `session_history`, `agent_metrics`, `agent_heartbeats`, `document_vectors`) is
> **not** mounted by this compose file; a start script must apply it. See
> [`memory-and-persistence.md`](memory-and-persistence.md).

## Provisioning: Supabase user → RAGFlow user

`scripts/create_provisioning_table.sql` defines `user_provisioning`, PK = JWT `sub`, with
`ragflow_provisioned`, `ragflow_user_id` (designed `== sub`), `email`, timestamps; **RLS on**, with
two policies:
- `service_role` gets full access (`FOR ALL`) — the provisioning backend.
- **(P3)** authenticated users get a `FOR SELECT TO authenticated` policy `USING (sub = auth.jwt() ->>
  'sub')`, so a user can read **only their own** provisioning row and never sees other users'
  provisioning state.

Flow:
1. `scripts/supabase_login.py` calls GoTrue (`/auth/v1/token`, `/signup`, `/magiclink`) with the
   project anon/publishable key to get a user JWT, cached to `~/.supabase_jwt`. Its `sub`/`email` are
   the identity.
2. The JWT is sent as Bearer to the orchestrator; `scripts/setup_provisioning.py` hits the agent
   `/tenant` endpoint (`AGENT_URL=http://127.0.0.1:8009`), which decodes `sub → tenant_id`, creates
   the RAGFlow user on first sight, and writes the `user_provisioning` row (`ragflow_user_id=sub`).
3. It confirms via `/rest/v1/user_provisioning?sub=eq.<sub>`.

So provisioning is the **lazy, idempotent, first-touch** mapping that ties a Supabase identity to a
RAGFlow capability-layer user, keyed on the same `sub` that becomes the memory model's user id.

## How it connects to the layers

- **Layer 3 (capability):** provisioning scopes RAGFlow retrieval/upload per identity.
- **Layer 2 (orchestrator):** connects to Postgres through the **Supavisor pooler** (transaction
  6543) for `PostgresSaver`/`PostgresStore`/`interaction_events`; consumes the GoTrue JWT; exposes
  `/tenant`.
- **Layer 1 (skills):** requests carry the Bearer JWT from `supabase_login.py`; Kong validates
  anon/service_role keys and routes.

## Gotchas

- The provisioning scripts hardcode a **public hosted** Supabase project URL + publishable key + a
  long-lived test JWT (exp 2026) + `AGENT_URL:8009` — they target the **cloud**, not this local
  stack on `localhost:8000`. Reconcile before relying on them.
- `scripts/init-db.sql` is **not** auto-mounted — apply it explicitly.
- `.env.example` secrets are insecure `CHANGEME` placeholders. **P3 adds a secret preflight before
  `up`:** run `python scripts/security/preflight_secrets.py` from the repo root — it exits nonzero if
  any placeholder/default secret is still present, catching an un-rotated `.env` before it reaches a
  running stack. The repo-specific hardening checklist lives in `supabase-project/README.md`
  (generate-keys → verify-jwt → loopback data ports → preflight).
- **Only Kong (`8000`/`8443`) is meant to be reachable off-host.** The data ports (analytics `4000`,
  pooler `5432`/`6543`, and MinIO in the S3 overlay) are loopback-bound; do not republish them on
  `0.0.0.0`.
- The actual checkpointer/store/`interaction_events` DDL is **not** in this checkout (owned by the
  orchestrator subsystem) — this stack only hosts them.
