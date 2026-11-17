# Deep-test readiness plan

Date: 2026-10-13. Planning record:
[2026-10-13-deep-test-readiness.md](../plans/2026-10-13-deep-test-readiness.md).

Prepared a Chinese plan in the local QA archive (`in-depth test/plan.md`), tracing local deployment, lightweight fully remote deployment, and real-machine feature acceptance to staged implementation, owner responsibilities, and explicit release gates. The archive is not distributed with the release candidate; this changelog remains historical context.

Current baseline inspected: `55c5927ac6d3a1508401eb4c1e7f320b5768551d`.
Source inspection confirmed a deterministic orchestrator slice, stdio MCP,
DB-backed CLI behavior, and a demo-fleet Compose rather than a production stack.
The current MCP tool order contains 21 tools; historical counts are not used
as current acceptance evidence.

Checks performed:

- Ruff 0.16.9 on `extensions tests scripts`: exit 1, 10 findings.
- Host Python 3.14.6 default pytest collection: exit 0, 345 tests collected,
  with missing asyncio plugin/config warnings. No functional suite was executed.
- Tracked-file secret scan: exit 1, 3 findings. HEAD-history scan: exit 1,
  67 findings. Printed only counts and safe location/type metadata, not matched values.
  The three tracked matches occur in synthetic test/invalid-auth inputs, not proof
  of three live credential leaks; they nevertheless currently fail the CI scanner.
  Historical findings have not been individually reclassified in this planning task.
- Document link validation: all local targets in the delivered planning documents
  resolve (including existing documentation links in the updated indexes).

No product behavior changed. Implementation, fresh-machine deployment, live
feature acceptance, credential rotation, and publication remain pending.

## Follow-up: explicit execution order

At the owner's request, added a prominent twelve-step guide to the user-facing
plan. Every step states owner actions, agent actions, artifacts, and exit criteria.
The first step includes six concrete intake fields; routine engineering steps
explicitly require no manual owner action. This revision does not execute the plan.

## Follow-up: owner answers incorporated

Preserved the owner's six inline `A:` answers. The plan now requires every README
feature and all four entry points, permits remote model/OCR APIs, and proposes
the owner's Mac plus the current Linux execution host as candidate test nodes.
It requires cross-machine reachability, clean-environment validation, and
resource-limited measurements before claiming remote/lightweight acceptance.
Added service/cost categories; no purchases or paid API calls were made.
Remaining intake is Mac specifications, connectivity, and a spending cap after
service inventory, rather than repeated scope questions.

Read-only host observations: Linux x86_64, 8 visible logical CPUs, about 15 GiB
host memory, Docker client/server 29.1.3 available. These are not guaranteed
allocations or evidence of long-lived hosting or Mac access. No secret values
were read or printed, and no product implementation or deployment was performed.

## Follow-up: Tailscale discovery

Owner confirmed Tailscale as the network. Read-only discovery found Running
Tailscale 1.96.2, multiple Mac peers, and no local SSH config. Device identity is
pending owner clarification; no Mac login or configuration change was attempted.
The plan now allows automatic read-only hardware/version inspection over existing
SSH, with local command/script execution if remote login is unavailable. Private
tailnet device names, addresses, and unrelated account data are not added to docs.

After the owner identified the test Mac, two targeted Tailscale pings succeeded
over DERP (~115–116 ms); TCP/22 timed out. Updated the current next action to a
one-time local read-only hardware/version query rather than repeating device
identification or requiring remote-login setup. SSH/app-level connectivity is
not claimed as verified, and no Mac configuration was changed.

## Follow-up: Mac specifications received

Recorded owner-provided command output: macOS 14.6 (23G80), arm64, Apple M1 Pro,
32 GiB memory (34359738368 bytes). Removed the repeated hardware-information
request and made ARM64 compatibility an explicit acceptance concern. The next
engineering deliverable is the complete feature/dependency/cost inventory;
application connectivity and product acceptance are still unverified.
