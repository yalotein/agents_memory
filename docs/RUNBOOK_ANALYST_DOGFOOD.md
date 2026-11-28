# Analyst guide: one investigation with agent memory

This guide is for an analyst who wants an AI assistant (Claude Code, Cursor or another MCP
client) to keep a lasting record of an investigation. It walks through one real
investigation, from connecting the assistant to checking that the next session remembers
what was found, what was ruled out, and why.

An *investigation* is one line of work, such as a freedom-to-operate or invalidity search.
While you work, the assistant records three kinds of memory in it:

- **Findings**: conclusions or hypotheses.
- **Ruled-out directions**: ideas you dropped, each with the reason.
- **Provenance**: which source supports or contradicts a claim, with the exact quote.

For the setup details behind each step, see
[Agent memory without RAGFlow](usage/agent-memory-only.md). This guide never shows a real
secret. Real values live only in the git-ignored `secrets.env`; see
[secrets guide](usage/secrets.md).

## 1. Before you start (one time)

You need three things.

**A provisioned memory store.** The Postgres `agents_memory` schema must exist, with the
`am_migrate` role (schema changes) and the `am_app` role (used at runtime). To create or
update the schema, run:

```bash
python -m agents_memory.memory.migrate
```

**A personal access key.** An *access key* is a secret that starts with `sk_am_` and tells
the server who you are. Nothing creates one for you. Create it in the Workbench under
**Access keys**, or directly against the database with the `am` command-line tool:

```bash
set -a; . secrets.env; set +a
am --profile local --as <analyst-name> keys create
```

The first line loads `secrets.env` into your shell. The second creates a key for the user
`<analyst-name>` and prints it. The key is shown only once (Postgres keeps only its sha256
hash), so save it right away as `AGENTS_MEMORY_API_KEY`.

**These settings in `secrets.env`:**

| Variable | What it is |
|---|---|
| `AGENTS_MEMORY_DSN` | The runtime connection string for the `am_app` role (`search_path=agents_memory`). The server uses it. |
| `AGENTS_MEMORY_API_KEY` | The `sk_am_` key you just created. There is no seeded or demo key. |

Also install the project, which brings in the `mcp` SDK: `pip install -e ".[dev]"`.

## 2. Connect your assistant

Add the server to your client's `mcpServers` config. The launcher loads `secrets.env`, so
the connection string reaches the server without putting any secret in this JSON:

```json
{
  "mcpServers": {
    "agents_memory": {
      "command": "bash",
      "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m agents_memory.memory mcp serve"],
      "cwd": "/absolute/path/to/agents_memory"
    }
  }
}
```

