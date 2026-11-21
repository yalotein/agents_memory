# config

Configuration files that are checked into the repository. Today this is only the agent
list for the A2A test fleet, the three demo agents that talk to each other in tests.

| File | What it is |
| --- | --- |
| [test_agents.yaml](test_agents.yaml) | The demo agents (Alpha, Beta, Gamma), their hosts, ports and abilities, used by `deploy/docker-compose.test.yml`. It holds no keys: each agent reads its key from an environment variable in `secrets.env` (for example `A2A_ALPHA_KEY`). |
