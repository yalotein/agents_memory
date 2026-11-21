# 2026-11-20 Member mode: dataset settings page leftovers and unverified browser saves

**Status:** resolved 2026-11-21 (rescue R4). Recorded by the Phase 0 exit run of the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md); not a leak
(the gateway refuses every request below), so it did not block 0.1.1.

## Resolution (R4, 2026-11-21)

Re-checked after P10 (each workspace has its own RAGFlow tenant): the gateway still denies
`/connectors` and `/providers` (`extensions/platform/gateway/policy.py`, `DENIED_FAMILIES`), and a
workspace tenant has no chat default when the operator sets no chat model
(`extensions/memory/ragflow_models.py`), so items 1 and 2 still applied.

- `ragflow/web/src/pages/dataset/setting/python/index.tsx`: the data-source section renders only
  once `conf.json` has loaded and member mode is off (gating on `workbenchUrl` alone still sent
  one `GET /connectors` before `conf.json` arrived).
- `ragflow/web/src/hooks/use-warn-empty-model.tsx`: in member mode the reminder's Confirm only
  closes it; no redirect to `/user-setting/model`.
- Ledger: [`ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md) "2026-11-21 member mode dataset
  settings (R4)". Jest: `member-mode.test.tsx` (3 passed), `use-warn-empty-model.test.tsx`
  (2 passed).

Browser check as a team member through the gateway (QA slot 3, platform `:8039`, gateway
`:18131`, fresh build of this tree):

- With a chat default: 0 "Link data source" controls, 0 `/connectors` or `/providers`
  requests, Save sent 1 `PUT /api/v1/datasets/<own>` (HTTP 200, code 0), dataset name unchanged
  and permission `me` after it; `POST /api/v1/chat/mindmap` on the team dataset (one parsed
  document) returned code 0 with children.
- Without a chat default (platform started without `OPENROUTER_CHAT_MODEL`): the reminder
  showed; Confirm closed it and the page stayed on `/dataset/configuration`; 0 `/connectors` or
  `/providers` requests; Save 1 `PUT`, code 0.

## What is wrong

A browser walk as a team member through the gateway on `:18081` (2026-11-20, `36158e9`) showed:

1. The dataset settings page (`/dataset/configuration/<id>`) still shows the **link data source**
   button and calls `GET /api/v1/connectors`, which the gateway answers with 403
   (`gateway/policy.py`, connectors are a denied family). Member mode
   (`ragflow/web/src/layouts/components/global-navbar.tsx`, `visibleMenuItems`) hides the navbar
   entries only, not this in-page control.
2. When the shared tenant has no default chat model, the settings page opens the "add an
   Embedding model and LLM" reminder. Its confirm button sends the member to
   `/user-setting/model`, which member mode does not list and whose `GET /api/v1/providers`
   calls the gateway refuses with 403.
3. Not verified in a browser on the local stack, because it has no default chat model: the
   dataset settings **Save** (the submit button sent no request) and the search-page **mind
   map**. The equivalent HTTP calls pass: `PUT /api/v1/datasets/<own>` returns 200 and keeps the
   `agent-memory::` name and `me` permission (P0-4 live check), and the binding name was intact
   after the walk.

Verified fine in the same walk: the navbar hides Agents, Memories and Files; the home page shows
only the Chats and Search tabs; the dataset files page lists the team document with no 4xx.

## Risk

Confusing dead ends for members (a button that fails, a redirect to an empty settings page).
No data is exposed.

## Proposed fix

- Hide the data-source control on the dataset settings page when `appConf.workbenchUrl` is set,
  in the same style as `visibleMenuItems`, and record it in `ragflow/UPSTREAM.md`.
- In member mode, make the no-model reminder text-only (no redirect), since members cannot
  configure models.
- Repeat the browser save and mind-map checks on a stack with a default chat model.

## Acceptance

- Jest test: the settings page renders no data-source control in member mode.
- Browser as a member: no `/connectors` or `/providers` request; settings Save sends one
  `PUT /api/v1/datasets/<own>` that returns code 0; mind map returns code 0.
