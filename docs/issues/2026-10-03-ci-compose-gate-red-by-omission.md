# 2026-10-03 — FULLSTACK-01 — ci compose gate red by omission (High, FULLSTACK-01)

## Status: RESOLVED 2026-10-03 (Wave 1, lane A)

Fixed same-day: `A2A_FLEET_PG_PASSWORD: ci-dummy-fleet-pg-pw` added to the compose job env in
`.github/workflows/ci.yml` (all four `${...:?}` required vars now resolve, YAML-parse verified).
Changelog: [`../changelogs/2026-10-03-review-wave1-fixes.md`](../changelogs/2026-10-03-review-wave1-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **ci.yml compose job sets dummy A2A keys but not A2A_FLEET_PG_PASSWORD, hard-required by docker-compose.test.yml:174; config fails rc=15 (reproduced) so every push/PR goes red once the compose change ships. Fix: add A2A_FLEET_PG_PASSWORD: ci-dummy-fleet-pg-pw (1 line).** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


