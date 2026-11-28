# testing

The A2A demo agent and the tests around it. *A2A* (agent-to-agent) is the protocol the demo
agents use to call each other. Nothing in this folder ships in the product; it exists so the
A2A path and the shared key check can be tested with real processes. The dialect is private
(not A2A 1.0) and the fleet is frozen: no new features
([record](../../docs/issues/2026-11-22-frozen-a2a-relay.md)).

| Files | What they are |
| --- | --- |
| [demo_agent/](demo_agent/) | A small agent; three copies of it (Alpha, Beta, Gamma) form the test fleet |
| [a2a_skills_contract.py](a2a_skills_contract.py) | Canonical demo A2A skill/action list + accessors (test-only contract, single source of truth for `/a2a/skills`) |
| [test_demo_agent.py](test_demo_agent.py), [test_demo_agent_auth.py](test_demo_agent_auth.py), [test_demo_agent_ask.py](test_demo_agent_ask.py) | Tests of the demo agent: its routes, its per-caller key checks, and one agent asking another over real HTTP |
| [test_apikey.py](test_apikey.py) | Tests of the shared key check in [`agents_memory/auth/apikey.py`](../auth/apikey.py) |

To run the fleet itself, see
[Testing and development](../../docs/architecture/testing-and-development.md).
