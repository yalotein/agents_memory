# Runbook — analyst dogfood (memory + provenance wedge)

A concise, no-secrets walkthrough for an analyst (or the owner role-playing one) to drive the
`agents_memory` MCP server through their AI client for **one real investigation**, then verify that
the memory and provenance actually persist and recall correctly.

This is the wedge acceptance flow from the
[memory-first design](plans/2026-06-22-memory-first-flip-design.md#success-criteria). Builder-level
setup detail lives in the [README quickstart](../README.md#b-memory--provenance-wedge--fully-runnable-); this
doc is the **analyst's** path and the **expected checks**.

> **No secrets here.** Real values live only in the git-ignored `secrets.env`
> (see [`SECRETS.md`](../SECRETS.md)). Every credential below is referred to by name, never inlined.

## 0. Prerequisites (one-time)

- The Postgres `agents_memory` schema is provisioned (roles `am_migrate` for DDL, `am_app` for
  runtime). Apply/refresh DDL with: `python -m extensions.memory.migrate`.
- You have a personal `sk_am_…` key. Nothing seeds one — mint it yourself, directly over the
  runtime DSN (no orchestrator):

  ```bash
  set -a; . secrets.env; set +a
  am --profile local --as <analyst-name> keys create
  ```

  The plaintext prints exactly once, so paste it into `secrets.env` immediately (only the
  sha256 hash is stored in Postgres).
- `secrets.env` contains:
  - `AGENTS_MEMORY_DSN` — the runtime `am_app` DSN (`search_path=agents_memory`), held by the server.
  - `AGENTS_MEMORY_API_KEY` — the `sk_am_…` key you minted above (there is no seeded/demo key).
- The MCP `mcp` SDK is installed (`pip install -e .[dev]`).

## 1. MCP config shape

Register the server in your client's `mcpServers` config (Claude Code / Cursor). The launcher sources
`secrets.env` so the DSN reaches the server **without inlining any secret** in this JSON:

```json
{
  "mcpServers": {
    "agents_memory": {
      "command": "bash",
      "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m extensions.memory mcp serve"],
      "cwd": "/absolute/path/to/agents_memory"
    }
  }
}
```

The server speaks MCP over **stdio**. On connect, `tools/list` must show the memory verbs **first** and
`search_corpus` **last** (positioning invariant):

```
start_investigation, record_finding, record_ruled_out, record_claim_provenance,
recall_investigation, what_have_we_ruled_out, provenance_for, search_corpus
```

## 2. `api_key` usage

`am` is the authenticator. Pass your `sk_am_…` key as the **`api_key` argument on every tool call**
(the key you minted in §0, also exported as `AGENTS_MEMORY_API_KEY` in `secrets.env`). The key —
never a client-supplied tenant/user — determines the `(tenant, user)` your memory is scoped to. For
a local single-key run you may instead rely on that export and omit the per-call arg.

- A missing/malformed/unknown/revoked key returns the closed `UNAUTHORIZED` envelope
  (`{"error": {...}}`), never a silent empty result.
- You **cannot** read another tenant's or user's investigation: a cross-scope read collapses to
  `NOT_FOUND` (CI-gated invariant).

## 3. One-investigation flow

Drive these from your AI client as you actually work a freedom-to-operate / invalidity pipeline. The
tool descriptions are written so the agent *proposes* records as a by-product — you just confirm.

1. **`start_investigation`** — leave `investigation_id` **empty** to open a new one; the server mints a
   UUID and returns it. Reuse that exact id for every later call (and to resume next week). A human
   slug is rejected with `VALIDATION_ERROR` — don't pass one.
2. **`record_finding`** — capture each conclusion/hypothesis (`summary` short; `detail` for nuance;
   `status` `open` or `decided`). e.g. *"US-1234567 claim 1 covers the rotary coupling we use"* with
   `detail={"risk":"high"}`.
3. **`record_ruled_out`** — capture each eliminated direction **with its reason** (e.g. *"design-around
   via magnetic coupling — fails the torque spec"*). Ruled-out memory stops a later session
   re-litigating dead ends.
4. **`record_claim_provenance`** — pin a claim to a `source` with the verbatim `quote`, a `stance`
   (`support|contradict|uncertain`), and a `locator` (page/figure/col). The quote is stored as
   **redactable** content; the structural link persists even after a forget.
5. **(later session, fresh connection)** **`recall_investigation`** — reload the compressed state.
6. **`provenance_for(claim)`** — produce the citation-backed defense of any conclusion.

A scripted version of this flow (record, recall in a new session, provenance, on every
surface) is the `investigations` scenario of the
[live acceptance suite](usage/acceptance.md). It needs only Postgres; run it to self-check the
install (scenarios that need RAGFlow, a model or the A2A fleet report `not_configured`):

```bash
bash scripts/acceptance/run.sh --only investigations   # last line: ACCEPTANCE PASS ... residue=0
```

## 4. Expected recall / provenance checks

After recording the example above and calling `recall_investigation` in a **new** session, expect the
**four-axis compression** (not a timeline dump):

- **`what_matters_now`** — the open priorities, ranked; contended/high-risk first, each tagged, e.g.
  `"… rotary coupling we use [high risk]"`. A contradicted/uncertain-only finding is tagged
  `[contested]`.
- **`decided`** — settled findings **plus** every ruled-out door with its reason, e.g.
  `"Ruled out: Design-around via magnetic coupling — fails the torque spec"`.
- **`still_open`** — open findings with **no supporting evidence yet** (reads differently from
  `what_matters_now`), e.g. `"… possible prior art (no provenance recorded yet)"`.
- **`why`** — **real citations** (source + quote + stance), not a count tally, e.g.
  `… — support via US-1234567: "a rotary coupling comprising …"`.

Provenance check — `provenance_for("US-1234567 claim 1 reads on our coupling")` returns one row per
recorded source (here: `US-1234567` support + `Competitor-Y-2019-product-manual` uncertain), each with
`stance`, `locator`, `confidence`, and the non-redacted `quote`.

Correctness invariants worth eyeballing:

- **No over-attach.** If two findings are near-duplicates, a single citation attaches to only the
  closest one — the same quote must **not** appear under both, and only one is tagged `[contested]`.
- **Distinct findings keep their own citations.** Two genuinely different findings each carry their own
  source/quote — no cross-contamination.
- **Forget works.** After a quote is redacted, `provenance_for` returns `quote: null, redacted: true`
  while the structural row (claim↔source, stance, locator) remains.

## 5. The real bar (demand signal)

Technical acceptance is necessary, not sufficient. The wedge is proven only if a real analyst, after
using it on their own task, **reuses it unprompted on a second investigation** (the stronger bar — not
merely "asks when it ships"). Capture that signal during dogfooding; it gates whether to package and
ship (Approach A/B). See the design's
[Success Criteria](plans/2026-06-22-memory-first-flip-design.md#success-criteria).
