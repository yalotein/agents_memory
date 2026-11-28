# Workspaces and document annotations

This guide is for people who use agents-memory in a web browser. It shows how to sign in,
pick a workspace, manage a team, organize documents into datasets and leave notes on
documents. The second half covers the same features for AI agents, the `am` command line
and the HTTP API.

## Words used in this guide

| Term | Meaning |
| --- | --- |
| **Workbench** | The agents-memory web app at `/workbench`. It has the screens Sign in, Workspaces, a workspace home (Members, Memory, Documents, Access keys), Annotations and Access keys, in English and Chinese, light and dark. |
| **Workspace** | Where your documents, notes and memories live. Everyone has a *personal* workspace, and each team has one *team* workspace. |
| **Team** | A group of accounts that share a team workspace. Each member is an *owner* or a *member*; owners manage the team. |
| **Dataset** | A collection of documents inside a workspace. RAGFlow parses and searches the documents in a dataset. |
| **Tenant** | The private space RAGFlow keeps for each workspace, so one team never sees another team's files. |
| **Session** | What you get when you sign in. It lasts up to 8 hours. |
| **Access key** | A long-lived key (it starts with `sk_am_`) that agents, the MCP server and the CLI use instead of a password. A *pinned* key works in one team workspace only. |
| **Annotation** | A note attached to a document: a quoted passage, a comment, or both. |
| **Visibility** | Who can see an annotation: **Team members** (`team`) or **Only me** (`private`). |
| **Web Gateway** | The address people open in the browser (port `18081`). It serves the Workbench and RAGFlow's pages, and keeps each workspace's documents apart. |

The agents-memory MCP server and the Skill use the same workspace checks, visibility
defaults and annotation fields as the Workbench.

## Sign in

Open `http://<host>:18081/workbench` and sign in with your email and password. There is no
sign-up link: an operator or a team owner creates your account (see
[accounts.md](accounts.md)). Signing in does not create an access key.

Other ways to get in:

- **Forgot password** and **Email me a sign-in link** replace the password field with a
  single email field. You always see the same neutral "we sent a link" message, whether or
  not the account exists. If the server has no email set up, it answers 503
  `MAIL_NOT_CONFIGURED`. An operator can then print a link for you with
  `am --profile local accounts link <email> --purpose reset` (or `--purpose magic`).
- **A link from an email** opens `#/auth/magic`, `#/auth/reset` or `#/auth/invite`. The app
  removes the token from the address bar before it does anything else. A reset or invite
  link asks you to type a new password twice (12 to 256 characters). A used or expired link
  shows `LINK_INVALID` and a way back to Sign in.
- **Use an access key instead** signs in with a personal access key. A pinned key cannot
  open a session (403 `PINNED_KEY_NOT_ALLOWED`).

Your session is stored in Postgres, so it survives a gateway restart. It ends after 8 hours,
when you click **Sign out**, or as soon as the platform rejects your credential
(`NO_SESSION`).

What happens behind the scenes: the app calls `POST /am/v1/auth/session`, hands the returned
session token to `PUT /workbench/session`, and then forgets it. Sign out calls
`DELETE /workbench/session`, which also revokes the session token.

## The app bar, the look and the keyboard

The app bar is one row: the wordmark, the workspace switcher, the four areas (Workspaces,
Annotations, Memory, Access keys) and the account menu. The account menu holds your email,
**Language**, **Theme** (Light, Dark or System; a new browser starts on System, and System
with no preference is dark), **Guide** and **Sign out**. The theme is stored per browser
under the key RAGFlow uses, so both apps match. On a phone (768 px wide and less) the four
areas move to a bar at the bottom and table rows become stacked cards.

The look is the shared design of agents-memory and agents-debate: the tokens in
`agents_memory/memory/web/tokens.css` (a byte copy of the debate design's file, checked by
`scripts/design/contrast_check.py` and `tests/test_workbench_tokens.py`), square corners,
2 px borders, hard shadows, Space Grotesk and Inter served from `/workbench/fonts/`. Each
screen has one main (red) button. An error is never only a colour: it is a block with an
octagon icon and the word **Error** (错误). Destructive buttons are outlined, with an icon.
After a create, delete or save the same message appears at the top right; a success
message leaves after 5 seconds and an error stays until you close it.

