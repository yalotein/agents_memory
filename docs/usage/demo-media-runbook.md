# Demo media runbook

This page is for anyone who wants to watch the demo video, or record a new one. It says
what the video shows, how to reproduce the walkthrough, and how to keep demo data safe.

## The video

The current end-to-end walkthrough is a video with Chinese captions. Its page is
[`../assets/demo-video/README.md`](../assets/demo-video/README.md). The media files are
attached to the GitHub Release `demo-2026-11-17`, not stored in the repo.

It was recorded against a local agents-memory Workbench at
`http://localhost:18082/workbench` and the RAGFlow pages built into it. It keeps its native
1440×900 resolution, with a higher-quality encode. Before the final cut, six unused demo
workspaces and their datasets were removed from the throwaway owner, so only the recording
team remains.

What it shows, in order:

1. The owner adds a member to a team, and the member confirms they can see the team.
2. The owner's and the member's workspace lists, each showing Personal and the recording
   team.
3. A document uploaded and parsed in the team dataset, then checked three ways: RAGFlow's
   Retrieval Test, a Chat answer with citations, and a Search App.
4. The owner sees the same dataset.
5. Chats are private to each account.
6. The team member list and roles, and the Agent Canvas templates.
7. One executed Agent workflow: a RAGFlow Agent runs Retrieval on the team dataset,
   answers from the synthetic guide, and returns a source.
8. An agents-memory investigation memory example, used through MCP and the CLI. It ends
   with a short sign-off from the presenter.

## What the video does not prove

The video walks through paths that were tested. It is not a release certification of
every feature in the README. In particular:

- It does not certify every API, MCP tool, SDK surface, file format, or workflow operator.
- The investigation-memory operations were run through MCP and summarized on a slide.
  Investigation memory is separate from RAGFlow datasets and chat history.

For what is finished and what is partial, see
[`../architecture/component-status.md`](../architecture/component-status.md).

## Reproduce the walkthrough

Use throwaway owner and member accounts, a new team workspace, and made-up documents.

1. Sign in to the Workbench with the agents-memory key, as the owner.
2. Create a team, and add the member by their account.
3. Sign in as the member. Check that the team appears in their workspace list.
4. Upload a document to the team dataset and parse it.
5. Check it with Retrieval Test, a Chat answer with citations, and a Search App.
6. Sign in as the owner again. Check that the same dataset is visible.

For what workspaces, teams and datasets are, see
[`workspaces-and-annotations.md`](workspaces-and-annotations.md).

## Demo data safety

- Use made-up content and throwaway accounts. The checked-in video uses a synthetic team
  guide, and no credentials appear in it.
- Never put API keys, provider credentials, or private documents in recordings or docs.
- When you are done, revoke temporary demo keys and remove the throwaway data.
- Keep RAGFlow credentials in your secret store, never in source files or command
  examples.

Host-side scripts that call the local RAGFlow need `RAGFLOW_BASE_URL` set to the real
deployed endpoint. In the recorded setup the host port was 19380; port mappings inside
containers may differ.
