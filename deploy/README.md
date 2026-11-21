# deploy

Files that build and run agents-memory in Docker. Run every command from the repo root:
the Compose files build from the repo root and read `secrets.env` there.

| File | What it is |
| --- | --- |
| [docker-compose.platform.yml](docker-compose.platform.yml) | The platform stack: Postgres, database setup, the API, the gateway and the retention jobs. Project name `agents-memory-platform`. |
| [docker-compose.platform.ragflow.yml](docker-compose.platform.ragflow.yml) | Optional add-on that joins the platform to a Docker RAGFlow network (`AM_RAGFLOW_DOCKER_NETWORK`). |
| [Dockerfile.platform](Dockerfile.platform) | The image for the API and gateway. It also builds RAGFlow's web pages. |
| [requirements.platform.lock](requirements.platform.lock) | Exact, hashed Python packages the image installs. |
| [docker-compose.test.yml](docker-compose.test.yml) | The three-agent A2A test fleet (Alpha, Beta, Gamma) on loopback ports 8010-8012. Project name `agents-memory-test`. |

Start the platform with `python scripts/platform_deploy.py up`
([platform deployment](../docs/usage/platform-deployment.md)). Start the test fleet with
`docker compose --env-file secrets.env -f deploy/docker-compose.test.yml up -d --build`
([testing and development](../docs/architecture/testing-and-development.md)).

To refresh the lock file after changing dependencies in `pyproject.toml`:

```bash
uv pip compile pyproject.toml --universal --extra agent --generate-hashes --output-file deploy/requirements.platform.lock
```
