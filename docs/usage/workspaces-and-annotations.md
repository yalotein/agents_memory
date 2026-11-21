# Workspaces and document annotations

This guide covers the workspace directory, team management in the browser, and persistent
document annotations. The agents-memory MCP server and Skill use the same workspace checks,
visibility defaults, and annotation fields. The browser app at `/workbench` is a set of task
screens (Sign in, Workspaces, Team, Annotations, Memory, Access keys) in English and Chinese,
light and dark; it has no tool console.

## Sign in

Open `http://<host>:18081/workbench` (the Web Gateway) and sign in with your email and password.
The app calls `POST /am/v1/auth/session`, hands the returned session token to
`PUT /workbench/session`, and forgets it; **no access key is created at sign-in**.

- **Forgot password** and **Email me a sign-in link** swap the password field for one email field.
  The answer is always the same neutral "we sent a link" text, whether or not the account exists.
  Without mail configured the server answers 503 `MAIL_NOT_CONFIGURED`; an operator can print a
  link instead with `am --profile local accounts link <email> --purpose reset` (or `--purpose magic`).
- A link opens `#/auth/magic`, `#/auth/reset` or `#/auth/invite`. The app removes the token from
  the address bar before any call. A reset or invite link asks for a new password (12 to 256
  characters, typed twice). A used or expired link shows `LINK_INVALID` with a way back to Sign in.
- **Use an access key instead** takes a personal access key. A pinned key cannot open a session
  (403 `PINNED_KEY_NOT_ALLOWED`). There is no sign-up link: an operator or a team owner creates
  the account ([accounts.md](accounts.md)).

Sessions are stored in Postgres, so they survive a gateway restart. They end after 8 hours, at
Sign out (`DELETE /workbench/session`, which also revokes the session token), or as soon as the
platform rejects the credential (`NO_SESSION`).

## Workspaces screen

One card per workspace, personal first. A card shows the name, kind and your role, the member
count (teams), and whether the dataset exists yet. **Open** enters the workspace: the gateway
prepares or resolves its server-bound RAGFlow dataset on first entry (503 `RAGFLOW_UNAVAILABLE`
if it cannot), then the browser goes to the native RAGFlow dataset page in the same origin.
Switching workspaces re-uses the session's sealed credential and rotates the cookie. Team cards
also link to **Manage team**. **Create team** asks for a name; you become its owner.

**Gateway-absent mode.** The platform also serves the app on its own port (`:8009/workbench`).
There you sign in with a personal access key (kept in the tab's memory only), and the cards
show no Open button: opening a workspace in RAGFlow needs the gateway, and a note says so.

## Team screen

The roster lists each account (email, or account ID), its role and when it was added; your own
row says "(you)". Every member can see the roster and the retention policy.

- **Add member** (owners): type an email. An existing account joins at once. An unknown email
  becomes a pending account, shown with a **Pending** badge, and is mailed a set-password link;
  with `MAIL_BACKEND=none`, print the link with
  `am --profile local accounts link <email> --purpose reset`. **Details** reveals an Account ID
  field for adding by id.
- **Roles** (owners): choosing Owner on another row transfers ownership after a confirmation
  (you become a member); choosing Member on another owner demotes them.
- **Remove…** (owners) asks for confirmation. Removal is immediate and revokes that member's
  pinned keys for the team in the same transaction; a re-added member mints new keys.
- **Leave team** appears on your own row only. The last owner cannot leave (409 `LAST_OWNER`);
  transfer ownership first.
- **Data retention** (owners edit, members read): memory days, and document days (empty keeps
  documents). **Run cleanup…** first shows a dry-run count, then deletes on confirmation.
- **Delete team…** asks you to type the team name. The team is archived at once; its memories,
  annotations and datasets are purged at the next cleanup.

The Workspaces and Team screens reload every 20 seconds and when the tab becomes visible again,
except while a dialog is open or you are typing in a form. A member who is removed loses the team
card on the next reload.

## Annotations, Memory and Access keys screens

Annotations and Memory act in the workspace chosen in the select at the top of the screen. It
starts at the session's workspace (or your personal one); changing it does not change the gateway
session or the workspace open in RAGFlow.

**Annotations.** A select lists the documents of the workspace's dataset by file name (the first
100), followed by the annotations on the chosen document. With no documents the screen says so.
**New annotation** opens a dialog: document, quoted text, comment, visibility (team workspaces
only; Team members by default, or Only me), and an optional **Position** with page, start and end
character. Start and end must be filled together, and the end must come after the start. No field
asks for an id or JSON. **Delete…** appears on your own annotations, and, for a team owner, on
every team-visible annotation; it asks for confirmation and the toast names the annotation.

