# 2026-11-22 · Three-layer rescue: agents_memory rows

Branch `rescue/2026-11-21-memory-hardening` (off `main` 5677bdf1), pushed on 2026-11-28: [pull request #16](https://github.com/yalotein/agents_memory/pull/16),
not merged. The plan,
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

Wave K (read by the final review's records on 2026-11-27): the coordinator's full `bash
scripts/gate_local.sh` on `e6a06df8`, from its step logs (a folder named for the commit, files of
2026-11-26 10:41 to 10:48): ruff All checks passed (765 files already formatted); lock matches uv.lock;
secrets OK; unit 1169 passed, 1251 skipped, 49 deselected; memory-gates 1189 passed and the kill-switch
rehearsal 12 passed; platform-db 1192 passed, 19 skipped, 49 deselected; e2e 14 passed, 32 skipped; restore
drill PASS (25 migrations, dump equals source, PUBLIC cannot connect); ad-contract 8 passed; coverage 90%
(TOTAL 10207 / 1002); js 8 passed; image built. The gate was not run again for it; a full gate ran later
on the merged tree (`917fe882`), above.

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


## Final whole-system review (2026-11-27)

The final whole-system review of the three-layer rescue (agents_debate's goal condition 6) read
the final trees of both repositories in three rounds on 2026-11-27. Its agents_memory findings
were fixed on the lane branch `rescue/final-review` and cherry-picked onto this branch with `-x`,
each commit the same patch as its source (checked with `git patch-id --stable`): `670e4911` to
`917fe882`, 15 commits. The plan, the findings (agents_debate's NEW-530 to NEW-691), the skeptic's
verdicts and both gates are in agents_debate's records (its
`docs/changelogs/2026-11-27-final-whole-system-review.md` on `review/2026-11-21-three-layer-review`).

Round 1 (2026-11-27):

- **`670e4911`, the front door.** `BodyLimit` (`agents_memory/platform/body_limit.py`) reads at
  most 1 MiB of every `/am/v1` request body itself and answers `413 PAYLOAD_TOO_LARGE`
  (`/am/v1/tools/` and the MCP mount keep their 16 MiB); the breaker takes a judge of what the
  route returned, so a dead store's 503 answers open it; `/health` is an async route, so a dead
  store no longer holds the liveness probe; a client's trace id is kept only when it is a
  canonical W3C one and the span records `http.path`, no longer `http.url`; the sign-in and reset
  link routes answer first and send the mail in a background task; a team's display name refuses
  control characters, and the invite mail folds a stored name's whitespace onto one line. Tests:
  `tests/test_body_limit.py`, `tests/test_rate_limit.py`, `tests/test_tracing_inbound.py`,
  `tests/test_auth_link_routes.py`, `tests/test_team_name.py`.
- **`6763b7c1`, the store.** `forget` clears a note's stored text and its tags, and the tags never
  enter the event log; a `remember` replayed under the key of a purged memory answers CONFLICT
  instead of writing the memory again; a memory forgotten while its index copy waited is not
  copied back; in recall a provenance row with a label goes to the finding of that label before
  any text is scored.
- **`f4860974`.** The gateway's decision log names a personal workspace as `personal`, never by
  its owner's account id; the retention page says what a team's window does not reach (the open
  issue `retention-window-skips-investigations`).
- **`984b8262`.** The breaker tests move to their own file.
- **`5c04b070`.** The breaker judges an answer by its code (only `STORE_UNAVAILABLE` is a
  failure), a body FastAPI cannot parse is 400 `VALIDATION_ERROR`, and routes included under a
  prefix share one breaker by template.
- **`3ef13fb6`.** Migration `0026_claim_provenance_source_label.sql`: a citation keeps its own
  label (`claim_provenance.source_label`), filled from the citation's metadata; a document cited
  for several claims keeps NULL and recall matches by text. Rollback file and migration test.
- **`4f5e5462`.** The one-off cleanup of notes forgotten before the clear is recorded in a new
  issue (`notes-forgotten-before-the-clear`), and the comment and the page that said tags enter
  the event payload now say the strip keeps reserved keys out of the stored tags.
- **`b1e111b2`.** The gateway answers 400 to a body its parser cannot take too.

Round 2 (2026-11-27):

- **`6043b5bd`.** The tools RPC answers 400 to a body nested past the parser's depth; a 3xx
  answer is neither a success nor a failure for the breaker, so the mount's redirects no longer
  erase its refusals.
- **`3f3bbecf`.** Postgres 15 is the minimum, as the migrations need.
- **`c08c0e26`.** The MCP mount answers 400 to a body the parser cannot take; the page states the
  count; the guide drops the Postgres 13 and 14 step.
- **`ca9bfcf3`.** The mount sends the error handlers' answer to a refused bearer.

Round 3 (2026-11-27):

- **`75abe092`.** The mount answers 400 to every body the parser cannot take (an integer literal
  past the interpreter's digit limit among them), and both 16 MiB doors bound how deep a body may
  nest: `agents_memory/memory/json_body.py`, `MAX_JSON_DEPTH = 64`. Tests: `tests/test_json_body.py`,
  `tests/test_memory_web_api.py`, `agents_memory/platform/test_mcp_http.py`.
- **`fc11862a`.** The document tool pages teach `warnings[]` (the four codes), not the removed
  `degraded` flag; a doc test holds them to it.
- **`917fe882`.** The deployment page states each door's answer to a malformed body, and the
  warning the document tools answer without a key.

Gate: the coordinator's full `bash scripts/gate_local.sh` on `917fe882` (dirty=no), every step
PASS:

```
commit: 917fe882eb364863b3c95fdc0f175f5f18a8f8b2 dirty=no; mode: full; ruff: PASS; lock: PASS; secrets: PASS; collect: PASS; unit: PASS 1266 passed, 1268 skipped, 49 deselected, 7 warnings in 66.21s; memory-gates: PASS 12 passed in 5.35s; platform-db: PASS 1283 passed, 19 skipped, 49 deselected in 177.05s; e2e: PASS 14 passed, 32 skipped, 2537 deselected in 4.37s; restore: PASS restore drill: PASS 26 migrations, restored dump equals the source, PUBLIC cannot connect; ad-contract: PASS 11 passed in 10.50s (agents_debate 3d9d49cda0e4 dirty=no); coverage: PASS TOTAL 10377 / 996 / 90%; js: PASS 8 passed in 5.74s; image: PASS; result: PASS
```

Not run: the browser suite (the four `tests/ui` modules skipped, as without `AM_UI_E2E=1` they
do), and the two gates by the records step.

Open issues of this half after the review and its records: `notes-forgotten-before-the-clear`
(AMFIX-5), `retention-window-skips-investigations` (AMMEM-4, the owner's decision),
`workbench-browser-suite-never-run` (CRITIC-3 of round 1),
`replay-after-purge-may-recreate-investigation-rows` (an observation under AMDOOR-4),
`breaker-ignores-dead-index-and-model` (an observation under AMFIX-2, the owner's decision) and
the frozen relay (`frozen-a2a-relay`). This half of the plan has a plan file since these records:
[the plan](../plans/2026-11-21-three-layer-rescue.md).

## Final review remainder (2026-11-28)

One low finding of the final review was the dev worker's to close: the observation under
AMDOOR-4 that a call replayed under the key of a finding, a ruled-out line or a provenance row
might write the row again after the purge of an archived team (agents_debate's NEW-689). Traced
on a real Postgres 16 through the real functions: each record written as `am_app`, the team
archived as the route archives it, the purge run as the job runs it, then each call replayed
under the same key with the same request and with another one. No replay reaches the three
statements and no row comes back. As deployed the replay is refused before the store (the
archive revoked the team's key; the context gate answers `NOT_FOUND` to an archived team). Past
the gate (the kill switch, the rollback of 0019) the replay meets the key's event, which the
purge keeps, so it is not a create, and each `INSERT` runs only when the event was created. No
product code changed.

- **`4a319deb`.** Three Postgres tests pin why, one per record, in
  `agents_memory/memory/test_replay_after_purge.py`: each replays past the context gate and
  checks that the replay reaches the event `INSERT`, never the projection `INSERT`, and that the
  team keeps no row. With each road opened on purpose in a working tree, all three fail.

The issue [`replay-after-purge-may-recreate-investigation-rows`](../issues/2026-11-27-replay-after-purge-may-recreate-investigation-rows.md)
is resolved; its Outcome section holds the trace and what such a replay answers past the gate
(nothing is written; left as it is). Checks run for this entry: the three tests and the database
tests of the purge guard and the investigations repo on a throwaway Postgres (90 passed), and
`GATE_AD_ROOT=none bash scripts/gate_local.sh --fast --no-db` on `4a319deb` (`result: PASS`).
The full gate is the coordinator's, after these records.

## Final records (2026-11-28)

The final records of the three-layer rescue were written on 2026-11-28 in both repositories; agents_debate's
are its `docs/changelogs/2026-11-28-rescue-final-state.md` on `review/2026-11-21-three-layer-review`, with the
goal's seven conditions, one by one, and every owner item with its command. This section completes the one above
for the two commits of the remainder it did not name, records the gate as a clean environment ran it on the
branch's last commit, and says what the owner still provides for this half. "By the commit's account" marks a
check the records step did not run and did not see in a log.

The two commits after `4c41b4b7`, tests only:

- **`1c74a5bf`** (REM-3; agents_debate's NEW-694). `agents_memory/memory/test_replay_after_purge.py` pinned the
  INSERTs of `claim_provenance`, `sources`, `findings` and `ruled_out` that a replay under the key of a purged
  record must not reach, and not the quote's `INSERT INTO agents_memory.claim_content`
  (`record_claim_provenance`), which has no conflict clause. By the commit's account, moved above
  `if not created:` in a working tree it wrote a new `claim_content` row under the purged team on a replay past the
  gate, and the file still passed (3 passed on a real Postgres). The provenance test now fails on it two ways: no
  statement the replay ran starts with `INSERT INTO agents_memory.claim_content`, and `claim_content` is counted in
  `TABLES`, which `_nothing_written` reads. Either alone fails with the INSERT moved. The file passes again (3
  passed, against a throwaway Postgres provisioned and migrated as the gate's `setup_db` does); the product file
  was restored byte for byte; `gate_local.sh --fast --no-db` PASS.
- **`4a980994`** (NEW-698). `test_validation_error_is_one_envelope_on_http_and_mcp`
  (`tests/test_surface_parity.py`) proved that a rejected argument value is never echoed by searching the whole
  HTTP body for it. The body also carries `error.request_id`, a random UUID (`agents_memory/platform/error_handlers.py:141`),
  which can hold `abc` or `999`. In the clean-environment gate of 2026-11-28 the id held `abc` (`...-8abc-1ed6...`)
  and the first parameter set failed on `assert 'abc' not in r.text` although nothing was echoed. The assertion now
  searches every key and value of the body apart from `error.request_id` (`_without_request_id`, line 148; the
  assertion at line 174). By the commit's account: a request id pinned to hold both values fails the test as it was
  (2 failed) and passes the fixed one (3 passed); a message that echoes the value fails the fixed test in all three
  parameter sets; the file 11 passed; `gate_local.sh --fast --no-db` PASS; no other test has the weakness. The
  commit's message puts the chance at about one run in seventy; agents_debate's register row holds that count and
  two others beside it.

Gate: a clean environment ran `bash scripts/gate_local.sh --fast` on `4a980994` (dirty=no) on 2026-11-28. Every
step PASS, result PASS. The coordinator's summary, without the lines of the e2e step's skips, which are counted
below, and without its last line (the folder of the step logs):

```
== gate_local summary ==
commit: 4a980994cb8be1725c86b94aae6409f00285ff5a dirty=no
mode: fast
ruff: PASS
lock: PASS
secrets: PASS
collect: PASS
unit: PASS 1266 passed, 1271 skipped, 49 deselected, 7 warnings in 77.43s (0:01:17)
memory-gates: PASS 12 passed in 5.44s
platform-db: PASS 1283 passed, 19 skipped, 49 deselected in 189.46s (0:03:09)
e2e: PASS 14 passed, 32 skipped, 2540 deselected in 4.37s
restore: PASS restore drill: PASS 26 migrations, restored dump equals the source, PUBLIC cannot connect
ad-contract: PASS 11 passed in 10.97s (agents_debate 2f3303130b4e dirty=no)
coverage: PASS TOTAL 10377 996 90%
js: PASS 8 passed in 7.38s
image: SKIP --fast
result: PASS
```

- **`image` was not run**, and could not be: `--fast` skips it, and Docker Desktop's engine does not answer on the
  host that ran the gate (the owner's containers run under it, so it was not restarted). The step's last run is the
  full gate on `917fe882` (image PASS, above), and `git diff --name-only 917fe882..4a980994` names documents and two
  test files alone. The issue
  [`platform-image-not-built-on-the-final-tree`](../issues/2026-11-28-platform-image-not-built-on-the-final-tree.md)
  holds it.
- **The e2e step's 32 skips**, counted in the step's log: one test for the A2A fleet's keys unset, the four
  `tests/ui` browser suites ([`workbench-browser-suite-never-run`](../issues/2026-11-27-workbench-browser-suite-never-run.md),
  skipped again) and 27 disposable-RAGFlow QA opt-ins, four of them also naming the QA DSN.
- **`memory-gates`** is the rehearsal's line in the summary (12 passed); the memory gates themselves, which run
  `agents_memory/memory` against the gate's Postgres (`scripts/ci/run_memory_gates.sh:61`), passed 1218, the three
  tests of `test_replay_after_purge.py` among what its `collect` step lists.

Open issues of this half after these records: `platform-image-not-built-on-the-final-tree` (the owner's Docker
engine), `workbench-browser-suite-never-run` (the owner's live stack), `breaker-ignores-dead-index-and-model`,
`retention-window-skips-investigations` and `notes-forgotten-before-the-clear` (the owner's decisions), and the
frozen relay (`frozen-a2a-relay`). Resolved: `replay-after-purge-may-recreate-investigation-rows`.

**What the owner still provides for this half:**

1. Docker Desktop's engine restarted, then the full gate from this checkout:
   `GATE_AD_ROOT=<agents_debate checkout> GATE_PG_PORT=<a free port> bash scripts/gate_local.sh` (without
   `--fast`; `image` must print PASS).
2. The live stack up (the gateway and the platform, with RAGFlow for the viewer module), then
   `AM_UI_E2E=1 .venv/bin/python -m pytest -m e2e tests/ui`; its counts and its date go into this changelog. With
   the search service up, agents_debate's recall case of its row I-086 (a published debate recalled by the index),
   which is not written yet, runs against this platform.
3. Three decisions, each on its issue file: the breaker's scope, the retention window's reach, and the tags
   already in the event log of notes forgotten before the clear.

The branch was not pushed when this section was written; it was pushed later on 2026-11-28, and its pull request
(#16, against `main`) is open, not merged (the subsection after this one). The records step ran neither the gate nor a browser; the checks it ran for this
entry are at the end of this section.

Checks run for this entry (on the tree of this commit): `GATE_AD_ROOT=none .venv/bin/python -m pytest -q
-p no:cacheprovider tests/test_docs_truth.py tests/test_docs_cli_examples.py tests/test_repository_layout.py`,
60 passed; the redaction scan's patterns by hand over the eight files this entry changed or added, no hit; the 45
commit-shaped tokens of their added lines, each a commit on one of the two review branches; their 370 relative
links, each resolving. The gate itself was not run.

### Pushed and on review (2026-11-28, after the final records)

The branch was pushed on 2026-11-28, at 11:44 by the host's clock, 80 commits over `main`, and is on review in
[pull request #16](https://github.com/yalotein/agents_memory/pull/16), with agents_debate's
[pull request #3](https://github.com/yalotein/agents_debate/pull/3); neither is merged, and nothing was tagged or released. The pre-push hook was not
installed on the machine that pushed, so no gate ran at the push: the gate's result is the clean-environment run
above, and the commits after it changed documents only. Before the push, every blob of this branch was read with a
scanner for credential-shaped strings against everything the remote holds outside it: fourteen values, each already
held by the remote. This commit also corrects the sentences that said the branch was not pushed: the handoff's first
paragraph, the plans board (its list and its table), this entry's opening and its final-records section, and the plan
file's status and its next action.

Checks for this commit: in this checkout, with `GATE_AD_ROOT=none`,
`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_docs_truth.py tests/test_docs_cli_examples.py
tests/test_repository_layout.py` printed `60 passed`; `.venv/bin/python scripts/security/scan_secrets.py --tracked
--fail-on-defaults` printed `OK: no known insecure default secrets found.`; and every relative link of the four changed
documents resolves. No gate ran for this commit: it changed documents only.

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
- Deploy this platform at `3ef13fb6` or later before agents_debate's final-review build: a labelled
  source attaches to the finding of its label (migration `0026_claim_provenance_source_label.sql` in
  `3ef13fb6`; an older platform down to `a9c1f205` matches a source by its text). Run
  `python -m agents_memory.memory.migrate` before deploying a platform built with migration 0026
  ([after 0.3.1](../usage/upgrading-to-0.3.md#after-031-a-citation-keeps-its-own-label-migration-0026)).
