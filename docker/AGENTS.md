# DOCKER / OPS SUBTREE

## OVERVIEW
`docker/` contains deployment and local orchestration assets for the core stack.

## WHERE TO LOOK
- Main compose profiles: `docker/docker-compose.yml`, `docker/docker-compose-base.yml`
- Process bootstrap: `docker/entrypoint.sh`, `docker/launch_backend_service.sh`
- Config templates: `docker/service_conf.yaml.template`, `docker/.env` (local, not committed)
- Nginx config: `docker/nginx/`

## CONVENTIONS
- Keep compose variable names synchronized with template/env usage.
- Keep startup scripts and compose service names aligned.
- Document profile-specific behavior when changing compose files.

## ANTI-PATTERNS
- Do not commit secrets or populated env files.
- Do not hardcode machine-specific absolute paths.
- Do not change exposed ports without updating docs and dependent scripts.

## COMMANDS
```bash
docker compose -f docker-compose-base.yml up -d
docker compose -f docker-compose.yml up -d
bash launch_backend_service.sh
```

## NOTES
- If you touch compose profiles, verify docs and default `.env` assumptions still match.
- Startup scripts should remain idempotent for local development loops.
