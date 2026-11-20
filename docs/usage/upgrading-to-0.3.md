# Upgrading to 0.3.0

For operators moving a deployment from 0.2.x to 0.3.0. Phases 9 to 13 of the release rescue ship
together as this one release (owner decision 23); each phase adds its section below. What
shipped is in the [0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md).

## Viewer annotations (Phase 9)

- **No migration and no new route family.** The RAGFlow document viewer calls the existing
  `POST /am/v1/tools/{list,create,delete}_annotation` routes through the gateway session
  (`X-AM-Workbench: 1`), which the identity allowlist already covers.
- **Rebuild the RAGFlow web bundle.** The panel lives in `ragflow/web`; a deploy that serves an
  old `dist` shows no panel. The Docker web stage (`Dockerfile.platform --target web`) builds it.
- **Member mode only.** The panel appears only when the served `conf.json` carries
  `workbenchUrl`; the gateway adds it at runtime, so nothing needs configuring.
- **What users see.** Members can select text in the PDF, text and Markdown previewers, choose
  **Annotate**, and browse or delete notes in the **Annotations** panel. Deletes are
  irreversible and audited. See
  [Annotating in the document viewer](workspaces-and-annotations.md#annotating-in-the-document-viewer)
  for the rules and the known limits (one PDF page per selection, CSS Highlight API browser
  versions).
