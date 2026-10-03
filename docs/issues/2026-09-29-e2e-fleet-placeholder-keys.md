# `tests/test_real_a2a.py` defaults to guaranteed-fail placeholder keys instead of skipping

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Fixed in `tests/test_real_a2a.py` and `scripts/interactive_test.py`. The test
module now skips at module level (`pytest.skip(..., allow_module_level=True)`)
when any `A2A_*_KEY` is unset or contains `CHANGEME`, with a reason naming
`./scripts/gen_secrets.sh` + `source scripts/secrets.sh` (and the compose
`--env-file secrets.env` contract); synthetic non-CHANGEME keys still collect
and run, so a future CI job can inject them. `interactive_test.py` fails fast
with the same hint on stderr and `sys.exit(2)`. Verified live:
`env -u A2A_ALPHA_KEY -u A2A_BETA_KEY -u A2A_GAMMA_KEY pytest -m e2e
tests/test_real_a2a.py` reports skipped-with-reason (acceptance check 1). The
7/7 live-fleet run (check 2) was not executed here — no fleet is running in
this checkout; with keys present the suite collects all 7 tests unchanged.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[devops-deployment #11](../review/2026-09-04-codespace-review/devops-deployment.md).
(Same class of issue as `scripts/interactive_test.py:52-56`, rated Medium in
[usage-patterns #7](../review/2026-09-04-codespace-review/usage-patterns.md) — fix both in
the same pass.)

## What is wrong

`tests/test_real_a2a.py:36-41` defaults to `sk_a2a_agent_alpha_CHANGEME` etc. when the
`A2A_*_KEY` env vars are unset. The demo agents run in strict mode once any peer key is
configured, so running the e2e suite without `source scripts/secrets.sh` fails every
authenticated call with 401 and no hint why.

## Risk

Low — wasted debugging time and a red suite that looks like a product bug.

## Bounded fix prompt

Detect unset-or-`CHANGEME` keys at module setup and `pytest.skip(...)` with a reason that
names `scripts/gen_secrets.sh` + `source scripts/secrets.sh` (and, for the compose path,
the `--env-file secrets.env` contract). Apply the same fail-fast-with-hint treatment to
`scripts/interactive_test.py`.

## Acceptance checks

- `env -u A2A_ALPHA_KEY -u A2A_BETA_KEY -u A2A_GAMMA_KEY pytest -m e2e tests/test_real_a2a.py`
  reports skipped-with-reason, not 401 failures.
- With real keys sourced, the suite still passes 7/7 against the fleet.