Keyboard: **Skip to content** is the first stop and moves to the page heading. Every control
shows a 2 px focus outline. After you follow a link, focus moves to the new page's heading
(an opened investigation focuses its title); tabs are plain links. The account menu closes
on Escape or when focus leaves it.

## Workspaces screen

This screen shows one card per workspace, with your personal workspace first. Each card
shows the workspace name as a link, its kind and your role as tags, the member count (for
teams) and how many datasets it has.

- The workspace name opens the **workspace home** (`#/w/<workspace>`).
- **Create team** asks for a name. You become the new team's owner, and its **Members** tab
  opens with the **Add member** field focused.

**Without the gateway.** The platform also serves the Workbench on its own port
(`:8009/workbench`). There you sign in with a personal access key, which is kept only in
the tab's memory. The **Documents** tab has no **Open documents in RAGFlow** button,
because opening RAGFlow needs the gateway; a note on the screen says so.

## Workspace home

The home shows the workspace name, its kind and your role, and the tabs **Members** (team
workspaces only), **Memory**, **Documents** (when RAGFlow is set up) and **Access keys**. It
opens on Members for a team and on Memory for your personal workspace. The workspace
switcher in the app bar moves you to the same tab of the workspace you pick. The older
address `#/teams/<id>` opens the team's Members tab.

**Documents** lists the workspace's datasets (see [Datasets](#datasets)) and links to the
Annotations screen. **Open documents in RAGFlow** enters the workspace with that dataset
open in RAGFlow. On the first visit the gateway prepares the workspace's RAGFlow dataset (or
answers 503 `RAGFLOW_UNAVAILABLE` if RAGFlow cannot be reached). The browser then opens
RAGFlow's own dataset page, on the same address. Opening reuses your signed-in session and
rotates the session cookie.

## Members tab

The roster lists each member by email (or account ID), their role and when they were
added. Your own row says "(you)". Every member can see the roster and the retention
policy. The actions are:

| Action | Who | What it does |
| --- | --- | --- |
| **Add member** | Owners | Type an email. An existing account is asked to join and becomes a member once it accepts. An unknown email becomes a *pending* account, shown with a **Pending** badge, and gets an email with a set-password link. **Details** shows an Account ID field for adding someone by id. |
| **Role** | Owners | Choosing Owner on another member's row transfers ownership after a confirmation, and you become a member. Choosing Member on another owner demotes them. |
| **Remove…** | Owners | Asks for confirmation, then removes the member at once. Their pinned keys for this team are revoked in the same step. If they are added back later, they create new keys. |
| **Leave team** | You (your own row only) | The last owner cannot leave (409 `LAST_OWNER`). Transfer ownership first. |
| **Data retention** | Owners edit, members read | How many days memories are kept, and how many days documents are kept (empty keeps documents). **Run cleanup…** first shows how much would be deleted, then deletes when you confirm. |
| **Delete team…** | Owners | Asks you to type the team name. The team is archived at once. Its memories, annotations and datasets are purged at the next cleanup. |

If email is not set up (`MAIL_BACKEND=none`), print the new member's set-password link with
`am --profile local accounts link <email> --purpose reset` and send it to them yourself.

The Workspaces screen and the Members tab reload every 20 seconds, and when the tab becomes visible
again. They do not reload while a dialog is open or while you are typing in a form. A
member who is removed loses the team card on the next reload.

## Datasets

A workspace holds one **default** dataset plus up to 19 **named** datasets: at most 20
datasets per workspace, the default included.

**In the Workbench.** The **Documents** tab of the workspace home lists the datasets, each
with **Open documents in RAGFlow**. Owners also see **Create dataset**, **Rename** and
**Delete dataset…** (type the name to confirm). On the **Annotations** screen, a dataset select ("All datasets" or one dataset)
limits the document list, the annotations shown and new annotations to that choice.

