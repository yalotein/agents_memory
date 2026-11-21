# 2026-11-21 Tidy repository root

**What changed.** The repo root now holds only folders and the files a tool needs there.

- `.github/` is gone. It held only a CI note, and GitHub showed that note instead of the
  root `README.md`. The note's still-true sentence moved to
  [Testing and development](../architecture/testing-and-development.md#local-gate).
- Docker files moved to [`deploy/`](../../deploy/README.md): `Dockerfile.platform`,
  `requirements.platform.lock`, `docker-compose.platform.yml`,
  `docker-compose.platform.ragflow.yml` and `docker-compose.test.yml`. Build contexts point
  back to the repo root. Both Compose files now set a fixed project name
  (`agents-memory-platform`, `agents-memory-test`), so the folder name does not become the
  project name. `platform_deploy.py` still passes `--project-name`
  (`AM_COMPOSE_PROJECT_NAME`). Volume, network and container names are unchanged.
- `README_zh.md` and `CONTRIBUTING.md` moved to `docs/`; `SECRETS.md` became
  [`docs/usage/secrets.md`](../usage/secrets.md); `secrets.env.example` moved to
  `config/`. The filled `secrets.env` stays at the repo root, and
  `scripts/gen_secrets.sh` creates it from the new template path.
- The root `conftest.py` became the pytest plugin
  `tests/_support/agents_memory_policy.py`, loaded for every test path by
  `addopts = ["-p", "agents_memory_policy"]`.
- Deleted `.env.a2a.example` (nothing reads `.env.a2a`; the name stays git-ignored) and the
  root `environment.yml` conda shim.
- `tests/test_repository_layout.py` fails if a new tracked file or folder appears at the
  root outside the allowlist.

**Why.** The owner asked for a well-organized, modular root, and for GitHub to show the
user-facing README.

**Upgrade.** Run Compose commands with the new paths, for example
`docker compose --env-file secrets.env -f deploy/docker-compose.test.yml up -d --build`.
A test fleet started before this change under the old project name: stop it with the old
checkout (or `docker rm -f` the `test_*` containers) before starting it again.

**Evidence.** `ruff check .` clean; `scan_secrets.py --tracked --fail-on-defaults` OK;
`docker compose config --quiet` OK for the platform file, platform + RAGFlow override, the
test fleet, and with `--project-name`/`--env-file`/`--profile ops`; default `pytest` with
the QA database and `AGENTS_MEMORY_REQUIRE_DB=1`: 2200 passed, 46 skipped, no DB skips;
full `scripts/gate_local.sh` PASS on `2ce25fd` (dirty=no; unit 1028, memory gates 12, platform-db 1060, e2e 14, coverage 90%, image built from `deploy/Dockerfile.platform`).
