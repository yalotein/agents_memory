# Deep-test readiness planning

Status: Done (owner answers incorporated; implementation and release acceptance have not started).
Owner: Codex. Date: 2026-10-13.

The original user-facing plan and requirements are in the local QA archive (`in-depth test/`), which is excluded from the release candidate. This retained document is a dated planning record, not current release acceptance.

## Scope

Inspect the current repository and historical evidence, then prepare a reviewable
Chinese plan for painless local deployment, lightweight fully remote deployment,
and real-machine acceptance of every advertised feature before shipping/open sourcing.
This task produces a plan; it does not implement the future remediation or publish anything.

## Execution checklist

- [x] Read repository instructions and the source requirements.
- [x] Inspect current packaging, CI, deployment scripts, feature status, and historical evidence.
- [x] Verify important conclusions directly against source and record present-environment limits.
- [x] Write the user-facing plan with requirement traceability, responsibilities, and release gates.
- [x] Validate document links and update the plans/changelog indexes.

## Evidence policy

Historical passing counts are context, not current-version acceptance. A skipped live
gate is not a pass. Missing features must be implemented or explicitly removed from
the release contract with an owner decision; they cannot be counted as tested.

## Execution log and outcome

- 2026-10-13 follow-up: The owner requested explicit sequential actions and their
  own responsibility at every step. Add a prominent step-by-step execution guide
  and a minimal first-step intake, retaining the supporting acceptance contract.
- 2026-10-13 follow-up completed: Added twelve sequential steps, each with owner
  actions, agent actions, deliverables, and exit criteria, plus six initial intake
  fields. Validated ordered steps, responsibilities, local links, and whitespace.
- 2026-10-13: Read requirements and repository guidance, then inspected packaging,
  CI, feature entry points, deployment scripts, and historical reports.
- 2026-10-13: Ruff 0.16.9 reported 10 findings; default pytest collection on host
  Python 3.14.6 collected 345 tests with asyncio plugin/config warnings. The
  memory/auth suites require explicit selection. No functional tests were run.
- 2026-10-13: Secret scans failed with 3 tracked findings and 67 HEAD-history
  findings; matched values were suppressed. The tracked matches are synthetic
  test/invalid-auth inputs; historical reclassification remains pending.
- 2026-10-13: Delivered the Chinese plan and updated the plans/changelog indexes.
  Verified local document targets. Planning is complete; no deployment readiness
  or release acceptance is claimed. No commits, pushes, or publishing performed.

Change record: [deep-test readiness plan](../changelogs/2026-10-13-deep-test-readiness-plan.md).

## Owner-answer revision

- Preserved the inline owner answers in `in-depth test/plan.md` (requirements.md
  still contains the original short requirements).
- Fixed scope to all README features and browser/CLI/MCP/Skill, allowing remote
  model/OCR APIs. Removed the earlier recommendation to narrow release scope.
- Added Mac-local and Mac-client/Linux-server test topology, clean-install
  isolation limits, resource-limited validation, and cost categories.
- Read-only host checks found Linux x86_64, 8 visible logical CPUs, about 15 GiB
  host memory, and a reachable Docker daemon. Mac specifications, cross-host
  reachability, hosting persistence, and cost caps remain unverified.
- Validated ordered steps, preserved answers, and local links. This is a planning
  update; no product implementation or deployment was executed.

## Tailscale/device discovery follow-up

- Owner confirmed Tailscale connectivity and requested automatic Mac discovery
  with fallback options. Linux Tailscale is Running (1.96.2); its map contains
  multiple macOS peers, including two online. No local SSH config was found.
- Asked which Mac belongs to this test. Exact macOS/chip/memory and actual
  connectivity remain unverified; no peer login attempted before identification.
- Updated the user-facing plan with read-only SSH discovery, standard SSH over
  Tailscale, local command/script fallback, and Mac-initiated remote testing.

- Owner supplied the test Mac's IP. Targeted Tailscale ping returned two pongs
  via DERP (~115–116 ms); TCP/22 timed out. No SSH login attempted, since no
  reachable SSH endpoint or configured identity was found. Mac version/hardware
  remain pending local read-only output. No addresses were added to public docs.

- Owner provided local output: macOS 14.6, build 23G80, arm64, Apple M1 Pro,
  34359738368 bytes (32 GiB). Updated the plan to mark hardware intake complete
  and require ARM64-specific install/artifact validation. No repeat intake or
  remote-login setup is needed just to read these facts. Product implementation,
  Mac application connectivity, and deployment acceptance remain pending.
