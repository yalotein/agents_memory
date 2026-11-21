# 2026-11-20 Member mode: dataset settings page leftovers and unverified browser saves

**Status:** open. Recorded by the Phase 0 exit run of the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md); not a leak
(the gateway refuses every request below), so it does not block 0.1.1.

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
