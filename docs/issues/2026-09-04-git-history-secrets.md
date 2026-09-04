# 2026-09-04 — Git history contains reachable secrets (M5, owner-gated)

## What is wrong

The working tree passes the tracked-file scan
(`python scripts/security/scan_secrets.py --tracked --fail-on-defaults`, CI-gated), but the
same scan with `--refs HEAD` reports **65 findings** (at review time): a live-shaped
OpenRouter API key reachable from three blobs, and valid JWTs embedded in
`docs/plans/REAL_TESTING_SUMMARY.md`. Containment commit `8ec44ec` removed them from the
tree only.

Evidence: run `python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults`.

## Risk

Anyone with read access to this repository can extract the OpenRouter key and run up
provider spend; the JWTs are shorter-lived but identify users/sessions. The repo must be
treated as **not shareable** until rotation at minimum.

## Required owner actions (destructive — explicit go-ahead needed)

1. **Rotate the OpenRouter key at the provider** (mandatory regardless of any scrub). Update
   `secrets.env` (`RAGFLOW_LLM_API_KEY`) on every machine that uses it.
2. **Decide: scrub vs. ruling.**
   - Scrub: rewrite history (`git filter-repo`) to purge the blobs, then force-push every
     remote and have all clones re-clone. This invalidates all existing clone URLs and open
     PRs; it is a coordinated operation.
   - Ruling: document in `SECRETS.md` that history is intentionally retained for a private
     single-maintainer repo, with rotation as the compensating control. Acceptable only while
     the repo stays private and single-maintainer.
3. **Gate CI on the refs scan**: add a workflow job running
   `scan_secrets.py --refs HEAD --fail-on-defaults` (mode exists; just not wired).

## Acceptance checks (when done)

- `--refs HEAD` scan exits 0, or the SECRETS.md ruling is recorded and dated.
- CI has a failing refs-scan job (demonstrate with a synthetic fixture if needed).
- Rotation confirmed by a call to the provider with the new key (never print it).

## Why recorded instead of fixed

Rotation needs the owner's provider account; history rewrite is destructive and
coordinated. Tracked as M5 in
[`../plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).
