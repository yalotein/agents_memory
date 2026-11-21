# Team dataset workbench and cross-surface tool parity

| | |
|---|---|
| **Date started** | 2026-11-13 |
| **Owner** | Codex |
| **Status** | `Done` |
| **Related** | [`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md), [`../architecture/four-surface-parity.md`](../architecture/four-surface-parity.md), [`../architecture/tool-surface-parity.md`](../architecture/tool-surface-parity.md), [`../architecture/ragflow-capability-layer.md`](../architecture/ragflow-capability-layer.md), [`../../感想.md`](../../感想.md) |

## Goal

Reshape the agents-memory entry flow around a user's accessible personal/team datasets, with agents-memory as the source of team membership and authorization. Establish one shared contract for the new workspace-selection and annotation capabilities across Workbench, MCP, and Skill. Existing capabilities are inventoried for context, but this plan does not force every legacy operation onto every surface. Persistent document highlights/annotations with private/team visibility are one example of this broader parity requirement.

## Context

- The current Workbench accepts one `sk_am_` key and renders agents-memory MCP tools plus manually wired management API routes; it does not offer a unified directory of personal and team datasets.
- RAGFlow's native MCP server currently exposes three tools, while its REST/UI surface contains substantially more dataset/document/chat/agent capabilities. The agents-memory Skill and CLI intentionally expose different subsets today. Inventory is required before defining the exact product tool layer contract.
- Current corpus binding resolves one dataset per authenticated personal/team scope. RAGFlow's native dataset/team permission model is separate from agents-memory team membership.
- Team membership and shared-memory authorization are implemented in agents-memory; team scope is key-bound today.
- RAGFlow PDF search highlights are transient retrieval visuals. The current PDF selection callback is a no-op; no user annotation is persisted for teammates.
- The user confirmed: agents-memory owns team relationships; backend dataset records remain flat; the UI may visually group datasets by team; selecting a dataset should enter the RAGFlow capability workflow; annotations may be private or team-visible.
- The user requires parity for newly added features: any new option (annotation visibility is one example) must also exist in Workbench, MCP, and Skill. This does not require full one-to-one parity for legacy operations or all upstream RAGFlow tools.

## Scope

- **In scope:** an inventory of existing tool surfaces to explain current boundaries; one canonical operation schema/authorization/result contract for newly introduced capabilities; authenticated dataset discovery and selection exposed through Workbench, MCP, and Skill; UI grouping by personal/team without a repo→dataset backend hierarchy; server-side authorization using agents-memory membership; persistent document annotation/highlight records; private/team visibility; relevant docs and parity matrices. Existing CLI/API/RAGFlow differences remain intentional unless a new capability directly needs an adapter.
- **Out of scope / non-goals:** a second RAGFlow team-management source of truth; per-document or per-dataset membership ACL; backend repo hierarchy; real-time co-editing; treating transient retrieval highlights as saved annotations; changes to unrelated dirty working-tree files; reproducing unrelated RAGFlow UI features that are not part of the agents-memory product tool layer.

## Plan (steps)

- [x] Step 1 — inventory every product tool-layer capability and option exposed by the current Workbench, agents-memory MCP, RAGFlow MCP/API, Skill, and CLI; define the in-scope canonical tool contract and record each existing gap.
- [x] Step 2 — inventory dataset identity/ownership paths and define a server-side dataset directory/selection contract using the flat model and agents-memory membership authority.
- [x] Step 3 — define and implement only the new workspace-selection and annotation operations across Workbench, MCP, and Skill with matching parameters, defaults, authorization, and result/error semantics; record legacy surface differences without retrofitting them.
- [x] Step 4 — connect → choose one accessible workspace (Personal, Team A, Team B, etc.) → enter the native RAGFlow UI. Preserve the RAGFlow UI; bridge agents-memory identity through the gateway and enforce membership and workspace checks on proxied requests. Keep agents-memory membership as the authority.
- [x] Step 4a — add a member panel on each team card; all members may view it, owners may directly add an existing account or remove a member, and new members discover the team from their workspace directory.
- [x] Step 4b — restore agents-memory authorization from the server-side session for team/memory requests after native RAGFlow full-page navigation; add Workbench Chinese/English selection and pass it to RAGFlow at boot.
- [x] Step 4c — keep RAGFlow chats personal to the authenticated agents-memory account; filter chat lists and guard chat detail/session/completion routes by account and accessible workspace datasets. Allow native RAGFlow operations through the authenticated gateway using the server-held service identity.
- [x] Step 4d — connect native RAGFlow operations through the authenticated workspace gateway, preserve the dataset and account scopes, and demonstrate the workspace, document, retrieval, chat, Search, and Agent flows.
- [x] Step 5 — add persistent annotation storage/authorization with dataset/document anchors, author, selection geometry, and private/team visibility; expose the same operations/options on Workbench, MCP, and Skill.
- [x] Step 6 — update architecture/component status, usage guide, parity matrix, changelog, and [`../../感想.md`](../../感想.md); inspect the final diff while preserving pre-existing user changes.

## Initial capability inventory

| Capability surface | Current state | Parity gap |
|---|---|---|
| agents-memory MCP | 29 registered tools: existing 25 plus workspace discovery and 3 annotation operations; 26 scope-bound tools accept `workspace_id` | Current canonical surface for memory/corpus tools and the new workspace/annotation operations |
| agents-memory Workbench | Dynamically renders the agents-memory MCP catalog, plus separately wired `/agent`, A2A, team-admin, identity, and key HTTP routes | Some Workbench actions are not MCP tools; operations are split between tool proxy and manual HTTP definitions |
| agents-memory Skill | 29 verbs mapped to the current MCP catalog | Existing corpus wrappers plus workspace directory/selector and annotation commands |
| agents-memory CLI | Deliberate operator subset | No corpus operations, no `search_memory`, no structured finding/provenance writes, and no one-to-one wrapper for every MCP tool |
| RAGFlow MCP | 3 tools: `ragflow_retrieval`, `ragflow_list_datasets`, `ragflow_list_chats` | RAGFlow dataset/document/chat/agent REST/UI operations beyond these are not available through this MCP |
| RAGFlow UI/REST | Much larger user-facing capability surface: dataset/document/chunk, retrieval, chat/session, agent/workflow and model configuration | Not available as a common operation catalog across agents-memory Workbench, MCP, Skill, and CLI; team identity is also not unified |

The inventory boundary covers the integrated user-facing workspace operations (dataset discovery and selection, documents, retrieval, chat, annotation, and agents-memory shared memory/team operations). This is an audit boundary, not a mandate to reproduce every capability on every surface. RAGFlow deployment/admin internals remain out of scope.

## Design decisions and implementation

- A personal agents-memory key lists the personal and team workspaces available to that account. The server checks current membership and binds the selected workspace to its dataset.
- Each workspace currently maps to one RAGFlow dataset. The backend remains flat; the Workbench presents the accessible workspace list.
- The same-origin gateway restores the agents-memory session and forwards native RAGFlow operations with a server-held service credential. Dataset operations stay within the selected workspace, while Chat and saved Search records are account-private. Agents-memory remains the membership authority.
- Persistent annotations store document anchors, author, and private/team visibility. Workbench, MCP, and Skill use the same operations and visibility defaults.

## Execution log

- **2026-11-13** — Plan created after user approval. User clarified that new tool-layer capabilities must remain consistent across surfaces; annotation visibility was only an example. The full inventory is for context, while parity closure applies to new capabilities only.
- **2026-11-13** — Initial inventory: agents-memory MCP registers 25 tools; Workbench adds manually wired HTTP operations; Skill initially missed several existing verbs; CLI is an intentional subset; RAGFlow MCP exposes only retrieval/list datasets/list chats while its REST/UI surface is much larger. These are documented as current boundaries; no blanket retrofit is required.
- **2026-11-13** — Added Skill verbs for corpus upload/parse/document listing and index projection status; the Skill now maps all 25 agents-memory MCP tools. Added [`../architecture/tool-surface-parity.md`](../architecture/tool-surface-parity.md) with the initial cross-surface capability matrix. No tests run.
- **2026-11-13** — Step 2 contract recorded: workspace id is the authenticated user id or a `team_…` scope; team selection requires a live membership check on each request. Current code binds one dataset per scope by stable name and corpus operations reject mismatched ids. The first directory slice will list only those bound datasets using read-only lookup; arbitrary/multiple RAGFlow datasets require an explicit flat ownership mapping and are not implied by the UI.
- **2026-11-13** — Step 3 workspace slice: added read-only `find_dataset` lookup; added `list_accessible_workspaces`; added membership-checked `workspace_id` to scope-bound memory, corpus, and prompt-template tools; exposed the same selector in the Workbench and Skill CLI. Selection remains backward-compatible when omitted. The Workbench labels its legacy assistant route as key-scoped. Static syntax checks passed; no tests run.
- **2026-11-13** — Step 3/5 annotation slice: added migration 0010 and persistent annotation storage with author-only delete, team/private visibility, shared locator validation, server-bound dataset checks, and three MCP tools. Workbench exposes create/list/delete forms; Skill CLI exposes the same fields/options. Team scope defaults to team-visible; personal scope defaults to private and rejects team visibility. Locator offsets are zero-based half-open character offsets into extracted document text. Static syntax checks passed; no tests run.
- **2026-11-13** — Step 4 was open at planning time. The agreed flow is a directory of individual accessible workspaces (personal plus each team); selecting one enters the native RAGFlow UI.
- **2026-11-13** — Local login troubleshooting: `/login` returns 502 because this machine's configured Supabase Auth endpoint is `127.0.0.1:8000`, where no gateway is listening. The local `supabase-auth` container exited after its host PostgreSQL dependency became unreachable. Starting PostgreSQL requires sudo unavailable to this session; no credentials were requested or changed.
- **2026-11-13** — Scope correction after user feedback: no blanket one-to-one retrofit of existing tools. Reverted the in-progress attempt to add `workspace_id` to all legacy MCP tools; workspace selection is a focused capability mirrored to Workbench/MCP/Skill.
- **2026-11-13** — Updated the parity inventory, component status, usage guide, changelog, and product reflection with implementation boundaries. Final diff review preserved unrelated pre-existing user changes. Static catalog check confirms 29 unique MCP tools and 29 Skill verbs with no missing MCP mappings.

## Outcome

Workspace discovery/selection, native RAGFlow entry through the agents-memory-authenticated gateway, team member controls, locale handoff, scoped team files, personal chat history, and persistent annotation operations are implemented. The reviewed Chinese and English walkthroughs demonstrate the workspace flow through shared-document upload/parse, retrieval, cited chat, Search, and native Agent retrieval. The gateway uses the server-held RAGFlow credential while agents-memory remains the membership authority. New annotation operations are aligned across Workbench, MCP, and Skill.


### Historical Step 4 decision — workspace chooser then native RAGFlow (2026-11-13; revised 2026-11-17)

The user clarified the entry flow: show one list of accessible destinations (for example, Personal, Team A, Team B), let the user choose one, then enter the native RAGFlow UI for that destination. Personal/team are not separate pages or tabs inside the RAGFlow UI. RAGFlow should retain its familiar interface after entry. This section records the original design discussion; the gateway policy below records the implemented Nov 17 approach.

The Nov 13 design note proposed a same-origin gateway that authenticated the agents-memory key and selected workspace, used a server-side RAGFlow credential, and scoped dataset requests. That policy was revised on Nov 17: after agents-memory workspace authorization, native RAGFlow operations pass through by default using the shared service identity. Dataset operations remain bound to the selected workspace; chats and saved Search records retain account privacy. This implements the requested RAGFlow UI while keeping agents-memory as the team membership authority.


- **2026-11-13** — Step 4 entry-flow correction: replace the personal/team tab idea with one destination list (Personal, Team A, Team B, etc.). Selecting a destination should open the native RAGFlow UI for that dataset, with no second RAGFlow login. Workbench now acts as the workspace chooser and redirects to `/dataset/files/{dataset_id}` after gateway authorization.
- **2026-11-13** — Step 4 bridge slice: gateway accepts the agents-memory key only on workspace entry, resolves/creates the bound dataset through the existing guarded `corpus_documents` operation, stores an opaque eight-hour HttpOnly session server-side, rechecks membership on each proxied RAGFlow API request, injects the RAGFlow key server-side, filters dataset-list reads, scopes dataset/chunk routes, and verifies global document preview/image IDs against documents in the selected dataset. The platform compose passes the RAGFlow key to the gateway; the browser does not receive it. RAGFlow login routes return users to the agents-memory chooser. Python and JavaScript static syntax checks passed. Full native-UI route coverage and live browser acceptance remained open.
- **2026-11-16** — Rebuilt only the existing `agents-memory-platform` Gateway service with the workspace bridge, preserving the current platform and database containers. `/workbench` returns HTTP 200 and RAGFlow `/login` redirects to the Workbench. The browser entry is ready for user hand-check; the full authenticated workspace-to-dataset flow has not yet been manually accepted.
- **2026-11-16** — First-use empty states: the unified workspace chooser now offers create-team and accept-invitation actions; Personal remains automatically available for a personal key. Explicitly entering any scope lazily resolves/creates its dataset. Entry errors distinguish an unconfigured RAGFlow integration from failure to resolve/create a dataset. The current login form authenticates existing accounts but does not self-register new accounts.
- **2026-11-16 status (superseded by the Nov 17 walkthrough):** Backend identity bridge verified before further UI work. The active RAGFlow database initially had zero API tokens, so the configured credential was from another database and returned 401. Issued a current-instance RAGFlow API token through its token endpoint and stored it only in ignored `secrets.env`; restarted platform/gateway. Backend smoke results: agents-memory key + team membership → workspace entry/dataset resolution succeeded (200); scoped dataset list and documents API succeeded (200); temporary document upload/delete succeeded (200); unselected dataset was rejected (403); invalid agents-memory key was rejected (401); unauthorized workspace was rejected (403). No test document remains. At that point, native RAGFlow browser-operation coverage was still being reviewed; Step 4 was completed on Nov 17, as recorded below.
- **2026-11-16 status (superseded by the Nov 17 walkthrough):** User clarified team administration and sharing boundaries: owner-only member management; owner directly adds a known existing account (no invitee accept step), after which the team appears in the member's directory; files/datasets are team-shared, chats are personal. Implemented the member panel, direct add/remove controls, periodic directory refresh, server-session auth forwarding after returning from RAGFlow, chat ownership filtering, provider/connector route handling, and Workbench→RAGFlow locale handoff. Headless Chromium verified team roster and owner controls; after a full-page trip through RAGFlow, the member-list request returned 200 without a browser-held key. Files, Chats, and Configuration routes loaded without API errors after tightening provider and connector behavior; selecting English set RAGFlow `lng=en`. Python/JavaScript syntax checks and `git diff --check` passed. No test suite was run in this Nov 16 work segment. The Nov 17 walkthrough later demonstrated chat creation/inference and the workspace-to-RAGFlow user flow.


- **2026-11-17 — Step 4 completed:** the owner confirmed the native RAGFlow workspace flow is connected. The final walkthrough demonstrates login/workspace entry, owner-managed team membership, shared document upload/parse, retrieval, cited chat, Search, and Agent retrieval. Updated the gateway policy and route documentation to describe the implemented service-identity proxy, with dataset and personal Chat/Search scoping. The separate agents-memory `/agent` endpoint is not the native RAGFlow Agent workflow.
