# MinerU retired from the operated surface

Date: 2026-10-04. Plan: `retire-mineru-and-gaps` in the parent `agents_home`
repository (`docs/plans/2026-10-04-retire-mineru-and-gaps/`).

## What changed

- `ragflow/common/constants.py`: `MINERU_ENV_KEYS` is now empty. Both
  env-provisioning paths (`tenant_model_service.ensure_mineru_from_env` and
  the legacy `TenantLLMService.ensure_mineru_from_env`) therefore return
  `None` before touching the database, even when `MINERU_*` variables are set.
  The upstream MinerU parser code stays untouched for upstream syncs.
- Deleted `scripts/test_mineru.py`, `tests/test_mineru_online.py`,
  `tests/test_mineru_script_classify.py`; removed `MINERU_*` from
  `secrets.env.example`, `scripts/secrets.sh`, `scripts/gen_secrets.sh` and
  the scripts README; `SECRETS.md` notes the retirement.
- New `tests/test_mineru_env_retired.py`: a real-DB test (ragflow env python)
  that sets dummy `MINERU_*` variables and proves neither path provisions a
  MinerU provider and no rows appear; skips without a DB or psycopg2.

## Why

Hosted mineru.net jobs stayed `pending` and a result CDN served an expired
certificate (closed as moot). Docmind is the layout parser; keeping a dead
provider in the key checks and env files invited confusion.

## Evidence

- Red/green: with `MINERU_API_TOKEN` back in the key list the test fails with
  `joint ensure_mineru_from_env provisioned: mineru-from-env@...`; with the
  empty list both tests pass (ragflow env python).
- `pytest tests/` in the agents-memory env: 249 passed, 5 skipped (the new
  test skips there by design).
