# Writing docs that people and agents can both read

Every README and doc in this repository has two kinds of readers: people, who skim and
want to know what to do next, and coding agents, who need exact names, paths and
commands. Plain, natural language serves both. This page says how to write that way.

## The root README is an onboarding page

The root [`README.md`](../../README.md) (and its Chinese twin
[`README_zh.md`](../README_zh.md)) is for people who want to use agents-memory. It
should get them from "what is this?" to a working setup quickly, then send them to the
right doc for anything deeper. In order, it covers:

1. What agents-memory is, in one or two sentences.
2. What you can do with it, as a short list of everyday tasks.
3. How the pieces fit together, in a paragraph and a simple diagram.
4. One clear way to get started, with only the commands a new user needs.
5. Where to go next: a short table that maps "I want to..." to the right doc.

Environment variables, internals, test commands, comparisons with other products and
release history belong in [`docs/`](../index.md), not in the README. Link to them instead.

## How to write any doc

- **Start with the purpose.** The first lines say what the page is for and who should read
  it.
- **Use plain sentences.** Prefer "Create a team, then add people by email" to a list of
  flags or a dense table. Keep sentences short, and use one idea per paragraph.
- **Explain a term the first time it appears.** For example: "A *workspace* is where your
  documents and memories live. Everyone has a personal workspace, and each team has one."
- **Keep exact things exact.** Commands, file paths, environment variables, ports and error
  codes go in `code` formatting, spelled exactly as the code spells them. Agents rely on
  this, and so do people who copy and paste.
- **Show the command, then say what it does and what you should see.** A command block
  without an expected result leaves the reader guessing.
- **Link instead of repeating.** If another doc explains something fully, give a
  one-sentence summary and a link.
- **Leave out internal shorthand** in reader-facing docs: task ids (`P10-3`), finding ids
  (`O5-F6`), "tier c", "the wedge", or emoji headings. Say what the thing is.
- **Be honest about limits.** If something is partial or untested, say so plainly and link to
  [`component-status.md`](../architecture/component-status.md).

## What this applies to

The rules apply to every reader-facing doc: the root README and its Chinese twin, folder
`README.md` files, [`docs/usage/`](../usage/README.md) (including the
[secrets guide](../usage/secrets.md)), [`docs/architecture/`](../architecture/README.md)
and [`docs/CONTRIBUTING.md`](../CONTRIBUTING.md). They also
apply to everything written from now on. Dated records (changelogs, reviews, plans,
issues and learning notes) keep the wording they had on their date. New entries follow
these rules.

Docs prose under `docs/` stays in English. `docs/README_zh.md` is the only Chinese page, and it
mirrors the structure of `README.md`.
