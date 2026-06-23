# Doc & Config Integrity Findings

Part of the [2026-06-17 production-readiness review](README.md). 9 findings (1 High, 5 Medium, 3 Low).
Theme: scripts/docs hardcode another machine's paths and make claims the wiring contradicts —
following them as written misconfigures or breaks the deployment. (This corroborates the drift already
catalogued in [`../../architecture/component-status.md`](../../architecture/component-status.md).)

## High

### `start_all.sh` / `stop_all.sh` hardcode `/home/xiaozhou` paths
`scripts/start_all.sh:19-20,71,101,103,139`, `scripts/stop_all.sh:16`
- `RAGFLOW_DIR=/home/xiaozhou/Projects/agents_memory/ragflow`, `AGENT_DIR=/home/xiaozhou/.../langchain_agent`, `source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow`, `cd /home/xiaozhou/Projects/ragflow`. This checkout is at `/home/frankji/Projects/Yalotein/agents_memory`.
- **Impact:** `start_all.sh` aborts at `cd "$AGENT_DIR"`/conda activate; `stop_all.sh`'s failed `cd` (no `set -e`) runs `docker compose down` in the wrong dir. Non-portable, unusable as shipped.
- **Fix:** derive paths from the script location (`SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); REPO_ROOT=$SCRIPT_DIR/..`); make the conda/python env configurable; note vendored RAGFlow is `$REPO_ROOT/ragflow`.

## Medium

- **`test_real_a2a.py` writes reports to a hardcoded `/home/xiaozhou` path** (`tests/test_real_a2a.py:394`) — `open(report_path,"w")` `FileNotFoundError`s on any other host, crashing `main()` after the tests run, regardless of pass/fail. → derive from `__file__`/env/tempfile, create the dir.
- **Cache & rate-limit configs aren't env-overridable** (`unified_cache.py:290-313,165`, `rate_limit.py:38-44,394-409`) — all tunables are dataclass defaults; no `os.getenv` anywhere; Redis URL hardcoded `redis://localhost:6379/0` in two places. In containers L2 silently targets localhost and limits can't be tuned without a code change. → read from env in `__post_init__`/factories; single source for the Redis URL.
- **`scripts/init-db.sql` claims auto-run but is mounted nowhere** (`scripts/init-db.sql:10`) — header says "automatically run by Docker Compose on first startup," but no compose file mounts it (the project's own docs confirm it must be applied manually). Operators trusting the comment deploy without the core app tables; agent flows then fail at runtime. → fix the comment to require manual `psql -f`, or add a mount/migration step.
- **Timeout script/doc hardcode a foreign path & reference an absent module** (`ragflow/configure_timeout.sh:24,85`, `TIMEOUT_CONFIG_CHANGES.md:32,47`) — writes a launcher to `/home/xiaozhou/Projects/ragflow/…` and edits `rag/llm/chat_model.py`, which isn't in this checkout. → parameterize via `$REPO_ROOT`; note `rag/` is in the separately-deployed layer.
- **PostgREST major mismatch: test v12.0.1 vs prod v14.3** (`docker-compose.test.yml` vs `supabase-project/docker-compose.yml:181`) — two majors apart; JWT/role/query semantics changed across v12→v14, so tests can pass against behavior that differs from prod. → align test to the prod major, or document the divergence.

## Low

- **`chat_with_agent.py` defaults `SUPABASE_ANON_KEY` to a placeholder** (`scripts/chat_with_agent.py:38`) — unset env → literal `YOUR_SUPABASE_ANON_KEY` apikey; session creation 401s but the script silently falls back to a random local `session_id`, so sessions look persisted but aren't. → fail-fast/warn on placeholder.
- **Sandbox docs reference a `docker/.env` that isn't shipped** (`ragflow/sandbox/README.md:60-69`) — instructs configuring `docker/.env`; only `service_conf.yaml.template` exists. Sandbox is correctly OFF by default, but enabling it per the README is half-documented. → ship a `docker/.env.example` documenting `SANDBOX_ENABLED`/`SANDBOX_HOST`/`COMPOSE_PROFILES=sandbox` together.
- **Supabase README security note understates the shipped exposures** (`supabase-project/README.md:71-83`) — generic upstream warning only; doesn't mention the committed `.env.old` leak, forgeable demo keys, `FUNCTIONS_VERIFY_JWT=false`, or host-published pooler/analytics. → add a repo-specific hardening checklist + a preflight that refuses to start on default secrets.
