# `scripts/chat_with_agent.py` still posts to the removed root `/agent` route

Status: resolved 2026-11-21, low. Recorded 2026-11-21 in the 0.3.1 closure review (finding F3); first noted as
"not fixed" in the R7 entry of [release 0.3.0](../changelogs/2026-11-20-release-0.3.0.md#r7-readme-quick-start-tiers-on-a-fresh-clone-2026-11-21).

## What is wrong

`scripts/chat_with_agent.py:157-158` posts `{message, session_id}` to `{AGENT_URL}/agent`. The
root `/agent` alias was removed in 0.3.0 (P13-1) and answers 404; the route is
`POST /am/v1/agent/messages` with `thread_id`. `scripts/start_all.sh:156` still prints the script
as the next step, and `CLAUDE.md` lists it under common commands.

## Risk

An operator following `start_all.sh` gets a 404 from the first chat. No data or security impact.

## Proposed fix

Point the client at `POST /am/v1/agent/messages`, send the stored session id as `thread_id`, and
keep the session file format. Alternatively delete the script and drop the two references.

## Acceptance checks

- With the platform on `:8009` and a valid key, one message through the script answers 200.
- A unit test pins the request path and body field names.

## Why recorded, not fixed

Pre-existing since 0.3.0 and outside the 0.3.1 closure scope (the review left it as a skip).

## Resolution

Fixed on 2026-11-21 after the 0.3.1 tag, with a test that fails without the fix: the script posts `{thread_id, message}` to `POST /am/v1/agent/messages` (`send_message`), pinned by `tests/test_chat_with_agent.py`.
