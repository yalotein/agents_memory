# Single Secret File — consolidate all secrets into one source of truth

| | |
|---|---|
| **Date started** | 2026-06-21 |
| **Owner** | Claude dynamic workflows |
| **Status** | `Done` (2026-06-21) — committed locally; not pushed |
| **Related** | [fix-and-improve roadmap](2026-06-17-fix-and-improve-roadmap.md) (P0 secret containment) |

## Goal

Let the operator manage **all** secrets in ONE git-ignored file and have every consumer refer to it,
instead of scattered `.env.a2a` + `supabase-project/.env` + `ragflow/conf/local.service_conf.yaml` +
ad-hoc shell exports.

## Constraint (why a render step is needed)

Consumers read secrets three different ways:
- **Docker Compose** (`docker-compose.test.yml`, `supabase-project/docker-compose.yml`) — `KEY=VALUE`
  env-file / `${VAR}` interpolation.
- **Python scripts** (`scripts/*.py`, orchestrator) — `os.environ`.
- **RAGFlow standalone** — reads `conf/service_conf.yaml` **literally; no env expansion** (per
  `ragflow/conf/SERVICE_CONF_ENV.md`). It cannot read a `.env`.

So a single `KEY=VALUE` file is the source of truth for the first two natively, and RAGFlow gets a
**generated override** rendered from the same vars.

## Design

1. **`secrets.env`** (repo root, git-ignored) — the single source of truth; created from
   **`secrets.env.example`** (tracked, placeholders only, grouped by subsystem with comments).
2. **`scripts/secrets.sh`** — `source` it to: (a) `set -a; source secrets.env; set +a` (export all),
   (b) render `ragflow/conf/local.service_conf.yaml` from the `RAGFLOW_*`/store vars,
   (c) warn about any var still left as a `CHANGEME`/placeholder. Idempotent; safe to re-source.
3. **`scripts/gen_secrets.sh`** — populate `secrets.env` with strong random values for everything
   that can be auto-generated (A2A keys, Supabase key set incl. the JWT triad derived from
   `JWT_SECRET`, RAGFlow store passwords + secret key); leave provider keys (OpenRouter LLM key,
   `OPENAI_API_KEY`, hosted-Supabase `SUPABASE_URL`/`SUPABASE_ANON_KEY`/`JWT`) as clearly-marked
   placeholders. Never echo secret values.
4. **Wiring:** `docker-compose.test.yml` `env_file:` → `secrets.env`; document running the Supabase
   stack with `--env-file secrets.env` (or after `source scripts/secrets.sh`). Scripts: run after
   `source scripts/secrets.sh`.
5. **Docs:** new root `SECRETS.md` (single-file model + per-consumer "how it's referenced" + run
   commands); update `supabase-project/README.md`, `ragflow/conf/SERVICE_CONF_ENV.md`, `AGENTS.md`,
   `CLAUDE.md`, and `docs/architecture/testing-and-development.md` to point at the single file.
6. **`.gitignore`:** `secrets.env` (+ `secrets.*.env`).

## Acceptance ("done when")

- `secrets.env.example` exists (tracked), lists every secret var grouped, **placeholders only**
  (secret scanner `--tracked --fail-on-defaults` stays rc=0).
- `bash -n scripts/secrets.sh scripts/gen_secrets.sh` ok; sourcing `secrets.sh` against a filled
  fixture exports the vars and writes a **valid** `ragflow/conf/local.service_conf.yaml`
  (`python -c "import yaml; yaml.safe_load(...)"`).
- `docker compose --env-file <filled> -f docker-compose.test.yml config` and the Supabase compose
  `config` both succeed sourcing only the single file.
- No real secret is committed; `secrets.env` + `ragflow/conf/local.service_conf.yaml` are git-ignored.
- Old paths still work (back-compat), but docs steer to the single file.

## Execution log

- **2026-06-21** — Plan written; built via dynamic workflow (build → verify → adversarial review).
- **2026-06-21** — Reviewer caught a HIGH bug: the sh render emitted leaf-only sections, but RAGFlow
  shallow-merges (`global_config.update`), so an override would drop `name/user/host/port` and crash
  (`KeyError('name')`). **Fixed** by replacing the sh here-doc with `scripts/render_ragflow_conf.py`,
  which copies the WHOLE base section from `conf/service_conf.yaml` and overrides only the secret leaf.
  Verified: rendered `mysql` keeps all keys; shallow-merge sim preserves `mysql.name`; LLM key
  JSON-wrapped with `factory` preserved. Also made `docker-compose.test.yml` `env_file: secrets.env`
  **optional** (`required: false`) so `config`/`build`/CI succeed before the git-ignored file exists.
- **2026-06-21 (naming/UX follow-up, user feedback)** — Renamed the opaque `JWT` env var to
  **`SUPABASE_USER_JWT`** (purpose-revealing; back-compat fallback to legacy `JWT` in the scripts) and
  added provider config alongside the LLM key: **`RAGFLOW_LLM_BASE_URL`**, **`RAGFLOW_LLM_FACTORY`**,
  and optional **`OPENAI_BASE_URL`**, wired into the renderer (overrides `user_default_llm.base_url`/
  `factory`/`api_key`, whole-section copy preserved). `base_url`/`factory` use a lenient placeholder
  filter (allow "example" in a URL). Built via dynamic workflow (build→verify→adversarial review:
  pass); Supabase-standard names (`JWT_SECRET`/`ANON_KEY`/`SERVICE_ROLE_KEY`) left intact (Compose
  consumes them by name). Existing local `secrets.env` patched in place.
- **2026-06-21 (user feedback: drop the ephemeral user token from the static file)** — Removed
  `SUPABASE_USER_JWT` from `secrets.env`/`secrets.env.example` (it is an end-user login token, ~1h
  expiry — not set-once infra). The provisioning/chat scripts now resolve it at **runtime**:
  `$SUPABASE_USER_JWT` → legacy `$JWT` → `~/.supabase_jwt` (written by `supabase_login.py`). Dropped it
  from the `secrets.sh` warning list and `gen_secrets.sh` output; `SECRETS.md` documents it as a
  runtime/ephemeral token, not a stored secret.
- **Outcome:** single source of truth = `secrets.env` (git-ignored, from `secrets.env.example`); one
  entry point = `source scripts/secrets.sh` (exports all + renders RAGFlow YAML); `./scripts/gen_secrets.sh`
  populates the auto-generatable values (incl. the derived Supabase JWT triad). Gates green: secret-scan
  rc=0, bash -n ok, render→valid YAML, compose config ok without the file. Old example paths retained.