**Memory.** The **Notes** tab lists your notes across all threads, newest 20 first, with a text
search (a substring match on the note, so it works while RAGFlow is down), **Add note** (text and
kind) and **Delete…** on each row. Deleting is soft: the content is removed and an audit record is
kept. Rows carry no author, so Delete… shows on every row and the server enforces who may delete
(the author, or a team owner); a refused delete shows the server's message on the screen. The
**Investigations** tab is read-only: agents record investigations, and choosing one shows its
findings (decided or open), the ruled-out directions and the sources summary.

**Access keys.** A table of your keys: name, pinned workspace and created time, with **Rotate** and
**Revoke…** on each row (both confirm first). **Create key…** asks for a required name and a
workspace to pin to ("Not pinned" first; only team workspaces can be pinned). The new key, or the
replacement after Rotate, is shown once in a read-only field with **Copy**; it stays until you
press **Saved it**, which clears it. **Details** shows your account ID with Copy. Keys are for
agents, the MCP server and the CLI; people sign in with email.

**Not in the app, on purpose.** There is no tool console and no agent, A2A or prompt-template
screen. Agents use the MCP tools, the Skill or the CLI for those; chat lives in RAGFlow **Chats**.

RAGFlow document datasets are shared within a team. Chat records remain personal to the
agents-memory account even when the user enters a team workspace. Choose Chinese or English in the
header; the same locale is applied when RAGFlow loads.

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

Agents can call `list_workspaces` (Skill: `list-workspaces`) to get the same directory.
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

## Datasets

From 0.3.0 a workspace holds one **default** document dataset plus up to 19 **named** ones: at
most 20 document datasets per workspace, the default included (owner decision 15).

- **Default and named.** The default dataset is created on the workspace's first document call
  and shows as "General" ("通用" in Chinese) until an owner renames it. It cannot be deleted
  (409 `CONFLICT`). Named datasets are created by an owner; "General" is a reserved name.
- **Owner-only writes.** Creating, renaming and deleting a named dataset are owner-only (403
  `OWNER_REQUIRED` for a member; a pinned key gets 403 `PINNED_KEY_NOT_ALLOWED`). The 21st
  dataset is 409 `DATASET_LIMIT_REACHED`. A delete asks for the dataset name, removes the RAGFlow
  dataset first and then its annotations; it is irreversible and audited. Every member can list
  and open every dataset of the workspace.
- **Names live in agents-memory only.** Names (1 to 64 characters, unique per workspace,
  case-insensitive) are stored in Postgres; RAGFlow keeps an opaque name, and the gateway shows
  the Postgres name inside RAGFlow. Renaming in RAGFlow is not synced back. There is no
  per-dataset retention: retention and team purges cover every dataset of the workspace.
- **Routes and CLI.** `GET|POST /am/v1/workspaces/{workspace_id}/datasets`,
  `PATCH|DELETE /am/v1/workspaces/{workspace_id}/datasets/{dataset_id}` (delete takes
  `{"confirm_name": "<name>"}`). CLI: `am --workspace <team-id> datasets list`, and
  `datasets create <name>`, `datasets rename <dataset-id> <name>` and
  `datasets delete <dataset-id>` (it asks for the name; `--yes` skips the prompt).
- **Selecting a dataset.** `upload_document`, `parse_document`, `list_documents`,
  `search_documents`, `create_annotation` and `list_annotations` take an optional `dataset_id`
  (CLI and Skill flag `--dataset-id`). It must be a dataset of the selected workspace (otherwise
  `NOT_FOUND` with `details.object="dataset"`); `list_workspaces` returns each workspace's
  `datasets[]`. Without it, uploads go to the default, listing and search cover every dataset of
  the workspace, and parse and annotate find the document wherever it is. The agent's retrieval
  searches every dataset too. When datasets use different embedding models, each is searched
  separately and the result carries the `MIXED_EMBEDDINGS` warning.
- **Workbench.** Each workspace card shows the dataset count and a **Datasets…** button. The dialog
  lists the datasets with **Open** (enters the workspace with that dataset in RAGFlow); owners
  also get **Create dataset**, **Rename** and **Delete dataset…** (type the name to confirm). On
  the **Annotations** screen a dataset select ("All datasets" or one dataset) scopes the document
  list, the annotations and new annotations.

## Save and retrieve annotations

Annotations are attached to the selected workspace's server-bound dataset and a document id.
Create one with a quote, a comment, or both. Team workspaces default to `team` visibility;
personal workspaces are always `private`. In a team workspace, explicitly select `private` to
keep an annotation visible only to its author. Listing returns team-visible annotations and the
caller's own private annotations. Deletion is limited to the author; a team owner may also
delete team-visible annotations (audited).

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

## Annotating in the document viewer

The RAGFlow PDF, text and Markdown previewers show the same annotations, when you reach RAGFlow
through the Web Gateway with a workspace selected. The viewer reads the workspace once, when it
opens, and calls the annotation tools through the gateway session. The panel appears wherever
RAGFlow previews a document: the document view, a dataset's chunk page, the dataflow result
page and the Search result preview.

