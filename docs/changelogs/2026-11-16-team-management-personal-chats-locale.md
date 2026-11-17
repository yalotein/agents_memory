# Team management, personal chats, and locale handoff

> **Historical policy note (2026-11-17):** the connector/provider restrictions described below were superseded by native RAGFlow pass-through after workspace authorization. See the [current route behavior](../architecture/ragflow-workspace-route-audit.md).

Updated the workspace chooser so each team has a member panel. All members can view the roster;
owners can directly add an existing account by ID or remove a member. New members gain access
immediately and see the team in their workspace directory after its refresh. Existing backend
owner checks remain authoritative.

Fixed team-management requests after returning from RAGFlow: the gateway now supplies the
agents-memory key from its HttpOnly server-side workspace session for team and memory API routes.
This prevents the browser's empty in-memory key from causing `invalid Authorization header` after a
full-page navigation.

Personalized RAGFlow chats with an account marker stored in a server-hidden description prefix.
List results are filtered by account and current dataset memberships; detail, session, and
completion routes validate the owning account. The marker is removed from responses. Model
catalogue reads are limited to the configured RAGFlow service tenant, while tenant-wide connector
lists return an empty result because there is no workspace-to-connector ownership mapping.

Added a Chinese/English selector to the Workbench and apply the selected locale to RAGFlow's `lng`
local-storage setting before the native UI initializes.

## Evidence

- `python -m py_compile extensions/custom_services/langchain_agent/web_gateway.py`
- `node --check extensions/memory/web/app.js`
- `git diff --check`
- Headless Chromium: team member list opened; owner controls rendered; after entering RAGFlow and
  returning to Workbench, the member API returned 200 without a browser-held key.
- Headless Chromium: native RAGFlow Files, Chats, and Configuration pages loaded; chat list and
  Configuration APIs had no 4xx/5xx after the connector/model scope handling was corrected.
- Headless Chromium: selecting English in Workbench set RAGFlow `localStorage.lng` to `en` and
  `document.documentElement.lang` to `en`.
- No test suite was run. Chat creation/inference, actual cross-account chat isolation, and the full
  RAGFlow UI surface remain unverified.

Plan: [`../plans/2026-11-13-team-dataset-workbench-annotations.md`](../plans/2026-11-13-team-dataset-workbench-annotations.md).
