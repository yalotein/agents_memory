# Multirole review — 2026-10-03

**Target:** branch `main` @ `a859ed4` + uncommitted working tree (244
modified/untracked files — the working tree IS the product; HEAD is a week
stale by the arc's zero-commit design). `ragflow/` is vendored upstream
v0.27.2 and out of scope except integration posture.

**Bottom line:** the skeleton is unusually disciplined, but the repo is
failing at its own trust layer. One Critical (PM-01: the entire product lives
uncommitted — no tag, no push, CI tests a stale tree) and seven confirmed
Highs: two real exposure (0.0.0.0 plaintext front door; XFF throttle bypass +
self-DoS) and five "the map is not the territory" (no packaged migrations,
red-by-omission CI gate, falsified sync ledger, dead-branch router doc,
never-failing e2e tests). Composite ≈ **7.3/10**. Start with
[`40-remediation-plan.md`](40-remediation-plan.md) wave 1 — six rows, under an
hour.

## Scores

| Reviewer | Score | | Reviewer | Score |
|---|---|---|---|---|
| architect | 8.1 | | feature-implementation | 8.0 |
| security | 7.8 | | testing | 7.5 (critic: inflated) |
| reliability-ops | 7.4 | | ai-developer | 7.4 |
| code-quality | 7.4 | | fullstack | 6.8 |
| user | 6.5 | | project-manager | 6.4 |

## Criticals and confirmed Highs

| ID | Sev | One-liner |
|----|-----|-----------|
| PM-01 | Critical | Whole product uncommitted; one `git clean` erases a verified week |
| SEC-01 | High | Front door defaults to 0.0.0.0 plaintext HTTP |
| AI-01 | High | XFF blind trust → throttle bypass + 10k-table self-DoS |
| FULLSTACK-01 | High | CI compose hard gate red-by-omission (1-line fix) |
| ARCH-01 | High | Non-editable install ships zero migrations, exits 0 |
| TESTING-01 | High | 7 fleet e2e tests can never fail |
| PM-04 | High | UPSTREAM.md denies +190/−18 vendored local mods |
| ARCH-02 | High | Router doc targets a dead branch, wrong MCP/tools/Python |

PM-02, PM-03, USER-01 downgraded High→Medium with evidence; zero REFUTED.

## Reproduced (by the review lead)

| Finding | Command | Result |
|---|---|---|
| PM-01 | `git rev-parse HEAD origin/main`; `git log --since=2026-09-27 --all`; `git diff --shortstat` | identical SHAs; 0 commits; 129 files +13535/−3302 |
| FULLSTACK-01 | `docker compose -f docker-compose.test.yml config` with exactly the CI env | rc=15, `required variable A2A_FLEET_PG_PASSWORD is missing a value` |
| AI-01 | drive `RateLimitMiddleware` with spoofed XFF + full table | XFF wins over peer; 60/60 spoofed allowed; legit IP denied |
| SEC-01 | `grep DEFAULT_HOST` / `grep "api_key": plaintext` | `__main__.py:21`, `app.py:767` |
| TESTING-01 | `pytest tests/test_real_a2a.py` with synthetic keys, dead fleet | 7 passed (skeptic-run) |

Could not run: git-history secret scan (73 findings taken as documented),
DB-backed live gates (need the live RAGFlow/Postgres stack).

## Methodology

Multirole-review skill: branch enumeration → scout (12 leads, cheap ones run
and marked) → 10 parallel reviewers on one schema (12-finding cap,
file:line + verbatim quote mandatory, fix-or-direction on every row) → dedup →
skeptic clusters refuting every High/Critical (4 clusters, live re-runs) →
lead reproduction of the top findings → completeness critic → redaction pass
→ this folder.

## Reading order

1. [`00-executive-summary.md`](00-executive-summary.md) — top ten + effort
2. [`40-remediation-plan.md`](40-remediation-plan.md) — four waves, row 1 startable now
3. [`01-findings-register.md`](01-findings-register.md) — all 106 findings + verdicts
4. Roles: [`10-architect.md`](10-architect.md) ·
   [`11-ai-developer.md`](11-ai-developer.md) ·
   [`12-fullstack.md`](12-fullstack.md) ·
   [`13-project-manager.md`](13-project-manager.md) ·
   [`14-user.md`](14-user.md)
5. Dimensions: [`20-feature-implementation.md`](20-feature-implementation.md) ·
   [`21-code-quality.md`](21-code-quality.md) ·
   [`22-security.md`](22-security.md) ·
   [`23-testing.md`](23-testing.md) ·
   [`24-reliability-ops.md`](24-reliability-ops.md)
6. [`30-completeness-critic.md`](30-completeness-critic.md) — what everyone missed
