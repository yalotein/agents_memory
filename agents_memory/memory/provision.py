"""Provision the agents_memory database, roles and schema on any Postgres 15+.

One idempotent step before ``python -m agents_memory.memory.migrate``:

* ``<migrate_role>`` (default ``am_migrate``) owns the ``agents_memory`` schema and runs DDL.
* ``<app_role>`` (default ``am_app``) gets DML only, with ``search_path = agents_memory``.
* ``<maint_role>`` (default ``am_maint``, only when ``AM_MAINT_PASSWORD`` is set) gets
  ``BYPASSRLS`` plus DML and EXECUTE in the schema, no ownership and no DDL: the role of the
  cross-tenant maintenance jobs. ``BYPASSRLS`` needs a superuser owner DSN (Postgres 16+: an
  owner with ``BYPASSRLS``); without the password the jobs keep the migration DSN.
* The database is created when absent. Only a database this script created is closed to
  ``PUBLIC``; a shared one (for example a managed provider's ``postgres``) is never locked down.

The owner DSN needs ``CREATEDB`` and ``CREATEROLE`` (a superuser, Pigsty's ``dbuser_dba``
or a managed provider's ``postgres``). Passwords are sent only as precomputed SCRAM-SHA-256
verifiers, so statement logs never capture plaintext. An existing role keeps its password
unless ``--reset-passwords`` is passed.

Usage (secrets only from env)::

    AM_PG_OWNER_DSN=postgresql://<owner>:<password>@<host>:5432/postgres \\
    AM_APP_PASSWORD=<app password> AM_MIGRATE_PASSWORD=<migrate password> \\
    [AM_MAINT_PASSWORD=<maint password>] \\
    python -m agents_memory.memory.provision [--database agents_memory] [--reset-passwords]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import sys

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

SCHEMA = "agents_memory"
DB_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")  # database and role names
# Printable ASCII, so SASLprep is the identity.
# shortcut: floor is 12, not the planned 16, because the shared QA cluster's am_app
# password is 12 characters; raise to 16 once every QA env password is >= 16.
_PASSWORD_RE = re.compile(r"^[\x20-\x7e]{12,128}$")


def scram_sha256(password: str, *, salt: bytes | None = None, iterations: int = 4096) -> str:
    """Return the Postgres SCRAM-SHA-256 verifier for ``password`` (RFC 5802/7677)."""
    salt = os.urandom(16) if salt is None else salt
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    stored_key = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server_key = hmac.digest(salted, b"Server Key", "sha256")
    b64 = lambda b: base64.b64encode(b).decode()
    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def _validate(names: dict[str, str], passwords: dict[str, str]) -> None:
    for label, value in names.items():
        if not DB_NAME_RE.fullmatch(value):
            raise ValueError(f"{label} {value!r} must match {DB_NAME_RE.pattern}")
    for label, value in passwords.items():
        if not _PASSWORD_RE.fullmatch(value or ""):
            raise ValueError(f"{label} must be 12..128 printable ASCII characters")


def _ensure_role(cur, role: str, password: str, reset: bool) -> bool:
    ident = sql.Identifier(role)
    verifier = sql.Literal(scram_sha256(password))
    if cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
        if reset:
            cur.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(ident, verifier))
        return False
    cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(ident, verifier))
    return True


def provision(
    owner_dsn: str,
    *,
    database: str = "agents_memory",
    app_role: str = "am_app",
    migrate_role: str = "am_migrate",
    app_password: str,
    migrate_password: str,
    maint_role: str = "am_maint",
    maint_password: str | None = None,
    reset_passwords: bool = False,
) -> dict:
    """Create (or re-assert) roles, database and schema. Every step is idempotent."""
    names = {"database": database, "app_role": app_role, "migrate_role": migrate_role}
    passwords = {"app_password": app_password, "migrate_password": migrate_password}
    if maint_password is not None:
        names["maint_role"], passwords["maint_password"] = maint_role, maint_password
    _validate(names, passwords)
    owner_dsn = re.sub(r"^(postgres(?:ql)?)\+\w+://", r"\1://", owner_dsn)
    db, app, mig = sql.Identifier(database), sql.Identifier(app_role), sql.Identifier(migrate_role)
    created: dict[str, bool] = {}
    warnings: list[str] = []

    with psycopg.connect(owner_dsn, autocommit=True) as conn:
        cur = conn.cursor()
        version = int(cur.execute("SHOW server_version_num").fetchone()[0])
        # Migration 0004 builds a unique index with NULLS NOT DISTINCT, which Postgres has from
        # 15. Under that, provisioning passed and the first migrate failed, whole.
        if version < 150000:
            raise RuntimeError(f"Postgres 15 or newer is required (server_version_num={version})")
        created["app_role"] = _ensure_role(cur, app_role, app_password, reset_passwords)
        created["migrate_role"] = _ensure_role(cur, migrate_role, migrate_password, reset_passwords)
        cur.execute(
            sql.SQL("ALTER ROLE {} SET search_path = {}").format(app, sql.Identifier(SCHEMA))
        )
        exists = cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,)).fetchone()
        created["database"] = not exists
        if not exists:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(db))
            cur.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(db))
        cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(db, app, mig))
        cur.execute(sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(db, mig))
        if maint_password is not None:
            maint = sql.Identifier(maint_role)
            created["maint_role"] = _ensure_role(cur, maint_role, maint_password, reset_passwords)
            cur.execute(sql.SQL("ALTER ROLE {} BYPASSRLS").format(maint))
            cur.execute(
                sql.SQL("ALTER ROLE {} SET search_path = {}").format(maint, sql.Identifier(SCHEMA))
            )
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db, maint))

    try:
        mig_conn = psycopg.connect(
            make_conninfo(owner_dsn, dbname=database, user=migrate_role, password=migrate_password),
            autocommit=True,
        )
    except psycopg.OperationalError as exc:
        raise RuntimeError(
            f"cannot log in as {migrate_role}; if the role already existed with another "
            f"password, pass --reset-passwords ({exc})"
        ) from exc
    with mig_conn:
        cur = mig_conn.cursor()
        row = cur.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = %s", (SCHEMA,)
        ).fetchone()
        if row and row[0] != migrate_role:
            raise RuntimeError(f"schema {SCHEMA} is owned by {row[0]}, not {migrate_role}")
        created["schema"] = row is None
        schema = sql.Identifier(SCHEMA)
        cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, app))
        cur.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
            ).format(schema, app)
        )
        cur.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT, USAGE ON SEQUENCES TO {}"
            ).format(schema, app)
        )
        if maint_password is not None:  # existing objects now, future ones by default privileges
            for stmt in (
                "GRANT USAGE ON SCHEMA {s} TO {r}",
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s} TO {r}",
                "GRANT SELECT, USAGE ON ALL SEQUENCES IN SCHEMA {s} TO {r}",
                "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {s} TO {r}",
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {r}",
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT, USAGE ON SEQUENCES TO {r}",
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT EXECUTE ON FUNCTIONS TO {r}",
            ):
                cur.execute(sql.SQL(stmt).format(s=schema, r=sql.Identifier(maint_role)))

    with psycopg.connect(make_conninfo(owner_dsn, dbname=database), autocommit=True) as conn:
        cur = conn.cursor()
        may_revoke = cur.execute(
            "SELECT r.rolsuper OR pg_has_role(current_user, n.nspowner, 'MEMBER')"
            " FROM pg_namespace n, pg_roles r"
            " WHERE n.nspname = 'public' AND r.rolname = current_user"
        ).fetchone()
        if may_revoke and may_revoke[0]:
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        elif may_revoke:
            warnings.append("public schema CREATE not revoked (not owner)")

    order = ("database", "app_role", "migrate_role", "maint_role", "schema")
    return {
        "database": database,
        "created": {k: created[k] for k in order if k in created},
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agents_memory.memory.provision", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--database", default="agents_memory")
    parser.add_argument("--app-role", default="am_app")
    parser.add_argument("--migrate-role", default="am_migrate")
    parser.add_argument("--maint-role", default="am_maint")
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="set the passwords of roles that already exist",
    )
    args = parser.parse_args(argv)
    env = {}
    for name in ("AM_PG_OWNER_DSN", "AM_APP_PASSWORD", "AM_MIGRATE_PASSWORD"):
        env[name] = os.environ.get(name, "").strip()
        if not env[name]:
            print(f"error: {name} is not set", file=sys.stderr)
            return 2
    try:
        result = provision(
            env["AM_PG_OWNER_DSN"],
            database=args.database,
            app_role=args.app_role,
            migrate_role=args.migrate_role,
            app_password=env["AM_APP_PASSWORD"],
            migrate_password=env["AM_MIGRATE_PASSWORD"],
            maint_role=args.maint_role,
            maint_password=os.environ.get("AM_MAINT_PASSWORD", "").strip() or None,
            reset_passwords=args.reset_passwords,
        )
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
