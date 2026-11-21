# Complete Workspace and RAGFlow Demonstration

| | |
|---|---|
| **Date started** | 2026-11-17 |
| **Owner** | Codex |
| **Status** | `Complete` |
| **Related** | [`workspaces-and-annotations.md`](../usage/workspaces-and-annotations.md), [`ragflow-workspace-route-audit.md`](../architecture/ragflow-workspace-route-audit.md), [agents-debate demo](../../../agents_debate/docs/assets/demo-video/README.md) |

## Goal

Produce checked, matching Chinese and English tutorial videos for agents-memory's real user-facing workflow: connect, choose a workspace, manage team membership, share documents, and use RAGFlow against those documents. Fix defects discovered while exercising this path and make the recordings clearly distinguish demonstrated capabilities from features outside the walkthrough.

## Context

At plan creation, the workspace guide described the then-current route audit and the narrower gateway policy. The Nov 17 capability repair updated the gateway to pass native RAGFlow operations through after workspace authorization, using the shared service identity while agents-memory remains the team membership authority. The walkthrough records the completed user-facing path and the operations demonstrated.

## Scope

- **In scope:** inspect README and agents-debate demo conventions; reproduce and fix duplicate chat-name collisions across agents-memory accounts; make an isolated demo team with two existing test identities; record, review by playback, and revise a Chinese end-to-end tutorial; update the media runbook and README links.
- **Out of scope / non-goals:** use or alter the user's personal/team data; expose credentials in footage; claim that every README feature is web-available if it is not; broad UI redesign.

## Plan (steps)

- [x] Audit README claims, existing recording conventions, active routes, and duplicate-chat root cause.
- [x] Fix and verify cross-account duplicate chat-name collision without changing visible chat titles.
- [x] Prepare disposable team, invite an existing test member, and verify both accounts' workspace access.
- [x] Record workspace entry, invite/member confirmation, document upload/parse, search, cited chat, and an executed Agent retrieval workflow.
- [x] Play back the video, inspect clarity, UI errors, captions/locale, and secret leakage; revise and repeat until clean.
- [x] Update README, usage indexes, runbook, and this plan with what the video does and does not cover.
- [x] Produce and review an English edition matching the approved Chinese walkthrough, including a successfully executed Agent workflow.

## Risks & open questions

- The shared RAGFlow service account may expose global resources beyond dataset/chat/search ownership; follow the documented route audit and do not demonstrate private data.
- Provider model configuration and document parsing must already be healthy for a full upload-to-chat take.
- README includes MCP/API/CLI and partially implemented features that cannot honestly be shown as complete web UI behavior.

## Execution log

- **2026-11-17** — Created plan. Confirmed README has seven feature groups and existing agents-debate recordings are bilingual, captioned walkthroughs. Source check found Chat API uniqueness is `(tenant_id, name)` while gateway owner markers only affect descriptions; a shared RAGFlow tenant can collide across agents-memory accounts.
- **2026-11-17** — Namespaced gateway-visible Chat titles per authenticated agents-memory account while stripping the internal suffix from user-facing names; added regression coverage. Verified the owner/member workspace flow, shared team dataset, upload/parse, retrieval, cited Chat, Search App, and member management in the live Workbench. Exercised the separate investigation-memory MCP operations and rendered their actual results into the video companion slide. Ran a temporary RAGFlow Agent workflow against the demo team dataset; verified its Retrieval call, grounded answer, and cited source in both the API result and UI. Replaced the gallery-only portion of the Chinese recording with that execution, removed an unrelated exit/reconnect transition from the ending, repositioned subtitles, and reviewed representative frames plus a full video decode. No credential appears in the committed media. The video does not claim exhaustive API/SDK/operator coverage.
- **2026-11-17** — For the final Chinese cut, deleted six unused reserved demo workspaces and their generated RAGFlow datasets under the disposable demo owner, while retaining the workspace used in the previous recording and the current final-demo workspace. Replaced stale workspace-list footage at both the initial workspace transition and owner return, then replaced the ending with a clean member-management view. Increased encode quality to CRF 15 without upscaling the native 1440×900 capture. The final video is 127.96 seconds; representative transition frames and a full decode were reviewed. No secrets were detected in the media.
- **2026-11-17 correction** — User review caught stale workspace cards in the first login-transition clip and an internal-only caption (“only the current demo team is retained”). Removed that login-transition clip, opened on the clean owner workspace list, then showed the member view; replaced the caption with user-facing guidance and retimed all subtitles. The corrected video is 121.96 seconds. Checked the opening, workspace-to-RAGFlow transition, and complete decode.
- **2026-11-17 English edition, revised after user review** — Configured the Agent from a blank workflow because the built-in starter had no model ID; connected Retrieval to the demo team dataset, mapped Agent output to Message, and ran the question “What is the default observation period for a pilot release?” The workflow returned “three business days” and cited `team_demo_brief.md`. The user caught Chinese demo data that the first English cut left visible. Renamed the retained demo workspace to “Pilot Release Demo Team,” renamed the legacy filename to `team_release_guide.md`, and disabled that legacy document so its original text cannot enter Search/Agent results. Re-recorded all affected UI clips, trimmed the Search app list before its older Chinese cards appeared, retimed captions, and reviewed representative frames across every chapter. The final video is 1440×900, 25 fps, 117.96 seconds; full decode passed. No credentials were shown and no services were restarted.

## Outcome

Delivered: [`agents-memory-workspace.zh.mp4`](../assets/demo-video/agents-memory-workspace.zh.mp4),
[`agents-memory-workspace.en.mp4`](../assets/demo-video/agents-memory-workspace.en.mp4), both SRT caption files, the Chinese poster, English memory visual, and updated media README. Both editions show the Owner adding a member, the member seeing the team, shared document upload and retrieval, Chat and Search, an executed Agent answer with its source, and the separate investigation-memory example. They are walkthroughs of these demonstrated paths, not exhaustive acceptance of every README feature.

- **2026-11-17 user review correction** — The previous cut dropped the Owner add-member action and had an awkward closing. Restored the Owner member-management and add flow at the opening, retained the member-account confirmation, replaced the report-like final line with “演示到这里。感谢观看。” and placed it at the established top subtitle position. The final Chinese cut is 117.96 seconds; the Owner add-success view and closing frame were reviewed again.
