# 2026-11-22 · Three-layer rescue: agents_memory rows

Branch `rescue/2026-11-21-memory-hardening` (off `main` 5677bdf1), not pushed. The plan,
findings and rulings live in agents_debate's records (its branch
`review/2026-11-21-three-layer-review`: `docs/review/2026-11-21-three-layer-review/` and
`docs/plans/2026-11-21-three-layer-rescue/`). agents_memory is the memory layer and the identity provider of
the three-layer system; agents_debate is its tenant.

## What changed

- **Wave 2, hardening (2026-11-21).** Gateway deny rules hold against an encoded `?` or `#`;
  rate limits per caller, probes exempt; readiness checks memory only; key rules; retention,
  restore and index drift no longer fail quietly; recall reads the newest rows; one error
  envelope. Migrations 0020 (key expiry), 0021 (index outbox), 0022 (agents_debate tenant:
  `am_member_role`).
- **Row 8.5.** The Workbench evidence view: an investigation shows its sources, quotes and
  stance; the address holds the screen.
- **Row 10.4.** Saved per-account language (migration 0023), opt-in recall items, idempotency
  keys, bilingual CLI and recall text.
- **Row 10.7.** Release acceptance: at most three runs per commit, a recorded provider fault or
  a blocked tag, a failed run keeps its tenant.
- **Row 10.3.** The Workbench restyled with the shared red tokens (byte-identical copy of the
  debate app's sheet), light and dark, one-row app bar, stacked cards on a phone, a new key shown
  in a dialog that closes only on "I saved it", one toast pattern, dates in the chosen language.
  A keyboard and contrast walk (9 screens, sign-in, account menu, key dialog; en and zh, light
  and dark, 1440 and 390 wide) runs in the gate's `js` step and fails when the browser is
  missing. Rulings: restyle, not a Vue rebuild; design 31's button styles.
- **Row 10.6.** The import package is `agents_memory` (a checkout-only `extensions` alias and a
  marker file keep older callers running); one shared store and RAGFlow index, closed on
  shutdown; one claim id (migration 0024); fixtures out of the wheel; a lock file generated from
  `uv.lock` with a gate check; `requests` dropped; line-length rule on; files over 500 lines
  split; the event log documented as an audit trail.
- **Remainder of rows 10.3 and 10.6 (`e305c85b`, `4e6b8ccd`).** `repo_reads.py`, which had
  reached exactly 500 lines, gives its provenance reads to the new `repo_provenance.py` (the
  `_Provenance` mixin on `MemoryRepo`, 136 lines; the method bodies are unchanged and
  `repo_reads.py` is 379 lines). `formatDate` returns a timestamp it cannot parse as text instead
  of throwing, and one test covers all six Workbench date sites. They close two findings of
  agents_debate's register, NEW-070 and NEW-069.
- **Row 9.3.** The relay is frozen and no longer called the product's A2A layer; remote agents
  join debates through agents_debate's A2A 1.0 seats. Deferred findings:
  [frozen A2A relay](../issues/2026-11-22-frozen-a2a-relay.md).
- **Row 8.4.** The memory contract is pinned on this side too: the gate's `ad-contract` step runs
  agents_debate's `tests/contract/test_memory_front_door.py` (through its
  `scripts/gate_contract.sh`) against this checkout, from the agents_debate checkout at
  `GATE_AD_ROOT`; without one it is a named skip.
- **Wave 8 (agents_memory side).** `recall_investigation` takes `narrative` (default true;
  false skips the model so a caller with a time budget gets the plain wording). The Workbench
  evidence view puts a published debate's source under its claim (a bounded label pattern
  anchored on the stance). `secrets.sh` no longer exports `MODERATOR_LLM_*`. The
  `extensions/platform/app.py` marker is gone (the `extensions` alias stays). The gate's
  `ad-contract` step runs agents_debate's memory contract test against this checkout, names the
  agents_debate commit it tested, and makes the result `INCOMPLETE` when it cannot run
  (`GATE_AD_ROOT=none` opts out).
- **Gate.** The image step removes the image a rebuild replaced; a Postgres container that will
  not start shows its own log.

## Wave K (2026-11-26)

Wave K of agents_debate's rescue plan closed the rows the join row had left on its board. Three
are this platform's (K.M1 to K.M3): built on 2026-11-25 and cherry-picked onto this branch, each
commit with the same patch as its source, with two review fixes on 2026-11-26. The plan, the
findings and the rulings are in agents_debate's records.

- **K.M1, a recalled line's note as a code (`a9c1f205`; `52a58962`).** A `still_open` line that
  `recall_investigation` returns is its summary alone; why it is open is the `gap` code beside it
  in `items.still_open` (`no_provenance` or `weak_evidence`), so no English is glued onto a line
  of another language. When items are asked for, `pack_envelope` packs the coded items first
  under `budget_chars`, and the narrator's payload carries `items`. The description of
  `recall_investigation` is back within the schema test's 80 words (`52a58962`).
- **K.M2, the invite emails (`1881c097`).** `list_team_invites` returns each invitee's `email`
  (a left join on the account row; null when the account has none), and `list_invites_for_user`,
  with `GET /am/v1/invites`, the inviter's `invited_by_email` beside `invited_by`. Neither
  route's identity check changes.