**The default dataset** is created the first time the workspace touches a document. It is
shown as "General" ("通用" in Chinese) until an owner renames it. It cannot be deleted
(409 `CONFLICT`), and "General" is a reserved name for named datasets.

**Rules for named datasets:**

- Only owners can create, rename or delete them. A member gets 403 `OWNER_REQUIRED`; a
  pinned key gets 403 `PINNED_KEY_NOT_ALLOWED`. Every member can list and open every
  dataset of the workspace.
- Creating a 21st dataset fails with 409 `DATASET_LIMIT_REACHED`.
- Deleting asks for the dataset name. It removes the RAGFlow dataset first and then its
  annotations. It cannot be undone, and it is recorded in the audit log.
- Names are 1 to 64 characters and unique within the workspace, ignoring case. They are
  stored in Postgres only. RAGFlow keeps an internal name, and the gateway shows the
  Postgres name inside RAGFlow's pages. Renaming a dataset inside RAGFlow is not copied
  back.
- There is no per-dataset retention. Retention and team purges cover every dataset of the
  workspace.

**From the API and the CLI.** The routes are `GET|POST /am/v1/workspaces/{workspace_id}/datasets`
and `PATCH|DELETE /am/v1/workspaces/{workspace_id}/datasets/{dataset_id}`. A delete takes
`{"confirm_name": "<name>"}`. On the command line:

```bash
am --workspace <team-id> datasets list
am --workspace <team-id> datasets create <name>
am --workspace <team-id> datasets rename <dataset-id> <name>
am --workspace <team-id> datasets delete <dataset-id>   # asks for the name; --yes skips the prompt
```

**Choosing a dataset in agent tools.** `upload_document`, `parse_document`,
`list_documents`, `search_documents`, `create_annotation` and `list_annotations` take an
optional `dataset_id` (CLI and Skill flag `--dataset-id`). It must be a dataset of the
selected workspace; otherwise the answer is `NOT_FOUND` with `details.object="dataset"`.
`list_workspaces` returns each workspace's `datasets[]`. Without `dataset_id`:

- uploads go to the default dataset;
- listing and search cover every dataset of the workspace;
- parse and annotate find the document in whichever dataset holds it.

The agent's own retrieval searches every dataset too. When datasets use different embedding
models, each is searched separately and the result carries the `MIXED_EMBEDDINGS` warning.

## Annotating in the document viewer

You can annotate documents directly in RAGFlow's PDF, text and Markdown previews, as long as
you reached RAGFlow through the Web Gateway with a workspace selected. The annotation panel
appears wherever RAGFlow previews a document: the document view, a dataset's chunk page,
the dataflow result page and the Search result preview. The viewer reads the workspace
once, when it opens, and saves notes through your gateway session.

- **Create.** Select text in the document and choose **Annotate**. Write a **Comment** and
  pick the visibility. **Team members** is the default in a team workspace. In a personal
  workspace notes are always **Only me**, so the choice is not shown. Saving stores the
  quote and its position.
- **Browse.** The **Annotations** button opens a panel with the notes on this document. Each
  row shows the author as **You** or **Teammate**, the visibility, the quote and the
  comment; PDF rows also show the page. **Show in document** scrolls to the passage.
- **Delete.** **Delete…** appears on your own notes. Workspace owners also see it on
  team-visible notes by others. Deletes cannot be undone. Every delete is audited by action,
  actor and ids; the audit record keeps no annotation content.
- **Refresh.** The list refreshes every 15 seconds while the tab is visible, and right after
  you create or delete a note.
- **Keyboard.** Tab to **Annotations** and press Enter, then **New annotation**, type the
  comment, and press Enter on **Save**. If you selected text and then clicked away, your
  draft is restored in that form.
- **Re-parsing.** Re-parsing a document keeps its notes. The preview shows the stored file,
  and text notes re-attach by their quote (the match nearest the stored position wins).
