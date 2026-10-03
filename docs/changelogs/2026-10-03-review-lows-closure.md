# 2026-10-03 — Review-lows closure: all 17 open 2026-09-29 issues dispositioned

Plan: [`../plans/2026-10-03-review-lows-closure.md`](../plans/2026-10-03-review-lows-closure.md)

The 17 low findings filed by the 2026-09-29 review-lows audit are now all
**RESOLVED** (none needed WON'T-DO). Work ran as a read-only triage swarm
(W1: every issue re-verified still-valid against the tree) followed by eight
file-ownership-partitioned fix lanes (W2). Three sub-items were carved out as
owner-gated records inside their issues: OTel span export, XFF trusted-proxy
policy, and the Pigsty `public`-table drop.

## What changed, per lane

- **Lane A — scripts:** `chat_with_agent.py` wrapped in `main()` (import is
  side-effect free) with `--session-id`/`--new-session` and a 0600 session
  store at `~/.config/agents_memory/session.json`; all user-facing scripts
  translated to English; `interactive_test.py` fails fast (exit 2) and
  `test_real_a2a.py` skips with a reason when A2A fleet keys are
  unset/`CHANGEME` (synthetic keys still run); `scripts/README.md` rewritten
  as a full taxonomy. 9 new tests.
- **Lane B — A2A fleet:** dead `acl.can_call` keys deleted (ACL documented as
  inbound-only); the dead `SkillRegistry`/endpoint/canned built-ins deleted,
  demo-skill contract demoted to `extensions/testing/a2a_skills_contract.py`;
  `docker-compose.test.yml` loopback-binds agent ports, drops the pg/redis
  publishes, and wires `POSTGRES_PASSWORD` from generated
  `A2A_FLEET_PG_PASSWORD`.
- **Lane C1 — MCP:** the memory server names its credential source on stderr
  at startup (stdio-safe); empty `AGENTS_MEMORY_API_KEY=` documented as
  disabling the fallback. 3 tests + a real-subprocess stdio probe.
- **Lane C2 — CLI:** `am login --host` provisions exactly once with
  `host`/`label`; the re-provision/revoke dance (and its key-cap hazard) is
  gone. 2 new tests.
- **Lane D1 — hardening facades:** Redis `clear`/`delete_pattern` failures now
  record via `_record_failure`; `app.py` engine/repo holders are typed with a
  single shared pool; stale LRU doc corrected. 2 new tests.
- **Lane D2 — rate limit:** circuit breaker scoped per route path with
  `/health`+`/_internal/*` exempt; `_state_history` and the per-IP table
  bounded; module logger replaces `print`. 7 new tests.
- **Lane E — docs:** gstack section single-sourced in AGENTS.md; `stop_all.sh`
  bullet corrected in AGENTS/CLAUDE; media-not-tracked policy in
  CONTRIBUTING.md; historical-context banners on the two xiaozhou plan docs;
  `provisioned` documented per-plane; orphan `init-db.sql` /
  `create_provisioning_table.sql` deleted with doc sweep.
- **Lane F — CI + hygiene:** compose build is now a hard gate (all three agent
  images); `filterwarnings` for the known deprecations (66→5 warnings);
  `setup.py` `build_py` keeps `test_*`/`conftest` out of the wheel (pyproject
  mechanisms provably can't); `pytest-cov` with a `--cov-fail-under=27`
  ratchet enforced in CI.

## Evidence

- `.venv/bin/python -m pytest tests -q` → 222 passed, 4 skipped
- `.venv/bin/python -m pytest extensions/memory -q` → 547 passed
- `.venv/bin/python -m pytest -q -m "not e2e"` → 283 passed, 14 skipped
- Coverage gate: `Required test coverage of 27% reached. Total coverage: 27.05%`
- `.venv/bin/python -m ruff check extensions tests scripts setup.py` → clean
  (0.16.9 pin)
- `docker-compose.test.yml` renders loopback-only publishes; agent Dockerfile
  builds green locally (first all-service compose build runs on next CI push)
- Zero residue, zero git commits (HEAD `a859ed4`); every issue file carries a
  dated RESOLVED banner with its evidence, original body preserved
