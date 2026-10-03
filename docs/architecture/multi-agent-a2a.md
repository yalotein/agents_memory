# Multi-Agent A2A (Agent-to-Agent)

> **Status:** ✅ protocol + test env work (the real implementation is the *demo agent*).
> P3 hardening applied to the demo agent: per-caller `hmac.compare_digest` auth + ACL enforcement and
> a single `/a2a/skills` source of truth.
> 🟡 `extensions/a2a/` is an empty placeholder (no modules); the `server`/`registry`/`client`/`models`
> modules its integration test imports are 📐 **absent**. See [`component-status.md`](component-status.md).

A2A is a lightweight HTTP/JSON protocol that lets agents call **each other directly** — a *lateral*
channel beside the central orchestrator. Use it for low-latency cross-agent exchanges like
"ask another agent's opinion" in a multi-agent discussion, without routing through Layer 2.

The canonical implementation is **`extensions/testing/demo_agent/main.py`** — a minimal FastAPI
agent. The three test agents (alpha/beta/gamma) are all the same image with different identity env.

## Wire protocol

**Inbound — `POST /a2a/call`.** Headers:

| Header | Required | Meaning |
|--------|:--:|---------|
| `X-Agent-API-Key` | ✔ | caller's API key |
| `X-Request-ID` | ✔ | request id |
| `X-Caller-Agent` | ✔ | caller's agent id |
| `X-Trace-ID` | — | propagated for cascade tracing |

Body `A2ARequest = {agent_type, action, params, context, request_id}`.
Response `A2AResponse = {request_id, status, data, error, trace_id, agent_id, timestamp}`.

**Auth (P3 — per-caller key + ACL).** Each inbound `/a2a/call` is authenticated and authorized
before dispatch:

1. The caller is identified by `X-Caller-Agent`. Its expected key is looked up in the per-caller key
   map; the presented `X-Agent-API-Key` is compared with **`hmac.compare_digest`** (via the shared
   `extensions/auth` comparator). Once any peer key or ACL is configured, an unknown caller **or** a
   wrong key → **`401`** (fail-closed; there is no bypass). Only the truly zero-config dev
   single-agent mode still falls back to the legacy `sk_a2a_` prefix check (`main.py:265-272`).
2. The caller→callee edge is checked against the registry **ACL**: the demo server enforces
   `can_be_called_by` (callee-side) plus the optional per-agent `allowed_actions` allowlist. The ACL
   is **inbound-only** — an outbound `can_call` direction was removed from the YAML because nothing
   read or enforced it. A caller without permission → **`403`**.

Only after auth+ACL pass does action dispatch run. Status-code contract: **`401`** unknown
caller / wrong key, **`403`** ACL denied, **`400`** unknown action, **`200`** success.

**Action dispatch** (`if/elif` on `action`):
- `health_check` → `{status, agent_id, agent_name}`
- `chat` → runs against in-memory per-session memory
- `ask_opinion` → a hard-coded per-agent opinion string (the multi-agent "discussion" primitive; no
  real LLM call yet)
- `get_capabilities` → `{agent_id, capabilities}`
- `list_agents` → `{agents: [...]}`
- unknown action → **HTTP `400`** with a `status="failed"` body (callers can detect failure by
  status code)

**Outbound — `A2AClient.call()`** looks up the target in the registry, builds `{base_url}/a2a/call`,
sets the `X-` headers, POSTs, and wraps failures into a `status="failed"` envelope rather than
raising.

**Other endpoints:** `GET /health`, `POST /chat` (auto-delegates to a peer if the message mentions
another agent's name), `GET /a2a/agents`, `GET /a2a/skills`, `GET /`.

## Agent registry, capabilities & ACL

`config/test_agents.yaml` is the registry. Each agent has `host/port/protocol/capabilities/api_key/
health_check`. The demo agent loads it (`AgentState._load_config`), reads its own capabilities, and
builds `other_agents` (base_url `http://{host}:{port}`) for every peer. **As of P3 it also loads the
`acl` block and the per-caller keys**, which back the `401`/`403` auth path above. (The committed
`api_key` values are `CHANGEME` placeholders; the effective per-agent key is injected at runtime via
the `A2A_*` env / `.env.a2a`, see `docker-compose.test.yml` — no real key lives in the YAML.)

| Agent | Capabilities |
|-------|--------------|
| alpha | chat, technical_discussion, ask_opinion |
| beta  | chat, code_review, ask_opinion |
| gamma | chat, architecture_design, ask_opinion |

The `acl` block (`can_be_called_by`, plus the optional `allowed_actions` allowlist) is fully meshed
across the three test agents, and it is **inbound-only**: the **live demo server enforces** the
callee-side direction (`can_be_called_by`) plus the per-agent `allowed_actions` allowlist
(`main.py:274-295`): a caller not in `allowed_callers` → 403. There is deliberately **no outbound
`can_call` key** in the YAML — the dispatch path never checked one, so it was deleted as dead
config. The table above documents exactly what the fleet enforces. The in-process integration
test's `AgentRegistry` (importing the absent
`extensions.a2a.registry`) remains a *second*, unreconciled enforcement path — see Gotchas.

