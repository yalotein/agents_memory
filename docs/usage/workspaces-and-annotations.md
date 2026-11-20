# Workspaces and document annotations

This guide covers the new workspace directory and persistent document annotations. The
agents-memory MCP server and Skill use the same workspace checks, visibility defaults, and
annotation fields. The Workbench is the workspace chooser: it lists workspaces, shows team
members and creates teams. It has no tool console; task screens arrive in 0.2.0.

## Sign in and enter a workspace

Open the browser through the Web Gateway (default port `18081`) and sign in with your email and
password. Sign-in sends the native session token to `PUT /workbench/session`, which opens your
personal workspace; **no access key is created at sign-in**. Access keys are for agents (the MCP
server, the Skill, the CLI); a personal key can also open a session, but a pinned key cannot (403
`PINNED_KEY_NOT_ALLOWED`). Choose a destination to enter it: the gateway prepares or resolves
that workspace's server-bound RAGFlow dataset on first entry (503 `RAGFLOW_UNAVAILABLE` if it
cannot), then opens the native RAGFlow dataset UI in the same browser origin. Switching
workspaces re-uses the session's sealed credential and rotates the cookie. Sessions are stored in
Postgres, so they survive a gateway restart; they end after 8 hours, at sign-out
(`DELETE /workbench/session`, which also revokes the session token), or as soon as the platform
rejects the credential (`NO_SESSION`).

Each team card has a **View team members** panel. All team members can view the member list. Only
an owner sees the controls to add or remove members. Owners add an existing account by its account
ID; the new membership is active immediately, and the account sees the team on its workspace list
refresh. The list refreshes every 20 seconds while the chooser is open. Removing a member revokes
future dataset access through the normal membership check. Removing a member revokes that
member's team keys in the same transaction; a re-added member mints new keys. Existing
deployments are backfilled by migration 0011. The team must retain at least one owner.

RAGFlow document datasets are shared within a team. Chat records remain personal to the
agents-memory account even when the user enters a team workspace. The gateway applies the verified
account and selected workspace to native RAGFlow requests, and sends the configured RAGFlow
credential from the server. Native connector and model settings use the configured RAGFlow service
identity. Choose Chinese or English in the Workbench header; the same locale is applied when
RAGFlow loads.

There is no public sign-up: an operator or a team owner creates the account
([accounts.md](accounts.md)).

The gateway keeps the credential sealed in `agents_memory.gateway_sessions` and sets an HttpOnly,
SameSite=Strict cookie that carries only a random id. It checks current workspace membership on proxied RAGFlow API requests and sends
the configured RAGFlow key only from the server. The browser never receives that RAGFlow key. The
gateway filters dataset lists, scopes dataset/document/chunk operations, validates global ingest
requests against documents in the selected dataset, and checks global document/image IDs against
that dataset. Personal chats use a server-hidden account marker and are checked against the
account's current workspace memberships. Native RAGFlow Agent, Memory, global file, API-token,
connector, model-provider, tenant and admin operations are not workspace-scoped, so the gateway
refuses them with 403. Sessions expire after eight hours and survive gateway restarts and any
worker count.

Agents can call `list_accessible_workspaces` (Skill: `workspaces`) to get the same directory.
Pass a returned `workspace_id` to scope-bound memory, investigation, corpus, prompt-template, and
annotation calls. The server checks team membership on each request. Omitting `workspace_id`
keeps the key's existing scope. A team key remains restricted to its own team; use a personal key
to choose among personal and joined-team workspaces.

From the CLI, `am workspaces list` shows the same directory, and the global `--workspace <id>`
flag (or `AM_WORKSPACE`) fills `workspace_id` on every data command, for example
`am --workspace <team-id> documents search coupling` or `am annotations list --workspace <team-id>`.

The Workbench is the entry point and workspace chooser. The RAGFlow UI is the document work
surface. Agents-memory remains authoritative for membership and persistent annotations; the
RAGFlow dataset is the document-processing tool layer.

`POST /am/v1/agent/messages` takes the same selector: a personal key plus `workspace_id` runs the
turn in that team (live membership checked), and a pinned key always runs in its own team (any
other `workspace_id` is 403 `PINNED_KEY_NOT_ALLOWED`). The response echoes `workspace_id`.

## Save and retrieve annotations

Annotations are attached to the selected workspace's server-bound dataset and a document id.
Create one with a quote, a comment, or both. Team workspaces default to `team` visibility;
personal workspaces are always `private`. In a team workspace, explicitly select `private` to
keep an annotation visible only to its author. Listing returns team-visible annotations and the
caller's own private annotations. Deletion is limited to the author.

Postgres owns annotations, so availability differs by operation:

- Listing and deletion read Postgres only. They work while RAGFlow is down, and a dataset rebind
  never hides annotations: each row keeps its `dataset_id` as information, not as a filter.
- A list without `document_id` returns every annotation visible to you in the workspace.
- Create needs RAGFlow to confirm that the document exists in the workspace dataset. An unknown
  document returns `NOT_FOUND`; when RAGFlow cannot be reached the call returns `degraded: true`
  and writes nothing. A workspace with no documents dataset returns `NOT_FOUND`; create never
  creates a dataset.
- The Skill's `list-annotations` takes `--document-id` as optional, like the MCP tool.

The common MCP operations are `create_annotation`, `list_annotations`, and `delete_annotation`.
The Skill commands are:

```sh
python extensions/claude-code-skills/agents-memory/memory_client.py list-workspaces
python extensions/claude-code-skills/agents-memory/memory_client.py create-annotation \
  --workspace-id team_<id> --document-id <document-id> \
  --quote "selected text" --body "why this matters" \
  --locator '{"page": 2, "start_offset": 15, "end_offset": 28}'
python extensions/claude-code-skills/agents-memory/memory_client.py list-annotations \
  --workspace-id team_<id> --document-id <document-id>
```

The `workspace_id` and `dataset_id` are selectors/confirmations, not grants. The server resolves
the authenticated user's access and the dataset binding. An explicitly supplied dataset id must
match the bound dataset.

## Locator format

`locator` is a JSON object. `page` is a 1-based page number. `start_offset` and `end_offset`
must be supplied together and are zero-based, half-open character offsets into extracted
document text. Optional `rects` is a list of up to 50 page-relative rectangles; each rectangle
has `x`, `y`, `width`, and `height`, normalized to the 0..1 page range, and requires `page`.
An empty locator is allowed for a document-level note.

## Using RAGFlow from a Workspace

The native RAGFlow interface remains available after choosing a Workspace. Use **Dataset → Files**
to upload and parse shared documents, **Search** to create a personal saved search over the selected
dataset, and **Chats** to ask questions with a personal chat history. Team members share the team's
dataset files; Search apps and chats are private to the agents-memory account. A short task guide is
linked from the RAGFlow navigation and the Workbench.

The workspace gateway restores the verified agents-memory session for native RAGFlow operations.
Dataset operations use the selected Workspace; team dataset files are shared, while chats and saved
Searches are private to the signed-in agents-memory account. The gateway uses the configured
RAGFlow service identity for native operations. The 2026-11-17 walkthrough demonstrates chat,
Search, and Agent retrieval through the workspace entry. See the [RAGFlow Workspace route
audit](../architecture/ragflow-workspace-route-audit.md) for the implemented gateway behavior.

The MCP server and Skill expose annotation create/list/delete operations. Supply a quote
and document locator when creating an annotation; choose private or team visibility for the saved
record.
