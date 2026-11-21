# 22 · UI and UX

**Lens:** ui-ux
**Score:** **4.4 / 10**
**Bottom line:** The workbench release is a small, tidy workspace chooser that hands off to native RAGFlow, and that handoff looks fine. The workbench as a product surface is mostly hollow, though. All nine tool groups (investigations, memory, annotations, prompts, keys, A2A, assistant, team admin) are still in app.js but can never be shown: the catalog is never loaded and #workspace-tools is never un-hidden. The docs, the guide and the browser e2e still describe them as live. A new user also cannot find their own account ID, and the team flow depends on it. On top of that the UI is dark-only, i18n is half-done, and the RAGFlow begin-form mod shows raw i18n keys. Score 4.4/10.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).
- [Correction] UI-U-02 downgraded High → Medium: The quoted lines exist. The help text sends users to 'Account & keys', where the only account-ID display is the 'account' operation (GET /tenant, :28), and that operation sits in the hidden panel. The roster shows raw member.user_id (:343). The blocking half depends on UI-U-01: fixing the hidden panel restores the account-ID lookup. The independent defect is that raw IDs appear in the roster and the add form, a usability problem rather than a separate blocker, so Medium.
- [Correction] UI-U-03 downgraded High → Medium: Confirmed: /workbench/session exists only in web_gateway.py (:266, :280, :357). web_api.py serves /workbench (:83) but has no session route, so a POST there returns 404. The 404 message is a hardcoded Chinese string that skips t() even when English is selected. platform-deployment.md:119 documents /workbench on the platform. Even through the gateway, entering a workspace only redirects to native RAGFlow, so the extra damage beyond INTE-01 is a misleading, untranslated dead end on a documented path. Medium.

---

## UI/UX review: agents-memory workbench and RAGFlow navbar mod

**Scope.** I read `extensions/memory/web/{index.html, style.css, app.js, guide.html}` at `codex/agents-memory-release-2026-11-17 @ 0e8de3a`, the vendored RAGFlow UI mods (`ragflow/web/src/layouts/components/global-navbar.tsx`, `locales/en.ts`, `locales/zh.ts`, `pages/agent/form/begin-form/index.tsx`) and the gateway glue in `web_gateway.py`. I also looked at the four committed PNGs under `docs/assets/demo-video/`. I judged everything against the product purpose: a team collaboration layer whose browser surface should let members choose a workspace, manage the team, and work with shared documents, memory and annotations next to RAGFlow. Read-only: no servers were started.

**Score: 4.4 / 10.** The workspace chooser is tidy and the RAGFlow handoff works, as the search and chat screenshots show. Everything agents-memory adds beyond choosing a workspace has no reachable UI, though, and the docs say it does.

### What is good
- **Safe rendering.** All DOM goes through `element()` and textContent (`app.js:181`), and `tests/test_memory_web_api.py:121` asserts that no innerHTML-style sinks exist.
- **Key handling.** The password is cleared before the request (`app.js:258-260`). The minted key is masked with explicit Show and Copy buttons (`index.html:26`), and keys live only in tab memory.
- **Chooser card IA.** Each card shows kind, role and dataset readiness, with one clear Enter action (`app.js:286-320`). It reads well in `agents-memory-workspace-list.zh.png`.
- **Minimal, gated RAGFlow mod.** The navbar links render only when `appConf.workbenchUrl` is set, and they cover desktop, fallback and mobile with test IDs (`global-navbar.tsx:151-161, 229-240, 349-359`).
- **Language bridge.** The workbench choice reaches RAGFlow through a cookie plus an index bootstrap (`web_gateway.py:165-180, 1043-1046`).

### Findings (worst first)

**UI-U-01 (High). The nine tool groups are dead code.** `app.js:4` sets `let catalog = [];` and nothing reassigns it. `app.js:171` sets `byId('workspace-tools').hidden = true;` and no line ever sets it false. Main used to call `catalog = (await api('/memory/tools')).tools; ... renderGroup('investigation')`, and the release removed that. Investigations, memory, annotations, prompts, keys, A2A and assistant are therefore unreachable in the browser. Several places still describe them: `tool-surface-parity.md:21` ("Dynamic MCP tool form"), `platform-deployment.md:126`, `guide.html:16/30/62-71`, and `run_workbench_browser_e2e.py:197`, which clicks hidden `[data-group]` buttons. The "workspace-memory.en.png" asset is a static slide labelled "MCP / CLI · real recorded operations", not UI.

**UI-U-02 (High). Team onboarding requires a raw account ID nobody can see.** `app.js:372` tells owners to enter the ID "shown under Account & keys", but that panel is hidden. The roster renders `${member.user_id}` (`app.js:343`), which the screenshot shows as `sub-provision-test · owner`. Without curl, a new member cannot learn their own ID.

