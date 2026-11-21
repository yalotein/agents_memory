# config

Configuration files that are checked into the repository: the settings template and the
agent list for the A2A test fleet (the three demo agents that talk to each other in tests).

| File | What it is |
| --- | --- |
| [secrets.env.example](secrets.env.example) | The template for `secrets.env`, with a fake value and a comment on every setting. `./scripts/gen_secrets.sh` copies it to `secrets.env` at the repo root (git-ignored) and fills the passwords. See the [secrets guide](../docs/usage/secrets.md). |
| [test_agents.yaml](test_agents.yaml) | The demo agents (Alpha, Beta, Gamma), their hosts, ports and abilities, used by `deploy/docker-compose.test.yml`. It holds no keys: each agent reads its key from an environment variable in `secrets.env` (for example `A2A_ALPHA_KEY`). |
