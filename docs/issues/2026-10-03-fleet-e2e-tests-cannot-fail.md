# 2026-10-03 — TESTING-01 — fleet e2e tests cannot fail (High, TESTING-01)

## Status: RESOLVED 2026-10-03 (Wave 2, lane G; :388 verdict was Wave 1 lane E)

Fixed same-day: all 7 scenario functions now assert their verdict predicates
(`assert all_success`, `assert success_count == 10`, `assert error_handling_ok`, …) so pytest
genuinely fails on a dead/broken fleet; `record_result(...)` calls kept — JSON/MD reports stay
a `main()` side effect; skip conditions and async execution (`asyncio_mode = "auto"`)
unchanged. Throwaway proof (created, run, deleted): monkeypatched dead fleet → real
`AssertionError` failures. Changelog:
[`../changelogs/2026-10-03-review-wave2-fixes.md`](../changelogs/2026-10-03-review-wave2-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **test_real_a2a.py returns verdicts instead of asserting (:195) and hardcodes the error-handling success (:388); reproduced 7 passed with nothing listening on :8010-8012. The documented future-CI path (synthetic keys) becomes a permanently green fake gate. Fix: assertions in each test function; JSON report stays a main() side effect; also CRITIC-05.** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