- **Create.** Select text in the document and choose **Annotate**. Write a **Comment** and pick
  the visibility: **Team members** is the default in a team workspace; personal workspaces are
  always **Only me**, so the choice is not shown there. Save stores the quote and its position.
- **Browse.** The **Annotations** button opens a panel with the notes on this document. Each row
  shows the author as **You** or **Teammate**, the visibility, the quote and the comment; PDF rows
  also show the page. **Show in document** scrolls to the passage.
- **Delete.** **Delete…** appears on your own notes, and for workspace owners also on
  team-visible notes by others. Deletes are **irreversible**. Every delete is audited by verb,
  actor and ids; the audit row keeps no annotation content.
- **Refresh.** The list refreshes every 15 seconds while the tab is visible, and right after
  your own create or delete.
- **Keyboard.** Tab to **Annotations** and press Enter, then **New annotation**, type the
  comment, and press Enter on **Save**. A draft from a selection you clicked away from is
  restored in that form.
- **Re-parsing.** Re-parsing a document keeps its notes: the preview serves the stored file,
  and text notes re-anchor by their quote (the nearest match to the stored offset wins).
- **Stale tabs.** A tab cannot post into another workspace: the workspace is fixed when the
  viewer opens, and create checks that the document belongs to that workspace.

Known limits:

- No area selection and no selection across PDF pages; select text on one page at a time.
- PDF notes without rectangles (for example ones written by an agent) list as "Page N" with
  no inline highlight.
- Text and Markdown highlights use the CSS Custom Highlight API: Chrome 105+, Safari 17.2+ or
  Firefox 140+. Older browsers still list the notes in the panel.
- When a `.md` file fails to load, the viewer shows no panel.
- Authors show as **You** or **Teammate**, not by name.
- Server messages in Traditional Chinese use the Simplified Chinese `message_zh` text.

## Locator format

`locator` is a JSON object. The `quote` is authoritative: the viewer anchors a note by its
quote first and treats the locator as a hint. `page` is a 1-based page number. `start_offset`
and `end_offset` must be supplied together and are zero-based, half-open offsets into the text
as the viewer renders it, counted in UTF-16 code units (as the browser counts them). Optional
`rects` is a list of up to 50 page-relative rectangles; each rectangle has `x`, `y`, `width`,
and `height`, normalized to the 0..1 page range, and requires `page`. PDF notes keep only
`page` and `rects`. An empty locator is allowed for a document-level note.

Each `list_annotations` row carries two booleans: `mine` (the caller wrote it) and
`can_delete` (the caller is its author, or a team owner and the row is team-visible). The
viewer uses `can_delete` to show the delete control; the server enforces the same rule.

## Using RAGFlow from a Workspace

The native RAGFlow interface remains available after choosing a Workspace. Use **Dataset → Files**
to upload and parse shared documents, **Search** to create a personal saved search over the selected
dataset, and **Chats** to ask questions with a personal chat history. Team members share the team's
dataset files; Search apps and chats are private to the agents-memory account. A short task guide is
linked from the RAGFlow navigation and the Workbench.

**A teammate's Search link answers 403.** In a team workspace the gateway lists only your own
Search apps and owner-checks every Search id (`/searches/<id>`, its completions, and the
Search id in mindmap, recommendation and retrieval requests). Opening a link to a Search
another member created returns 403 `OUTSIDE_WORKSPACE` from the gateway, not from RAGFlow, and
the page shows no results. This is intended: the dataset files are shared, so create your own
Search over the same dataset to get the same answers.

The workspace gateway restores the verified agents-memory session for native RAGFlow operations.
Dataset operations use the selected Workspace; team dataset files are shared, while chats and saved
Searches are private to the signed-in agents-memory account. The gateway uses the configured
RAGFlow service identity for native operations. The 2026-11-17 walkthrough demonstrates chat,
Search, and Agent retrieval through the workspace entry. See the [RAGFlow Workspace route
audit](../architecture/ragflow-workspace-route-audit.md) for the implemented gateway behavior.

**Language.** The language follows the last choice made in either UI. Choosing English or Chinese
in the Workbench (`PUT /workbench/language`, 204) sets the `am_ui_language` cookie, and RAGFlow
loads in that language. Choosing English or Simplified Chinese in RAGFlow sets the same cookie, so
the Workbench follows on its next load. Any other RAGFlow language (for example Traditional
Chinese or Japanese) clears the cookie: RAGFlow keeps it, and the Workbench reads Traditional
Chinese as Chinese and otherwise falls back to the browser language. Open Workbench tabs switch
together without a reload.

The MCP server and Skill expose annotation create/list/delete operations. Supply a quote
and document locator when creating an annotation; choose private or team visibility for the saved
record.
