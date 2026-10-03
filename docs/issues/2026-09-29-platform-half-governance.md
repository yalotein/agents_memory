# Platform half is under-governed: `provisioned` is permanently False with no tracked fix

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

**RESOLVED 2026-10-03 (docs-sync residual).** `/tenant` no longer reports a
constant: since the 2026-09-27 auth split it returns `provisioned: True` for
`sk_am_` key-plane callers (the key **is** the provisioned credential) and
`False` for JWT-plane callers — `app.py` `/tenant` handler (key branch ~:656-661),
pinned by `tests/test_auth_app.py` (JWT case asserts `False`, Postgres key case
asserts `True`). All four "always False" doc sites now say this:
`docs/architecture/overview.md` glossary (Provisioning row),
`docs/architecture/orchestrator.md` (auth/provisioning.py bullet + `/tenant`
route-table row), `docs/SUPABASE_PIGSTY_INTEGRATION.md` (§4.2 + §6 live-test
line); `provisioning.py`'s module docstring notes the key-plane `True`. The
`component-status.md` row 39 rewrite is reserved for closeout (W4). Full
user→RAGFlow provisioning remains a deliberate won't-implement (no service-role
key by design; Option B path documented). `pytest tests/test_auth_app.py -q`
green; ruff 0.16.9 clean on the touched `.py`. Body below kept for the record.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[feature-design #8](../review/2026-09-04-codespace-review/feature-design.md).

## What is wrong

The memory wedge has migrations, CI hard gates, a runbook, a CLI, and quality judgments;
the platform half has design docs and placeholders with no equivalent acceptance
machinery. Concretely: `/tenant` reports `provisioned: False` for every user
(`extensions/custom_services/langchain_agent/auth/provisioning.py` — verified still
always-False on 2026-09-29) and no issue or plan tracks changing that, even though the
README feature matrix marks the user→RAGFlow provisioning feature ✅ and the glossary
quietly notes `provisioned` is always False. (The review's other example — invalid DDL in
`demo_agent/sql/init.sql` — was already stale when written; the file is valid Postgres.)

## Risk

Low technical, moderate strategic: a permanently-dead feature flag reported as shipped
corrodes the trust the honest docs otherwise earn, and the platform half keeps accruing
surface (M6 slice, team memory) without acceptance criteria.

## Bounded fix prompt

Decide the fate of user→RAGFlow provisioning: implement it (PostgREST Option B per
`docs/SUPABASE_PIGSTY_INTEGRATION.md`, or a Postgres-native equivalent), or delete the
flag from the response and downgrade the feature-matrix claim to 📐/not-provisioned in
`component-status.md` and the README. Either way, add the minimal acceptance machinery the
platform half lacks: one tracked issue/plan per placeholder feature.

## Acceptance checks

- `provisioned` is either honestly computed or removed; no doc claims it as a live feature
  while it is constant.
- Every ✅ platform-half row in the README feature matrix either has a test/gate or is
  downgraded.
