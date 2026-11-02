#!/usr/bin/env bash
# Provision runtime/DDL roles without putting passwords in command arguments.
set -euo pipefail
{
  printf '\\getenv am_migrate_pw AM_MIGRATE_PASSWORD\n'
  printf '\\getenv am_app_pw AM_APP_PASSWORD\n'
  cat /opt/agents-memory/provision_schema.sql
} | psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1
