# A2A test fleet publishes plaintext-key services and a superuser Postgres on all interfaces

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Fix: agent ports are loopback-bound (`127.0.0.1:8010-8012:8000`) so the host
e2e tests (`tests/test_real_a2a.py` → `localhost:8010-8012`) keep working; the
Postgres `5433` and Redis `6380` host publishes are dropped (no host consumer —
both stay reachable on the compose network). The fleet Postgres password is
generated like every other secret: `A2A_FLEET_PG_PASSWORD` added to
`scripts/gen_secrets.sh` + `secrets.env.example`, wired into
`POSTGRES_PASSWORD` and the three agents' `DATABASE_URL` via
`${A2A_FLEET_PG_PASSWORD:?...}`; no `postgres:postgres` literal remains. A
header comment states the one-fleet-per-machine / no-reuse constraint. Static
check: `docker-compose -f docker-compose.test.yml --env-file
secrets.env.example config` renders only the three loopback publishes with the
password interpolated.

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[security #6](../review/2026-09-04-codespace-review/security.md) (interface-publish part),
[usage-patterns #9](../review/2026-09-04-codespace-review/usage-patterns.md),
[data-layer F6](../review/2026-09-04-codespace-review/data-layer.md) (superuser remark).

## What is wrong

`docker-compose.test.yml` publishes the demo agents (`8010-8012`), Postgres (`5433`), and
Redis (`6380`) on **all host interfaces** via short `ports:` syntax (`"8010:8000"`,
`"5433:5432"`, `"6380:6379"` — lines 27, 71, 115, 166, 185), and the fleet Postgres runs as
`postgres:postgres` superuser (`docker-compose.test.yml:163-164`). Peer A2A keys are
compared as plaintext from env — acceptable for an isolated test net, but the compose file
publishes that net to every interface on the host, and it is the third, weakest credential
posture in the repo, unremarked anywhere.

## Risk

Low for a throwaway test rig on a single-user machine; real the moment the compose file is
reused on a shared host, a self-hosted CI runner, or promoted as a deployment template.

## Bounded fix prompt

Bind every published port to loopback (`"127.0.0.1:8010:8000"` etc.) or drop the host
publishes entirely (the tests can reach services over the compose network); generate the
fleet Postgres password into `secrets.env` like every other secret (or create a dedicated
non-superuser role); add a header comment stating the one-fleet-per-machine constraint or
parameterize host ports (`"${A2A_ALPHA_PORT:-8010}:8000"`).

## Acceptance checks

- `docker compose -f docker-compose.test.yml config` shows loopback-bound (or absent) host
  ports; `docker compose -f docker-compose.test.yml up -d` + `pytest -m e2e tests/test_real_a2a.py`
  still passes with keys from `secrets.env`.
- No `postgres:postgres` superuser remains in the file.