A **real (non-test) deployment** identity lives in `.env.a2a`:
`A2A_AGENT_ID=ragflow_agent`, `A2A_API_KEY=sk_a2a_ragflow_agent_CHANGEME` (placeholder;
the real value lives only in the git-ignored `.env.a2a`), `A2A_CONFIG_PATH=/app/config/agents.yaml`.

## The demo skill contract (`extensions/testing/a2a_skills_contract.py`)

The former `SkillRegistry` scaffolding that lived at `extensions/a2a/skills.py` (class-level global
registry, `@register_skill` decorator, six canned placeholder built-ins, and the never-mounted
`add_skills_endpoint` helper) was **deleted** — it had zero live consumers and presented placeholder
scaffolding as the A2A layer (see
[`2026-09-29-a2a-skills-registry-placeholder.md`](../issues/2026-09-29-a2a-skills-registry-placeholder.md)).

**Single source of truth for `/a2a/skills` (P3, now test-only).** There is exactly **one**
`/a2a/skills` source: the demo agent's endpoint serves the 3-entry `DEMO_A2A_SKILLS` list from
`extensions/testing/a2a_skills_contract.py` (via `get_demo_a2a_skills()`) instead of
hand-maintaining a second copy inline in `main.py`, so what `/a2a/skills` advertises and the
canonical list holds cannot drift apart. A drift-guard test
(`extensions/testing/test_demo_agent_auth.py`) asserts the advertised set equals the canonical set.
This module is **test-only**: it documents the demo action list, not an A2A capability registry.
(If a real `extensions/a2a/server.py` later lands, the
`component-status.md` entry flips accordingly.)

## Test environment (`docker-compose.test.yml`)

Three demo-agent containers + supporting infra on the `agents_test_network` bridge:

| Service | Image | Host port |
|---------|-------|-----------|
| agent-alpha / beta / gamma | built from `demo_agent/Dockerfile` (py3.11) | `127.0.0.1`: 8010 / 8011 / 8012 → 8000 (loopback only, for the host e2e tests) |
| postgres | `pgvector/pgvector:0.8.0-pg16` (db `agents_test`, seeded by `demo_agent/sql/init.sql`) | not published — compose network only |
| redis | `redis:7.4.5-alpine` (declared; injected `REDIS_URL` is never read — see below) | not published — compose network only |

**Network posture:** the fleet is a single-user, **one-fleet-per-machine** test rig. Only the three
agent ports are published, and only on host loopback; Postgres/Redis are unreachable from the host
(and the fleet Postgres password is the generated `A2A_FLEET_PG_PASSWORD` from `secrets.env`, not a
committed literal). Do not reuse this compose file on a shared host or as a deployment template.

**Dead infra:** compose injects `DATABASE_URL` and `REDIS_URL` into the agents, and `init.sql`
seeds `agent_messages`, `a2a_call_log`, and `agent_state` tables — but the demo code never reads
those env vars or tables (chat memory is an in-process per-session dict, last 5 turns only, lost on
restart; nothing logs A2A calls). Nothing writes them either; treat the Postgres container as
scaffolding until a future slice wires it up.

Agents resolve peers by Docker DNS hostname on internal port 8000; each healthchecks via
`curl http://localhost:8000/health`.

```bash
docker compose -f docker-compose.test.yml up -d --build
python tests/test_real_a2a.py        # drive the live agents
docker compose -f docker-compose.test.yml down -v
```

## Test suites

- **`tests/test_real_a2a.py`** ✅ — now a real pytest module (marked `e2e`, so `pytest -m "not
  e2e"` excludes it from unit runs) that talks to the live agents over
  `localhost:8010/8011/8012`: parallel health, `list_agents`, point-to-point + cascade
  `ask_opinion` (shared `trace_id`), `/chat` conversation, 10× concurrency, error handling; writes
  JSON+MD reports to the repo root (`test_report.json` / `test_report.md`, override with
  `REPORT_DIR`) — the old machine-specific hardcoded paths are gone.
- **`extensions/testing/test_a2a_integration.py`** — **deleted 2026-10-03** (Wave 3, TESTING-03):
  every test structurally skipped on `extensions.a2a.{server,registry,client,models}`, which are
  absent from this checkout, so the file documented an intended package that was never committed
  and could never run here. The design record lives in this document and
  [`component-status.md`](component-status.md), not in dead tests.

## Gotchas (summary)

- Auth (P3) = per-caller `hmac.compare_digest` + fail-closed ACL on the **live demo server** (once
  any peer key or ACL is configured): `401` unknown caller / wrong key, `403` ACL deny (callee-side
  `can_be_called_by` / `allowed_actions`), `400` unknown action, `200` ok. Only the zero-config
  dev single-agent mode still falls back to the `sk_a2a_` prefix check. Keys are still **plaintext
  shared secrets** (injected via env, not the YAML) — adequate for the test fleet, not real PKI.
- Two still-unreconciled A2A implementations (the live demo server vs. the integration test's
  expected `extensions.a2a.*` package, which is absent so that test only skips) — only the demo
  server actually enforces anything today.
- `ask_opinion` is canned, not LLM-backed; memory is process-local (last 5 turns per session, lost
  on restart) — the compose Postgres/Redis plumbing is dead infra, not shared memory.
