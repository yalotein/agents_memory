# The Workbench browser suite has no recorded run on this branch

Status: open, medium. Recorded 2026-11-27 by the final whole-system review of the three-layer
rescue (finding CRITIC-3 of its first round; agents_debate's register row NEW-582).

Dated 2026-11-28: a clean environment ran the gate in `--fast` mode on `4a980994`, the branch's
last commit, and its e2e step skipped the four suites again (14 passed, 32 skipped). The run
still waits on the owner's live stack, whose keys are the owner's; agents_debate's board holds it
as its row I-090. The command below is unchanged.

## What is wrong

The browser suite, four modules under `tests/ui` (`test_workbench_team.py`,
`test_workbench_content.py`, `test_workbench_datasets.py`, `test_ragflow_viewer_annotations.py`;
21 test functions), skips at import unless `AM_UI_E2E=1` is set, with the reason "browser suite:
set AM_UI_E2E=1 with the live stack up" (`tests/ui/test_workbench_team.py:10-11` and the same
lines of the other three). The gate's `e2e` step selects `-m "e2e or ragflow"`
(`scripts/gate_local.sh:264`) and quotes every skip reason, so the skip is visible but fails
nothing: the full gate on `917fe882` passed with those four suites among its skips.

The last full run the records name is the rescue P5 entry
(`docs/changelogs/2026-11-20-rescue-p5.md:37`: `AM_UI_E2E=1 pytest -m e2e tests/ui`, 16 passed).
Since then the Workbench was restyled (row 10.3) and its evidence view, workspace pages and
dialogs changed (rows 8.5, 10.4, 10.6, wave K), and no record shows the suite run against them.

## Risk

A regression in the Workbench's behaviour in a real browser (sign-in, the workspace switcher,
the evidence view, the annotation dialogs, the RAGFlow viewers) passes every gate: the unit
tests and the keyboard walk do not drive the pages in a browser.

## Proposed fix

Run the suite on the final tree with the live stack: `AM_UI_E2E=1 .venv/bin/python -m pytest -m e2e
tests/ui` (the gateway and the platform up; RAGFlow for the viewer module), fix what it finds,
and record the run with its counts in the rescue changelog.

## Acceptance checks

- The command above exits 0 on `917fe882` or its successor, and the rescue changelog records the
  counts and the date.
- The four modules' skip reason still names the opt-in, as `docs/architecture/testing-and-development.md`
  describes for the `e2e` step.

## Why recorded, not fixed

Running the suite needs the live stack and a browser; the records step may not start services,
and a failure it finds is a fix of its own.
