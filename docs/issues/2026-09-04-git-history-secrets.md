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

## Status (2026-09-04)

- [x] **Ruling recorded** — owner decision: history retained (private single-maintainer
      repo); rotation is the compensating control. Recorded in SECRETS.md "Known exposure".
- [x] **CI refs-scan gate wired** — new `history-secret-scan` job in `.github/workflows/ci.yml`
      runs `scan_secrets.py --refs HEAD --fail-on-defaults` with `fetch-depth: 0`, in
      **advisory** mode (`continue-on-error`) so CI stays green while history is retained.
- [ ] **Rotate the OpenRouter key at the provider** — the one remaining mandatory action;
      needs the owner's OpenRouter account (no API path exists without it). Update
      `secrets.env` (`RAGFLOW_LLM_API_KEY`) on every machine afterwards. Confirm with a
      provider call using the new key (never print it).
- [ ] *(conditional)* Scrub + flip the CI job to a hard gate — only if the repo goes
      multi-maintainer/public, or the owner chooses rewrite later (`git filter-repo`,
      force-push all remotes, re-clone everywhere).

## Acceptance checks (when done)

- Rotation confirmed by a call to the provider with the new key (never print it).
- CI `history-secret-scan` job runs on every push (advisory until any future scrub).
- SECRETS.md ruling stays current while the repo remains private/single-maintainer.

## Why recorded instead of fixed

Rotation needs the owner's provider account; history rewrite is destructive and
coordinated. Tracked as M5 in
[`../plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).
