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
