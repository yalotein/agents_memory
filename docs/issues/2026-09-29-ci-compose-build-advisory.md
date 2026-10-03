# CI compose build is best-effort by design — the job that should catch Dockerfile rot cannot fail

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

ci.yml: `continue-on-error: true` removed from the agent build step; step renamed
'Build agent images'; it now builds ALL services (`docker compose -f
docker-compose.test.yml build`, no service arg) so beta/gamma Dockerfile rot fails CI;
the job env comment states the build is a hard gate. The advisory
continue-on-error on the history-secret-scan job (ci.yml:126) is intentionally
untouched per this issue and 2026-09-04-git-history-secrets.md. Evidence: local
`docker build` of the compose build section (all three services share
extensions/testing/demo_agent/Dockerfile, root context) passed (72s); the compose
job incl. the alpha build was green in CI run 36234256807. Note: the exact
all-service compose command could not run locally (compose v2.15.1 predates the
env_file long syntax) — it first takes effect on the next CI push. `gh` is
authenticated; last 3 main runs (2026-09-26) are red on the SECRET-SCAN steps,
not compose — main was already red before this change.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[devops-deployment #9](../review/2026-09-04-codespace-review/devops-deployment.md).

## What is wrong

`.github/workflows/ci.yml` sets `continue-on-error: true` on the agent image build
(verified still present, ci.yml:171, with a second advisory `continue-on-error` at :126
for the history-secret-scan gate — that one is intentional and owner-gated per
[`2026-09-04-git-history-secrets.md`](2026-09-04-git-history-secrets.md)). A Dockerfile
breakage (e.g. the root-relative COPY convention,
`extensions/testing/demo_agent/Dockerfile:13-15`) surfaces only when someone runs Path B
locally.

## Risk

Low frequency, high surprise: the only fully runnable path (the A2A demo fleet) has no
automated verification of its one build step.

## Bounded fix prompt

Give the Path B compose build a real gate — either remove `continue-on-error` from the
compose build step, or add a small job that runs `docker compose -f docker-compose.test.yml
up -d` with dummy keys plus `pytest -m e2e tests/test_real_a2a.py` on a runner with Docker
(scheduled, not per-PR, if CI minutes matter).

## Acceptance checks

- A deliberately broken `Dockerfile` makes CI red.
- The green Path B job runs the e2e suite (or the compose build) with dummy keys and
  zero live residue.