- **K.M3, a key's shape and its last use (`fa280405`; `e6a06df8`).** Migration `0025_key_shape.sql`
  adds nullable `key_prefix`, `key_last4` and `last_used_at` to `api_keys`, with CHECKs on the
  two shape columns and a grant of `last_used_at` alone to `am_app`. `mint_key` and `rotate_key`
  write the new key's shape; `mark_used` stamps a verified key at most once every five minutes
  for one key; `list_keys` and `GET /am/v1/keys` return the three fields. A key minted before
  0025 never shows a shape, since a shape is written only when a key is minted or rotated; only
  its `last_used_at` is filled, when the key is next verified. `e6a06df8` corrected that sentence
  in the five places that promised more and holds it with `tests/test_docs_truth.py`.

**Review.** The wave's review filed three findings on this side, all Low; none was refuted, and
no skeptic verdict was recorded for a Low:

- **K:MEM-2.** The narrator's payload carries `items`, but `_bounded_prompt` shrank only the
  top-level lists, so a slice whose coded items alone exceeded the cap was sent as text cut at
  24,000 characters that was no longer JSON. Fixed in `826e3b81`: the lists inside `items` are
  trimmed too (`agents_memory/memory/recall_llm.py`;
  `agents_memory/memory/test_recall_llm_bounds.py`, 6 passed by the review's independent
  reader).
- **K:TRUTH-12.** The key-list row of `docs/architecture/orchestrator.md` promised a key minted
  before 0025 its masked shape once used. Fixed in `e6a06df8`; these records say the sentence
  again from the code (`agents_memory/memory/keymint.py`).
- **K:TRUTH-6.** The handoff named `073737f0` as the platform agents_debate needs. That commit
  has the `with_items` argument, which `recall_investigation` has taken since row 10.4
  (`8ff43c44`); what it lacks is the still-open line as its summary alone with the `gap` code
  beside it, which the platform sends from `a9c1f205`. The handoff names `a9c1f205` since these
  records.

**Gate.** The full `scripts/gate_local.sh` on this branch passed at `e6a06df8` in the wave's
first run: every step PASS (the coordinator's run; its counts are not in agents_debate's
records). With these records, `.venv/bin/python -m pytest -q tests/test_docs_truth.py
tests/test_docs_cli_examples.py tests/test_repository_layout.py`: 58 passed.

**Corrected on 2026-11-26**, after an independent reader read these records (its finding
KREC-1): the handoff and the upgrade note below first credited `a9c1f205` with the `with_items`
argument. Read in this checkout: `git grep -l with_items 8ff43c44^ -- extensions agents_memory`
names no file and the same at `8ff43c44` names seven; `8ff43c44` is an ancestor of both
`073737f0` and `a9c1f205`; `git show a9c1f205 -- agents_memory/memory/tool_args.py` changes only
the argument's description, and `a9c1f205` is the first commit whose `recall_select.py` returns
a still-open line as its summary alone. agents_debate's own check (`contract_mismatch` in its
`agents_debate/memory.py`) was run on the tool catalogue built from the source of each commit:
it passes for `073737f0` and for every commit through `a9c1f205`, and stops at `8ff43c44` and
its parent, whose `recall_investigation` has no `narrative`. So a platform between the two
passes agents_debate's handshake; what `a9c1f205` brings is the still-open line as its summary
alone with the `gap` code beside it, and the pin stays. The three test files were run again
after the correction: 58 passed.

## Evidence

Remainder: `bash scripts/gate_local.sh` (full mode) on `4e6b8ccd`, dirty=no, from the
coordinator's log: unit 1144 passed; memory-gates 12 passed; platform-db 1187 passed; e2e 14
passed; restore drill PASS (24 migrations, dump equals source, PUBLIC cannot connect);
ad-contract PASS 8 passed (agents_debate `a1361342e710` dirty=no); coverage 90%; js 8 passed;
image PASS; result PASS.

Wave 8: `GATE_AD_ROOT=<agents_debate review branch> bash scripts/gate_local.sh` on `fbc29138`,
dirty=no, run by the coordinator: unit 1143 passed; memory-gates 12; platform-db 1186; e2e 14;
restore PASS; ad-contract PASS 8 passed (agents_debate `630c0d3ececf` dirty=no); coverage 90%;
js 8; image PASS; result PASS.

Earlier: `bash scripts/gate_local.sh` (full mode) on `eb657a58`, dirty=no, run by the coordinator:
ruff, lock, secrets, collect PASS; unit 1139 passed; memory-gates 12 passed; platform-db 1182
passed; e2e 14 passed; restore drill PASS (24 migrations, dump equals source, PUBLIC cannot
connect); coverage 90%; js 8 passed (keyboard walk); image PASS; result PASS. agents_debate's
tier-2 gate runs against this checkout.

## Upgrade notes

- Import `agents_memory.*` (for example `python -m agents_memory.memory.migrate`); the
  `extensions.*` alias works from a checkout only and goes away in a later release.
- An editable install needs `uv sync` (or `pip install -e .`) again for the `am` entry point.
- Migration 0024 fills `claim_id` for existing claims.
- Deploy this platform before agents_debate: agents_debate sends `narrative` and an older
  platform refuses every memory call with `MEMORY_CONTRACT_MISMATCH`.
- A host without an agents_debate checkout runs the gate with `GATE_AD_ROOT=none`.
- Deploy this platform at `a9c1f205` or later before agents_debate's wave K: a still-open line
  must come as its summary alone with the `gap` code beside it (row K.M1). agents_debate's
  handshake also names `with_items`, which this platform has taken since row 10.4 (`8ff43c44`);
  against a platform without the argument every memory call fails closed with
  `MEMORY_CONTRACT_MISMATCH`. Run `python -m agents_memory.memory.migrate`
  before deploying a platform built with migration 0025
  ([after 0.3.1](../usage/upgrading-to-0.3.md#after-031-a-keys-shape-and-its-last-use-migration-0025)).
