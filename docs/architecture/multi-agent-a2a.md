# Multi-agent A2A (agent-to-agent)

This page describes the private agent-to-agent dialect, the platform relay that calls it,
and the three-agent demo fleet that exercises it. Read it if you work on that relay, run the
demo fleet, or change its keys and access rules.

**Status: frozen.** This is a private 0.1 dialect (`POST /a2a/call`), not the public A2A 1.0
protocol, and it is **not the product's A2A layer**. Remote agents join debates through
agents_debate, which is an A2A 1.0 client. The relay and the demo fleet get no new features
and no new callers; security fixes still land and their tests still run in the gate. The
known findings deferred with them (EXCH-11 and others) are in
[`2026-11-22-frozen-a2a-relay.md`](../issues/2026-11-22-frozen-a2a-relay.md).

The protocol and the test fleet work. The working implementation is the demo
agent. It checks a separate key for each caller with `hmac.compare_digest`, enforces an
access list, and serves its skill list from one source of truth. The old placeholder
package `extensions/a2a/` was deleted on 2026-11-20 ([changelog](../changelogs/2026-11-20-rescue-p7.md)). See
[`component-status.md`](component-status.md).

## What A2A is for

The dialect is a lightweight HTTP/JSON protocol for the demo agents to call **each other
directly**. It was built as a side channel next to the central orchestrator, for quick
exchanges such as "ask another agent's opinion", and it exists now to test the per-caller
key check and access list with real processes.

The reference implementation is **`agents_memory/testing/demo_agent/main.py`**, a small FastAPI
agent. Its auth and memory code is in `demo_state.py`, and its request models are in
`demo_models.py`. The three test agents, alpha, beta and gamma, run the same image with
different identity settings.

