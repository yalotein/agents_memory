# 2026-10-03 — ARCH-01 — packaged install ships no migrations (High, ARCH-01)

## Status: RESOLVED 2026-10-03 (Wave 2, lane F)

Fixed same-day: `migrate.py` discovers migrations via `importlib.resources.files()` (works in
editable checkouts and installed wheels alike); `pyproject.toml` declares
`"extensions.memory" = ["migrations/*.sql"]` package data; empty/missing discovery now raises
`RuntimeError` and `main()` exits 1. Wheel-verified: built wheel contains all 8
`migrations/*.sql` and zero test modules; import-from-wheel discovery returns 8 ordered
migrations. 8 new tests in `tests/test_migrate_packaging.py` (TDD red→green). Changelog:
[`../changelogs/2026-10-03-review-wave2-fixes.md`](../changelogs/2026-10-03-review-wave2-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **migrate.py discovers SQL by filesystem path; wheel/sdist contain 0 .sql files (verified via pip wheel); empty discovery prints 'no pending migrations' and exits 0; _dsn.py secrets.env fallback is site-packages blind. pip install . → schema never created, circular diagnosis. Fix: package-data + MANIFEST.in + importlib.resources; empty discovery = hard error.** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


