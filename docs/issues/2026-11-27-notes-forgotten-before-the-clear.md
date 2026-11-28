# Notes forgotten before the clear keep their tags and stored text

Status: open, low. Recorded 2026-11-27 by the final review of the three-layer rescue (finding
AMFIX-5). The architecture page now says what holds; the rows are unchanged until the
maintenance statement below has been run.

## What is wrong

`forget` on a general note now leaves no text of its own behind: `repo_memories_forget.py`
sets `tags = '{}'` and `content = NULL` on the `memories` row and clears the note's
`claim_content` row (`agents_memory/memory/repo_memories_forget.py:148-189`).

A note forgotten **before** that change was written by the older statement, which set
`status = 'forgotten', content = NULL` and only marked the content row redacted. For those rows
the tables still hold:

- the note's tags, the caller's free text, in `memories.tags`;
- the note's text in `claim_content.content`, under `redacted = true`.

Nothing clears them. The change came with no maintenance statement, and nothing in this
repository records one as run. The tools do not return a forgotten note (`search_memory` reads
active rows only, `agents_memory/memory/repo_memories.py:242`); the text is there for every
reader of the table: backups, dumps and anything that reads the schema directly.

A second leftover is in the event log. A `memory_recorded` event written before the change
carries the note's tags in its payload. The log is append-only by contract (no trigger stops an
owner from updating it), so that text stays unless the payloads are rewritten.

## Risk

An author who forgot a note before the change is told that a forgotten note "leaves no text of
its own behind" (`docs/architecture/memory-and-persistence.md`), and for that note the tables
still hold its tags and its text. The exposure is to whoever can read the database or a backup of
it, not to other callers through the tools.

## Proposed fix

**The tables.** Run once per database, after a backup, over the maintenance DSN
(`AGENTS_MEMORY_MAINT_DSN`: `am_maint` has `BYPASSRLS` and UPDATE on both tables), in one
transaction:

```sql
UPDATE agents_memory.memories
   SET tags = '{}'::jsonb
 WHERE status = 'forgotten' AND tags <> '{}'::jsonb;

UPDATE agents_memory.claim_content c
   SET content = NULL
  FROM agents_memory.memories m
 WHERE m.content_id = c.id AND m.status = 'forgotten' AND c.content IS NOT NULL;
```

Checked on a private database against rows in the old shape: a note forgotten before the change
loses its tags and its text; a note forgotten after it, and an active note, are untouched.
Before running it,
`SELECT count(*) FROM agents_memory.memories WHERE status = 'forgotten' AND tags <> '{}'::jsonb`
says how many rows the first statement will touch.

**The log: an owner decision.** Two ways forward.

1. **Leave the payloads.** The log is the audit trail and is never rewritten. The architecture
   page then keeps saying that events written before the change hold their note's tags.
2. **Rewrite them once.** A maintenance statement removes the `tags` key from every
   `memory_recorded` payload whose memory is forgotten. It edits audit history, so it needs the
   owner's yes, a backup and a record of what was changed.

## Acceptance checks

- After the statements, `SELECT count(*) FROM agents_memory.memories WHERE status = 'forgotten'
  AND tags <> '{}'::jsonb` is 0, and no `claim_content` row of a forgotten memory holds text.
- An active note keeps its tags and its text.
- The decision on the log payloads is recorded here, either way.

## Why recorded, not fixed

A statement against production data is an operator's step, not a code change, and it belongs
with a backup. Rewriting the event log is a decision about the audit trail that the owner makes.