The platform also has a relay, `/am/v1/a2a/peers*`, that lets a signed-in user call an
allowlisted peer of this dialect through the server without seeing the peer's key. It is
frozen with the fleet. It is configured in
[platform deployment: A2A peers](../usage/platform-deployment.md#a2a-peers).

## Wire protocol

### Incoming calls: `POST /a2a/call`

Headers:

| Header | Required | Meaning |
|--------|:--:|---------|
| `X-Agent-API-Key` | yes | the caller's API key |
| `X-Request-ID` | yes | request id |
| `X-Caller-Agent` | yes | the caller's agent id |
| `X-Trace-ID` | no | passed along so a chain of calls shares one trace |

The body is `A2ARequest = {agent_type, action, params, context, request_id}`.
The response is `A2AResponse = {request_id, status, data, error, trace_id, agent_id, timestamp}`.

### Authentication and access control

Each call to `/a2a/call` is checked in two steps before anything runs:

1. **Who is calling.** The caller names itself in `X-Caller-Agent`. The agent looks up that
   caller's expected key and compares it with `X-Agent-API-Key` using
   **`hmac.compare_digest`** (through the shared comparator in `agents_memory/auth`). An unknown
   caller or a wrong key gets **`401`**. There is no prefix shortcut and no bypass: an agent
   with no keys configured accepts no one.
2. **May they call this agent.** The caller must appear in this agent's `can_be_called_by`
   list, and, if this agent has an `allowed_actions` list, the action must be on it.
   Otherwise the answer is **`403`**. If the registry has no `acl` block at all, any caller
   with a valid key is allowed. The access list is **inbound-only**: it says who may call
   this agent, never whom this agent may call.

Only then does the action run. Status codes: **`401`** unknown caller or wrong key,
**`403`** access denied, **`400`** unknown action, **`200`** success.

### Actions

`/a2a/call` dispatches on `action`:

- `health_check` returns `{status, agent_id, agent_name}`.
- `chat` answers from the agent's in-memory history for the session.
- `ask_opinion` returns a fixed, per-agent opinion string. It is the building block of the
  multi-agent "discussion" and makes no real model call yet.
- `ask_peer` makes this agent call another agent with `{target, action, params}`.
- `get_capabilities` returns `{agent_id, capabilities}`.
- `list_agents` returns `{agents: [...]}`.
- Any other action gets **HTTP `400`** with a `status="failed"` body, so callers can detect
  the failure from the status code.

### Outgoing calls: `A2AClient.call()`

The client looks the target up in the registry, builds `{base_url}/a2a/call`, sets the `X-`
headers with this agent's own key, and posts. A failure comes back as a `status="failed"`
response instead of an exception.

### Other endpoints

| Endpoint | What it does |
|---|---|
| `GET /health` | health and status |
| `POST /chat` | chat with this agent; needs this agent's own key in `X-Agent-API-Key`. If the message names another agent, it is passed to that agent. |
| `POST /a2a/ask` | make this agent call a peer (`{target, action, params}`); needs this agent's own key. Answers 502 when the peer refuses or fails. |
| `GET /a2a/agents` | the peers this agent knows |
| `GET /a2a/skills` | the agent's skill list |
| `GET /` | basic information |

## Agent registry, keys and access list

`config/test_agents.yaml` is the registry. Each agent entry has `name`, `host`, `port`,
`protocol`, `capabilities` and `health_check`. The demo agent reads it from
`A2A_CONFIG_PATH` (default `/app/config/test_agents.yaml`) in `AgentState._load_config`. It
reads its own capabilities, and lists every other agent as a peer with the base URL
`http://{host}:{port}`. It also loads the `acl` block.

**Keys are never in the YAML.** Each agent's key comes from an environment variable named
after its id: `agent_alpha` uses `A2A_ALPHA_KEY`, `agent_beta` uses `A2A_BETA_KEY`, and so
on. `deploy/docker-compose.test.yml` passes these from `secrets.env`. The `external_callers` list
names callers that are not fleet agents, such as the platform relay `agent_web`
(`A2A_WEB_KEY`); they get a key check but are not peers.

| Agent | Capabilities |
|-------|--------------|
| alpha | chat, technical_discussion, ask_opinion |
| beta  | chat, code_review, ask_opinion |
| gamma | chat, architecture_design, ask_opinion |

The `acl` block lets every fleet agent call every other one, and also lets `agent_web` call
alpha. There is deliberately **no outbound `can_call` key**: nothing ever checked one, so it
was removed as dead config.

The settings template `config/secrets.env.example` still lists `A2A_AGENT_ID`, `A2A_API_KEY`
and `A2A_CONFIG_PATH=/app/config/agents.yaml` for a non-test agent. No such deployment
exists: nothing uses `A2A_AGENT_ID` or `A2A_API_KEY`, and the fleet sets its own
`A2A_CONFIG_PATH`. Removing them is deferred with the frozen relay (EXCH-05).

## The demo skill list (`agents_memory/testing/a2a_skills_contract.py`)

`/a2a/skills` has exactly **one** source. The demo agent serves the `DEMO_A2A_SKILLS` list
from `agents_memory/testing/a2a_skills_contract.py` (through `get_demo_a2a_skills()`), so what
the endpoint advertises and the canonical list cannot drift apart. The list has four
entries: `chat`, `ask_opinion`, `ask_peer` and `health_check`. A drift test,
`agents_memory/testing/test_demo_agent_auth.py`, checks that the advertised set equals the
canonical set.

This module is **test-only**. It documents the demo's actions; it is not a general A2A
skill registry. An earlier `SkillRegistry` scaffold in `extensions/a2a/skills.py` had no
users and was deleted (see
[`2026-09-29-a2a-skills-registry-placeholder.md`](../issues/2026-09-29-a2a-skills-registry-placeholder.md)).
No A2A server is planned here: the code is frozen.

## Test environment (`deploy/docker-compose.test.yml`)

Three demo-agent containers and supporting services run on the `agents_test_network`
bridge network:

| Service | Image | Host port |
|---------|-------|-----------|
| agent-alpha / beta / gamma | built from `demo_agent/Dockerfile` (py3.11) | `127.0.0.1`: 8010 / 8011 / 8012 → 8000 (loopback only, for the host e2e tests) |
| postgres | `pgvector/pgvector:0.8.0-pg16` (db `agents_test`, seeded by `demo_agent/sql/init.sql`) | not published — compose network only |
| redis | `redis:7.4.5-alpine` (declared; injected `REDIS_URL` is never read — see below) | not published — compose network only |

**Network posture.** The fleet is a single-user, **one-fleet-per-machine** test rig. Only the
three agent ports are published, and only on the host's loopback address. Postgres and Redis
cannot be reached from the host. The fleet's Postgres password is `A2A_FLEET_PG_PASSWORD`,
generated into `secrets.env`, not a committed value. Do not reuse this compose file on a
shared host or as a deployment template.

**Unused services.** Compose passes `DATABASE_URL` and `REDIS_URL` to the agents, and
`init.sql` creates the tables `agent_messages`, `a2a_call_log` and `agent_state`. The demo
code never reads those variables or tables, and nothing writes them. Chat history is an
in-process dictionary per session that keeps the last 5 turns and is lost on restart, and
no A2A call is logged. Treat the Postgres container as scaffolding.

Agents find each other by Docker DNS name on internal port 8000. Each one's health check is
`curl http://localhost:8000/health`.

```bash
source scripts/secrets.sh                                  # loads the A2A keys from secrets.env
docker compose -f deploy/docker-compose.test.yml up -d --build
python tests/test_real_a2a.py                              # drive the live agents
docker compose -f deploy/docker-compose.test.yml down -v
```

The compose file reads the keys from your shell, so load `secrets.env` first (or pass
`--env-file secrets.env`). If a key is missing, compose stops with a message telling you to
run `./scripts/gen_secrets.sh`. [Testing and development](testing-and-development.md)
walks through the whole demo.

## Test suites

- **`tests/test_real_a2a.py`** is a pytest module marked `e2e`, so `pytest -m "not e2e"`
  leaves it out of unit runs. It talks to the live agents at `localhost:8010/8011/8012` and
  checks: health in parallel, `list_agents`, point-to-point and chained `ask_opinion` (with a
  shared `trace_id`), a `/chat` conversation, 10 concurrent calls, and error handling. It
  writes JSON and Markdown reports (`test_report.json` and `test_report.md`) to the
  system temp folder and prints their paths; set `REPORT_DIR` to write them elsewhere.
- The unit tests of the demo agent are in `agents_memory/testing/` (`test_demo_agent.py`,
  `test_demo_agent_ask.py`, `test_demo_agent_auth.py`).
- An older in-process test, `agents_memory/testing/test_a2a_integration.py`, was deleted on
  2026-10-03. It imported an `extensions.a2a` package that was never committed, so every test
  in it skipped.

## Limits to know

- Keys are **plaintext shared secrets** passed in through the environment. That is fine for
  the test fleet, but it is not real public-key infrastructure.
- `ask_opinion` returns fixed text; no model is called.
- Chat history is per process (the last 5 turns per session) and is lost on restart. The
  compose Postgres and Redis are not shared memory.
