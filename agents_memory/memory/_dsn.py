"""DSN resolution helpers shared by the migration runner and the repo.

Reads a ``postgresql://`` DSN from the environment (preferred) or the repo-root
``secrets.env`` (git-ignored fallback), and rewrites it to the
``postgresql+psycopg://`` SQLAlchemy scheme (psycopg 3 — plain ``postgresql://``
defaults to psycopg2, which is not installed).

Three env vars:
  * ``AGENTS_MEMORY_DSN``          — runtime DML role (am_app); used by repo.py
  * ``AGENTS_MEMORY_MIGRATE_DSN``  — DDL role (am_migrate); used by migrate.py
  * ``AGENTS_MEMORY_MAINT_DSN``    — cross-tenant maintenance role (am_maint: BYPASSRLS, DML,
    no DDL); used by the maintenance jobs, which fall back to the migration DSN when unset
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

APP_DSN_ENV = "AGENTS_MEMORY_DSN"
MIGRATE_DSN_ENV = "AGENTS_MEMORY_MIGRATE_DSN"
MAINT_DSN_ENV = "AGENTS_MEMORY_MAINT_DSN"


def _repo_root() -> Path:
    # agents_memory/memory/_dsn.py -> repo root is three parents up.
    return Path(__file__).resolve().parents[2]


def read_secrets_env(key: str) -> str | None:
    """Best-effort read of ``key`` from repo-root ``secrets.env`` (git-ignored)."""
    secrets = _repo_root() / "secrets.env"
    if not secrets.is_file():
        return None
    for raw in secrets.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == key:
            return value.strip().strip("'\"")  # secrets.env may quote values
    return None


def to_sqlalchemy_url(dsn: str) -> str:
    """Rewrite a raw ``postgresql://`` DSN to the psycopg-3 SQLAlchemy scheme."""
    if dsn.startswith("postgresql+psycopg://"):
        return dsn
    if dsn.startswith("postgresql://"):
        return "postgresql+psycopg://" + dsn[len("postgresql://") :]
    if dsn.startswith("postgres://"):
        return "postgresql+psycopg://" + dsn[len("postgres://") :]
    return dsn


def resolve_dsn(env_var: str, *, required: bool = True) -> str | None:
    """Resolve ``env_var`` from the environment or ``secrets.env`` and rewrite it.

    Returns ``None`` if unset and ``required`` is False; raises otherwise.
    """
    raw = os.environ.get(env_var) or read_secrets_env(env_var)
    if not raw:
        if required:
            raise RuntimeError(
                f"{env_var} is not set (checked environment and secrets.env)."
            )
        return None
    return to_sqlalchemy_url(raw)


def maint_dsn() -> str:
    """The maintenance DSN (am_maint), else the migration DSN for deployments without am_maint."""
    dsn = resolve_dsn(MAINT_DSN_ENV, required=False)
    if dsn:
        return dsn
    log.warning("%s is not set: maintenance runs as the migration role (%s)", MAINT_DSN_ENV, MIGRATE_DSN_ENV)
    return resolve_dsn(MIGRATE_DSN_ENV)
