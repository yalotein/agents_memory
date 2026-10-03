# 00 — Executive summary

Ten reviewers (5 roles + 5 dimensions), one schema, one 0–10 scale; every
High/Critical refuted-by-default through a skeptic; the top findings
reproduced by the review lead; a completeness critic on top. 106 findings
filed, zero refuted, three downgraded with evidence.

**Bottom line:** the skeleton is unusually disciplined (one identity
vocabulary, one event-sourced store seam, honest degradation everywhere) — but
the repo is failing at its own trust layer. The single Critical is procedural:
a week of live-verified product exists only in an uncommitted working tree.
Of the seven confirmed Highs, five are "the map is not the territory": the
packaged install ships no migrations, the CI hard gate is red-by-omission, the
sync ledger denies its own vendored diff, the router doc targets a dead
branch, and the flagship e2e tests can never fail. The other two are real
exposure: the auth front door binds 0.0.0.0 on plaintext HTTP, and the only
brute-force throttle is bypassable — and now self-DoSes — via X-Forwarded-For.

## Top ten

| # | ID | Sev | Finding | Fix size |
|---|----|-----|---------|----------|
| 1 | PM-01 | Critical | Whole product lives uncommitted; CI tests a stale tree; one `git clean` erases the week | commit+tag (owner) |
| 2 | SEC-01 | High | Front door (login/provision-key) defaults to 0.0.0.0 plaintext HTTP | ~3 lines |
| 3 | AI-01 | High | XFF blind trust: brute-force throttle bypass + 10k-table self-DoS (reproduced) | ~30 lines |
| 4 | FULLSTACK-01 | High | CI compose hard gate missing one env var → every push red (reproduced rc=15) | 1 line |
| 5 | ARCH-01 | High | Non-editable install ships 0 migrations; `migrate` exits 0 on empty (wheel verified) | ~30 lines |
| 6 | TESTING-01 | High | 7 fleet e2e tests can never fail under pytest (reproduced 7/7 green, dead fleet) | ~120 lines |
| 7 | PM-04 | High | UPSTREAM.md claims byte-identical tree over +190/−18 local vendored mods | ~15 lines |
| 8 | ARCH-02 | High | Router doc: "main is empty", 49-tool MCP, Python 3.11 — all false | ~30 lines |
| 9 | USER-01 | Medium | Flagship quick-start has no documented key bootstrap; "seeded demo key" doesn't exist | ~15 lines |
| 10 | PM-02/-03 | Medium | Python floor stated 5 ways; NOTICE/README_zh still say RAGFlow v0.21.1 | ~18 lines |

## Effort by bucket

| Bucket | Findings | Notes |
|--------|----------|-------|
| Docs/truth repair | ~45 | Largest bucket by count; Wave 1 + Wave 3 clear most |
| Small code (<30 lines) | ~25 | Rate-limit, cache, disposal, bounds |
| Structural lanes | ~15 | Packaging, e2e assertions, queue backpressure, file splits |
| Owner decisions | 4–6 | Commit/tag, untrusted-content contract, retention scheduling, perf budget |

## Where the scores landed

| Reviewer | Score | Post-verdict read |
|---|---|---|
| architect | 8.1 | Skeleton genuinely strong; score generous next to 2 Highs (critic) |
| feature-implementation | 8.0 | Honest feature matrix; FEAT-02's fabricated success is the dent |
| security | 7.8 | Two confirmed exposure items keep it from the 8s |
| testing | 7.5 | Critic: too high — a proven fake gate + miscalibrated floor |
| reliability-ops | 7.4 | All network calls have timeouts; bounds mostly landed 10-03 |
| ai-developer | 7.4 | Trust boundary for retrieved text is the open contract |
| code-quality | 7.4 | Three chunky files (cli/app/repo) carry most of the debt |
| fullstack | 6.8 | Bring-up path has real traps (env parity, stop/start lies) |
| user | 6.5 | First-three-minutes dead-ends at the key bootstrap |
| project-manager | 6.4 | Release-readiness: no commit, no tag, stale attribution |

**Composite ≈ 7.3 / 10** — a good product trapped in an untrustworthy
envelope. Wave 1 of the remediation plan is six rows and under an hour.
