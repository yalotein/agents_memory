# 2026-09-27 — Demo/asset scripts target pre-v0.27.2 routes (and another machine's paths)

> **RESOLVED 2026-09-29** (lane A, wave 1 of the close-all-open-issues sweep; locked
> split decision in
> [`../plans/2026-09-29-close-all-open-issues.md`](../plans/2026-09-29-close-all-open-issues.md)):
>
> - `scripts/seed_demo_data.py` **retargeted** to the v0.27.2 REST surface
>   (`/api/v1/datasets` + documents upload/parse + `/api/v1/chats` assistant), base URL
>   and token from env only. **Run live green 2026-09-29** against the loopback RAGFlow:
>   dataset `demo-seed-ad3fcfc8` created → 3 documents uploaded → parse `DONE` with
>   chunks → chat assistant created → assistant + dataset deleted again and verified
>   gone (exit 0, zero residue).
> - `scripts/capture_screenshots.py`, `scripts/record_hybrid.py`,
>   `scripts/record_demo_video.py` **retired** (deleted) together with the rest of that
>   unverifiable recording toolchain — `record_one_take.sh` (drove `record_hybrid.py`),
>   `burn_cursor.py` (post-processor for `record_demo_video.py`), `ragflow_page_api.py`
>   (browser-login helper, hardcoded demo credentials, no importers) — and the README
>   assets they produced (`docs/assets/screenshots/`, `docs/assets/demo-video/`).
>   Root/READMEs and [`../../scripts/README.md`](../../scripts/README.md) updated in the
>   same change set. Manual replacement:
>   [`../usage/demo-media-runbook.md`](../usage/demo-media-runbook.md) (seed + screenshots
>   + video, with the v0.27.2 REST route map).
> - No `/home/xiaozhou` or `localhost:9222` strings remain in any retained script or
>   living doc; only dated historical records (the 2026-09-04 review, 2026-09-01 /
>   2026-08-26 plans) still quote them — those are lane C / closeout-owned records of the
>   past, left intact.
> - Loopback ops note: the first live run FAILED at parse because the loopback
>   Elasticsearch had hit its flood-stage watermark (host disk 98%); remediated
>   deployment-locally with transient watermark settings (documented in the runbook's
>   troubleshooting). The host disk still wants freeing — flagged to the lead.

## What is wrong

The demo toolchain was built against the pre-sync RAGFlow (Flask-Login web +
`/v1/*` page API) and broke in the 2026-09-26 v0.27.2 sync (commit `7afd3f2`), which
deleted the web shim (`ragflow/api/frontend.py`) it drove:

- `scripts/seed_demo_data.py:109-141` drives, via in-page `fetch()`, routes v0.27.2 no
  longer serves: `/v1/kb/create` (`:109`), `/v1/document/upload` (`:117`),
  `/v1/document/run` (`:127`), `/v1/dialog/set_dialog` (`:141`). The compatibility layer
  `ragflow/api/apps/backward_compat.py` maps only a handful of legacy paths
  (`/v1/document/upload_info`, `/v1/document/download`, `/v1/file/*`, chunk PUT→PATCH) —
  none of the four above — so seeding fails outright.
- `scripts/capture_screenshots.py:10-11`, `scripts/record_hybrid.py:9-14`, and
  `scripts/record_demo_video.py:12-17` are additionally pinned to a different machine:
  `BASE = "http://localhost:9222"` (a debug-Chrome port, not the app), output/sys.path
  under `/home/xiaozhou/Projects/agents_memory`, and — in the two recorders — hardcoded
  demo entity ids (`DIA`/`KB`) that only existed in that machine's database. The
  screenshot page list (`capture_screenshots.py:22-32`) also reflects the old UI routes.

## Risk

Low for production, but corrosive for verification: these scripts are the only recorded
way to produce the README screenshots/demo video and to seed a fresh environment, and
every future "does it still work?" check starts from a script that cannot run. They also
anchor docs to pre-sync route names, accelerating doc/code drift.

## Bounded fix prompt

Pick one, per script:

- **Retarget.** Rewrite `seed_demo_data.py` against the v0.27.2 REST surface
  (`/api/v1/datasets`, `/api/v1/datasets/{id}/documents` upload+parse, chats API for the
  assistant step), with base URL and credentials from env (via `scripts/secrets.sh`), no
  machine-specific paths. Then re-point the screenshot/recorder page lists at the current
  UI routes and regenerate the assets.
- **Retire.** Delete the four scripts and the README assets that depend on them, and
  record the demo flow as a manual runbook under `docs/usage/` instead.

## Acceptance checks

- Chosen scripts run green against a fresh v0.27.2 deployment and regenerate their
  artifacts (screenshots/demo video/seeded KB), or are deleted with the README/docs
  references to them removed in the same change set.
- No `/home/xiaozhou` or `localhost:9222` strings remain in any retained script.
- New-route behavior is documented in the same change (route map in `docs/usage/` or the
  runbook).

## Why deferred

The 2026-09-27 audit was read-only docs sync, and the fix needs a live RAGFlow + browser
environment to verify against — same dependency as
[`2026-09-27-embedding-blocker-verification.md`](2026-09-27-embedding-blocker-verification.md).
Recorded so the next environment owner fixes or retires them in one bounded pass instead
of rediscovering each breakage.
