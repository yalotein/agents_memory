# DevEx Review

## Verdict

**The API grammar is promising; the first-run story is still the sharp edge.** A developer should be able to tell in under five minutes whether the system is unwired, memory-only, or RAG-ready. The current docs and scripts blur those states.

## Developer Journey

```mermaid
flowchart LR
  A["Clone repo"] --> B["Install editable package"]
  B --> C["Load secrets"]
  C --> D["Start/check dependencies"]
  D --> E["Login"]
  E --> F["Call /v1/capabilities"]
  F --> G["Call /v1/agent"]
  G --> H["Understand exact current state"]
```

## Friction Points

| Step | Current Friction | Plan Fix Needed |
|---|---|---|
| Start | `start_all.sh` exports placeholder secrets and only precondition-checks RAGFlow/MCP. | Source `scripts/secrets.sh`, run a loud preflight, and say exactly which services it starts. |
| Health | Script expects `"ok": true`, app returns `status:"ok"`. | Stabilize `/health` and `/v1/ready` JSON and update scripts. |
| Chat | `chat_with_agent.py` handles current `200 accepted` placeholder. | Teach it the new closed error envelope and `agent_core_unwired`. |
| Docs | `docs/plans/QUICK_START.md` still says port `8008`, hardcoded a previous developer's machine-specific paths, and real RAG answers. | Retire or rewrite it during P0; do not keep a misleading quickstart. |
| Capabilities | No machine-readable "what works" endpoint yet. | Ship `/v1/capabilities` early and make blocked/unwired states explicit. |

## Recommended Copy Standard

Use three visible states everywhere:

- `real` — implemented and tested in this checkout.
- `unwired` — route/auth shell exists, but the backing core is absent.
- `blocked` — cannot work until an owner-named blocker is resolved.

Avoid "zero-to-call" until the real memory turn exists. In P0, say "zero-to-placeholder-call" or "zero-to-honest-unwired-call." The phrasing is less glamorous, but it prevents the first developer interaction from feeling like a bait-and-switch.

## DX Acceptance Gates

- Fresh clone can run one documented command path without machine-specific paths.
- The quickstart output matches the real placeholder in P0 and the real memory response in P1.
- Every failed route returns the closed error envelope with a stable `code`.
- `/v1/capabilities` is sufficient for clients to hide blocked/unwired operations.