- **Old tabs.** A tab cannot save a note into another workspace. The workspace is fixed when
  the viewer opens, and saving checks that the document belongs to that workspace.

Known limits:

- You cannot select an area, or select across PDF pages. Select text on one page at a time.
- PDF notes without highlight rectangles (for example, notes written by an agent) are listed
  as "Page N" with no highlight in the page.
- Text and Markdown highlights need the CSS Custom Highlight API: Chrome 105+, Safari 17.2+
  or Firefox 140+. Older browsers still list the notes in the panel.
- When a `.md` file fails to load, the viewer shows no panel.
- Authors show as **You** or **Teammate**, not by name.
- Server messages in Traditional Chinese use the Simplified Chinese `message_zh` text.

## Annotations, Memory and Access keys screens

The Annotations and Memory screens work in the workspace chosen in the workspace switcher
in the app bar. It starts at your session's workspace (or your personal one). Changing it does
not change your gateway session or the workspace open in RAGFlow.

The address holds what you look at, so a reload or a shared link opens the same view:
`#/w/<workspace>/annotations?dataset=<id>&document=<id>`, `#/w/<workspace>/memory/notes`
with the filters, `#/w/<workspace>/memory/investigations` and
`#/w/<workspace>/memory/investigations/<id>`. The short forms `#/annotations` and `#/memory`
open the current workspace.

**Annotations.** Pick a document from the list of the workspace's documents (by file name,
the first 100). The screen then lists the annotations on that document; with no documents,
it says so. **New annotation** opens a dialog with:

- the document, the quoted text and your comment;
- the visibility (team workspaces only): **Team members** by default, or **Only me**;
- an optional **Position**: page, start character and end character. Start and end must
  be filled in together, and the end must come after the start.

No field asks for an id or for JSON. **Delete…** appears on your own annotations and, for
a team owner, on every team-visible annotation. It asks for confirmation, and the message
afterwards names the annotation that was deleted.

**Memory.** This screen shows what you and your agents have recorded. Notes and the
investigations list reload every 20 seconds; an opened investigation loads once (each load
reruns recall). The screen says when it last loaded.

- The **Notes** tab lists your notes from all threads, newest first, and says how many of
  how many it shows; **Load more** adds 20 rows, up to 200. Filters: the search box (any
  part of the note text, so it works even while RAGFlow is down), the kind and the thread.
  Each row shows the thread and the tags. **Add note** takes the text and a kind.
  **Delete…** removes the content and keeps an audit record. It appears on your own notes
  and, for a team owner, on every note in the team workspace: the same rule the server uses.
- The **Investigations** tab is read-only and pages by 20. Agents record investigations;
  opening one shows **What matters now**, **Still open**, **Decided** and **Ruled out** (with
  its date). Under each claim are its sources: whether the source supports, contradicts or
  leaves the claim uncertain, the source title, where in the source, and the quote. A source
  sits under a claim only when its claim text is the same (case and spacing aside); every
  other source is under **Other sources**. **Summary of reasons** comes last.
  When the summary had to leave items out, the screen says how many, and it says when only
  the newest findings or ruled-out directions could be read.

