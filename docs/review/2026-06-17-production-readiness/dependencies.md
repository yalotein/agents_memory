# Dependencies & Supply-Chain Findings

Part of the [2026-06-17 production-readiness review](README.md). 5 findings (2 Medium, 3 Low).
Most staleness is inherited from the vendored RAGFlow v0.21.1 rather than introduced here, but it
ships in what is deployed. Items marked _(verify)_ need an external CVE/version lookup — the review
did not fabricate CVE IDs.

## Medium

### Dependency resolution hard-wired to a single third-party PyPI mirror (no upstream fallback)
`ragflow/pyproject.toml:158-159` + every artifact URL in `ragflow/uv.lock`
*(finder tagged this security/High; adversarial verification reclassified it to dependencies/Medium — `uv.lock` records sha256 hashes that uv verifies on install, so tampered pinned artifacts fail; the residual risk is availability + future `uv lock` refresh, not an exploitable runtime hole.)*
- The only configured index is the Tsinghua mirror (`pypi.tuna.tsinghua.edu.cn`); all 3,475 lock URLs point there, **zero** at `files.pythonhosted.org`. No primary/fallback PyPI.
- **Impact:** build/CI availability + integrity depend on one external mirror; a `uv lock` refresh (before hashes re-pin) inherits full trust in it; latency/availability liability outside China.
- **Fix:** make PyPI the default index and demote the mirror to an optional extra-index (or env-configurable); keep `uv sync --frozen` mandatory in CI.

### `anthropic` SDK hard-pinned to `0.34.1` (~2 years old)
`ragflow/pyproject.toml:15` (confirmed `uv.lock:202-203`)
- Pinned `==0.34.1` (Aug 2024) — predates current model IDs and tool-use/streaming/bug fixes; RAGFlow's Anthropic chat path runs against it. Hard `==` won't pick up patches.
- **Fix:** bump to a current release, relax to a compatible range, re-test the Anthropic path. _(verify latest version against PyPI before bumping.)_

## Low

- **Deprecated FastAPI `@app.on_event` startup/shutdown hooks** (`extensions/testing/demo_agent/main.py:423`) — deprecated under the lifespan model (pinned `fastapi==0.109.0` already warns); breaks on a future FastAPI upgrade. → migrate to the `lifespan` context manager.
- **Multiple old exact pins inherited from RAGFlow** (`ragflow/pyproject.toml:71-113`) — `xgboost==1.6.0` (predates 2.x), `scikit-learn==1.5.0`, `pillow==10.4.0`, `protobuf==5.27.2`, `requests==2.32.2`, `werkzeug==3.0.6`. Hard `==` pins block patch-level security updates; staleness compounds over the deploy lifetime. (The lock itself was resolved recently — e.g. aiohttp 3.13.1 — so staleness is in these direct pins.) → run `pip-audit`/`uv pip audit`/Dependabot and bump the oldest (esp. xgboost, pillow). _(specific CVEs need external lookup.)_
- **Vendored RAGFlow is Apache-2.0 — attribution/NOTICE obligations** (`ragflow/LICENSE`) — Apache-2.0 requires retaining LICENSE/NOTICE, preserving copyright, and stating significant changes (the `extensions/` modify behavior). Supabase components alongside are Apache-2.0/MIT/PostgreSQL — permissive, **no copyleft trigger**. → retain `ragflow/LICENSE` + any upstream NOTICE in any distribution; add a top-level NOTICE crediting RAGFlow v0.21.1 and noting modifications. _(confirm whether upstream ships a NOTICE file and copy it if so.)_
