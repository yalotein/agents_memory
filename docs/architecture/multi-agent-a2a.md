# Multi-Agent A2A (Agent-to-Agent)

> **Status:** ✅ protocol + test env work (the real implementation is the *demo agent*).
> P3 hardening applied to the demo agent: per-caller `hmac.compare_digest` auth + ACL enforcement and
> a single `/a2a/skills` source of truth.
> 🟡 `extensions/a2a/` has only `skills.py`; the `server`/`registry`/`client`/`models` modules its
> integration test imports are 📐 **absent**. See [`component-status.md`](component-status.md).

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

1. The caller is identified by `X-Caller-Agent`. Its expected key is looked up in the registry; the
   presented `X-Agent-API-Key` is compared with **`hmac.compare_digest`** (constant-time, no
   `sk_a2a_` prefix shortcut). An unknown caller **or** a wrong key → **`401`**.
2. The caller→callee edge is checked against the registry **ACL** (`can_call` /
   `can_be_called_by`). A caller without permission → **`403`**.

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

| Agent | Capabilities | Can call (ACL) |
|-------|--------------|----------------|
| alpha | chat, technical_discussion, ask_opinion | beta, gamma |
| beta  | chat, code_review, ask_opinion | alpha, gamma |
| gamma | chat, architecture_design, ask_opinion | alpha, beta |

The `acl` (`can_call`/`can_be_called_by`) is fully meshed across the three test agents and is now
enforced in the **live demo server** (`401` unknown caller/wrong key → `403` ACL deny). The
in-process integration test's `AgentRegistry` (importing the absent `extensions.a2a.registry`)
remains a *second*, unreconciled enforcement path — see Gotchas.

A **real (non-test) deployment** identity lives in `.env.a2a`:
`A2A_AGENT_ID=ragflow_agent`, `A2A_API_KEY=sk_a2a_ragflow_agent_CHANGEME` (placeholder;
the real value lives only in the git-ignored `.env.a2a`), `A2A_CONFIG_PATH=/app/config/agents.yaml`.

## The Skill registry (`extensions/a2a/skills.py`)

A capability-advertisement system. `SkillRegistry` is a class-level global keyed by name, with
`_by_category`/`_by_agent` indexes. `@register_skill` introspects a function signature to build
`SkillParameter`s. Built-ins include `health_check`, `list_agents`, `query_knowledge`/`rag_chat`
(bound to `agent_id="ragflow_agent"`), `ask_opinion`, and `write_plan` (→ `docs/plans/{title}.md`).
`add_skills_endpoint(app, agent_id, agent_name)` attaches `GET /a2a/skills`, `/a2a/skills/{name}`,
`/a2a/skills/category/{category}`. The built-ins return placeholder data — this is contract
scaffolding.

**Single source of truth for `/a2a/skills` (P3).** There is now exactly **one** `/a2a/skills`
source: the demo agent no longer hand-maintains a second, drifting skills list inline in `main.py` —
its endpoint is fed from the same registry, so what `/a2a/skills` advertises and what the registry
holds cannot drift apart. A drift-guard test asserts the advertised set is a subset of the registry.
(If a real `extensions/a2a/server.py` later lands, the `component-status.md` entry flips accordingly.)

## Test environment (`docker-compose.test.yml`)

Three demo-agent containers + supporting infra on the `agents_test_network` bridge:

| Service | Image | Host port |
|---------|-------|-----------|
| agent-alpha / beta / gamma | built from `demo_agent/Dockerfile` (py3.11) | 8010 / 8011 / 8012 → 8000 |
| postgres | `pgvector/pgvector:pg16` (db `agents_test`, seeded by `demo_agent/sql/init.sql`) | 5433 → 5432 |
| redis | `redis:7-alpine` (declared, unused by demo code) | 6380 → 6379 |
| supabase_rest | `postgrest/postgrest:v12.0.1` (stripped Supabase REST) | 3000 |

Agents resolve peers by Docker DNS hostname on internal port 8000; each healthchecks via
`curl http://localhost:8000/health`.

```bash
docker compose -f docker-compose.test.yml up -d --build
python tests/test_real_a2a.py        # drive the live agents
docker compose -f docker-compose.test.yml down -v
```

## Test suites

- **`tests/test_real_a2a.py`** ✅ — a plain asyncio script (not pytest) that talks to the live
  agents over `localhost:8010/8011/8012`: parallel health, `list_agents`, point-to-point + cascade
  `ask_opinion` (shared `trace_id`), `/chat` conversation, 10× concurrency, error handling; writes
  JSON+MD reports. ⚠ report paths are hardcoded to a previous developer's machine-specific paths.
- **`extensions/testing/test_a2a_integration.py`** 📐 — in-process pytest that imports
  `extensions.a2a.{server,registry,client,models}` (absent) and asserts endpoints (`/a2a/health`,
  `AgentRegistry`, `A2AClient.build_request`) that the demo server doesn't expose. **Cannot be
  collected today** — it documents an intended package that was never committed.

## Gotchas (summary)

- Auth (P3) = per-caller `hmac.compare_digest` + ACL on the **live demo server**: `401` unknown
  caller / wrong key, `403` ACL deny, `400` unknown action, `200` ok. Keys are still **plaintext
  shared secrets** (injected via env, not the YAML) — adequate for the test fleet, not real PKI.
- Two still-unreconciled A2A implementations (demo server vs. the integration test's expected
  `extensions.a2a.*` package); both now enforce an ACL, but from different code.
- `ask_opinion` is canned, not LLM-backed; memory is process-local (lost on restart).
- `demo_agent/sql/init.sql` uses MySQL-style inline `INDEX` — invalid Postgres DDL.