**Access keys.** A table of your keys shows the name, pinned workspace, creation time and
expiry, with **Rotate** and **Revoke…** on each row (both ask first; **Revoke…** asks you to
type the key's name). **Create key…** asks for a name (required), a workspace to pin to
("Not pinned" is first; only team workspaces can be pinned; from a team's home it starts on
that team) and an expiry (Never, 30, 90 or 365 days). Create and Rotate ask for your
password every time; a browser signed in with an access key cannot create or rotate keys,
so it shows neither button. The new key, or the replacement after **Rotate**, is shown once
in a dialog with **Copy** (where the browser refuses, the key is selected and the button
says to copy it by hand). Under it are a ready-to-paste `am` line and a
`claude mcp add` line; both read the key from `AGENTS_MEMORY_API_KEY`, so the key itself is
never in them, nor in Claude Code's saved config (it expands the variable when it connects). The dialog closes only on **I saved it**: Escape does not close it, and
navigation and a language change wait until it is closed. **Details** shows your account
ID with **Copy**. Keys are for agents, the MCP server and the CLI; people sign in with
email. The same screen is the **Access keys** tab of a workspace home.

**Not in the Workbench, on purpose.** There is no tool console, and no agent, A2A
(agent-to-agent) or prompt-template screen. Agents use the MCP tools, the Skill or the CLI
for those. Chat lives in RAGFlow's **Chats** page.

## Using RAGFlow from a Workspace

After you open a workspace, you work in RAGFlow's own pages:

- **Dataset → Files** to upload and parse shared documents;
- **Search** to create a personal saved search over the selected dataset;
- **Chats** to ask questions, with a personal chat history.

Team members share the team's dataset files. Saved searches and chats are private to your
agents-memory account, even inside a team workspace. A short task guide is linked from the
RAGFlow navigation and from the Workbench.

**A teammate's Search link answers 403.** In a team workspace the gateway lists only your
own Search apps and checks the owner of every Search id (`/searches/<id>`, its completions,
and the Search id in mindmap, recommendation and retrieval requests). Opening a link to a
Search another member created returns 403 `OUTSIDE_WORKSPACE` from the gateway, not from
RAGFlow, and the page shows no results. This is intended. The files are shared, so create
your own Search over the same dataset to get the same answers.

**Language.** The Workbench and RAGFlow follow the last language you chose in either one.

- Choosing English or Chinese in the Workbench (`PUT /workbench/language`, 204) sets the
  `am_ui_language` cookie, and RAGFlow loads in that language.
- Choosing English or Simplified Chinese in RAGFlow sets the same cookie, so the Workbench
  follows on its next load.
- Choosing any other RAGFlow language (for example Traditional Chinese or Japanese) clears
  the cookie. RAGFlow keeps that language; the Workbench reads Traditional Chinese as
  Chinese and otherwise falls back to the browser language.

Open Workbench tabs switch language together, without a reload.

The Workbench is where you sign in and choose a workspace; RAGFlow's pages are where you
work with documents. agents-memory stays the source of truth for team membership and
annotations; the RAGFlow dataset is the layer that processes documents.

## How the gateway keeps workspaces apart

This section is for operators and reviewers who want to know what the gateway enforces.

- **The session.** The gateway keeps your credential sealed in
  `agents_memory.gateway_sessions` and sets an HttpOnly, SameSite=Strict cookie that holds
  only a random id. Sessions expire after eight hours and survive gateway restarts and any
  number of workers.
- **The RAGFlow key.** The gateway sends the configured RAGFlow key only from the server.
  The browser never receives it.
- **Membership.** It checks your current workspace membership on every RAGFlow API request
  it forwards.
- **Datasets and documents.** It filters dataset lists and limits dataset, document and
  chunk operations to the selected workspace. It checks global ingest requests against the
  documents in the selected dataset, and checks global document and image ids against that
  dataset.
- **Chats.** Personal chats carry an account marker the browser cannot see, and are checked
  against your current workspace memberships.
- **Refused operations.** Native RAGFlow Agent, Memory, global file, API-token, connector,
  model-provider, tenant and admin operations are not scoped to a workspace, so the gateway
  refuses them with 403.

For native operations, the gateway restores your verified agents-memory session and uses the
configured RAGFlow service identity. Dataset operations use the selected workspace. The
[RAGFlow Workspace route audit](../architecture/ragflow-workspace-route-audit.md) lists
the implemented behavior route by route.

## Workspaces for agents, the CLI and the API

Agents choose a workspace per call; the server checks team membership on every request.

- **MCP and the Skill.** `list_workspaces` (Skill: `list-workspaces`) returns the same
  directory as the Workspaces screen. Pass a returned `workspace_id` to memory,
  investigation, corpus, prompt-template and annotation calls. Leaving out `workspace_id`
  keeps the key's existing scope.
- **Which key to use.** A team key stays limited to its own team. Use a personal key to
  choose among your personal workspace and the teams you belong to.
- **CLI.** `am workspaces list` shows the same directory. The global `--workspace <id>` flag
  (or `AGENTS_MEMORY_WORKSPACE_ID`) fills in `workspace_id` on every data command, for example
  `am --workspace <team-id> documents search coupling` or
  `am annotations list --workspace <team-id>`.
- **Agent chat route.** `POST /am/v1/agent/messages` takes the same selector. A personal
  key plus `workspace_id` runs the turn in that team, after a live membership check. A
  pinned key always runs in its own team; any other `workspace_id` is 403
  `PINNED_KEY_NOT_ALLOWED`. The response echoes `workspace_id`.

`workspace_id` and `dataset_id` are selectors and confirmations, not grants. The server
works out what the signed-in account may access and which dataset is bound to the
workspace. A `dataset_id` you supply must match a dataset of that workspace.

## Save and retrieve annotations

This section describes annotations as agents and the API see them. The MCP tools are
`create_annotation`, `list_annotations` and `delete_annotation`; the Skill has matching
commands.

An annotation belongs to the selected workspace's dataset and a document id. Create one
with a quote, a comment, or both, and a locator that says where the passage is (see
[Locator format](#locator-format)).

- **Visibility.** Team workspaces default to `team`. Personal workspaces are always
  `private`. In a team workspace, choose `private` to keep a note visible only to you.
- **Listing** returns team-visible annotations plus your own private ones. Without a
  `document_id`, it returns every annotation visible to you in the workspace. The Skill's
  `list-annotations` takes `--document-id` as optional, like the MCP tool.
- **Deleting** is limited to the author. A team owner may also delete team-visible
  annotations; that is audited.

Annotations are stored in Postgres, so what works depends on the operation:

- Listing and deleting read Postgres only. They work while RAGFlow is down. Rebinding a
  dataset never hides annotations: each row keeps its `dataset_id` for information, not as
  a filter.
- Creating needs RAGFlow to confirm that the document exists in the workspace dataset. An
  unknown document returns `NOT_FOUND`. When RAGFlow is not configured or cannot be reached,
  the call keeps its success shape with a `RAGFLOW_UNCONFIGURED` or `RAGFLOW_UNAVAILABLE`
  warning, and saves nothing: check `warnings`, as for the
  [document tools](corpus-file-ingest.md#when-the-index-cannot-be-reached-all-four-tools). A
  workspace with no documents dataset returns `NOT_FOUND`; creating an annotation never creates
  a dataset.

With the Skill:

```sh
python agents_memory/claude-code-skills/agents-memory/memory_client.py list-workspaces
python agents_memory/claude-code-skills/agents-memory/memory_client.py create-annotation \
  --workspace-id team_<id> --document-id <document-id> \
  --quote "selected text" --body "why this matters" \
  --locator '{"page": 2, "start_offset": 15, "end_offset": 28}'
python agents_memory/claude-code-skills/agents-memory/memory_client.py list-annotations \
  --workspace-id team_<id> --document-id <document-id>
```

The first command lists your workspaces and their ids. The second saves a team-visible note
on page 2 of the document. The third lists the notes on that document that you can see.

## Locator format

`locator` is a JSON object that says where a note's passage is. The `quote` comes first:
the viewer finds a note by its quote and treats the locator only as a hint.

| Field | Meaning |
| --- | --- |
| `page` | 1-based page number. |
| `start_offset`, `end_offset` | Supplied together. Zero-based, half-open offsets into the text as the viewer shows it, counted in UTF-16 code units (as the browser counts them). |
| `rects` | Optional list of up to 50 rectangles on the page. Each has `x`, `y`, `width` and `height`, scaled to the 0..1 page range, and needs `page`. |

PDF notes keep only `page` and `rects`. An empty locator is allowed for a note about the
whole document.

Each `list_annotations` row carries two booleans: `mine` (you wrote it) and `can_delete`
(you are the author, or you are a team owner and the row is team-visible). The viewer uses
`can_delete` to show the delete control; the server enforces the same rule.
