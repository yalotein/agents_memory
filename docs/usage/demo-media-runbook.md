# Demo media runbook

The current end-to-end workspace walkthrough is available as a Chinese-captioned
video in [`../assets/demo-video/README.md`](../assets/demo-video/README.md); the media files
are GitHub Release assets (`demo-2026-11-17`). It was
recorded against the running local agents-memory Workbench at
`http://localhost:18082/workbench` and its integrated RAGFlow UI.

## Reproduce the walkthrough

Use disposable owner and member identities, a new team workspace, and synthetic
documents. Sign in through the Workbench with the agents-memory key, create a team,
add the member by account identity, then sign in as that member and confirm the team
appears in their workspace list. Upload and parse a document in the team dataset;
verify it through Retrieval Test, a cited Chat answer, and a Search App. Return as
the owner and confirm the same dataset is visible. The video also shows that chats
are account-private, the team member list/role, Agent Canvas templates, and a
separate agents-memory investigation memory example through MCP/CLI.

The final Chinese video keeps the previously used demo team and removes six unused
reserved demo workspaces and their generated datasets from the disposable demo owner.
The opening shows the Owner adding a member, followed by the member confirming access.
The owner and member workspace lists show Personal and the retained recording team. The
video closes on the investigation-memory example with a short presenter sign-off. It keeps
its native 1440×900 resolution and uses a higher-quality encode.

The video is a walkthrough of accepted paths, not a release certification of every
README feature. It includes one executed Agent workflow: RAGFlow Agent invokes
Retrieval on the team dataset, answers from the synthetic guide, and returns a source.
This does not certify every API, MCP tool, SDK surface, file format, or workflow
operator. Investigation-memory operations were exercised via MCP and summarized in a
slide; they are distinct from RAGFlow datasets and chat history.

## Demo data safety

Use synthetic content and disposable identities. Do not place API keys, provider
credentials, or private documents in recordings or documentation. Revoke temporary
demo keys and remove disposable data when appropriate. The checked-in video uses a
synthetic team guide; credentials are not shown.

For host-side scripts that call the local RAGFlow service, set `RAGFLOW_BASE_URL` to
the actual deployed endpoint. In the recorded environment the host port was 19380;
container-internal port mappings may differ. Keep RAGFlow credentials in the
operator's secret store, never in source files or command examples.

See [`workspaces-and-annotations.md`](workspaces-and-annotations.md) for workspace
semantics and [`../architecture/component-status.md`](../architecture/component-status.md)
for broader release status.
