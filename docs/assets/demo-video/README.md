# agents-memory workspace walkthrough

The videos and screenshots are published as assets of the `demo-2026-11-17` GitHub Release;
only this README and the SRT caption files are tracked in git (see
[CONTRIBUTING](../../../CONTRIBUTING.md)).

- **Video:** [Chinese walkthrough, MP4](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace.zh.mp4)
- **Captions:** [Chinese subtitles, SRT](agents-memory-workspace.zh.srt)
- **Poster:** [Workspace list and team members](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace-list.zh.png)
- **English video:** [English walkthrough, MP4](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace.en.mp4)
- **English captions:** [English subtitles, SRT](agents-memory-workspace.en.srt)
- **English memory visual:** [Investigation memory example](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace-memory.en.png)
- **Screenshots:** [Complete workspace](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-complete.zh.png),
  [Workspace search](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace-search.zh.png)
- **Format:** 1440×900, 25 fps, 117.96 seconds

The recording follows workspace entry, owner-created team, member access, document
upload and parsing, retrieval, cited Chat, Search App, member management, and an
executed Agent workflow that retrieves from the team dataset and cites its source. It
also shows a separate agents-memory investigation memory example executed through
MCP/CLI.

The MCP/CLI example records and recalls findings, a ruled-out direction, a claim, and
its source provenance. The Agent example executes a workflow with Retrieval against
the team dataset and answers from a synthetic guide. The walkthrough does not certify
every README feature, API, SDK, file type, or workflow operator. It displays no
credentials. The workspace list shows the automatically provided Personal space and the retained
demo team. Unused reserved demo workspaces from earlier recordings were removed, while
the team used in the prior recording was retained.

The English edition follows the same walkthrough and timing. All visible interface
text, workspace and dataset names, filenames, Agent/Chat content, and captions are in
English. The retained demo workspace is named “Pilot Release Demo Team.” An older
legacy document was renamed in the UI and disabled so its source text cannot appear in
Search or Agent results; the file remains in the dataset. The Agent section was
configured from a blank workflow because the built-in starter had no model selected.
It was run against the team dataset and returned “three business days” with
`team_demo_brief.md` as its source. The video does not claim exhaustive coverage of
every README feature or RAGFlow operation.