**UI-U-03 (High). The platform-only workbench dead-ends.** `web_api.py:83` serves `/workbench`, but `/workbench/session` exists only in the gateway (`web_gateway.py:280`). Clicking Enter therefore shows a Chinese-only message (`app.js:425`: "当前页面没有经过 RAGFlow 网关…"), while `platform-deployment.md:119` documents this path as working.

**UI-U-04 (Medium). Inside RAGFlow, nothing shows which workspace is active.** The gateway injects only `workbenchUrl` (`web_gateway.py:1033`). The navbar spends a pill on "工作空间指南" (`global-navbar.tsx:151`), bringing primary nav to 9 items, but never shows "Team A" or "Personal". That is risky in a product whose core promise is personal versus shared scope.

**UI-U-05 (Medium). Raw i18n keys in the RAGFlow Begin node.** `begin-form/index.tsx:31` calls `t('flow.conversationalModeShort')`, but the keys were added under `knowledgeDetails` (`en.ts:485`, `zh.ts:432`). The dropdown shows "Conversational · flow.conversationalModeShort".

**UI-U-06 (Medium). i18n is half-done.** Chinese-only: `app.js:240` `'操作完成。'`, `:266`, `:329`, `:387`, `:403`, `:435`, `:468`. English-only: `:243` `'No records found.'`, `:451` `'Working…'`. `index.html:2` is static `lang="en"` over Chinese copy, aria-labels are Chinese, `server.py:1600` returns `"Personal"`, and the English guide has 4 of the 8 sections.

**UI-U-07 (Medium). Dark-only.** `style.css:1` sets `:root { color-scheme: dark; ...}` with no light palette, while RAGFlow beside it has a day/night toggle. This fails the Day/Night requirement.

**UI-U-08 (Medium). Feedback and destructive states.** `#status` sits after the tall card (`index.html:50`), so errors appear below the fold. `api()` calls `response.json()` unguarded (`app.js:177`). Remove-member has no confirmation (`app.js:347`), and Connect has no loading state.

**UI-U-09 (Medium). The guide makes a false safety claim.** `guide.html:108` says "The gateway blocks those global APIs to protect other workspaces", but `web_gateway.py:864` says "pass native RAGFlow operations through by default".

**UI-U-10 (Low). Hierarchy and CSS hygiene.** `style.css:58` makes every card button primary, so "收起团队成员" looks the same as "进入空间". Grid stretch leaves an empty, tall Personal card. `.workspace-switcher` is defined three times, and `.workspace-kind-tabs` and `#workspace-picker-help` are unused. The visual language does not match RAGFlow's pill and token system.

**UI-U-11 (Low). Accessibility.** The add-member input has no associated label (`app.js:366-369`). The Remove buttons carry no member context. The 20 s refresh (`app.js:326-328, 472`) re-renders the list, closing an open panel and wiping typed input under `aria-live`.

**UI-U-12 (Low). One-way language sync.** `web_gateway.py:1045` overwrites RAGFlow's `lng` on every index load, so a language chosen in RAGFlow's own picker reverts on reload.

### Lead verification

| Lead | Verdict (UI lens) | Notes |
|---|---|---|
| L4 gateway pass-through | Confirmed, plus a copy contradiction | The guide claims blocking (UI-U-09) |
| L6 surface parity | Extended | The Workbench column is effectively empty too, not just the CLI (UI-U-01) |
| L9 vanilla JS, 'zh' default, hand-listed routes | Confirmed and sharpened | The hand-listed routes in `management` are unreachable. Default `zh` at `app.js:13` with `lang="en"` at `index.html:2` |
| L10 dist not built | Not re-checked | The navbar mod can only be seen after a RAGFlow web build |
| L11 demo assets | Confirmed | `workspace-memory.en.png` is a slide, not product UI |
| L8 HANDOFF stale | Consistent | The guide and parity docs are stale in the same way |

### Recommendations
1. Decide chooser versus workbench, and make the code, guide, parity docs and e2e agree.
2. Show identity and context: an account-ID chip on the chooser and an active-workspace chip in the RAGFlow nav.
3. Fix the begin-form locale placement (12 lines).
4. Route all strings through `t()`, make `lang` dynamic, and add a light theme.
5. Put feedback inline, confirm before remove, and make `api()` JSON-safe.

**The three UI changes with the highest user payoff:** (1) a workspace-scoped "Memory & team" panel restoring annotations, keys (with your account ID) and memory search; (2) an active-workspace chip in the RAGFlow navbar in place of the guide pill; (3) light/dark theming plus complete EN/CN coverage.

### What this role would do first
Settle the fate of `#workspace-tools`. A ~25-line restore, which fetches `/memory/tools` after workspace selection and un-hides the panel with only annotations, keys and memory search, turns the workbench from a redirect page into the collaboration surface the docs describe. The guide, parity docs and e2e should be rewritten in the same change so they match.
