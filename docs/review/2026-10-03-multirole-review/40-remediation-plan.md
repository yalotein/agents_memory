# 40 — Remediation plan

Ordered by impact over effort. Every row names file, change, and diff size; a
reader with no other context can start at row one. Post-verdict severities.
Wave 1 is the "stop the bleeding" set — each is minutes of work.

## Wave 1 — same-day, tiny diffs, kills a confirmed High each

| # | Finding | File | Change | Diff size |
|---|---------|------|--------|-----------|
| 1 | FULLSTACK-01 (High) | `.github/workflows/ci.yml:155` | Add `A2A_FLEET_PG_PASSWORD: ci-dummy-fleet-pg-pw` to the compose job env — un-reds every push/PR the moment the compose change ships | 1 line |
| 2 | SEC-01 (High) | `extensions/custom_services/langchain_agent/__main__.py:21` | `DEFAULT_HOST = "127.0.0.1"`; explicit `AGENT_HOST` opt-in + startup warning when off-loopback over http | ~3 lines + docs |
| 3 | AI-01 (High) | `extensions/custom_services/langchain_agent/rate_limit.py:596` | Client IP from transport peer unless a trusted-proxy allowlist is configured; on full `ip_limiters` evict oldest instead of refusing new IPs | ~30 lines |
| 4 | PM-02 (Medium) | `pyproject.toml` + 4 doc surfaces | Sweep the Python floor to >=3.13 everywhere (README_zh, CONTRIBUTING ×2, component-status, CI step names) | ~12 lines |
| 5 | PM-03 + CRITIC-01 (Medium) | `NOTICE:13,23`, `README_zh.md:11,61` | v0.21.1 → v0.27.2 in the legal attribution and the Chinese front door | ~6 lines |
| 6 | CRITIC-05 (Medium) | `tests/test_real_a2a.py:388` | Record the actual negative outcome instead of unconditional `True` | ~2 lines |

## Wave 2 — structural, needs a short lane each

| # | Finding | File | Change | Diff size |
|---|---------|------|--------|-----------|
| 7 | ARCH-01 (High) | `extensions/memory/migrate.py`, `pyproject.toml`, new `MANIFEST.in` | Ship `migrations/*.sql` as package data, load via `importlib.resources`, make empty discovery a hard error | ~30 lines |
| 8 | TESTING-01 (High) | `tests/test_real_a2a.py` | Convert the 7 scenario verdicts into real assertions; JSON report stays a `main()` side effect | ~120 lines |
| 9 | PM-04 (High) | `ragflow/UPSTREAM.md` | Replace the false "None / byte-identical" ledger with a per-file record of the 8 local mods + 1 new file (MINERU/DashScope integration) | ~15 lines |
| 10 | ARCH-02 (High) | `docs/architecture/repository-layout.md` | Rewrite branch landscape (main is canonical), vendored MCP = upstream 3-tool server, tooling paragraph syncs pyproject verbatim | ~30 lines |
| 11 | USER-01 (Medium) | `README.md:176`, `docs/RUNBOOK_ANALYST_DOGFOOD.md`, `SKILL.md` | Document the real bootstrap (`am keys mint --local --identity <name>`), demote `am login`, delete the false "seeded demo key" claim | ~15 lines |
| 12 | REL-04 (Medium) | `extensions/memory/repo.py` | Bound the index-projection submit queue with drop-and-count backpressure | ~20 lines |
| 13 | REL-05 (Medium) | `langchain_agent/app.py`, `extensions/memory/server.py` | Lifespan/atexit disposal for engine, repo, and the RagflowIndex httpx client | ~25 lines |

## Wave 3 — hygiene sweep (docs/truth-anchor repair + small code)

| # | Finding | Change |
|---|---------|--------|
| 14 | CRITIC-02/-03/-08 | Ground-truth repair: fix the QUICK_START ledger item, date-stamp suite counts, document the memory-suite invocation in README/CLAUDE |
| 15 | TESTING-02 | Coverage denominator: omit `test_*`/`conftest` from `--cov` measurement so the 27% floor measures product code (re-measure; expected ~47%) |
| 16 | CRITIC-04 | Fleet Dockerfile: pin base digest, non-root user, English comments |
| 17 | CRITIC-06 | Promote `scripts/provision_schema.sql` from the CI-only reference; name it in README tier b |
| 18 | REL-02 | Bound the per-path `circuit_breakers` dict (normalize param'd route paths, cap distinct keys) |
| 19 | CQ-01/-02/-03 | Split `cli.py` / `app.py` / `repo.py` per the repo's own modularization rule (record target structure first) |
| 20 | TESTING-03/-05 … | Skip hygiene: register the `ragflow` mark, delete or re-home the 9 permanently-skipped benchmark tests, wire the e2e matrix deliberately |

## Wave 4 — owner decisions (not code)

| # | Finding | Decision needed |
|---|---------|-----------------|
| 21 | PM-01 (Critical) | Commit + push + tag the arc. The zero-commit working style made sense mid-flight; it is now the single largest risk in the repo. Per-plan squash commits preserve history hygiene. **Owner sign-off required — this ends the zero-commit invariant.** |
| 22 | SEC-04 / REL-12 | Retention scheduling + `gen_secrets.sh` rotation story |
| 23 | AI-05 / AI-06 | Untrusted-content contract for retrieved text crossing into tool-enabled agents (labeling, author attribution in team recall) |
| 24 | CRITIC-07 | Performance dimension: adopt a p95 recall budget and a seeded benchmark, or formally declare it out of scope for the pilot |

## Not in scope yet (leave alone)

- Vendored `ragflow/` internals — the 8 local mods get a ledger (row 9), not a review.
- L3 `VectorCacheBackend` and the LangGraph orchestrator body — design-stage 📐, do not "finish" them as a side effect of this plan.
- OTel span export, Pigsty `public`-table drop, OpenRouter key rotation — already owner-gated on record.
- The 42 MB tarball / demo.mp4 blobs in git history — handled by the joint scrub policy if the repo is ever shared.