This server speaks MCP over stdio. If you run the Docker platform, you can connect over
HTTP instead, as shown in step 5 of the [README](../README.md#5-connect-your-ai-assistant-optional).

When the assistant connects, its tool list (`tools/list`) starts with the investigation
tools, in this order:

```
start_investigation, record_finding, record_ruled_out, record_claim_provenance,
recall_investigation, list_ruled_out, get_provenance, redact_quote, list_investigations
```

The general memory tools (`remember`, `recall_memory`, `forget`, `list_memory_threads`)
come next. Search, document, annotation, workspace and prompt-template tools come after all
memory tools, so the assistant sees memory first. The full list of 26 tools is in the
[tool surface table](architecture/tool-surface-parity.md).

## 3. How your key is used

Every tool call takes your `sk_am_` key as its `api_key` argument. The key decides who you
are, and so whose memory you read and write; a client cannot pass in another user's
identity. For a local run with a single key, you can leave out the per-call argument, and
the server uses `AGENTS_MEMORY_API_KEY` from its environment.

- A missing, malformed, unknown or revoked key returns the closed `UNAUTHORIZED` error
  (`{"error": {...}}`). It never returns a silent empty result.
- You cannot read another user's or another workspace's investigation. Such a read returns
  `NOT_FOUND`, and the test suite checks this.

## 4. Work one investigation

Use these tools from your assistant as you do the actual work. The tool descriptions ask
the assistant to *propose* records as it goes; you only confirm them.

1. **`start_investigation`**: leave `investigation_id` empty to open a new investigation.
   The server creates a UUID and returns it. Use that exact id in every later call, and to
   resume next week. A readable name such as a slug is rejected with `VALIDATION_ERROR`,
   so do not pass one.
2. **`record_finding`**: record each conclusion or hypothesis. Keep `summary` short and put
   nuance in `detail`. `status` is `open` (the default) or `decided`; `closed` and
   `resolved` are also accepted. Example: summary *"US-1234567 claim 1 covers the rotary
   coupling we use"* with `detail={"risk":"high"}`.
3. **`record_ruled_out`**: record each dropped `direction` with its `reason`, for example
   *"design-around via magnetic coupling"* because it *"fails the torque spec"*. This stops a
   later session from reopening dead ends.
4. **`record_claim_provenance`**: tie a `claim` to a source (`source_ref`) with the exact
   `quote`, a `stance` (`support`, `contradict` or `uncertain`), and a `locator` such as a
   page, figure or column. The quote is stored as content you can later remove; the link
   between claim and source stays.
5. **Later, in a new session**: call **`recall_investigation`** to load a compact summary of
   the investigation.
6. Call **`get_provenance`** with the `investigation_id` and a `claim` (or `claim_id`) to get
   the cited evidence behind any conclusion.

A scripted version of this flow is the `investigations` scenario of the
[live acceptance suite](usage/acceptance.md). It records, recalls in a new session and reads
provenance on every surface. It needs only Postgres, so you can use it to check your
install:

```bash
bash scripts/acceptance/run.sh --only investigations   # last line: ACCEPTANCE PASS ... residue=0
```

The last line should start with `ACCEPTANCE PASS` and end with `residue=0` (nothing left
behind in the database). Scenarios that need RAGFlow, a model or the A2A fleet report
`not_configured`; that is expected here.

## 5. Check what the next session sees

After recording the example above, open a new session and call `recall_investigation`. You
should get a summary on four axes, not a timeline of every event:

| Axis | What it holds | Example |
|---|---|---|
| `what_matters_now` | Open findings, ranked. Contested and high-risk ones come first and are tagged. A finding with any contradicting evidence, or only uncertain evidence, is tagged `[contested]`. | `"… rotary coupling we use [high risk]"` |
| `decided` | Settled findings, plus every ruled-out direction with its reason. | `"Ruled out: Design-around via magnetic coupling — fails the torque spec"` |
| `still_open` | Open findings that have no supporting evidence yet. A line is the summary alone; pass `with_items=true` to get each one's gap as a code beside it (`no_provenance` or `weak_evidence`). | `"… possible prior art"` |
| `why` | Real citations (source, stance and quote), not a count. | `… — support via US-1234567: "a rotary coupling comprising …"` |

To check provenance, call `get_provenance` for the claim *"US-1234567 claim 1 reads on our
coupling"*. It returns one row per recorded source; in this example, `US-1234567` with
stance `support`, and `Competitor-Y-2019-product-manual` with stance `uncertain`. Each row
has `stance`, `locator`, `confidence`, `redacted` and the `quote`.

Also check these three behaviors:

- **A citation attaches to one finding only.** If two findings are near-duplicates, a single
  citation attaches only to the closer one. The same quote must not appear under both, and
  only one of them is tagged `[contested]`.
- **Different findings keep their own citations.** Two clearly different findings each show
  their own source and quote, with no mixing.
- **Removing a quote works.** After `redact_quote` (with the `investigation_id` and the
  `provenance_id`), `get_provenance` returns `quote: null, redacted: true`, while the rest
  of the row (claim, source, stance, locator) remains.

## 6. The real test: do analysts come back?

Passing the checks above shows the feature works. It does not show that people want it.
The real test is whether an analyst, after using it on their own task, uses it again on a
second investigation without being asked. Watch for that while you try it; it decides
whether investigation memory is packaged and shipped on its own. The original success
criteria are in the
[memory-first design](plans/2026-06-22-memory-first-flip-design.md#success-criteria).
