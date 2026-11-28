# The private A2A relay and demo fleet are frozen

Status: **open, deferred on purpose** (recorded 2026-11-22, rescue Wave 9 row 9.3). Severity
of the deferred findings: one Medium (EXCH-11), the rest Medium or Low on test code.

## What is frozen

- The platform relay `/am/v1/a2a/peers*` in
  [`agents_memory/platform/a2a_web.py`](../../agents_memory/platform/a2a_web.py).
- The demo agent [`agents_memory/testing/demo_agent/`](../../agents_memory/testing/demo_agent/),
  its skill list [`a2a_skills_contract.py`](../../agents_memory/testing/a2a_skills_contract.py),
  the three-agent fleet [`deploy/docker-compose.test.yml`](../../deploy/docker-compose.test.yml)
  with [`config/test_agents.yaml`](../../config/test_agents.yaml), and the fleet scripts
  (`scripts/interactive_client.py`, `scripts/a2a_converse.py`, `scripts/test_a2a_fleet.sh`).

Both speak a private 0.1 dialect (`POST /a2a/call` with `X-Agent-API-Key`). It is **not** the
public A2A 1.0 protocol and it is **not** the product's agent-exchange layer. Remote agents
join debates through agents_debate, which builds A2A 1.0 seats as a client in its own Wave 9
(three-layer rescue plan, design ruling B24).

Frozen means: no new features and no new callers. Security fixes still land. The existing
tests keep running in the gate, so the code stays working until its fate is decided.

## Why it is recorded instead of fixed

Ruling B24 of the three-layer rescue keeps the two release trains apart: agents_debate's plan
neither extends nor deletes this code, and agents_memory decides its fate later. Fixing the
findings below would extend a surface no product path uses.

## Deferred findings

From agents_debate's three-layer review (`42-fix-list-part-2.md`, RC-19):

| Finding | Severity | Evidence | Deferred fix |
|---|---|---|---|
| EXCH-11 | Medium | `agents_memory/platform/a2a_web.py:236` reports a peer timeout as `peer_unavailable` with no reason; `:67` and `:75` strip the trailing slash from the unstripped value, so a base URL with surrounding spaces is stored with them | Catch `httpx.TimeoutException` first and return `peer_call_failed` with reason `timeout`; keep the relay timeout (`PEER_TIMEOUT_SECONDS = 15`, `:27`) above the peer's own or pass the remaining seconds in a header; return `value.strip().rstrip("/")` |
| EXCH-03 | High (ruling) | `agents_memory/testing/demo_agent/main.py` serves a private dialect whose only peer is the test fleet | The docs half is done here: the docs call it a private 0.1 dialect. A public A2A dialect in AM is not planned; agents_debate is the A2A 1.0 client |
| EXCH-05 | Medium | `ask_opinion` returns fixed text (`demo_agent/main.py:360`); dead `A2A_API_KEY` and `A2A_CONFIG_PATH` constants (`main.py:73-74`) and the `A2A_AGENT_ID`/`A2A_API_KEY`/`A2A_CONFIG_PATH` template entries (`config/secrets.env.example:429-432`) | Delete the dead settings; a model-backed turn only if the fleet is revived |
| EXCH-12 | Low | Outbound `ask_peer` calls carry no `X-Original-Caller` (`demo_agent/main.py`) | Send it and refuse when the original caller is not in the target's `can_be_called_by` |
| MIFC-01 | High (ruling) | The relay verbs are HTTP only (`a2a_web.py`), absent from MCP and the Skill | Not asked of AM (design 20, B24); add registry rows only if the relay is revived |
| ARCH-03 (demo half) | High | The demo agent's canned reply and its request models live in test code | The product half is agents_debate's `A2AProvider`; the demo half waits with the fleet |

## When the freeze lifts

Pick one, in one change set:

1. **Delete** the relay, its routes and error codes, the demo fleet, its compose file, config
   and scripts, and their tests; drop the `a2a` acceptance scenario; update
   [`component-status.md`](../architecture/component-status.md),
   [`multi-agent-a2a.md`](../architecture/multi-agent-a2a.md) and the platform deployment guide.
2. **Revive** it: apply the fixes above, each with a test that fails without it (a peer that
   sleeps past the timeout answers `peer_call_failed` with reason `timeout`; `" https://x/ "`
   loads as `https://x`).

Acceptance: `git grep -n "frozen" docs/architecture/multi-agent-a2a.md` no longer matches,
and this file is closed in [`README.md`](README.md).
