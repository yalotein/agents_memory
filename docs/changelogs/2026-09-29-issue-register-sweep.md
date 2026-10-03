# 2026-09-29 — Issue-register sweep: every open item dispositioned

Plan: [`../plans/2026-09-29-close-all-open-issues.md`](../plans/2026-09-29-close-all-open-issues.md)
(W1 / W1.5 / W2 / W3 all ticked). Scope: the seven open items in
[`../issues/README.md`](../issues/README.md) as of 2026-09-29 — nothing else.
No commit — everything lives in the working tree.

## W1 lane A — demo scripts (issue: stale demo/asset scripts) — RESOLVED

`scripts/seed_demo_data.py` rewritten to pure httpx against the v0.27.2 REST
surface (env-based URL/token via `scripts/secrets.sh`, nonce-scoped dataset,
`--keep` flag, `SEED_OK`/`SEED_FAIL` lines) and run **live green**: 3 docs
uploaded → parse DONE → assistant created → all deleted, zero residue.

Retired as never-re-verifiable in this checkout (the Vue frontend is absent):
`capture_screenshots.py`, `record_hybrid.py`, `record_demo_video.py` and the
rest of that toolchain (`record_one_take.sh`, `burn_cursor.py`,
`ragflow_page_api.py`) plus all of `docs/assets/` (13 screenshots,
`demo.mp4`, 3 READMEs). `README.md`/`README_zh.md` demo-media blocks replaced
with a runbook pointer; new manual runbook [`../usage/demo-media-runbook.md`](../usage/demo-media-runbook.md)
(indexed). No `/home/xiaozhou` / `localhost:9222` strings survive in retained
files. Issue
[`../issues/2026-09-27-stale-demo-scripts.md`](../issues/2026-09-27-stale-demo-scripts.md)
RESOLVED.

## W1 lane B — wedge polish (issues: scenario-gaps item 6 + CLI crumb) — RESOLVED

- **Search-hit scope metadata shipped:** `RagflowIndex._search_httpx` now sends
  `include_metadata: true` (v0.27.2 REST; the SDK cannot), so every
  `search_memory` hit carries a `metadata` block — `namespace`/`thread_id`/
  `event_id` where the wedge uploads them, `{}` otherwise — and `search_corpus`
  hits gain `document_id` + `dataset_id` (corpus files honestly have no scope).
  Tool descriptions document the honest shapes; the trace-back rule:
  `namespace == "investigation"` ⇒ `metadata.thread_id` **IS** the
  investigation id.
- **CLI crumb shipped:** repo-level `list_investigations(namespace=...)` —
  `None` unchanged / `"investigation"` = rows with an investigation_started
  event / other = payload namespace match / blank = ValidationError — and the
  MCP tool exposes a `namespace="investigation"` de-noised default. CLI/skill
  verbs deliberately untouched (neither had the flag).
- TDD red-first (9 tests); **live 13/13 through the real index**;
  `pytest extensions/memory` 542 passed.
Issues [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md)
and [`../issues/2026-09-27-cli-parity-gap.md`](../issues/2026-09-27-cli-parity-gap.md)
RESOLVED.

## W1 lane C — review lows audit — 17 new issues filed

The 50 low-severity rows of the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md)
collapse to 17 unique findings, all dispositioned in its new
[Low findings disposition (2026-09-29)](../review/2026-09-04-codespace-review/README.md#low-findings-disposition-2026-09-29)
section (already-fixed / fixed-now-docs / accepted / still-valid); the 17
still-valid ones became dated files under
[`../issues/2026-09-29-*.md`](../issues/README.md) (rows added).

## W1 lane D — secrets verification — issue stays OPEN (owner-gated)

CI `history-secret-scan` advisory job verified intact (zero diff). The
tracked scan was found FAILING (regression from the v0.27.2 sync — see W1.5).
Fresh refs scan: **73 findings** (vs 65; the +8 are vendored
`ragflow/conf/service_conf.yaml` known-default lines; live-secret profile
unchanged), full finder breakdown recorded in
[`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md);
owner rotation checklist appended. Rotation at the provider remains the one
mandatory owner action — the issue stays **OPEN**.

## W1.5 — tracked-scan regression fix

`scan_secrets.py` curation fixed via the existing vendored-known-default
scope mechanism: the stale whitelist entry for `ragflow/conf/service_conf.yaml`
was removed (the file is upstream-pure since the sync — `ragflow/UPSTREAM.md`
records zero local mods), so upstream's published loopback defaults are curated
like every other vendored path; the issue doc's own label literals were
redacted (they were 3 self-tripping findings). `--tracked --fail-on-defaults`
exits 0 again (CI `lint-test` green); `tests/security` 27 passed with new
regression guards. No vendored code edited.

## W2 — ruff 0.16.9 upgrade (ran alone, per wave sequencing) — RESOLVED

Pin `ruff==0.9.3` → `ruff==0.16.9` (exact) in `pyproject.toml` dev extras.
457 findings on the new version → 0 (285 safe-autofixed, ~91 hand-fixed across
S110/S112/SIM102/SIM117/RUF059/RUF013/EXE001/SIM115/PLW1510/PLR1722/TRY002
etc.). `[tool.ruff.lint] select` now **explicitly enumerates the 413-rule
0.16.9 default set** (machine-verified set-equal) so future upgrades cannot
silently move the gate; only `BLE001` is ignored (75 deliberate catch-alls,
justified); flake8-bugbear `extend-immutable-calls` covers FastAPI
`Depends`/`Query`/`Path` so B008 stays on; the vendored `ragflow/` exclusion
is intact. Suites on 0.16.9: **610 + 211 passed (3 skipped)**; both
`ruff check extensions tests scripts` and `ruff check .` clean. Issue
[`../issues/2026-09-04-ruff-0.16-upgrade.md`](../issues/2026-09-04-ruff-0.16-upgrade.md)
RESOLVED. **Note for the eventual commit:** 10 files gained `chmod +x`
(EXE001) — those mode bits must land with the commit.

## W3 — docs closeout

Issues-README truth pass (mcp-tools-lost marked RESOLVED; secrets row
refreshed to the 73-finding count + stays-OPEN; every other row re-verified
against its file's banner); this changelog; component-status rows refreshed;
HANDOFF pickup line; the sweep plan's checkboxes + log. Link sweep clean.
