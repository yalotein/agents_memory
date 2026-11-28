# The platform image has not been built on the final tree of the branch

Status: open, low; blocked on the owner's Docker engine. Recorded 2026-11-28 by the final records of the
three-layer rescue (agents_debate's board row I-089, in its `docs/changelogs/2026-11-28-rescue-final-state.md`).

## What is wrong

The gate's `image` step clones the checkout at its head, builds `agents-memory-platform:gate` from
`deploy/Dockerfile.platform`, checks that the web bundle is in the image, imports the four entry modules and
creates both apps, and builds the compose test images (`scripts/gate_local.sh:201-240`). `--fast` skips it
(`scripts/gate_local.sh:7`, `:91`).

The step's last run is the full gate on `917fe882` (image PASS, the coordinator's run of 2026-11-27). On the
branch's last commit, `4a980994`, a clean environment ran the gate in `--fast` mode on 2026-11-28: every step
passed and the summary reads `image: SKIP --fast`. It could not be run in full mode there: Docker Desktop's engine
does not answer on that host (a ping on its socket gets no answer in ten seconds and every `docker` call waits
for ever, first seen at about 01:50 on 2026-11-28), and the owner's containers run under it, so it was not
restarted.

## Risk

Small here, and exactly this: between `917fe882` and `4a980994` the diff names documents and two test files
alone (`git diff --name-only 917fe882..4a980994`), so the image the step would build is of the same product
sources as the one that passed. What does not exist is the record that the image of the branch's last commit
builds and imports, which is the step's own claim.

## Proposed fix

The owner restarts Docker Desktop, then runs the full gate from this checkout, without `--fast`:

```bash
GATE_AD_ROOT=<agents_debate checkout> GATE_PG_PORT=<a free port> bash scripts/gate_local.sh
```

`image` must print PASS, and `result` with it.

## Acceptance checks

- The command above prints `image: PASS` and `result: PASS` on `4a980994` or its successor, and the
  [rescue changelog](../changelogs/2026-11-22-three-layer-rescue.md) records the run and its date.
- `--fast` keeps skipping the step and saying so in the summary (`image: SKIP --fast`), as
  `scripts/gate_local.sh:91` does.

## Why recorded, not fixed

The step needs Docker's engine, which does not answer on the host that ran the clean-environment gate; the owner's
containers run under it, so this rescue may not restart it. Everything else in the gate passed on the same commit.
