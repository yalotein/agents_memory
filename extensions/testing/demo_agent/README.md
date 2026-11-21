# demo_agent

A small agent for testing A2A calls and short-term memory. The test fleet runs three copies
of it (Alpha, Beta and Gamma) from `deploy/docker-compose.test.yml`, on loopback ports
`8010`-`8012`.

To run it outside Docker, create its environment from `environment.yml` (Python 3.13 and
the packages in `requirements.demo.txt`).

| Path | What it is |
| --- | --- |
| [main.py](main.py) | The agent's web app: chat, A2A endpoints and health check |
| [demo_models.py](demo_models.py) | Request, response and chat message models |
| [demo_state.py](demo_state.py) | Per-caller key checks, who may call whom, and short-term memory |
| [sql/](sql/) | The script that sets up the fleet's test database |
| [Dockerfile](Dockerfile) | Builds the agent image used by `deploy/docker-compose.test.yml` |
| [environment.yml](environment.yml) | Conda environment for running the agent locally |
| [requirements.demo.txt](requirements.demo.txt) | Python packages the agent needs, used by both the Dockerfile and `environment.yml` |
| `.venv/` | Local virtual environment created by the setup steps; not committed. |
